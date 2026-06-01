from datetime import datetime
from typing import Literal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class JobExperimentOptions(BaseModel):
    delay_seconds: float = Field(
        default=0,
        ge=0,
        le=120,
        description="压测实验延迟秒数。worker 会在渲染前 sleep 这段时间，用于制造排队和观察并发。",
        examples=[5],
    )
    fail_mode: Literal["none", "before_render", "after_render"] = Field(
        default="none",
        description="压测实验失败模式。none=不强制失败，before_render=渲染前失败，after_render=生成临时 PDF 后失败。",
        examples=["none"],
    )


class JobCreateRequest(BaseModel):
    template_name: str = Field(
        min_length=1,
        max_length=100,
        description="模板名称。Agent 应根据用户意图选择：invoice、report、resume、proposal 或 product_catalog。",
        examples=["resume"],
    )
    data: dict[str, Any] = Field(
        description="传给 Jinja2 模板的业务数据对象。不同模板需要不同字段，字段会直接参与 HTML/PDF 渲染。",
        examples=[
            {
                "profile": {
                    "name": "林启航",
                    "role": "高级后端工程师",
                    "headline": "负责异步任务平台、报表生成和后端稳定性建设。",
                },
                "contacts": [{"label": "邮箱", "value": "qihang.lin@example.com"}],
                "summary": "8 年后端研发经验，擅长 FastAPI、Celery、PostgreSQL 和 Playwright PDF 渲染。",
                "skill_groups": [{"name": "后端", "skills": ["FastAPI", "Celery", "PostgreSQL"]}],
                "experience": [],
                "projects": [],
                "education": [],
            }
        ],
    )
    options: JobExperimentOptions | None = Field(
        default=None,
        description="可选压测实验参数。普通业务调用不需要传；压测时可传 delay_seconds 或 fail_mode。",
        examples=[{"delay_seconds": 5, "fail_mode": "none"}],
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "template_name": "resume",
                    "data": {
                        "profile": {
                            "name": "林启航",
                            "role": "高级后端工程师",
                            "headline": "负责异步任务平台、报表生成和后端稳定性建设。",
                        },
                        "contacts": [{"label": "邮箱", "value": "qihang.lin@example.com"}],
                        "summary": "8 年后端研发经验，擅长 FastAPI、Celery、PostgreSQL 和 Playwright PDF 渲染。",
                        "skill_groups": [{"name": "后端", "skills": ["FastAPI", "Celery", "PostgreSQL"]}],
                        "experience": [],
                        "projects": [],
                        "education": [],
                    },
                    "options": {"delay_seconds": 5, "fail_mode": "none"},
                },
                {
                    "template_name": "invoice",
                    "data": {
                        "customer": "Alice",
                        "items": [{"name": "Service A", "price": 100}],
                        "total": 100,
                    },
                    "options": {"delay_seconds": 0, "fail_mode": "none"},
                },
            ]
        }
    )


class JobCreateResponse(BaseModel):
    id: str = Field(description="任务 ID。后续查询、下载和删除文件都使用这个 ID。", examples=["c8de64b6-fa72-4f63-b92a-76e2eb0397e7"])
    status: str = Field(description="任务初始状态，创建后通常为 queued。", examples=["queued"])
    template_name: str = Field(description="任务使用的模板名称。", examples=["resume"])

    model_config = ConfigDict(from_attributes=True)


class JobResponse(BaseModel):
    id: str = Field(description="任务 ID。", examples=["c8de64b6-fa72-4f63-b92a-76e2eb0397e7"])
    template_name: str = Field(description="任务使用的模板名称。", examples=["resume"])
    status: str = Field(description="任务状态：queued、running、succeeded、failed 或 quota_exhausted。", examples=["succeeded"])
    user_id: str | None = Field(default=None, description="v0.93 轻量用户 ID。匿名任务为空。")
    template_id: str | None = Field(default=None, description="v0.93 持久化模板 ID。历史任务可能为空。")
    quota_scope_type: str | None = Field(default=None, description="本任务使用的导出额度作用域类型。")
    quota_scope_key: str | None = Field(default=None, description="本任务使用的导出额度作用域键。")
    output_path: str | None = Field(description="生成 PDF 的存储路径。任务未成功时可能为空。", examples=["storage/generated/c8de64b6-fa72-4f63-b92a-76e2eb0397e7.pdf"])
    error_message: str | None = Field(description="失败原因。任务未失败时为空。", examples=[None])
    retry_count: int = Field(description="重试次数，当前版本默认为 0。", examples=[0])
    created_at: datetime = Field(description="任务创建时间。")
    started_at: datetime | None = Field(description="worker 开始处理任务的时间。")
    finished_at: datetime | None = Field(description="任务完成或失败的时间。")
    output_deleted_at: datetime | None = Field(description="PDF 文件被清理的时间。为空表示未清理。")
    file_exists: bool = Field(description="当前环境下 PDF 文件是否仍存在且未被标记清理。", examples=[True])

    model_config = ConfigDict(from_attributes=True)


class JobListResponse(BaseModel):
    items: list[JobResponse] = Field(description="当前页任务列表。")
    total: int = Field(description="符合筛选条件的任务总数。", examples=[42])
    limit: int = Field(description="当前页大小。", examples=[50])
    offset: int = Field(description="当前页偏移量。", examples=[0])


class BulkDeleteFilesRequest(BaseModel):
    job_ids: list[str] = Field(
        default_factory=list,
        description="需要删除或预览删除 PDF 文件的任务 ID 列表。",
        examples=[["c8de64b6-fa72-4f63-b92a-76e2eb0397e7"]],
    )
    dry_run: bool = Field(
        default=True,
        description="是否只预览删除结果。true 不会删除文件，false 才会真正清理 PDF。",
        examples=[True],
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "job_ids": ["c8de64b6-fa72-4f63-b92a-76e2eb0397e7"],
                    "dry_run": True,
                }
            ]
        }
    )


