import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, ClientFailurePenalty, ExportQuota, Job, JobStatus, PdfTemplate, User, utc_now
from app.db.session import get_db
from app.main import app


@pytest.fixture()
def db_session():
    """创建内存 SQLite 会话，用于隔离 API 测试中的数据库状态。"""
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    with TestingSessionLocal() as session:
        yield session


@pytest.fixture()
def client(db_session, monkeypatch):
    """创建 FastAPI 测试客户端，并替换数据库依赖和 Celery 投递函数。"""
    def override_get_db():
        """让测试请求复用当前内存数据库会话。"""
        yield db_session

    enqueued = []

    def fake_enqueue(job_id: str):
        """记录被投递的任务 ID，避免测试中真正访问 Celery。"""
        enqueued.append(job_id)

    app.dependency_overrides[get_db] = override_get_db
    app.state.failure_session_factory = sessionmaker(bind=db_session.get_bind(), autoflush=False, expire_on_commit=False)
    monkeypatch.setattr("app.api.routes.enqueue_generate_pdf", fake_enqueue)
    with TestClient(app) as test_client:
        test_client.enqueued_jobs = enqueued
        yield test_client
    app.dependency_overrides.clear()
    if hasattr(app.state, "failure_session_factory"):
        delattr(app.state, "failure_session_factory")


def test_health_returns_ok(client):
    """验证健康检查接口返回固定的 ok 状态。"""
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_includes_agent_tool_calling_guidance(client):
    """验证 OpenAPI 文档包含 Agent tool calling 所需的说明、参数和示例。"""
    response = client.get("/openapi.json")

    assert response.status_code == 200
    spec = response.json()
    create_operation = spec["paths"]["/jobs"]["post"]
    list_operation = spec["paths"]["/jobs"]["get"]
    cleanup_operation = spec["paths"]["/jobs/cleanup-files"]["post"]
    create_schema = spec["components"]["schemas"]["JobCreateRequest"]

    assert "创建异步 PDF 转换任务" == create_operation["summary"]
    assert "创建任务并立即返回任务 ID" in create_operation["description"]
    assert "轮询" in spec["info"]["description"]
    assert "resume" in str(create_schema["examples"])
    assert "模板名称" in create_schema["properties"]["template_name"]["description"]
    assert "options" in create_schema["properties"]
    assert "压测实验参数" in create_schema["properties"]["options"]["description"]
    assert any(parameter["name"] == "file_state" for parameter in list_operation["parameters"])
    assert "dry_run=true" in cleanup_operation["description"]


def test_create_job_persists_queued_job_and_enqueues_task(client, db_session):
    """验证创建任务会写入 queued 记录，并投递对应任务 ID。"""
    response = client.post(
        "/jobs",
        json={
            "template_name": "invoice",
            "data": {"customer": "Alice", "items": [{"name": "Service A", "price": 100}]},
        },
    )

    assert response.status_code == 202
    body = response.json()
    job = db_session.get(Job, body["id"])
    assert uuid.UUID(body["id"])
    assert body["status"] == JobStatus.queued.value
    assert body["template_name"] == "invoice"
    assert job is not None
    assert job.status == JobStatus.queued.value
    assert client.enqueued_jobs == [body["id"]]


def test_create_job_with_user_key_links_user_template_and_quota_scope(client, db_session):
    """验证 v0.93 创建任务时会记录用户、模板和模板额度 scope。"""
    response = client.post(
        "/jobs",
        json={
            "template_name": "resume",
            "data": {"profile": {"name": "Alice"}},
        },
        headers={"X-User-Key": "alice"},
    )

    assert response.status_code == 202
    body = response.json()
    user = db_session.query(User).filter_by(user_key="alice").one()
    template = db_session.query(PdfTemplate).filter_by(template_name="resume").one()
    job = db_session.get(Job, body["id"])
    assert job.user_id == user.id
    assert job.template_id == template.id
    assert job.client_key == "user:alice"
    assert job.quota_scope_type == "template"
    assert job.quota_scope_key == template.id


