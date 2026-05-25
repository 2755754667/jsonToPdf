from pathlib import Path

from app.core.paths import get_templates_dir


class TemplateNotFoundError(ValueError):
    pass


ALLOWED_TEMPLATES = {
    "invoice": "invoice.html",
    "product_catalog": "product_catalog.html",
    "proposal": "proposal.html",
    "report": "report.html",
    "resume": "resume.html",
}


def validate_template_name(template_name: str) -> str:
    """校验模板名是否在白名单内，并返回对应的模板文件名。"""
    try:
        return ALLOWED_TEMPLATES[template_name]
    except KeyError as exc:
        raise TemplateNotFoundError(template_name) from exc


def template_path(template_name: str) -> Path:
    """根据合法模板名返回模板文件的完整路径。"""
    return get_templates_dir() / validate_template_name(template_name)
