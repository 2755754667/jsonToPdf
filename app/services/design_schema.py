from __future__ import annotations

import json
import re
from typing import Any


DESIGN_TEMPLATE_NAME = "__design__"
MAX_DESIGN_BYTES = 1_000_000
MAX_SECTIONS = 80
MAX_TABLE_ROWS = 300

ALLOWED_TEMPLATE_TYPES = {"business_document", "resume", "portfolio"}
ALLOWED_SECTION_TYPES = {"flow", "columns", "positioned", "page_break"}
ALLOWED_COMPONENT_TYPES = {
    "heading",
    "paragraph",
    "rich_text",
    "image",
    "table",
    "list",
    "profile_header",
    "work_experience",
    "education_history",
    "project_experience",
    "implementation_flow",
    "implementation_plan",
    "timeline",
    "skill_tags",
    "project_card",
    "cover_block",
    "quote_table",
    "signature_block",
}
ALLOWED_STYLE_KEYS = {
    "align",
    "background",
    "border_color",
    "border_width",
    "color",
    "columns",
    "font_size",
    "font_weight",
    "gap",
    "height",
    "level",
    "margin",
    "margin_bottom",
    "margin_top",
    "padding",
    "radius",
    "width",
    "x",
    "y",
}
HEX_COLOR_PATTERN = re.compile(r"^#[0-9A-Fa-f]{6}$")
BINDING_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)*$")


class DesignValidationError(ValueError):
    def __init__(self, errors: list[dict[str, str]]):
        self.errors = errors
        super().__init__("invalid design_json")


def validate_design(design: dict[str, Any]) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    if not isinstance(design, dict):
        raise DesignValidationError([_issue("$", "design must be an object")])
    _validate_size(design, errors)
    _validate_schema_version(design, errors)
    _validate_template_type(design.get("template_type"), errors)
    _validate_document(design.get("document"), errors)
    _validate_sections(design.get("sections"), errors, warnings)

    if errors:
        raise DesignValidationError(errors)
    return warnings


def _validate_size(design: dict[str, Any], errors: list[dict[str, str]]) -> None:
    try:
        size = len(json.dumps(design, ensure_ascii=False).encode("utf-8"))
    except TypeError:
        errors.append(_issue("$", "design must be JSON serializable"))
        return
    if size > MAX_DESIGN_BYTES:
        errors.append(_issue("$", "design_json exceeds 1 MB"))


def _validate_schema_version(design: dict[str, Any], errors: list[dict[str, str]]) -> None:
    if design.get("schema_version") != "1.0":
        errors.append(_issue("schema_version", "schema_version must be 1.0"))


def _validate_template_type(value: Any, errors: list[dict[str, str]]) -> None:
    if value is not None and value not in ALLOWED_TEMPLATE_TYPES:
        errors.append(_issue("template_type", "template_type is unknown"))


def _validate_document(document: Any, errors: list[dict[str, str]]) -> None:
    if not isinstance(document, dict):
        errors.append(_issue("document", "document must be an object"))
        return
    page = document.get("page")
    if not isinstance(page, dict):
        errors.append(_issue("document.page", "page must be an object"))
        return
    if page.get("size") != "A4":
        errors.append(_issue("document.page.size", "only A4 page size is supported"))
    _validate_margin(page.get("margin"), errors)


def _validate_margin(margin: Any, errors: list[dict[str, str]]) -> None:
    if not isinstance(margin, dict):
        errors.append(_issue("document.page.margin", "margin must be an object"))
        return
    for key in ("top", "right", "bottom", "left"):
        if not isinstance(margin.get(key), int | float):
            errors.append(_issue(f"document.page.margin.{key}", "margin must be numeric"))


def _validate_sections(sections: Any, errors: list[dict[str, str]], warnings: list[dict[str, str]]) -> None:
    if not isinstance(sections, list) or not sections:
        errors.append(_issue("sections", "sections must be a non-empty array"))
        return
    if len(sections) > MAX_SECTIONS:
        errors.append(_issue("sections", f"sections must contain at most {MAX_SECTIONS} items"))
        return
    seen_ids: set[str] = set()
    for index, section in enumerate(sections):
        _validate_section(section, f"sections.{index}", seen_ids, errors, warnings)


