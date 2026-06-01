from pathlib import Path
from time import sleep

from app.core.paths import generated_pdf_path
from app.core.paths import stored_generated_pdf_path
from app.db.models import Job, JobStatus, utc_now
from app.db.session import SessionLocal
from app.services.design_renderer import render_design_to_html
from app.services.design_schema import DESIGN_TEMPLATE_NAME
from app.services.experiment import split_experiment_options
from app.services.export_quotas import QUOTA_EXHAUSTED_MESSAGE, claim_job_export_quota, release_claimed_export_quota
from app.services.failure_penalties import clear_client_failures, record_client_failure
from app.services.jobs import claim_queued_job
from app.services.pdf import generate_pdf
from app.services.renderer import render_template_to_html
from app.workers.celery_app import celery_app


def enqueue_generate_pdf(job_id: str):
    """把 PDF 生成任务投递到 Celery 队列，只传递轻量的任务 ID。"""
    return generate_pdf_task.delay(job_id)


def _temporary_path(output_path: Path) -> Path:
    """为目标 PDF 路径生成临时文件路径，避免半成品直接暴露给下载接口。"""
    return output_path.with_name(f"{output_path.stem}.tmp{output_path.suffix}")


def _experiment_delay_seconds(options: dict) -> float:
    """从压测实验参数中读取延迟秒数，并限制在 worker 可控范围内。"""
    try:
        delay_seconds = float(options.get("delay_seconds", 0) or 0)
    except (TypeError, ValueError):
        return 0
    return min(max(delay_seconds, 0), 120)


def _apply_experiment_delay(options: dict) -> None:
    """根据压测实验参数让 worker 主动等待，用于制造队列堆积。"""
    delay_seconds = _experiment_delay_seconds(options)
    if delay_seconds > 0:
        sleep(delay_seconds)


def _raise_for_experiment_failure(options: dict, stage: str) -> None:
    """在指定阶段触发压测实验失败，用于观察 failed 状态和错误信息。"""
    if options.get("fail_mode") == stage:
        raise RuntimeError(f"实验模式强制失败：{stage}")


def _render_job_html(template_name: str, data: dict) -> str:
    """Render either a built-in template or a user-designed dynamic template."""
    if template_name == DESIGN_TEMPLATE_NAME:
        return render_design_to_html(data["design"], data.get("data", {}))
    return render_template_to_html(template_name, data)


@celery_app.task(name="app.workers.tasks.generate_pdf_task")
def generate_pdf_task(job_id: str):
    """执行单个 PDF 转换任务，并根据成功或失败更新数据库状态。"""
    db = SessionLocal()
    try:
        job = db.get(Job, job_id)
        if job is None:
            return {"job_id": job_id, "status": "missing", "skipped": True}
        if job.status != JobStatus.queued.value:
            return {"job_id": job_id, "status": job.status, "skipped": True}

        job = claim_queued_job(db, job_id)
        if job is None:
            current_job = db.get(Job, job_id)
            current_status = current_job.status if current_job is not None else "missing"
            return {"job_id": job_id, "status": current_status, "skipped": True}

        quota_claim = None
        try:
            quota_claim = claim_job_export_quota(db, job)
            if not quota_claim.allowed:
                job.status = JobStatus.quota_exhausted.value
                job.error_message = QUOTA_EXHAUSTED_MESSAGE
                job.finished_at = utc_now()
                db.commit()
                return {"job_id": job_id, "status": JobStatus.quota_exhausted.value}

            template_data, experiment_options = split_experiment_options(job.input_data)
            _apply_experiment_delay(experiment_options)
            _raise_for_experiment_failure(experiment_options, "before_render")
            html = _render_job_html(job.template_name, template_data)
            output_path = generated_pdf_path(job.id)
            temp_path = _temporary_path(output_path)
            generate_pdf(html, temp_path)
            _raise_for_experiment_failure(experiment_options, "after_render")
            temp_path.replace(output_path)
        except Exception as exc:
            if "temp_path" in locals() and temp_path.exists():
                temp_path.unlink()
            db.rollback()
            if quota_claim is not None and quota_claim.claimed is not None:
                release_claimed_export_quota(db, quota_claim.claimed)
            job = db.get(Job, job_id)
            job.status = JobStatus.failed.value
            job.error_message = str(exc)
            job.finished_at = utc_now()
            db.commit()
            record_client_failure(db, job.client_key)
            raise

        job.status = JobStatus.succeeded.value
        job.output_path = stored_generated_pdf_path(output_path)
        job.finished_at = utc_now()
        db.commit()
        clear_client_failures(db, job.client_key)
        return {"job_id": job_id, "status": JobStatus.succeeded.value}
    finally:
        db.close()
