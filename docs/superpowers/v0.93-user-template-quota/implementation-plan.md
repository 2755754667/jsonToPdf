# v0.93 User Template Quota Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a lightweight user system and template-level PDF export quotas so multiple users can compete for the same template quota under Celery concurrency.

**Architecture:** Reuse the v0.92 `export_quotas.scope_type/scope_key` design. Persist lightweight users and template records, attach `user_id`, `template_id`, and quota scope fields to each job, then let the worker claim the job-specific template quota before rendering. If a template quota is not configured, keep the v0.92 global quota as fallback.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, PostgreSQL, SQLite test fixtures, Celery, pytest.

---

## File Structure

- Modify `app/db/models.py`: add `User`, `PdfTemplate`, and job association/quota scope fields.
- Create `alembic/versions/20260601_0005_add_users_and_template_quota.py`: add user/template tables and job columns.
- Create `app/services/users.py`: resolve optional `X-User-Key`, normalize user identity, and upsert users.
- Create `app/services/pdf_templates.py`: seed built-in templates, resolve template records, and expose template quota helpers.
- Modify `app/services/jobs.py`: accept `user_id`, `template_id`, `quota_scope_type`, and `quota_scope_key`.
- Modify `app/services/export_quotas.py`: add scoped quota response helpers and job quota claim/release helpers.
- Modify `app/services/failure_penalties.py`: prefer `X-User-Key` before `X-Client-Key`.
- Modify `app/api/routes.py`: resolve user and template context when creating normal jobs.
- Modify `app/api/designer.py`: resolve user and special `__design__` template context for designer jobs.
- Modify `app/api/admin.py`: add user, template, and template quota admin endpoints; extend experiment stats.
- Modify `app/api/schemas.py`: add user/template/quota response schemas and include user/template fields in job responses.
- Modify `app/workers/tasks.py`: claim and release job-specific quota scope.
- Modify `scripts/submit_samples.py`: add `--user-key`, `--user-prefix`, and `--user-count`.
- Modify tests:
  - `tests/test_jobs_api.py`
  - `tests/test_designer_api.py`
  - `tests/test_worker_task.py`
  - `tests/test_submit_samples.py`

## Task 1: Add Data Model and Migration

**Files:**
- Modify: `app/db/models.py`
- Create: `alembic/versions/20260601_0005_add_users_and_template_quota.py`
- Test: `tests/test_jobs_api.py`

- [x] Add `User` and `PdfTemplate` models.

Update imports in `app/db/models.py`:

```python
from sqlalchemy import Boolean, CHAR, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
```

Expected model shape:

```python
class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True, index=True)
    display_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class PdfTemplate(Base):
    __tablename__ = "pdf_templates"

    id: Mapped[str] = mapped_column(GUID(), primary_key=True, default=lambda: str(uuid.uuid4()))
    template_name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    template_type: Mapped[str] = mapped_column(String(50), nullable=False, default="built_in")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)
```

- [x] Add nullable fields to `Job`.

Expected fields:

```python
user_id: Mapped[str | None] = mapped_column(GUID(), ForeignKey("users.id"), nullable=True, index=True)
template_id: Mapped[str | None] = mapped_column(GUID(), ForeignKey("pdf_templates.id"), nullable=True, index=True)
quota_scope_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
quota_scope_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
```

- [x] Create migration with tables, indexes, and job columns.

Migration must:

```text
create users
create pdf_templates
add jobs.user_id
add jobs.template_id
add jobs.quota_scope_type
add jobs.quota_scope_key
create indexes for users.user_key, pdf_templates.template_name, jobs.user_id, jobs.template_id
seed built-in templates: invoice, report, resume, proposal, product_catalog, __design__
```

Use fixed UUID strings for seeded templates so SQLite and PostgreSQL tests can assert stable IDs when needed.

- [x] Run migration checks.

Run:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current
```

Expected: current revision is `20260601_0005`.

## Task 2: Add User Resolution Service

**Files:**
- Create: `app/services/users.py`
- Modify: `app/services/failure_penalties.py`
- Test: `tests/test_jobs_api.py`

- [x] Create `app/services/users.py`.

Required constants and functions:

```python
USER_KEY_HEADER = "x-user-key"

