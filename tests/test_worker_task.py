from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, ClientFailurePenalty, ExportQuota, Job, JobStatus, PdfTemplate, User
from app.services.design_schema import DESIGN_TEMPLATE_NAME
from app.workers.tasks import generate_pdf_task


@pytest.fixture()
def session_factory():
    """创建内存 SQLite sessionmaker，用于 worker 任务测试。"""
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    return TestingSessionLocal


def test_generate_pdf_task_marks_job_succeeded_and_writes_output(
    session_factory,
    tmp_path,
    monkeypatch,
):
    """验证 worker 成功生成 PDF 后会写入输出路径并标记任务成功。"""
    with session_factory() as session:
        job = Job(template_name="invoice", input_data={"customer": "Alice"})
        session.add(job)
        session.commit()
    job_id = job.id

    def fake_generate_pdf(html: str, output_path: Path):
        """模拟 PDF 生成逻辑，直接写入一个最小 PDF 文件。"""
        output_path.write_bytes(b"%PDF-1.4\nfake pdf\n")

    monkeypatch.setattr("app.workers.tasks.SessionLocal", session_factory)
    monkeypatch.setattr("app.workers.tasks.generate_pdf", fake_generate_pdf)
    monkeypatch.setattr("app.workers.tasks.generated_pdf_path", lambda value: tmp_path / f"{value}.pdf")

    result = generate_pdf_task(job_id)

    with session_factory() as session:
        refreshed = session.get(Job, job_id)
        assert result == {"job_id": job_id, "status": JobStatus.succeeded.value}
        assert refreshed.status == JobStatus.succeeded.value
        assert refreshed.started_at is not None
        assert refreshed.finished_at is not None
        assert refreshed.error_message is None
        assert Path(refreshed.output_path).exists()


def test_generate_pdf_task_without_quota_record_keeps_existing_unlimited_behavior(
    session_factory,
    tmp_path,
    monkeypatch,
):
    """验证未配置导出额度时, worker 仍按旧行为生成 PDF。"""
    with session_factory() as session:
        job = Job(template_name="invoice", input_data={"customer": "Alice"})
        session.add(job)
        session.commit()
    job_id = job.id

    def fake_generate_pdf(html: str, output_path: Path):
        output_path.write_bytes(b"%PDF-1.4\nfake pdf\n")

    monkeypatch.setattr("app.workers.tasks.SessionLocal", session_factory)
    monkeypatch.setattr("app.workers.tasks.generate_pdf", fake_generate_pdf)
    monkeypatch.setattr("app.workers.tasks.generated_pdf_path", lambda value: tmp_path / f"{value}.pdf")

    result = generate_pdf_task(job_id)

    with session_factory() as session:
        refreshed = session.get(Job, job_id)
        assert result == {"job_id": job_id, "status": JobStatus.succeeded.value}
        assert refreshed.status == JobStatus.succeeded.value
        assert Path(refreshed.output_path).exists()


def test_generate_pdf_task_marks_extra_jobs_quota_exhausted(
    session_factory,
    tmp_path,
    monkeypatch,
):
    """验证多个任务竞争单次导出额度时, 只有一个任务生成 PDF。"""
    with session_factory() as session:
        quota = ExportQuota(
            scope_type="global",
            scope_key="pdf_export",
            total_count=1,
            remaining_count=1,
        )
        first = Job(template_name="invoice", input_data={"customer": "Alice"})
        second = Job(template_name="invoice", input_data={"customer": "Bob"})
        session.add_all([quota, first, second])
        session.commit()
        first_id = first.id
        second_id = second.id

    def fake_generate_pdf(html: str, output_path: Path):
        output_path.write_bytes(b"%PDF-1.4\nfake pdf\n")

    monkeypatch.setattr("app.workers.tasks.SessionLocal", session_factory)
    monkeypatch.setattr("app.workers.tasks.generate_pdf", fake_generate_pdf)
    monkeypatch.setattr("app.workers.tasks.generated_pdf_path", lambda value: tmp_path / f"{value}.pdf")

    first_result = generate_pdf_task(first_id)
    second_result = generate_pdf_task(second_id)

    with session_factory() as session:
        refreshed_quota = session.query(ExportQuota).one()
        refreshed_first = session.get(Job, first_id)
        refreshed_second = session.get(Job, second_id)

        assert first_result == {"job_id": first_id, "status": JobStatus.succeeded.value}
        assert second_result == {"job_id": second_id, "status": JobStatus.quota_exhausted.value}
        assert refreshed_first.status == JobStatus.succeeded.value
        assert refreshed_first.output_path is not None
        assert refreshed_second.status == JobStatus.quota_exhausted.value
        assert refreshed_second.output_path is None
        assert refreshed_second.finished_at is not None
        assert refreshed_second.error_message == "PDF 导出额度已用尽"
        assert refreshed_quota.remaining_count == 0
        assert refreshed_quota.claimed_count == 1


