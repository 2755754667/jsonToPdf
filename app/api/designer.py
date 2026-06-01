from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.designer_schemas import DesignRenderRequest, DesignValidationResponse
from app.api.schemas import JobCreateResponse
from app.core.paths import resolve_project_path
from app.db.session import get_db
from app.services.design_schema import DESIGN_TEMPLATE_NAME, DesignValidationError, validate_design
from app.services.failure_penalties import resolve_client_key
from app.services.jobs import create_job as persist_job
from app.workers.tasks import enqueue_generate_pdf


router = APIRouter(tags=["designer"])
DESIGNER_DIR = resolve_project_path("app/web/designer")
ALLOWED_ASSETS = {
    "app.js": "application/javascript",
    "catalog.js": "application/javascript",
    "components.js": "application/javascript",
    "styles.css": "text/css",
}


@router.post("/designer/validate", response_model=DesignValidationResponse)
def validate_designer_payload(payload: DesignRenderRequest):
    """Validate a user-designed template payload before import or PDF export."""
    try:
        warnings = validate_design(payload.design)
    except DesignValidationError as exc:
        return {"valid": False, "errors": exc.errors, "warnings": []}
    return {"valid": True, "errors": [], "warnings": warnings}


@router.post(
    "/designer/jobs",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobCreateResponse,
)
def create_designer_job(payload: DesignRenderRequest, request: Request, db: Session = Depends(get_db)):
    """Persist a dynamic design job and enqueue it for PDF generation."""
    try:
        validate_design(payload.design)
    except DesignValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors) from exc

    job = persist_job(db, DESIGN_TEMPLATE_NAME, {"design": payload.design, "data": payload.data}, client_key=resolve_client_key(request))
    enqueue_generate_pdf(job.id)
    return job


@router.get("/designer", response_class=FileResponse)
def designer_page():
    """Serve the no-build visual template designer."""
    return FileResponse(DESIGNER_DIR / "index.html", media_type="text/html")


@router.get("/designer/assets/{asset_name}", response_class=FileResponse)
def designer_asset(asset_name: str):
    """Serve allow-listed designer assets."""
    media_type = ALLOWED_ASSETS.get(asset_name)
    if media_type is None:
        raise HTTPException(status_code=404, detail="asset not found")
    return FileResponse(DESIGNER_DIR / asset_name, media_type=media_type)