def normalize_identity(value: str) -> str:
    normalized = " ".join(value.strip().split())
    return normalized[:180]

def request_user_key(request: Request) -> str | None:
    header_value = request.headers.get(USER_KEY_HEADER)
    if header_value is None or not header_value.strip():
        return None
    return normalize_identity(header_value)

def get_or_create_user(db: Session, user_key: str) -> User:
    user = db.scalar(select(User).where(User.user_key == user_key))
    if user is not None:
        return user
    user = User(user_key=user_key, display_name=user_key)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user
```

- [x] Update failure penalty identity priority.

`resolve_client_key(request)` should use:

```text
X-User-Key -> X-Client-Key -> request IP
```

Expected output examples:

```text
X-User-Key: alice   -> user:alice
X-Client-Key: load  -> client:load
IP fallback         -> ip:127.0.0.1
```

- [x] Add tests.

Test cases:

```python
def test_create_job_with_user_key_creates_user_and_links_job(...):
    response = client.post("/jobs", json=payload, headers={"X-User-Key": "alice"})
    assert response.status_code == 202
    user = db_session.query(User).filter_by(user_key="alice").one()
    job = db_session.get(Job, response.json()["id"])
    assert job.user_id == user.id
    assert job.client_key == "user:alice"
```

```python
def test_failure_penalty_prefers_user_key_over_client_key(...):
    for _ in range(5):
        client.post("/jobs", json=bad_payload, headers={"X-User-Key": "alice", "X-Client-Key": "shared"})
    assert db_session.get(ClientFailurePenalty, "user:alice") is not None
    assert db_session.get(ClientFailurePenalty, "client:shared") is None
```

## Task 3: Add Template Resolution and Template Quota Admin API

**Files:**
- Create: `app/services/pdf_templates.py`
- Modify: `app/api/admin.py`
- Modify: `app/api/schemas.py`
- Test: `tests/test_jobs_api.py`

- [x] Create template service.

Required constants and functions:

```python
TEMPLATE_EXPORT_SCOPE_TYPE = "template"
BUILT_IN_TEMPLATE_NAMES = ["invoice", "report", "resume", "proposal", "product_catalog"]
DESIGN_TEMPLATE_DISPLAY_NAME = "用户设计模板"

def get_or_create_pdf_template(db: Session, template_name: str, template_type: str = "built_in") -> PdfTemplate:
    template = db.scalar(select(PdfTemplate).where(PdfTemplate.template_name == template_name))
    if template is not None:
        return template
    template = PdfTemplate(
        template_name=template_name,
        display_name=template_name,
        template_type=template_type,
        active=True,
    )
    db.add(template)
    db.commit()
    db.refresh(template)
    return template

def template_quota_scope(template: PdfTemplate) -> tuple[str, str]:
    return TEMPLATE_EXPORT_SCOPE_TYPE, template.id
```

- [x] Add schemas.

Required schema names:

```text
PdfTemplateResponse
PdfTemplateListResponse
TemplateQuotaResponse
UserResponse
UserListResponse
UserJobsResponse
```

- [x] Add admin endpoints.

Required endpoints:

```text
GET /admin/templates
GET /admin/templates/{template_name}
GET /admin/templates/{template_name}/export-quota
PUT /admin/templates/{template_name}/export-quota
GET /admin/users
GET /admin/users/{user_key}/jobs
```

- [x] Add API tests.

Test cases:

```python
def test_put_template_export_quota_sets_resume_quota(client, db_session):
    response = client.put("/admin/templates/resume/export-quota", json={"total_count": 5})
    assert response.status_code == 200
    body = response.json()
    assert body["scope_type"] == "template"
    assert body["limited"] is True
    assert body["total_count"] == 5
```

```python
def test_admin_templates_lists_quota_summary(client):
    client.put("/admin/templates/resume/export-quota", json={"total_count": 5})
    response = client.get("/admin/templates")
    assert response.status_code == 200
    assert any(item["template_name"] == "resume" for item in response.json()["items"])
