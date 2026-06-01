from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.api.admin import router as admin_router
from app.api.designer import router as designer_router
from app.api.routes import router
from app.db.session import SessionLocal
from app.services.failure_penalties import BLOCKED_DETAIL
from app.services.failure_penalties import CLIENT_FAILURE_STATUS_CODES
from app.services.failure_penalties import get_active_blocked_until
from app.services.failure_penalties import is_protected_export_request
from app.services.failure_penalties import record_client_failure
from app.services.failure_penalties import resolve_client_key


app = FastAPI(
    title="DocForge JSON to PDF",
    summary="异步 JSON 转 PDF 任务平台",
    description=(
        "DocForge 提供适合 Agent tool calling 的异步 PDF 转换 API。"
        "典型调用顺序是：创建任务、轮询任务状态、下载 PDF，并按需清理生成文件。"
        "内置模板包括 invoice、report、resume、proposal 和 product_catalog。"
    ),
    version="0.2.0",
)
app.include_router(router)
app.include_router(admin_router)
app.include_router(designer_router)


@app.middleware("http")
async def export_failure_penalty_middleware(request, call_next):
    """Temporarily block clients with repeated failed export job submissions."""
    if not is_protected_export_request(request.method, request.url.path):
        return await call_next(request)

    session_factory = getattr(request.app.state, "failure_session_factory", SessionLocal)
    client_key = resolve_client_key(request)
    with session_factory() as db:
        blocked_until = get_active_blocked_until(db, client_key)
        if blocked_until is not None:
            return JSONResponse(
                status_code=429,
                content={"detail": BLOCKED_DETAIL},
                headers={"Retry-After": "300"},
            )

    response = await call_next(request)
    if response.status_code in CLIENT_FAILURE_STATUS_CODES:
        with session_factory() as db:
            record_client_failure(db, client_key)
    return response


@app.get(
    "/health",
    tags=["system"],
    summary="检查 API 健康状态",
    description="Agent 或部署脚本可调用该接口确认 FastAPI 服务是否正在运行。",
)
def health_check():
    """返回 API 健康状态，用于确认 FastAPI 服务是否可用。"""
    return {"status": "ok"}
