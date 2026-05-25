from __future__ import annotations

from html import escape
from typing import Any

from app.services.design_schema import validate_design


def render_design_to_html(design: dict[str, Any], data: dict[str, Any]) -> str:
    validate_design(design)
    document = design["document"]
    page = document["page"]
    theme = document.get("theme", {})
    effective_data = data or design.get("sample_data", {})
    body = "\n".join(_render_section(section, effective_data) for section in design["sections"])
    return _document_html(document, page, theme, body)


def _document_html(document: dict[str, Any], page: dict[str, Any], theme: dict[str, Any], body: str) -> str:
    margin = page["margin"]
    title = escape(str(document.get("title", "DocForge Design")))
    font_family = escape(str(theme.get("font_family", "Noto Sans CJK SC")))
    text_color = escape(str(theme.get("text_color", "#172033")))
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>{title}</title>
  <style>
    @page {{
      size: {escape(str(page.get("size", "A4")))};
      margin: {margin["top"]}px {margin["right"]}px {margin["bottom"]}px {margin["left"]}px;
    }}
    body {{ font-family: "{font_family}", Arial, sans-serif; color: {text_color}; margin: 0; line-height: 1.55; }}
    .df-section {{ box-sizing: border-box; break-inside: auto; }}
    .df-section-positioned {{ position: relative; break-inside: avoid; }}
    .df-columns {{ display: grid; grid-template-columns: repeat(var(--cols), 1fr); gap: var(--gap); }}
    .df-component {{ box-sizing: border-box; margin-bottom: 12px; }}
    .df-absolute {{ position: absolute; }}
    .skill-tag {{ display: inline-block; padding: 4px 8px; margin: 0 6px 6px 0; border: 1px solid #cbd5e1; border-radius: 4px; }}
    .timeline-item, .project-card, .domain-list-item {{ border-left: 3px solid #0f766e; padding-left: 12px; margin-bottom: 12px; }}
    .implementation-flow, .implementation-plan, .work-experience, .education-history, .project-experience {{ margin-bottom: 14px; }}
    table {{ width: 100%; border-collapse: collapse; }}
    th, td {{ border: 1px solid #d1d5db; padding: 6px; text-align: left; vertical-align: top; }}
    thead {{ display: table-header-group; }}
  </style>
</head>
<body>
{body}
</body>
</html>"""


def _render_section(section: dict[str, Any], data: dict[str, Any]) -> str:
    section_type = section["type"]
    if section_type == "page_break":
        return '<div style="break-after: page;"></div>'

    content = "\n".join(_render_component(component, data) for component in section.get("components", []))
    if section_type == "columns":
        style = section.get("style", {})
        cols = int(style.get("columns", 2))
        gap = int(style.get("gap", 16))
        content = f'<div class="df-columns" style="--cols:{cols}; --gap:{gap}px;">{content}</div>'

    classes = ["df-section"]
    if section_type == "positioned":
        classes.append("df-section-positioned")
    css = _style_to_css(section.get("style", {}))
    section_id = escape(section["id"])
    return f'<section class="{" ".join(classes)}" data-section-id="{section_id}" style="{css}">{content}</section>'


def _render_component(component: dict[str, Any], data: dict[str, Any]) -> str:
    renderers = {
        "heading": _render_heading,
        "paragraph": _render_paragraph,
        "rich_text": _render_paragraph,
        "image": _render_image,
        "table": _render_table,
        "quote_table": _render_table,
        "list": _render_list,
        "skill_tags": _render_skill_tags,
        "timeline": _render_timeline,
        "project_card": _render_project_card,
        "profile_header": _render_profile_header,
        "work_experience": _render_work_experience,
        "education_history": _render_education_history,
        "project_experience": _render_project_experience,
        "implementation_flow": _render_implementation_flow,
        "implementation_plan": _render_implementation_plan,
        "cover_block": _render_cover_block,
        "signature_block": _render_signature_block,
    }
    renderer = renderers.get(component["type"], _render_paragraph)
    return renderer(component, data)


def _render_heading(component: dict[str, Any], data: dict[str, Any]) -> str:
    level = min(max(int(component.get("style", {}).get("level", 2)), 1), 4)
    text = _component_value(component, "text", data)
    return _wrap(component, f"h{level}", escape(text))


def _render_paragraph(component: dict[str, Any], data: dict[str, Any]) -> str:
    return _wrap(component, "p", escape(_component_value(component, "text", data)))


def _render_image(component: dict[str, Any], data: dict[str, Any]) -> str:
    content = component.get("content", {})
    src = escape(str(_bound_or_content(component, "src", data) or content.get("src", "")))
    alt = escape(str(content.get("alt", "")))
    return f'<img class="df-component" src="{src}" alt="{alt}" style="max-width:100%;{_style_to_css(component.get("style", {}))}">'


def _render_table(component: dict[str, Any], data: dict[str, Any]) -> str:
    headers = _as_list(_bound_or_content(component, "headers", data))
    rows = _as_list(_bound_or_content(component, "rows", data))
    head = "".join(f"<th>{escape(str(header))}</th>" for header in headers)
    body = "".join(_render_table_row(row) for row in rows)
    return f'<table class="df-component" style="{_style_to_css(component.get("style", {}))}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def _render_list(component: dict[str, Any], data: dict[str, Any]) -> str:
    items = _as_list(_bound_or_content(component, "items", data))
    body = "".join(f"<li>{escape(str(item))}</li>" for item in items)
    return _wrap(component, "ul", body)


def _render_skill_tags(component: dict[str, Any], data: dict[str, Any]) -> str:
    items = _as_list(_bound_or_content(component, "items", data))
    tags = "".join(f'<span class="skill-tag">{escape(str(item))}</span>' for item in items)
    return _wrap(component, "div", tags)


def _render_timeline(component: dict[str, Any], data: dict[str, Any]) -> str:
    items = _as_list(_bound_or_content(component, "items", data))
    body = "".join(f'<div class="timeline-item">{_render_object_summary(item)}</div>' for item in items)
    return _wrap(component, "div", body)


def _render_project_card(component: dict[str, Any], data: dict[str, Any]) -> str:
    value = _bound_or_content(component, "item", data) or component.get("content", {})
    return _wrap(component, "div", f'<div class="project-card">{_render_object_summary(value)}</div>')


def _render_profile_header(component: dict[str, Any], data: dict[str, Any]) -> str:
    profile = _bound_or_content(component, "profile", data) or component.get("content", {})
    return _wrap(component, "header", _render_object_summary(profile))


def _render_work_experience(component: dict[str, Any], data: dict[str, Any]) -> str:
    return _render_domain_list(component, data, "work-experience")


def _render_education_history(component: dict[str, Any], data: dict[str, Any]) -> str:
    return _render_domain_list(component, data, "education-history")


def _render_project_experience(component: dict[str, Any], data: dict[str, Any]) -> str:
    return _render_domain_list(component, data, "project-experience")


def _render_implementation_flow(component: dict[str, Any], data: dict[str, Any]) -> str:
    return _render_domain_list(component, data, "implementation-flow")


def _render_implementation_plan(component: dict[str, Any], data: dict[str, Any]) -> str:
    return _wrap(component, "div", f'<div class="implementation-plan">{_render_table(component, data)}</div>')


def _render_domain_list(component: dict[str, Any], data: dict[str, Any], class_name: str) -> str:
    items = _as_list(_bound_or_content(component, "items", data))
    body = "".join(f'<div class="domain-list-item">{_render_object_summary(item)}</div>' for item in items)
    return _wrap(component, "div", f'<div class="{class_name}">{body}</div>')


def _render_cover_block(component: dict[str, Any], data: dict[str, Any]) -> str:
    title = _component_value(component, "title", data) or _component_value(component, "text", data)
    subtitle = _component_value(component, "subtitle", data)
    return _wrap(component, "div", f"<h1>{escape(title)}</h1><p>{escape(subtitle)}</p>")


def _render_signature_block(component: dict[str, Any], data: dict[str, Any]) -> str:
    signer = _component_value(component, "signer", data) or _component_value(component, "text", data)
    date = _component_value(component, "date", data)
    return _wrap(component, "div", f"<p>{escape(signer)}</p><p>{escape(date)}</p>")


def _render_table_row(row: Any) -> str:
    cells = row.values() if isinstance(row, dict) else _as_list(row)
    return "<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in cells) + "</tr>"


def _render_object_summary(value: Any) -> str:
    if isinstance(value, dict):
        return "".join(f"<p><strong>{escape(str(key))}</strong>: {escape(str(item))}</p>" for key, item in value.items())
    return escape(str(value))


def _wrap(component: dict[str, Any], tag: str, body: str) -> str:
    component_id = escape(component["id"])
    css = _style_to_css(component.get("style", {}))
    return f'<{tag} class="df-component" data-component-id="{component_id}" style="{css}">{body}</{tag}>'


def _component_value(component: dict[str, Any], key: str, data: dict[str, Any]) -> str:
    value = _bound_or_content(component, key, data)
    return "" if value is None else str(value)


def _bound_or_content(component: dict[str, Any], key: str, data: dict[str, Any]) -> Any:
    binding = component.get("binding", {})
    if isinstance(binding, dict) and key in binding:
        return _resolve_path(data, binding[key])
    return component.get("content", {}).get(key, "")


def _resolve_path(data: dict[str, Any], path: str) -> Any:
    current: Any = data
    for part in path.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        elif isinstance(current, list) and part.isdigit():
            current = current[int(part)] if int(part) < len(current) else None
        else:
            return None
        if current is None:
            return None
    return current


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _style_to_css(style: dict[str, Any]) -> str:
    mapping = {
        "align": "text-align",
        "background": "background",
        "border_color": "border-color",
        "border_width": "border-width",
        "color": "color",
        "font_size": "font-size",
        "font_weight": "font-weight",
        "gap": "gap",
        "height": "height",
        "margin": "margin",
        "margin_bottom": "margin-bottom",
        "margin_top": "margin-top",
        "padding": "padding",
        "radius": "border-radius",
        "width": "width",
        "x": "left",
        "y": "top",
    }
    return ";".join(_css_pair(mapping[key], value) for key, value in style.items() if key in mapping)


def _css_pair(css_key: str, value: Any) -> str:
    css_value = f"{value}px" if isinstance(value, int | float) else str(value)
    return f"{css_key}:{escape(css_value)}"