def test_create_job_accepts_experiment_options(client, db_session):
    """验证创建任务时可以附带压测实验参数，并写入任务输入元数据。"""
    response = client.post(
        "/jobs",
        json={
            "template_name": "resume",
            "data": {"profile": {"name": "压测候选人"}},
            "options": {"delay_seconds": 2.5, "fail_mode": "none"},
        },
    )

    assert response.status_code == 202
    job = db_session.get(Job, response.json()["id"])
    assert job.input_data["profile"]["name"] == "压测候选人"
    assert job.input_data["__experiment_options"] == {
        "delay_seconds": 2.5,
        "fail_mode": "none",
    }


def test_create_job_rejects_invalid_experiment_delay(client):
    """验证压测延迟参数有上限，避免误填过大值导致 worker 长时间阻塞。"""
    response = client.post(
        "/jobs",
        json={
            "template_name": "resume",
            "data": {"profile": {"name": "压测候选人"}},
            "options": {"delay_seconds": 121},
        },
    )

    assert response.status_code == 422


def test_create_job_rejects_unknown_template(client):
    """验证未知模板名会被 API 拒绝并返回 400。"""
    response = client.post("/jobs", json={"template_name": "unknown", "data": {}})

    assert response.status_code == 400
    assert response.json()["detail"] == "模板不存在"


def test_repeated_failed_job_requests_block_client_temporarily(client, db_session):
    """验证同一客户端短时间连续提交失败请求后会被临时封禁。"""
    headers = {"X-Client-Key": "failure-window-user"}

    responses = [
        client.post("/jobs", json={"template_name": "unknown", "data": {}}, headers=headers)
        for _ in range(5)
    ]
    blocked_response = client.post(
        "/jobs",
        json={
            "template_name": "invoice",
            "data": {"customer": "Alice", "items": [{"name": "Service A", "price": 100}]},
        },
        headers=headers,
    )

    penalty = db_session.get(ClientFailurePenalty, "client:failure-window-user")
    assert [response.status_code for response in responses] == [400, 400, 400, 400, 400]
    assert blocked_response.status_code == 429
    assert blocked_response.json()["detail"] == "失败次数过多，请稍后再试"
    assert client.enqueued_jobs == []
    assert penalty.failure_count == 5
    assert penalty.blocked_until is not None


def test_failure_penalty_prefers_user_key_over_client_key(client, db_session):
    """验证 v0.93 失败封禁优先按用户身份计数。"""
    headers = {"X-User-Key": "alice", "X-Client-Key": "shared-client"}

    responses = [client.post("/jobs", json={"template_name": "unknown", "data": {}}, headers=headers) for _ in range(5)]

    assert [response.status_code for response in responses] == [400, 400, 400, 400, 400]
    assert db_session.get(ClientFailurePenalty, "user:alice") is not None
    assert db_session.get(ClientFailurePenalty, "client:shared-client") is None


def test_get_job_returns_metadata(client, db_session):
    """验证查询已存在任务时会返回任务状态和创建时间等元数据。"""
    job = Job(template_name="invoice", input_data={"customer": "Alice"})
    db_session.add(job)
    db_session.commit()

    response = client.get(f"/jobs/{job.id}")

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == job.id
    assert body["status"] == JobStatus.queued.value
    assert body["template_name"] == "invoice"
    assert body["created_at"] is not None


def test_get_missing_job_returns_404(client):
    """验证查询不存在的任务 ID 时返回 404。"""
    response = client.get(f"/jobs/{uuid.uuid4()}")

    assert response.status_code == 404
    assert response.json()["detail"] == "任务不存在"


def test_download_unfinished_job_returns_409(client, db_session):
    """验证任务未成功完成时下载接口返回 409。"""
    job = Job(template_name="invoice", input_data={"customer": "Alice"})
    db_session.add(job)
    db_session.commit()

    response = client.get(f"/jobs/{job.id}/download")

    assert response.status_code == 409
    assert response.json()["detail"] == "任务尚未完成"


def test_quota_exhausted_job_is_readable_and_not_downloadable(client, db_session):
    """验证导出额度耗尽的任务可查询, 但不能下载 PDF。"""
    job = Job(
        template_name="resume",
        input_data={"profile": {"name": "Alice"}},
        status=JobStatus.quota_exhausted.value,
        error_message="PDF 导出额度已用尽",
    )
    db_session.add(job)
    db_session.commit()

    read_response = client.get(f"/jobs/{job.id}")
    download_response = client.get(f"/jobs/{job.id}/download")

    assert read_response.status_code == 200
    assert read_response.json()["status"] == JobStatus.quota_exhausted.value
    assert read_response.json()["error_message"] == "PDF 导出额度已用尽"
    assert download_response.status_code == 409
    assert download_response.json()["detail"] == "任务尚未完成"