def test_generate_pdf_task_uses_template_quota_before_global_quota(session_factory, tmp_path, monkeypatch):
    """验证多个用户竞争同一模板额度时, 成功 PDF 数量不超过模板额度。"""
    with session_factory() as session:
        first_user = User(user_key="user-a", display_name="user-a")
        second_user = User(user_key="user-b", display_name="user-b")
        template = PdfTemplate(template_name="resume", display_name="resume", template_type="built_in")
        session.add_all([first_user, second_user, template])
        session.flush()
        quota = ExportQuota(scope_type="template", scope_key=template.id, total_count=1, remaining_count=1)
        first = Job(
            template_name="resume",
            input_data={"profile": {"name": "Alice"}},
            user_id=first_user.id,
            template_id=template.id,
            quota_scope_type="template",
            quota_scope_key=template.id,
        )
        second = Job(
            template_name="resume",
            input_data={"profile": {"name": "Bob"}},
            user_id=second_user.id,
            template_id=template.id,
            quota_scope_type="template",
            quota_scope_key=template.id,
        )
        session.add_all([quota, first, second])
        session.commit()
        first_id = first.id
        second_id = second.id

    def fake_generate_pdf(html: str, output_path: Path):
        output_path.write_bytes(b"%PDF-1.4\nfake pdf\n")

    monkeypatch.setattr("app.workers.tasks.SessionLocal", session_factory)
    monkeypatch.setattr("app.workers.tasks.generate_pdf", fake_generate_pdf)
    monkeypatch.setattr("app.workers.tasks.generated_pdf_path", lambda value: tmp_path / f"{value}.pdf")

    first_result = generate_pdf_task(first_id)
    second_result = generate_pdf_task(second_id)

    with session_factory() as session:
        refreshed_quota = session.query(ExportQuota).filter_by(scope_type="template").one()
        refreshed_first = session.get(Job, first_id)
        refreshed_second = session.get(Job, second_id)
        assert first_result["status"] == JobStatus.succeeded.value
        assert second_result["status"] == JobStatus.quota_exhausted.value
        assert refreshed_first.output_path is not None
        assert refreshed_second.output_path is None
        assert refreshed_quota.remaining_count == 0
        assert refreshed_quota.claimed_count == 1
        assert session.query(ClientFailurePenalty).count() == 0


def test_generate_pdf_task_falls_back_to_global_quota_when_template_quota_missing(
    session_factory,
    tmp_path,
    monkeypatch,
):
    """验证未配置模板额度时仍会沿用 v0.92 全局额度。"""
    with session_factory() as session:
        template = PdfTemplate(template_name="resume", display_name="resume", template_type="built_in")
        session.add(template)
        session.flush()
        quota = ExportQuota(scope_type="global", scope_key="pdf_export", total_count=1, remaining_count=1)
        first = Job(
            template_name="resume",
            input_data={"profile": {"name": "Alice"}},
            template_id=template.id,
            quota_scope_type="template",
            quota_scope_key=template.id,
        )
        second = Job(
            template_name="resume",
            input_data={"profile": {"name": "Bob"}},
            template_id=template.id,
            quota_scope_type="template",
            quota_scope_key=template.id,
        )
        session.add_all([quota, first, second])
        session.commit()
        first_id = first.id
        second_id = second.id

    def fake_generate_pdf(html: str, output_path: Path):
        output_path.write_bytes(b"%PDF-1.4\nfake pdf\n")

    monkeypatch.setattr("app.workers.tasks.SessionLocal", session_factory)
    monkeypatch.setattr("app.workers.tasks.generate_pdf", fake_generate_pdf)
    monkeypatch.setattr("app.workers.tasks.generated_pdf_path", lambda value: tmp_path / f"{value}.pdf")

    first_result = generate_pdf_task(first_id)
    second_result = generate_pdf_task(second_id)

    with session_factory() as session:
        refreshed_quota = session.query(ExportQuota).filter_by(scope_type="global").one()
        assert first_result["status"] == JobStatus.succeeded.value
        assert second_result["status"] == JobStatus.quota_exhausted.value
        assert refreshed_quota.remaining_count == 0
        assert refreshed_quota.claimed_count == 1


