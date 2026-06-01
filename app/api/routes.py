from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path as PathParam, Query, Request, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.schemas import (
    BulkDeleteFilesRequest,
    BulkDeleteFilesResponse,
    CleanupFilesRequest,
    JobCreateRequest,
    JobCreateResponse,
    JobListResponse,
    JobResponse,
)
from app.core.paths import resolve_generated_output_path
from app.db.models import JobStatus
from app.db.session import get_db
from app.services.jobs import create_job as persist_job
from app.services.jobs import cleanup_output_files
from app.services.jobs import delete_job_output_file
from app.services.jobs import delete_job_output_files
from app.services.jobs import get_job
from app.services.jobs import list_jobs
from app.services.failure_penalties import resolve_client_key
from app.services.pdf_templates import get_or_create_pdf_template, template_quota_scope
from app.services.templates import TemplateNotFoundError, validate_template_name
from app.services.users import get_or_create_user, request_user_key
from app.workers.tasks import enqueue_generate_pdf


router = APIRouter(tags=["jobs"])


@router.post(
    "/jobs",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobCreateResponse,
    summary="创建异步 PDF 转换任务",
    description=(
        "Agent 使用场景：当用户要求把结构化 JSON 转成 PDF 时调用。"
        "请求只创建任务并立即返回任务 ID，PDF 生成由 Celery worker 异步完成。"
        "调用后应轮询 `GET /jobs/{job_id}`，直到状态变为 `succeeded`、`failed` 或 `quota_exhausted`。"
    ),
    response_description="已创建的异步任务元数据。",
    responses={
        400: {"description": "模板不存在。Agent 应改用白名单中的模板名后重新调用。"},
        202: {
            "description": "任务已进入队列。",
            "content": {
                "application/json": {
                    "example": {
                        "id": "c8de64b6-fa72-4f63-b92a-76e2eb0397e7",
                        "status": "queued",
                        "template_name": "resume",
                    }
                }
            },
        },
    },
)
def create_job(payload: JobCreateRequest, request: Request, db: Session = Depends(get_db)):
    """创建异步 PDF 转换任务，并把任务编号投递给 Celery worker。"""
    try:
        validate_template_name(payload.template_name)
    except TemplateNotFoundError as exc:
        raise HTTPException(status_code=400, detail="模板不存在") from exc

    experiment_options = payload.options.model_dump() if payload.options is not None else None
    user_key = request_user_key(request)
    user = get_or_create_user(db, user_key) if user_key is not None else None
    template = get_or_create_pdf_template(db, payload.template_name)
    quota_scope_type, quota_scope_key = template_quota_scope(template)
    job = persist_job(
        db,
        payload.template_name,
        payload.data,
        experiment_options,
        resolve_client_key(request),
        user_id=user.id if user is not None else None,
        template_id=template.id,
        quota_scope_type=quota_scope_type,
        quota_scope_key=quota_scope_key,
    )
    enqueue_generate_pdf(job.id)
    return job


@router.get(
    "/jobs",
    response_model=JobListResponse,
    summary="浏览和筛选 PDF 转换任务",
    description=(
        "Agent 使用场景：当用户想查看队列、查找任务、管理 PDF 文件或确认清理结果时调用。"
        "`file_state=active` 适合管理现存 PDF，`deleted` 用于查看已清理历史记录，"
        "`empty` 用于查看尚无输出文件的任务，`all` 返回全部任务。"
    ),
    response_description="分页任务列表。",
)
def browse_jobs(
    status_filter: str | None = Query(
        default=None,
        alias="status",
        description="按任务状态筛选。常用值：queued、running、succeeded、failed、quota_exhausted。",
        examples=["succeeded"],
    ),
    template_name: str | None = Query(
        default=None,
        description="按模板名称筛选。常用值：invoice、report、resume、proposal、product_catalog。",
        examples=["resume"],
    ),
    created_from: datetime | None = Query(
        default=None,
        description="只返回创建时间不早于该时间的任务，使用 ISO 8601 格式。",
        examples=["2026-05-21T00:00:00Z"],
    ),
    created_to: datetime | None = Query(
        default=None,
        description="只返回创建时间不晚于该时间的任务，使用 ISO 8601 格式。",
        examples=["2026-05-22T00:00:00Z"],
    ),
    file_state: Literal["all", "active", "deleted", "empty"] | None = Query(
        default=None,
        description="按 PDF 文件状态筛选：active=未清理且有输出路径，deleted=已清理，empty=无输出，all=全部。",
        examples=["active"],
    ),
    limit: int = Query(default=50, ge=1, le=200, description="分页大小，最大 200。", examples=[50]),
    offset: int = Query(default=0, ge=0, description="分页偏移量。", examples=[0]),
    db: Session = Depends(get_db),
):
    """分页浏览任务列表，并支持按状态、模板名、文件状态和创建时间筛选。"""
    items, total = list_jobs(
        db,
        status=status_filter,
        template_name=template_name,
        created_from=created_from,
        created_to=created_to,
        file_state=None if file_state == "all" else file_state,
        limit=limit,
        offset=offset,
    )
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.post(
    "/jobs/bulk-delete-files",
    response_model=BulkDeleteFilesResponse,
    summary="批量删除或预览删除 PDF 文件",
    description=(
        "Agent 使用场景：当用户选择多个任务并希望清理生成的 PDF 文件时调用。"
        "建议先传 `dry_run=true` 预览，再在用户确认后传 `dry_run=false`。"
        "该接口只删除 PDF 文件，不删除任务数据库记录。"
    ),
    response_description="每个任务的删除或预览结果。",
)
def bulk_delete_job_files(payload: BulkDeleteFilesRequest, db: Session = Depends(get_db)):
    """按任务 ID 批量删除或预览删除生成的 PDF 文件。"""
    return delete_job_output_files(db, payload.job_ids, payload.dry_run)