def test_download_missing_output_returns_500(client, db_session):
    """验证任务成功但 PDF 文件缺失时下载接口返回 500。"""
    job = Job(
        template_name="invoice",
        input_data={"customer": "Alice"},
        status=JobStatus.succeeded.value,
        output_path="storage/generated/missing.pdf",
    )
    db_session.add(job)
    db_session.commit()

    response = client.get(f"/jobs/{job.id}/download")

    assert response.status_code == 500
    assert response.json()["detail"] == "输出文件不存在"


def test_list_jobs_filters_and_reports_file_exists(client, db_session, tmp_path):
    """验证任务列表支持筛选，并返回 PDF 文件是否仍存在。"""
    output_file = tmp_path / "invoice.pdf"
    output_file.write_bytes(b"%PDF-1.4\n")
    visible_job = Job(
        template_name="invoice",
        input_data={"customer": "Alice"},
        status=JobStatus.succeeded.value,
        output_path=str(output_file),
        finished_at=utc_now(),
    )
    hidden_job = Job(template_name="report", input_data={}, status=JobStatus.failed.value)
    db_session.add_all([visible_job, hidden_job])
    db_session.commit()

    response = client.get("/jobs", params={"status": "succeeded", "template_name": "invoice"})

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["id"] == visible_job.id
    assert body["items"][0]["file_exists"] is True
    assert body["items"][0]["output_deleted_at"] is None


def test_list_jobs_filters_by_file_state(client, db_session, tmp_path):
    """验证任务列表可按文件状态过滤已清理和无输出任务。"""
    active_file = tmp_path / "active.pdf"
    deleted_file = tmp_path / "deleted.pdf"
    active_file.write_bytes(b"%PDF-1.4\n")
    deleted_file.write_bytes(b"%PDF-1.4\n")
    active_job = Job(
        template_name="resume",
        input_data={},
        status=JobStatus.succeeded.value,
        output_path=str(active_file),
    )
    deleted_job = Job(
        template_name="resume",
        input_data={},
        status=JobStatus.succeeded.value,
        output_path=str(deleted_file),
        output_deleted_at=utc_now(),
    )
    empty_job = Job(template_name="resume", input_data={}, status=JobStatus.failed.value)
    db_session.add_all([active_job, deleted_job, empty_job])
    db_session.commit()

    active_response = client.get("/jobs", params={"file_state": "active"})
    deleted_response = client.get("/jobs", params={"file_state": "deleted"})
    empty_response = client.get("/jobs", params={"file_state": "empty"})

    assert active_response.status_code == 200
    assert [item["id"] for item in active_response.json()["items"]] == [active_job.id]
    assert deleted_response.status_code == 200
    assert [item["id"] for item in deleted_response.json()["items"]] == [deleted_job.id]
    assert empty_response.status_code == 200
    assert [item["id"] for item in empty_response.json()["items"]] == [empty_job.id]


def test_download_handles_container_generated_output_path(client, db_session, tmp_path, monkeypatch):
    """验证下载接口会兼容 Docker worker 写入的容器内生成目录路径。"""
    monkeypatch.setenv("GENERATED_DIR", str(tmp_path))
    output_file = tmp_path / "mapped.pdf"
    output_content = b"%PDF-1.4\nmapped pdf\n"
    output_file.write_bytes(output_content)
    job = Job(
        template_name="resume",
        input_data={},
        status=JobStatus.succeeded.value,
        output_path="/app/storage/generated/mapped.pdf",
    )
    db_session.add(job)
    db_session.commit()

    list_response = client.get("/jobs", params={"status": "succeeded", "template_name": "resume"})
    download_response = client.get(f"/jobs/{job.id}/download")

    assert list_response.status_code == 200
    assert list_response.json()["items"][0]["file_exists"] is True
    assert download_response.status_code == 200
    assert download_response.content == output_content