def test_generate_pdf_task_releases_template_quota_on_failure(session_factory, monkeypatch):
    """验证模板额度被预占后如果 PDF 失败, 会释放同一个模板额度。"""
    with session_factory() as session:
        template = PdfTemplate(template_name="resume", display_name="resume", template_type="built_in")
        session.add(template)
        session.flush()
        quota = ExportQuota(scope_type="template", scope_key=template.id, total_count=1, remaining_count=1)
        job = Job(
            template_name="resume",
            input_data={"profile": {"name": "Alice"}},
            template_id=template.id,
            quota_scope_type="template",
            quota_scope_key=template.id,
        )
        session.add_all([quota, job])
        session.commit()
    job_id = job.id

    def broken_generate_pdf(html: str, output_path: Path):
        raise RuntimeError("browser crashed")

    monkeypatch.setattr("app.workers.tasks.SessionLocal", session_factory)
    monkeypatch.setattr("app.workers.tasks.generate_pdf", broken_generate_pdf)

    with pytest.raises(RuntimeError, match="browser crashed"):
        generate_pdf_task(job_id)

    with session_factory() as session:
        refreshed_quota = session.query(ExportQuota).filter_by(scope_type="template").one()
        refreshed_job = session.get(Job, job_id)
        assert refreshed_job.status == JobStatus.failed.value
        assert refreshed_quota.remaining_count == 1
        assert refreshed_quota.claimed_count == 0


def test_generate_pdf_task_renders_dynamic_design(session_factory, tmp_path, monkeypatch):
    """Verify worker can render a user-designed template stored in job input data."""
    design = {
        "schema_version": "1.0",
        "document": {
            "title": "Dynamic",
            "page": {
                "size": "A4",
                "margin": {"top": 24, "right": 24, "bottom": 24, "left": 24},
            },
        },
        "sections": [
            {
                "id": "section-1",
                "type": "flow",
                "components": [
                    {
                        "id": "heading-1",
                        "type": "heading",
                        "content": {"text": "Dynamic PDF"},
                        "style": {"level": 1},
                    }
                ],
            }
        ],
    }
    with session_factory() as session:
        job = Job(template_name=DESIGN_TEMPLATE_NAME, input_data={"design": design, "data": {}})
        session.add(job)
        session.commit()
    job_id = job.id
    rendered_html = []

    def fake_generate_pdf(html: str, output_path: Path):
        rendered_html.append(html)
        output_path.write_bytes(b"%PDF-1.4\nfake pdf\n")

    monkeypatch.setattr("app.workers.tasks.SessionLocal", session_factory)
    monkeypatch.setattr("app.workers.tasks.generate_pdf", fake_generate_pdf)
    monkeypatch.setattr("app.workers.tasks.generated_pdf_path", lambda value: tmp_path / f"{value}.pdf")

    result = generate_pdf_task(job_id)

    with session_factory() as session:
        refreshed = session.get(Job, job_id)
        assert result == {"job_id": job_id, "status": JobStatus.succeeded.value}
        assert refreshed.status == JobStatus.succeeded.value
        assert "Dynamic PDF" in rendered_html[0]


def test_generate_pdf_task_applies_experiment_delay(session_factory, tmp_path, monkeypatch):
    """验证压测实验模式会在 worker 生成 PDF 前施加可控延迟。"""
    with session_factory() as session:
        job = Job(
            template_name="invoice",
            input_data={
                "customer": "Alice",
                "__experiment_options": {"delay_seconds": 3, "fail_mode": "none"},
            },
        )
        session.add(job)
        session.commit()
    job_id = job.id
    sleep_calls = []

    def fake_generate_pdf(html: str, output_path: Path):
        """模拟 PDF 生成逻辑，直接写入一个最小 PDF 文件。"""
        output_path.write_bytes(b"%PDF-1.4\nfake pdf\n")

    def fake_sleep(seconds: float):
        """记录实验延迟秒数，避免测试真的等待。"""
        sleep_calls.append(seconds)

    monkeypatch.setattr("app.workers.tasks.SessionLocal", session_factory)
    monkeypatch.setattr("app.workers.tasks.generate_pdf", fake_generate_pdf)
    monkeypatch.setattr("app.workers.tasks.generated_pdf_path", lambda value: tmp_path / f"{value}.pdf")
    monkeypatch.setattr("app.workers.tasks.sleep", fake_sleep)

    result = generate_pdf_task(job_id)

    with session_factory() as session:
        refreshed = session.get(Job, job_id)
        assert result == {"job_id": job_id, "status": JobStatus.succeeded.value}
        assert sleep_calls == [3]
        assert refreshed.status == JobStatus.succeeded.value