def _validate_section(
    section: Any,
    path: str,
    seen_ids: set[str],
    errors: list[dict[str, str]],
    warnings: list[dict[str, str]],
) -> None:
    if not isinstance(section, dict):
        errors.append(_issue(path, "section must be an object"))
        return
    _validate_id(section.get("id"), f"{path}.id", seen_ids, errors)
    section_type = section.get("type")
    if section_type not in ALLOWED_SECTION_TYPES:
        errors.append(_issue(f"{path}.type", "unknown section type"))
    _validate_style(section.get("style", {}), f"{path}.style", errors)
    if section_type == "page_break":
        return
    _validate_components(section.get("components", []), f"{path}.components", seen_ids, errors, warnings)


def _validate_components(
    components: Any,
    path: str,
    seen_ids: set[str],
    errors: list[dict[str, str]],
    warnings: list[dict[str, str]],
) -> None:
    if not isinstance(components, list):
        errors.append(_issue(path, "components must be an array"))
        return
    for index, component in enumerate(components):
        _validate_component(component, f"{path}.{index}", seen_ids, errors, warnings)


def _validate_component(
    component: Any,
    path: str,
    seen_ids: set[str],
    errors: list[dict[str, str]],
    warnings: list[dict[str, str]],
) -> None:
    if not isinstance(component, dict):
        errors.append(_issue(path, "component must be an object"))
        return
    _validate_id(component.get("id"), f"{path}.id", seen_ids, errors)
    component_type = component.get("type")
    if component_type not in ALLOWED_COMPONENT_TYPES:
        errors.append(_issue(f"{path}.type", "unknown component type"))
    content = component.get("content", {})
    if not isinstance(content, dict):
        errors.append(_issue(f"{path}.content", "content must be an object"))
        content = {}
    _validate_component_content(component_type, content, f"{path}.content", errors)
    _validate_style(component.get("style", {}), f"{path}.style", errors)
    _validate_binding(component.get("binding", {}), f"{path}.binding", errors, warnings)


def _validate_component_content(component_type: Any, content: dict[str, Any], path: str, errors: list[dict[str, str]]) -> None:
    if component_type == "image":
        _validate_image(content.get("src"), f"{path}.src", errors)
    if component_type in {"table", "quote_table"}:
        rows = content.get("rows", [])
        if isinstance(rows, list) and len(rows) > MAX_TABLE_ROWS:
            errors.append(_issue(f"{path}.rows", f"table supports at most {MAX_TABLE_ROWS} rows"))


def _validate_id(value: Any, path: str, seen_ids: set[str], errors: list[dict[str, str]]) -> None:
    if not isinstance(value, str) or not value.strip():
        errors.append(_issue(path, "id must be a non-empty string"))
        return
    if value in seen_ids:
        errors.append(_issue(path, "id must be unique"))
    seen_ids.add(value)


def _validate_style(style: Any, path: str, errors: list[dict[str, str]]) -> None:
    if not isinstance(style, dict):
        errors.append(_issue(path, "style must be an object"))
        return
    for key, value in style.items():
        if key not in ALLOWED_STYLE_KEYS:
            errors.append(_issue(f"{path}.{key}", "unknown style key"))
        if key in {"background", "border_color", "color"}:
            _validate_color(value, f"{path}.{key}", errors)


def _validate_color(value: Any, path: str, errors: list[dict[str, str]]) -> None:
    if not isinstance(value, str) or not HEX_COLOR_PATTERN.match(value):
        errors.append(_issue(path, "color must be a six-digit hex value"))


def _validate_binding(binding: Any, path: str, errors: list[dict[str, str]], warnings: list[dict[str, str]]) -> None:
    if not binding:
        return
    if not isinstance(binding, dict):
        errors.append(_issue(path, "binding must be an object"))
        return
    for key, value in binding.items():
        if not isinstance(value, str) or not BINDING_PATTERN.match(value):
            errors.append(_issue(f"{path}.{key}", "binding must be a safe dot path"))
        elif value.startswith("sample_data."):
            warnings.append(_issue(f"{path}.{key}", "binding should be relative to data root"))


def _validate_image(src: Any, path: str, errors: list[dict[str, str]]) -> None:
    if not isinstance(src, str):
        errors.append(_issue(path, "image src must be a string"))
        return
    if src.startswith(("https://", "http://localhost", "http://127.0.0.1", "data:image/")):
        return
    errors.append(_issue(path, "image src must be a safe image URL"))


def _issue(path: str, message: str) -> dict[str, str]:
    return {"path": path, "message": message}
