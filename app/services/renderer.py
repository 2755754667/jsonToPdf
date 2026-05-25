from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.core.paths import get_templates_dir
from app.services.templates import validate_template_name


def build_environment() -> Environment:
    """创建 Jinja2 渲染环境，并绑定项目模板目录。"""
    return Environment(
        loader=FileSystemLoader(get_templates_dir()),
        autoescape=select_autoescape(["html", "xml"]),
    )


def render_template_to_html(template_name: str, data: dict[str, Any]) -> str:
    """校验模板名称后，将 JSON 数据渲染为 HTML 字符串。"""
    template_file = validate_template_name(template_name)
    template = build_environment().get_template(template_file)
    return template.render(data=data, **data)