def test_generate_pdf_task_supports_forced_experiment_failure(session_factory, monkeypatch):
    """验证压测实验模式可以强制任务失败，用于观察失败状态和错误信息。"""
    with session_factory() as session:
        job = Job(
            template_name="invoice",
            input_data={
                "customer": "Alice",
                "__experiment_options": {"delay_seconds": 0, "fail_mode": "before_render"},
            },
        )
        session.add(job)
        session.commit()
    job_id = job.id
    called = False

    def fake_generate_pdf(html: str, output_path: Path):
        """记录 PDF 生成函数是否被调用，用于确认失败发生在渲染前。"""
        nonlocal called
        called = True

    monkeypatch.setattr("app.workers.tasks.SessionLocal", session_factory)
    monkeypatch.setattr("app.workers.tasks.generate_pdf", fake_generate_pdf)

    with pytest.raises(RuntimeError, match="实验模式强制失败"):
        generate_pdf_task(job_id)

    with session_factory() as session:
        refreshed = session.get(Job, job_id)
        assert refreshed.status == JobStatus.failed.value
        assert "实验模式强制失败" in refreshed.error_message
        assert refreshed.finished_at is not None
        assert called is False


def test_generate_pdf_task_records_client_failure_on_worker_error(session_factory, monkeypatch):
    """验证 worker 阶段失败会计入对应客户端失败次数。"""
    with session_factory() as session:
        job = Job(
            template_name="invoice",
            input_data={
                "customer": "Alice",
                "__experiment_options": {"delay_seconds": 0, "fail_mode": "before_render"},
            },
            client_key="client:worker-failure-user",
        )
        session.add(job)
        session.commit()
    job_id = job.id

    monkeypatch.setattr("app.workers.tasks.SessionLocal", session_factory)

    with pytest.raises(RuntimeError, match="实验模式强制失败"):
        generate_pdf_task(job_id)

    with session_factory() as session:
        penalty = session.get(ClientFailurePenalty, "client:worker-failure-user")
        assert penalty.failure_count == 1
        assert penalty.blocked_until is None


def test_generate_pdf_task_records_failure(session_factory, monkeypatch):
    """验证 PDF 生成异常时 worker 会记录 failed 状态和错误信息。"""
    with session_factory() as session:
        job = Job(template_name="invoice", input_data={"customer": "Alice"})
        session.add(job)
        session.commit()
    job_id = job.id

    def broken_generate_pdf(html: str, output_path: Path):
        """模拟浏览器崩溃导致的 PDF 生成失败。"""
        raise RuntimeError("browser crashed")

    monkeypatch.setattr("app.workers.tasks.SessionLocal", session_factory)
    monkeypatch.setattr("app.workers.tasks.generate_pdf", broken_generate_pdf)

    with pytest.raises(RuntimeError, match="browser crashed"):
        generate_pdf_task(job_id)

    with session_factory() as session:
        refreshed = session.get(Job, job_id)
        assert refreshed.status == JobStatus.failed.value
        assert "browser crashed" in refreshed.error_message
        assert refreshed.finished_at is not None


def test_generate_pdf_task_releases_claimed_quota_on_failure(session_factory, monkeypatch):
    """验证 PDF 生成失败会释放已预占的全局导出额度。"""
    with session_factory() as session:
        quota = ExportQuota(
            scope_type="global",
            scope_key="pdf_export",
            total_count=1,
            remaining_count=1,
        )
        job = Job(template_name="invoice", input_data={"customer": "Alice"})
        session.add_all([quota, job])
        session.commit()
    job_id = job.id

    def broken_generate_pdf(html: str, output_path: Path):
        raise RuntimeError("browser crashed")

    monkeypatch.setattr("app.workers.tasks.SessionLocal", session_factory)
    monkeypatch.setattr("app.workers.tasks.generate_pdf", broken_generate_pdf)

    with pytest.raises(RuntimeError, match="browser crashed"):
        generate_pdf_task(job_id)

    with session_factory() as session:
        refreshed_quota = session.query(ExportQuota).one()
        refreshed_job = session.get(Job, job_id)
        assert refreshed_job.status == JobStatus.failed.value
        assert refreshed_quota.remaining_count == 1
        assert refreshed_quota.claimed_count == 0


def test_generate_pdf_task_skips_non_queued_job(session_factory, monkeypatch):
    """验证非 queued 状态的任务不会被 worker 重复执行。"""
    with session_factory() as session:
        job = Job(
            template_name="invoice",
            input_data={"customer": "Alice"},
            status=JobStatus.running.value,
        )
        session.add(job)
        session.commit()
        job_id = job.id

    called = False

    def fake_generate_pdf(html: str, output_path: Path):
        """记录 PDF 生成函数是否被调用，用于断言跳过逻辑。"""
        nonlocal called
        called = True

    monkeypatch.setattr("app.workers.tasks.SessionLocal", session_factory)
    monkeypatch.setattr("app.workers.tasks.generate_pdf", fake_generate_pdf)

    result = generate_pdf_task(job_id)

    assert result == {"job_id": job_id, "status": JobStatus.running.value, "skipped": True}
    assert called is False