```

## Task 4: Wire Job Creation to User and Template Context

**Files:**
- Modify: `app/services/jobs.py`
- Modify: `app/api/routes.py`
- Modify: `app/api/designer.py`
- Modify: `app/api/schemas.py`
- Test: `tests/test_jobs_api.py`, `tests/test_designer_api.py`

- [x] Extend `create_job()`.

Signature:

```python
def create_job(
    db: Session,
    template_name: str,
    data: dict[str, Any],
    experiment_options: dict[str, Any] | None = None,
    client_key: str | None = None,
    user_id: str | None = None,
    template_id: str | None = None,
    quota_scope_type: str | None = None,
    quota_scope_key: str | None = None,
) -> Job:
```

- [x] Update `/jobs`.

Flow:

```text
validate template_name
user_key = request_user_key(request)
user = get_or_create_user(db, user_key) if present
template = get_or_create_pdf_template(db, payload.template_name)
quota_scope_type, quota_scope_key = template_quota_scope(template)
persist job with user/template/quota fields
enqueue worker
```

- [x] Update `/designer/jobs`.

Use:

```text
template_name = DESIGN_TEMPLATE_NAME
template_type = "designer"
quota_scope_type = "template"
quota_scope_key = __design__ template id
```

- [x] Extend `JobResponse`.

Add nullable response fields:

```text
user_id
template_id
quota_scope_type
quota_scope_key
```

- [x] Add tests for normal and designer jobs.

Expected assertions:

```python
assert job.user_id == user.id
assert job.template_id == template.id
assert job.quota_scope_type == "template"
assert job.quota_scope_key == template.id
```

## Task 5: Add Job-Specific Quota Claim and Release

**Files:**
- Modify: `app/services/export_quotas.py`
- Modify: `app/workers/tasks.py`
- Test: `tests/test_worker_task.py`

- [x] Add scoped quota helpers.

Required helper behavior:

```text
claim_job_export_quota(db, job)
  -> if job.quota_scope_type/key has configured quota, claim that quota
  -> if configured template quota is exhausted, return exhausted
  -> if no template quota row exists, fallback to global quota
  -> if no global quota row exists, allow unlimited

release_claimed_export_quota(db, claimed_scope)
  -> release the same scope that was claimed
```

Important: do not call the existing `claim_export_quota()` directly for the template fallback decision, because it intentionally returns `True` when a quota row is missing. First check whether the template quota row exists; only fallback to global when the template quota row is absent.

Suggested return type:

```python
@dataclass(frozen=True)
class ClaimedQuota:
    scope_type: str
    scope_key: str

@dataclass(frozen=True)
class QuotaClaimResult:
    allowed: bool
    claimed: ClaimedQuota | None
```

- [x] Update worker.

Replace:

```python
quota_claimed = False
if not claim_global_export_quota(db):
    ...
quota_claimed = True
```

With:

```python
quota_claim = claim_job_export_quota(db, job)
if not quota_claim.allowed:
    job.status = JobStatus.quota_exhausted.value
    job.error_message = QUOTA_EXHAUSTED_MESSAGE
    job.finished_at = utc_now()
    db.commit()
    return {"job_id": job_id, "status": JobStatus.quota_exhausted.value}
```

On failure:

```python
if quota_claim.claimed is not None:
    release_claimed_export_quota(db, quota_claim.claimed)
```

- [x] Add worker tests.

Required test cases:

```text
template quota total_count=1, two users, two resume jobs -> one succeeded, one quota_exhausted
template quota missing, global quota total_count=1 -> global fallback still works
template quota missing, global quota missing -> unlimited behavior still works
template quota claimed then PDF fails -> template quota is released
quota_exhausted does not create ClientFailurePenalty
```

## Task 6: Extend Experiment Stats

**Files:**
- Modify: `app/api/admin.py`
- Modify: `app/api/schemas.py`
- Test: `tests/test_jobs_api.py`

- [x] Extend `GET /admin/experiment-stats`.

Add:

```json
{
  "users": {"total": 3},
  "template_quotas": [
    {
      "template_name": "resume",
      "scope_type": "template",
      "scope_key": "<template-id>",
      "limited": true,
      "total_count": 5,
      "remaining_count": 0,
      "claimed_count": 5
    }
  ]
}
```

- [x] Keep existing response keys.

Must not remove:

```text
jobs
export_quota
failure_penalties
```

- [x] Add test.

Expected assertions:

```python
assert body["users"]["total"] == 2
assert body["template_quotas"][0]["template_name"] == "resume"
assert body["template_quotas"][0]["remaining_count"] == 0
```

## Task 7: Extend Submit Samples Script

**Files:**
- Modify: `scripts/submit_samples.py`
- Test: `tests/test_submit_samples.py`

- [x] Add CLI options.

```text
--user-key
--user-prefix
--user-count
```

Validation rules:

```text
--user-key cannot be combined with --user-prefix
--user-count requires --user-prefix
--user-count must be >= 1
```

- [x] Add request header.

When `--user-key alice`:

```text
X-User-Key: alice
```

When `--user-prefix load-user --user-count 3`, requests rotate:

```text
load-user-1
load-user-2
load-user-3
load-user-1
```

- [x] Add tests.

Test cases:

```python
def test_submit_directory_sends_user_key_header(...):
    ...
    assert request.headers["X-user-key"] == "alice"
