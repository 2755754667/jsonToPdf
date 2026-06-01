# v0.92 Export Quota Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

Status: completed and verified on 2026-06-01.

**Goal:** Add a global PDF export quota so queued Celery jobs compete for a limited export count before rendering PDFs.

**Architecture:** Store quota state in PostgreSQL through SQLAlchemy. Celery workers atomically claim one quota unit before PDF rendering. Jobs that cannot claim quota finish as `quota_exhausted` without creating output files.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, Celery, PostgreSQL, SQLite test fixtures, pytest.

---

## File Structure

- Modify `app/db/models.py`: add `ExportQuota` model and `quota_exhausted` job status.
- Create `app/services/export_quotas.py`: hold quota constants and claim logic.
- Modify `app/api/admin.py`: expose the global quota read/reset experiment API.
- Modify `app/api/schemas.py`: add quota API request and response models.
- Modify `app/workers/tasks.py`: call quota service before rendering.
- Create `app/services/failure_penalties.py`: track repeated failed export attempts by temporary client key.
- Modify `app/main.py`: add middleware for protected export creation endpoints.
- Create `alembic/versions/20260527_0004_add_failure_penalties.py`: add failure windows and job client key.
- Create `alembic/versions/20260526_0003_add_export_quotas.py`: add the quota table.
- Modify `tests/test_worker_task.py`: cover unlimited behavior and quota exhaustion behavior.
- Modify `tests/test_jobs_api.py`: cover list/read/download behavior for `quota_exhausted`.

## Tasks

### Task 1: Add API-visible quota status tests

- [x] Add a `quota_exhausted` job fixture in `tests/test_jobs_api.py`.
- [x] Assert `GET /jobs/{job_id}` returns `quota_exhausted`.
- [x] Assert `GET /jobs/{job_id}/download` returns 409 for that status.
- [x] Run `pytest tests/test_jobs_api.py -q` and confirm the new status fails before implementation if the enum is missing.

### Task 2: Add worker quota behavior tests

- [x] In `tests/test_worker_task.py`, add a test where no quota record exists and the PDF still succeeds.
- [x] Add a test with one quota record and two jobs; execute both tasks and assert one succeeds and one becomes `quota_exhausted`.
- [x] Assert `remaining_count == 0`, `claimed_count == 1`, and only the successful job has an output path.
- [x] Run the focused worker tests and confirm the quota test fails before implementation.

### Task 3: Add model and migration

- [x] Add `JobStatus.quota_exhausted`.
- [x] Add `ExportQuota` model with unique constraint on `(scope_type, scope_key)`.
- [x] Add Alembic migration creating `export_quotas`.
- [x] Run model tests again to catch schema mismatches.

### Task 4: Implement quota service

- [x] Create `app/services/export_quotas.py`.
- [x] Implement `claim_global_export_quota(db) -> bool`.
- [x] Return `True` when no global quota row exists.
- [x] Return `True` only when an atomic update decrements a positive `remaining_count`.
- [x] Return `False` when the global quota row exists but has no remaining count.

### Task 5: Wire worker behavior

- [x] Import quota service in `app/workers/tasks.py`.
- [x] After the job is marked `running`, call `claim_global_export_quota`.
- [x] If it returns `False`, mark the job `quota_exhausted`, set `error_message`, set `finished_at`, commit, and return a normal task result.
- [x] If PDF generation fails after quota is claimed, release the claimed quota before marking the job failed.
- [x] Claim the job through an atomic `queued -> running` update so duplicate worker deliveries skip stale jobs.
- [x] Keep existing render and failure behavior unchanged.

### Task 6: Add quota configuration API

- [x] Add request and response schemas for the global quota API.
- [x] Add `GET /admin/export-quota/global` to report `limited=false` when no quota row exists.
- [x] Add `PUT /admin/export-quota/global` to create or reset the global quota row.
- [x] Test that resetting quota sets `remaining_count=total_count` and `claimed_count=0`.

### Task 7: Verification

- [x] Run `pytest tests/test_worker_task.py tests/test_jobs_api.py -q`.
- [x] Run full `pytest -q`.
- [x] Check `git diff --stat` and inspect touched files for unrelated edits.

### Task 8: Add Failure Penalty Window

- [x] Add `ClientFailurePenalty` model and `Job.client_key`.
- [x] Add middleware for `POST /jobs` and `POST /designer/jobs`.
- [x] Resolve clients from `X-Client-Key`, falling back to request IP.
- [x] Record API 400/422 responses as failures.
- [x] Record worker render failures as failures when the job has a client key.
- [x] Return 429 when a client reaches 5 failures within 10 minutes.
- [x] Clear the failure window after a successful PDF generation.
- [x] Add tests for repeated API failures and worker failures.

### Task 9: Add Experiment Management and Script Helpers

- [x] Add `GET /admin/failure-penalties`.
- [x] Add `DELETE /admin/failure-penalties/{client_key}`.
- [x] Add `GET /admin/experiment-stats`.
- [x] Add `scripts/submit_samples.py --client-key`.
- [x] Add `scripts/submit_samples.py --summary`.
- [x] Treat `quota_exhausted` as a terminal status in wait mode.

## Final Verification

- `pytest -q`: 66 passed.
- `alembic heads`: `20260527_0004 (head)`.
- `alembic current`: `20260527_0004 (head)`.
- `git diff --check`: no whitespace errors.

## Self-Review

- Spec coverage: the plan covers status, model, migration, claim service, quota configuration API, failure window, worker behavior, and tests.
- Placeholder scan: no TBD or unresolved implementation placeholders remain.
- Type consistency: `quota_exhausted`, `ExportQuota`, and `claim_global_export_quota` are named consistently across tasks.
