from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import PdfTemplate
from app.services.design_schema import DESIGN_TEMPLATE_NAME


TEMPLATE_EXPORT_SCOPE_TYPE = "template"
BUILT_IN_TEMPLATE_NAMES = ["invoice", "report", "resume", "proposal", "product_catalog"]
DESIGN_TEMPLATE_DISPLAY_NAME = "用户设计模板"
DEFAULT_TEMPLATE_DEFINITIONS = [
    ("invoice", "invoice", "built_in"),
    ("report", "report", "built_in"),
    ("resume", "resume", "built_in"),
    ("proposal", "proposal", "built_in"),
    ("product_catalog", "product_catalog", "built_in"),
    (DESIGN_TEMPLATE_NAME, DESIGN_TEMPLATE_DISPLAY_NAME, "designer"),
]


def get_or_create_pdf_template(db: Session, template_name: str, template_type: str = "built_in") -> PdfTemplate:
    """Return a persisted PDF template record, creating one for known templates on demand."""
    template = db.scalar(select(PdfTemplate).where(PdfTemplate.template_name == template_name))
    if template is not None:
        return template
    display_name = DESIGN_TEMPLATE_DISPLAY_NAME if template_name == DESIGN_TEMPLATE_NAME else template_name
    template = PdfTemplate(
        template_name=template_name,
        display_name=display_name,
        template_type=template_type,
        active=True,
    )
    db.add(template)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        template = db.scalar(select(PdfTemplate).where(PdfTemplate.template_name == template_name))
        if template is None:
            raise
        return template
    db.refresh(template)
    return template


def template_quota_scope(template: PdfTemplate) -> tuple[str, str]:
    """Return the export quota scope used by all jobs for this template."""
    return TEMPLATE_EXPORT_SCOPE_TYPE, template.id


def list_pdf_templates(db: Session) -> list[PdfTemplate]:
    """List templates in a stable order for admin views."""
    return list(db.scalars(select(PdfTemplate).order_by(PdfTemplate.template_name)))


def ensure_default_pdf_templates(db: Session) -> None:
    """Ensure built-in and designer template records exist for admin views."""
    for template_name, display_name, template_type in DEFAULT_TEMPLATE_DEFINITIONS:
        template = db.scalar(select(PdfTemplate).where(PdfTemplate.template_name == template_name))
        if template is None:
            db.add(
                PdfTemplate(
                    template_name=template_name,
                    display_name=display_name,
                    template_type=template_type,
                    active=True,
                )
            )
    db.commit()