def test_delete_job_file_removes_pdf_and_marks_deleted(client, db_session, tmp_path):
    """验证单个删除接口只删除 PDF 文件，并保留任务记录和删除时间。"""
    output_file = tmp_path / "invoice.pdf"
    output_file.write_bytes(b"%PDF-1.4\n")
    job = Job(
        template_name="invoice",
        input_data={"customer": "Alice"},
        status=JobStatus.succeeded.value,
        output_path=str(output_file),
    )
    db_session.add(job)
    db_session.commit()

    response = client.delete(f"/jobs/{job.id}/file")

    assert response.status_code == 200
    body = response.json()
    db_session.refresh(job)
    assert body["job_id"] == job.id
    assert body["deleted"] is True
    assert body["file_exists"] is False
    assert output_file.exists() is False
    assert job.output_deleted_at is not None


def test_bulk_delete_files_supports_dry_run(client, db_session, tmp_path):
    """验证批量删除 dry-run 只预览结果，不删除实际 PDF 文件。"""
    first_file = tmp_path / "first.pdf"
    second_file = tmp_path / "second.pdf"
    first_file.write_bytes(b"%PDF-1.4\n")
    second_file.write_bytes(b"%PDF-1.4\n")
    first = Job(
        template_name="invoice",
        input_data={},
        status=JobStatus.succeeded.value,
        output_path=str(first_file),
    )
    second = Job(
        template_name="report",
        input_data={},
        status=JobStatus.succeeded.value,
        output_path=str(second_file),
    )
    db_session.add_all([first, second])
    db_session.commit()

    response = client.post(
        "/jobs/bulk-delete-files",
        json={"job_ids": [first.id, second.id], "dry_run": True},
    )

    assert response.status_code == 200
    body = response.json()
    db_session.refresh(first)
    db_session.refresh(second)
    assert body["dry_run"] is True
    assert body["matched_count"] == 2
    assert body["deleted_count"] == 0
    assert first_file.exists() is True
    assert second_file.exists() is True
    assert first.output_deleted_at is None
    assert second.output_deleted_at is None


def test_bulk_delete_files_deletes_selected_outputs(client, db_session, tmp_path):
    """验证批量删除会删除选中的 PDF 文件并标记删除时间。"""
    first_file = tmp_path / "first.pdf"
    second_file = tmp_path / "second.pdf"
    first_file.write_bytes(b"%PDF-1.4\n")
    second_file.write_bytes(b"%PDF-1.4\n")
    first = Job(
        template_name="invoice",
        input_data={},
        status=JobStatus.succeeded.value,
        output_path=str(first_file),
    )
    second = Job(
        template_name="report",
        input_data={},
        status=JobStatus.succeeded.value,
        output_path=str(second_file),
    )
    db_session.add_all([first, second])
    db_session.commit()

    response = client.post(
        "/jobs/bulk-delete-files",
        json={"job_ids": [first.id, second.id], "dry_run": False},
    )

    assert response.status_code == 200
    body = response.json()
    db_session.refresh(first)
    db_session.refresh(second)
    assert body["dry_run"] is False
    assert body["matched_count"] == 2
    assert body["deleted_count"] == 2
    assert first_file.exists() is False
    assert second_file.exists() is False
    assert first.output_deleted_at is not None
    assert second.output_deleted_at is not None


