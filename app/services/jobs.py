from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Select, func, select, update
from sqlalchemy.orm import Session

from app.core.paths import resolve_generated_output_path
from app.db.models import Job, JobStatus, utc_now
from app.services.experiment import attach_experiment_options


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
    """创建 queued 状态的任务记录，并持久化用户提交的数据。"""
    job = Job(
        template_name=template_name,
        input_data=attach_experiment_options(data, experiment_options),
        client_key=client_key,
        user_id=user_id,
        template_id=template_id,
        quota_scope_type=quota_scope_type,
        quota_scope_key=quota_scope_key,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def get_job(db: Session, job_id: str) -> Job | None:
    """按任务 ID 从数据库读取任务记录，不存在时返回 None。"""
    return db.get(Job, job_id)


def claim_queued_job(db: Session, job_id: str) -> Job | None:
    """Atomically move a queued job to running and return it when this worker won the claim."""
    result = db.execute(
        update(Job)
        .where(Job.id == job_id, Job.status == JobStatus.queued.value)
        .values(status=JobStatus.running.value, started_at=utc_now(), error_message=None)
    )
    if result.rowcount != 1:
        db.rollback()
        return None
    db.commit()
    return db.get(Job, job_id)


def _apply_job_filters(
    statement: Select,
    status: str | None,
    template_name: str | None,
    created_from: datetime | None,
    created_to: datetime | None,
    file_state: str | None,
) -> Select:
    """把任务列表查询的可选筛选条件追加到 SQLAlchemy 查询上。"""
    if status:
        statement = statement.where(Job.status == status)
    if template_name:
        statement = statement.where(Job.template_name == template_name)
    if created_from:
        statement = statement.where(Job.created_at >= created_from)
    if created_to:
        statement = statement.where(Job.created_at <= created_to)
    if file_state == "active":
        statement = statement.where(Job.output_path.is_not(None), Job.output_deleted_at.is_(None))
    elif file_state == "deleted":
        statement = statement.where(Job.output_deleted_at.is_not(None))
    elif file_state == "empty":
        statement = statement.where(Job.output_path.is_(None))
    return statement


def list_jobs(
    db: Session,
    status: str | None = None,
    template_name: str | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    file_state: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Job], int]:
    """按筛选条件分页查询任务列表，并返回总数。"""
    filtered_count = _apply_job_filters(
        select(func.count()).select_from(Job),
        status,
        template_name,
        created_from,
        created_to,
        file_state,
    )
    total = db.scalar(filtered_count) or 0
    statement = _apply_job_filters(select(Job), status, template_name, created_from, created_to, file_state)
    statement = statement.order_by(Job.created_at.desc()).limit(limit).offset(offset)
    return list(db.scalars(statement)), total


def delete_job_output_file(db: Session, job: Job, dry_run: bool) -> dict[str, Any]:
    """删除或预览删除单个任务的 PDF 文件，并返回统一结果结构。"""
    if job.output_path is None:
        return _delete_result(job, False, False, "任务没有输出文件")
    if job.output_deleted_at is not None:
        return _delete_result(job, False, False, "输出文件已被清理")

    path = resolve_generated_output_path(job.output_path)
    exists_before = path.exists()
    if dry_run:
        return _delete_result(job, False, exists_before, "dry-run 预览")

    if exists_before:
        path.unlink()
        job.output_deleted_at = utc_now()
        db.commit()
        db.refresh(job)
        return _delete_result(job, True, False, "输出文件已删除")

    job.output_deleted_at = utc_now()
    db.commit()
    db.refresh(job)
    return _delete_result(job, False, False, "输出文件不存在，已标记为清理")


def _delete_result(job: Job, deleted: bool, file_exists: bool, message: str) -> dict[str, Any]:
    """构造单个文件删除操作的响应数据。"""
    return {
        "job_id": job.id,
        "matched": True,
        "deleted": deleted,
        "file_exists": file_exists,
        "output_deleted_at": job.output_deleted_at,
        "message": message,
    }


def delete_job_output_files(db: Session, job_ids: list[str], dry_run: bool) -> dict[str, Any]:
    """按任务 ID 批量删除或预览删除 PDF 文件。"""
    items = []
    for job_id in job_ids:
        job = get_job(db, job_id)
        if job is None:
            items.append(_missing_delete_result(job_id))
            continue
        items.append(delete_job_output_file(db, job, dry_run))

    return {
        "dry_run": dry_run,
        "matched_count": sum(1 for item in items if item["matched"]),
        "deleted_count": sum(1 for item in items if item["deleted"]),
        "items": items,
    }


def _missing_delete_result(job_id: str) -> dict[str, Any]:
    """构造任务不存在时的批量删除结果。"""
    return {
        "job_id": job_id,
        "matched": False,
        "deleted": False,
        "file_exists": False,
        "output_deleted_at": None,
        "message": "任务不存在",
    }


def cleanup_output_files(db: Session, older_than_days: int, status: str, dry_run: bool) -> dict[str, Any]:
    """按完成时间和状态选择旧 PDF 文件，并执行或预览清理。"""
    cutoff = utc_now() - timedelta(days=older_than_days)
    statement = select(Job.id).where(
        Job.status == status,
        Job.output_path.is_not(None),
        Job.output_deleted_at.is_(None),
        Job.finished_at.is_not(None),
        Job.finished_at <= cutoff,
    )
    if status != JobStatus.succeeded.value:
        statement = statement.where(Job.status == status)
    job_ids = list(db.scalars(statement))
    return delete_job_output_files(db, job_ids, dry_run)