@router.post(
    "/jobs/cleanup-files",
    response_model=BulkDeleteFilesResponse,
    summary="按完成时间清理旧 PDF 文件",
    description=(
        "Agent 使用场景：当用户想清理一批旧 PDF 文件时调用。"
        "`older_than_days` 控制清理窗口，默认建议使用 `dry_run=true` 先预览。"
        "该接口适合做定期清理或运维操作。"
    ),
    response_description="批量清理或预览结果。",
)
def cleanup_job_files(payload: CleanupFilesRequest, db: Session = Depends(get_db)):
    """按任务完成时间批量清理旧 PDF 文件，默认使用 dry-run 预览。"""
    return cleanup_output_files(db, payload.older_than_days, payload.status, payload.dry_run)


@router.get(
    "/jobs/{job_id}",
    response_model=JobResponse,
    summary="查询单个 PDF 转换任务状态",
    description=(
        "Agent 使用场景：创建任务后轮询该接口。"
        "当 `status=succeeded` 且 `file_exists=true` 时，可以继续调用下载接口。"
        "当 `status=failed` 或 `quota_exhausted` 时，应读取 `error_message` 并向用户解释原因。"
    ),
    response_description="任务状态、输出路径和错误信息。",
    responses={404: {"description": "任务不存在。"}},
)
def read_job(
    job_id: str = PathParam(description="任务 ID，由 `POST /jobs` 返回。", examples=["c8de64b6-fa72-4f63-b92a-76e2eb0397e7"]),
    db: Session = Depends(get_db),
):
    """按任务 ID 查询任务状态、输出路径和错误信息等元数据。"""
    job = get_job(db, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return job


@router.get(
    "/jobs/{job_id}/download",
    summary="下载生成的 PDF 文件",
    description=(
        "Agent 使用场景：仅在任务状态为 `succeeded` 且文件存在时调用。"
        "如果任务仍在排队、运行、失败或额度耗尽，会返回 409；如果 PDF 已被清理，会返回 410。"
    ),
    response_class=FileResponse,
    responses={
        200: {
            "description": "PDF 文件二进制内容。",
            "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
        },
        404: {"description": "任务不存在。"},
        409: {"description": "任务尚未完成。Agent 应继续轮询任务状态。"},
        410: {"description": "输出文件已被清理。"},
        500: {"description": "任务成功但输出文件不存在。"},
    },
)
def download_job(
    job_id: str = PathParam(description="任务 ID，由 `POST /jobs` 返回。", examples=["c8de64b6-fa72-4f63-b92a-76e2eb0397e7"]),
    db: Session = Depends(get_db),
):
    """在任务成功后返回生成的 PDF 文件，未完成或文件缺失时返回明确错误。"""
    job = get_job(db, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if job.status != JobStatus.succeeded.value:
        raise HTTPException(status_code=409, detail="任务尚未完成")
    if job.output_deleted_at is not None:
        raise HTTPException(status_code=410, detail="输出文件已被清理")
    if job.output_path is None:
        raise HTTPException(status_code=500, detail="输出文件不存在")
    output_path = resolve_generated_output_path(job.output_path)
    if not output_path.exists():
        raise HTTPException(status_code=500, detail="输出文件不存在")
    return FileResponse(output_path, media_type="application/pdf", filename=f"{job.id}.pdf")


@router.delete(
    "/jobs/{job_id}/file",
    summary="删除单个任务的 PDF 文件",
    description=(
        "Agent 使用场景：当用户明确要求删除某个任务的 PDF 文件时调用。"
        "该接口只删除文件并写入 `output_deleted_at`，不会删除任务记录。"
    ),
    responses={404: {"description": "任务不存在。"}},
)
def delete_job_file(
    job_id: str = PathParam(description="任务 ID，由 `POST /jobs` 或任务列表返回。", examples=["c8de64b6-fa72-4f63-b92a-76e2eb0397e7"]),
    db: Session = Depends(get_db),
):
    """删除单个任务关联的 PDF 文件，但保留数据库任务记录。"""
    job = get_job(db, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return delete_job_output_file(db, job, dry_run=False)