```

```python
def test_submit_directory_rotates_user_prefix(...):
    ...
    assert captured_user_keys == ["load-user-1", "load-user-2", "load-user-1"]
```

## Task 8: Documentation and Smoke Test

**Files:**
- Modify: `README.md`
- Modify: `docs/architecture.md`
- Modify: `docs/implementation-plan.md`
- Test: Docker smoke command sequence

- [x] Update README with v0.93 usage.

Must include:

```powershell
Invoke-RestMethod -Method Put `
  -Uri http://127.0.0.1:8000/admin/templates/resume/export-quota `
  -ContentType "application/json" `
  -Body '{"total_count":5}'

.\.venv\Scripts\python.exe .\scripts\submit_samples.py .\sample_json_large `
  --pattern resume-large-120-projects.json `
  --repeat 20 `
  --wait `
  --summary `
  --user-prefix quota-user `
  --user-count 10 `
  --timeout-seconds 300
```

- [x] Update architecture docs.

Document:

```text
users
pdf_templates
jobs.user_id/template_id/quota_scope
template quota precedence over global quota
```

- [x] Run full local verification.

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m alembic heads
.\.venv\Scripts\python.exe -m alembic current
git diff --check
```

Expected:

```text
all tests pass
single Alembic head
current database at latest head
git diff --check has no output
```

- [x] Run Docker smoke after implementation.

Command sequence:

```powershell
docker compose run --rm api alembic upgrade head
docker compose restart api worker
Invoke-RestMethod -Method Put -Uri http://127.0.0.1:8000/admin/templates/resume/export-quota -ContentType "application/json" -Body '{"total_count":5}'
.\.venv\Scripts\python.exe .\scripts\submit_samples.py .\sample_json_large --pattern resume-large-120-projects.json --repeat 20 --wait --summary --user-prefix quota-user --user-count 10 --timeout-seconds 300
Invoke-RestMethod http://127.0.0.1:8000/admin/experiment-stats
```

Expected:

```text
succeeded <= 5
quota_exhausted >= 15
resume template quota remaining_count = 0
no long-running queued/running jobs from this run
```

## Final Verification

Local verification:

```text
.\.venv\Scripts\python.exe -m pytest tests\test_jobs_api.py tests\test_designer_api.py tests\test_worker_task.py tests\test_submit_samples.py -q
57 passed

.\.venv\Scripts\python.exe -m pytest -q
77 passed

.\.venv\Scripts\python.exe -m alembic heads
20260601_0005 (head)

.\.venv\Scripts\python.exe -m alembic current
20260601_0005 (head)

git diff --check
no output
```

Docker smoke verification:

```text
resume template quota total_count=5, remaining_count=5, claimed_count=0 before run
submitted 20 resume jobs with 10 rotating users
succeeded=5
quota_exhausted=15
resume template quota total_count=5, remaining_count=0, claimed_count=5 after run
```

## Self-Review

- Spec coverage: this plan covers users, templates, template quotas, job associations, worker quota claim/release, failure penalty identity, admin APIs, scripts, docs, and Docker smoke verification.
- Compatibility: existing anonymous calls remain valid; v0.92 global quota remains available as fallback.
- Placeholder scan: no unresolved placeholders remain.
- Type consistency: `User`, `PdfTemplate`, `quota_scope_type`, `quota_scope_key`, `X-User-Key`, and template scope names are used consistently across tasks.