def test_cleanup_files_selects_succeeded_jobs_older_than_days(client, db_session, tmp_path):
    """验证按时间清理接口只选择超过保留天数且成功的任务。"""
    old_file = tmp_path / "old.pdf"
    fresh_file = tmp_path / "fresh.pdf"
    old_file.write_bytes(b"%PDF-1.4\n")
    fresh_file.write_bytes(b"%PDF-1.4\n")
    old_job = Job(
        template_name="invoice",
        input_data={},
        status=JobStatus.succeeded.value,
        output_path=str(old_file),
        finished_at=utc_now() - timedelta(days=10),
    )
    fresh_job = Job(
        template_name="invoice",
        input_data={},
        status=JobStatus.succeeded.value,
        output_path=str(fresh_file),
        finished_at=utc_now(),
    )
    failed_job = Job(
        template_name="invoice",
        input_data={},
        status=JobStatus.failed.value,
        output_path=str(tmp_path / "failed.pdf"),
        finished_at=utc_now() - timedelta(days=10),
    )
    db_session.add_all([old_job, fresh_job, failed_job])
    db_session.commit()

    response = client.post(
        "/jobs/cleanup-files",
        json={"older_than_days": 7, "status": "succeeded", "dry_run": True},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["dry_run"] is True
    assert body["matched_count"] == 1
    assert body["deleted_count"] == 0
    assert body["items"][0]["job_id"] == old_job.id
    assert old_file.exists() is True


def test_download_deleted_output_returns_410(client, db_session, tmp_path):
    """验证已标记删除的 PDF 再次下载时返回 410。"""
    output_file = tmp_path / "deleted.pdf"
    output_file.write_bytes(b"%PDF-1.4\n")
    job = Job(
        template_name="invoice",
        input_data={},
        status=JobStatus.succeeded.value,
        output_path=str(output_file),
        output_deleted_at=utc_now(),
    )
    db_session.add(job)
    db_session.commit()

    response = client.get(f"/jobs/{job.id}/download")

    assert response.status_code == 410
    assert response.json()["detail"] == "输出文件已被清理"


def test_admin_jobs_page_returns_management_html(client):
    """验证任务管理页面入口可以返回 HTML 页面。"""
    response = client.get("/admin/jobs")

    assert response.status_code == 200
    assert "DocForge 任务管理" in response.text
    assert "file_state" in response.text
    assert "bulk-delete-files" in response.text


def test_get_global_export_quota_reports_unlimited_by_default(client):
    """验证未配置全局导出额度时, 管理接口报告不限量。"""
    response = client.get("/admin/export-quota/global")

    assert response.status_code == 200
    assert response.json() == {
        "scope_type": "global",
        "scope_key": "pdf_export",
        "limited": False,
        "total_count": None,
        "remaining_count": None,
        "claimed_count": None,
    }


def test_put_global_export_quota_resets_counts(client, db_session):
    """验证管理接口可以设置并重置全局导出额度。"""
    create_response = client.put("/admin/export-quota/global", json={"total_count": 2})
    reset_response = client.put("/admin/export-quota/global", json={"total_count": 5})

    quota = db_session.query(ExportQuota).one()
    assert create_response.status_code == 200
    assert create_response.json()["total_count"] == 2
    assert create_response.json()["remaining_count"] == 2
    assert create_response.json()["claimed_count"] == 0
    assert reset_response.status_code == 200
    assert reset_response.json() == {
        "scope_type": "global",
        "scope_key": "pdf_export",
        "limited": True,
        "total_count": 5,
        "remaining_count": 5,
        "claimed_count": 0,
    }
    assert quota.total_count == 5
    assert quota.remaining_count == 5
    assert quota.claimed_count == 0


def test_put_template_export_quota_sets_resume_quota(client, db_session):
    """验证 v0.93 可为单个模板设置共享导出额度。"""
    response = client.put("/admin/templates/resume/export-quota", json={"total_count": 5})

    template = db_session.query(PdfTemplate).filter_by(template_name="resume").one()
    quota = db_session.query(ExportQuota).filter_by(scope_type="template", scope_key=template.id).one()
    assert response.status_code == 200
    assert response.json() == {
        "scope_type": "template",
        "scope_key": template.id,
        "limited": True,
        "total_count": 5,
        "remaining_count": 5,
        "claimed_count": 0,
    }
    assert quota.total_count == 5
    assert quota.remaining_count == 5
    assert quota.claimed_count == 0


def test_admin_templates_lists_quota_summary(client):
    """验证模板管理接口会返回模板和额度摘要。"""
    client.put("/admin/templates/resume/export-quota", json={"total_count": 5})

    response = client.get("/admin/templates")

    assert response.status_code == 200
    body = response.json()
    resume = next(item for item in body["items"] if item["template_name"] == "resume")
    assert body["total"] >= 1
    assert resume["quota"]["limited"] is True
    assert resume["quota"]["total_count"] == 5


def test_admin_users_and_user_jobs_can_be_listed(client, db_session):
    """验证用户观测接口可以列出用户和用户任务。"""
    create_response = client.post(
        "/jobs",
        json={"template_name": "invoice", "data": {"customer": "Alice"}},
        headers={"X-User-Key": "alice"},
    )

    users_response = client.get("/admin/users")
    jobs_response = client.get("/admin/users/alice/jobs")

    assert create_response.status_code == 202
    assert users_response.status_code == 200
    assert users_response.json()["items"][0]["user_key"] == "alice"
    assert jobs_response.status_code == 200
    assert jobs_response.json()["user"]["user_key"] == "alice"
    assert jobs_response.json()["jobs"]["items"][0]["id"] == create_response.json()["id"]


def test_admin_user_jobs_reports_total_beyond_first_page(client, db_session):
    """验证用户任务观测接口的 total 是真实总数，而不是当前页数量。"""
    user = User(user_key="alice", display_name="alice")
    db_session.add(user)
    db_session.flush()
    db_session.add_all([Job(template_name="invoice", input_data={}, user_id=user.id) for _ in range(55)])
    db_session.commit()

    response = client.get("/admin/users/alice/jobs")

    assert response.status_code == 200
    body = response.json()["jobs"]
    assert body["total"] == 55
    assert len(body["items"]) == 50


def test_admin_failure_penalties_can_be_listed_and_deleted(client, db_session):
    """验证管理接口可以查看和清除失败封禁窗口。"""
    penalty = ClientFailurePenalty(
        client_key="client:blocked-user",
        failure_count=5,
        window_started_at=utc_now(),
        last_failure_at=utc_now(),
        blocked_until=utc_now() + timedelta(minutes=5),
    )
    db_session.add(penalty)
    db_session.commit()

    list_response = client.get("/admin/failure-penalties")
    delete_response = client.delete("/admin/failure-penalties/client%3Ablocked-user")
    list_after_delete = client.get("/admin/failure-penalties")

    assert list_response.status_code == 200
    assert list_response.json()["total"] == 1
    assert list_response.json()["items"][0]["client_key"] == "client:blocked-user"
    assert list_response.json()["items"][0]["blocked"] is True
    assert delete_response.status_code == 200
    assert delete_response.json() == {"client_key": "client:blocked-user", "deleted": True}
    assert db_session.get(ClientFailurePenalty, "client:blocked-user") is None
    assert list_after_delete.json()["total"] == 0


def test_admin_experiment_stats_reports_jobs_quota_templates_users_and_failure_penalties(client, db_session):
    """验证实验统计接口返回任务状态、额度和封禁概览。"""
    user = User(user_key="alice", display_name="alice")
    template = PdfTemplate(template_name="resume", display_name="resume", template_type="built_in")
    db_session.add_all([user, template])
    db_session.flush()
    db_session.add_all(
        [
            Job(template_name="invoice", input_data={}, status=JobStatus.succeeded.value),
            Job(template_name="invoice", input_data={}, status=JobStatus.failed.value),
            Job(
                template_name="resume",
                input_data={},
                status=JobStatus.quota_exhausted.value,
                user_id=user.id,
                template_id=template.id,
                quota_scope_type="template",
                quota_scope_key=template.id,
            ),
            ExportQuota(scope_type="global", scope_key="pdf_export", total_count=5, remaining_count=2, claimed_count=3),
            ExportQuota(scope_type="template", scope_key=template.id, total_count=5, remaining_count=0, claimed_count=5),
            ClientFailurePenalty(
                client_key="client:blocked-user",
                failure_count=5,
                window_started_at=utc_now(),
                last_failure_at=utc_now(),
                blocked_until=utc_now() + timedelta(minutes=5),
            ),
        ]
    )
    db_session.commit()

    response = client.get("/admin/experiment-stats")

    assert response.status_code == 200
    body = response.json()
    assert body["jobs"]["succeeded"] == 1
    assert body["jobs"]["failed"] == 1
    assert body["jobs"]["quota_exhausted"] == 1
    assert body["export_quota"]["limited"] is True
    assert body["export_quota"]["remaining_count"] == 2
    assert body["users"]["total"] == 1
    assert body["template_quotas"][0]["template_name"] == "resume"
    assert body["template_quotas"][0]["remaining_count"] == 0
    assert body["failure_penalties"]["total"] == 1
    assert body["failure_penalties"]["blocked"] == 1