class CleanupFilesRequest(BaseModel):
    older_than_days: int = Field(
        ge=0,
        description="清理完成时间早于多少天的任务输出文件。0 表示选择当前时间以前已经完成的任务。",
        examples=[7],
    )
    status: str = Field(
        default="succeeded",
        description="要清理的任务状态，通常使用 succeeded。",
        examples=["succeeded"],
    )
    dry_run: bool = Field(
        default=True,
        description="是否只预览清理结果。建议 Agent 第一次调用时使用 true，让用户确认后再传 false。",
        examples=[True],
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "older_than_days": 7,
                    "status": "succeeded",
                    "dry_run": True,
                }
            ]
        }
    )


class DeleteFileResult(BaseModel):
    job_id: str = Field(description="本次处理的任务 ID。", examples=["c8de64b6-fa72-4f63-b92a-76e2eb0397e7"])
    matched: bool = Field(description="数据库中是否找到对应任务。", examples=[True])
    deleted: bool = Field(description="本次调用是否实际删除了 PDF 文件。dry-run 时恒为 false。", examples=[False])
    file_exists: bool = Field(description="处理前或处理后的文件存在状态，取决于具体操作结果。", examples=[True])
    output_deleted_at: datetime | None = Field(description="文件被标记清理的时间。预览或未清理时为空。")
    message: str = Field(description="面向调用方的结果说明。", examples=["dry-run 预览"])


class BulkDeleteFilesResponse(BaseModel):
    dry_run: bool = Field(description="本次是否为预览模式。", examples=[True])
    matched_count: int = Field(description="匹配到的任务数量。", examples=[1])
    deleted_count: int = Field(description="实际删除的 PDF 文件数量。", examples=[0])
    items: list[DeleteFileResult] = Field(description="每个任务的删除或预览结果。")


class ExportQuotaConfigureRequest(BaseModel):
    total_count: int = Field(
        ge=0,
        description="重置后的全局 PDF 导出总次数。0 表示所有后续任务都会额度耗尽。",
        examples=[10],
    )


class ExportQuotaResponse(BaseModel):
    scope_type: str = Field(description="额度作用域类型。v0.92 使用 global，v0.93 可使用 template。", examples=["global"])
    scope_key: str = Field(description="额度作用域键。global 使用 pdf_export，template 使用模板 ID。", examples=["pdf_export"])
    limited: bool = Field(description="当前是否启用了额度限制。")
    total_count: int | None = Field(description="总导出次数。未启用限制时为空。", examples=[10])
    remaining_count: int | None = Field(description="剩余导出次数。未启用限制时为空。", examples=[7])
    claimed_count: int | None = Field(description="已抢占导出次数。未启用限制时为空。", examples=[3])


class FailurePenaltyItem(BaseModel):
    client_key: str = Field(description="临时客户端标识。")
    failure_count: int = Field(description="当前窗口内失败次数。")
    window_started_at: datetime = Field(description="失败窗口开始时间。")
    last_failure_at: datetime = Field(description="最近失败时间。")
    blocked_until: datetime | None = Field(description="封禁结束时间，未封禁时为空。")
    blocked: bool = Field(description="当前是否仍处于封禁期。")


class FailurePenaltyListResponse(BaseModel):
    items: list[FailurePenaltyItem] = Field(description="失败窗口列表。")
    total: int = Field(description="失败窗口总数。")
    blocked_count: int = Field(description="当前仍处于封禁期的客户端数量。")


class FailurePenaltyDeleteResponse(BaseModel):
    client_key: str = Field(description="被请求删除的客户端标识。")
    deleted: bool = Field(description="是否实际删除了记录。")


class PdfTemplateResponse(BaseModel):
    id: str = Field(description="模板 ID。")
    template_name: str = Field(description="模板名称。", examples=["resume"])
    display_name: str = Field(description="模板展示名。")
    template_type: str = Field(description="模板类型。built_in 或 designer。")
    active: bool = Field(description="模板是否启用。")
    quota: ExportQuotaResponse = Field(description="模板级导出额度状态。")


class PdfTemplateListResponse(BaseModel):
    items: list[PdfTemplateResponse] = Field(description="模板列表。")
    total: int = Field(description="模板总数。")


class TemplateQuotaResponse(ExportQuotaResponse):
    pass


class UserResponse(BaseModel):
    id: str = Field(description="用户 ID。")
    user_key: str = Field(description="轻量用户标识。")
    display_name: str | None = Field(description="用户展示名。")
    created_at: datetime = Field(description="用户创建时间。")
    updated_at: datetime = Field(description="用户更新时间。")

    model_config = ConfigDict(from_attributes=True)


class UserListResponse(BaseModel):
    items: list[UserResponse] = Field(description="用户列表。")
    total: int = Field(description="用户总数。")


class UserJobsResponse(BaseModel):
    user: UserResponse = Field(description="用户信息。")
    jobs: JobListResponse = Field(description="该用户的任务列表。")


class ExperimentStatsResponse(BaseModel):
    jobs: dict[str, int] = Field(description="按 job 状态聚合的任务数量。")
    export_quota: ExportQuotaResponse = Field(description="全局导出额度状态。")
    template_quotas: list[dict[str, Any]] = Field(default_factory=list, description="模板级额度状态。")
    users: dict[str, int] = Field(default_factory=dict, description="用户统计。")
    failure_penalties: dict[str, int] = Field(description="失败窗口与封禁数量。")
