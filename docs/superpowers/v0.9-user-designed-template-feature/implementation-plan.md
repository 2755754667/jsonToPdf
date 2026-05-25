# v0.9 用户设计模板功能 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build v0.9 用户设计模板功能: a JSON-import/export visual document designer that can generate PDFs from dynamic designs without saving templates in the database.

**Execution Status:** Implemented on 2026-05-25. Verified with targeted design/worker/API tests, full `pytest`, JavaScript syntax checks, HTTP smoke, and Playwright UI smoke.

**Architecture:** Add a dynamic design path beside the existing fixed-template path. The designer page produces `design_json`; FastAPI validates it, creates a `jobs` record with `template_name="__design__"`, and the Celery worker renders it through a safe component renderer before calling the existing Playwright PDF service.

**Tech Stack:** FastAPI, SQLAlchemy, Celery, Jinja2-adjacent safe HTML rendering, Playwright PDF, pytest, native HTML/CSS/JavaScript.

---

## File Structure

- Create `app/services/design_schema.py`: validates `design_json`, enforces component/style/binding/image limits, exposes `DESIGN_TEMPLATE_NAME`.
- Create `app/services/design_renderer.py`: converts validated design JSON and data into standalone HTML for Playwright.
- Create `app/api/designer_schemas.py`: Pydantic request/response models for validation and PDF export.
- Create `app/api/designer.py`: `/designer` page, static designer assets, `/designer/validate`, `/designer/jobs`.
- Modify `app/main.py`: include the designer router.
- Modify `app/workers/tasks.py`: route `template_name="__design__"` through the dynamic renderer.
- Create `app/web/designer/index.html`: designer shell.
- Create `app/web/designer/styles.css`: workbench, canvas, toolbar, panels.
- Create `app/web/designer/app.js`: state, component catalog, import/export, preview, PDF submission.
- Create `tests/test_design_schema.py`: schema validation behavior.
- Create `tests/test_design_renderer.py`: dynamic HTML rendering behavior.
- Create `tests/test_designer_api.py`: designer routes and job creation behavior.
- Modify `tests/test_worker_task.py`: worker dynamic-render branch.
- Modify `README.md`: add designer quickstart.

No Alembic migration is needed because template designs are not persisted separately.

---

### Task 1: Design Schema Validation

**Files:**
- Create: `app/services/design_schema.py`
- Test: `tests/test_design_schema.py`

- [ ] **Step 1: Write schema validation tests**

Create `tests/test_design_schema.py`:

```python
import pytest

from app.services.design_schema import DESIGN_TEMPLATE_NAME
from app.services.design_schema import DesignValidationError
from app.services.design_schema import validate_design


def minimal_design():
    return {
        "schema_version": "1.0",
        "document": {
            "title": "Demo",
            "page": {
                "size": "A4",
                "margin": {"top": 24, "right": 24, "bottom": 24, "left": 24},
            },
            "theme": {
                "font_family": "Noto Sans CJK SC",
                "primary_color": "#0f766e",
                "text_color": "#172033",
            },
        },
        "sample_data": {"profile": {"name": "Alice"}},
        "sections": [
            {
                "id": "section-1",
                "type": "flow",
                "name": "Intro",
                "style": {"padding": 24, "background": "#ffffff"},
                "components": [
                    {
                        "id": "heading-1",
                        "type": "heading",
                        "content": {"text": "Hello"},
                        "binding": {"text": "profile.name"},
                        "style": {"level": 1, "align": "left"},
                    }
                ],
            }
        ],
    }


def assert_invalid(design, message):
    with pytest.raises(DesignValidationError) as exc:
        validate_design(design)
    assert any(message in item["message"] for item in exc.value.errors)


def test_design_template_name_is_reserved():
    assert DESIGN_TEMPLATE_NAME == "__design__"


def test_validate_design_accepts_minimal_design():
    warnings = validate_design(minimal_design())

    assert warnings == []


def test_validate_design_rejects_unknown_schema_version():
    design = minimal_design()
    design["schema_version"] = "2.0"

    assert_invalid(design, "schema_version")


def test_validate_design_rejects_unknown_component_type():
    design = minimal_design()
    design["sections"][0]["components"][0]["type"] = "script"

    assert_invalid(design, "component type")


def test_validate_design_rejects_unknown_style_key():
    design = minimal_design()
    design["sections"][0]["components"][0]["style"]["position"] = "fixed"

    assert_invalid(design, "style")


def test_validate_design_rejects_invalid_binding_path():
    design = minimal_design()
    design["sections"][0]["components"][0]["binding"]["text"] = "profile[name]"

    assert_invalid(design, "binding")


def test_validate_design_rejects_unsafe_image_source():
    design = minimal_design()
    design["sections"][0]["components"][0] = {
        "id": "image-1",
        "type": "image",
        "content": {"src": "javascript:alert(1)", "alt": "bad"},
        "style": {},
    }

    assert_invalid(design, "image")
```

- [ ] **Step 2: Run the failing tests**

Run:

```powershell
python -m pytest tests/test_design_schema.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'app.services.design_schema'`.

- [ ] **Step 3: Implement validation service**

Create `app/services/design_schema.py`:

```python
from __future__ import annotations

import re
from sys import getsizeof
from typing import Any


DESIGN_TEMPLATE_NAME = "__design__"
MAX_DESIGN_BYTES = 1_000_000
MAX_SECTIONS = 80
MAX_TABLE_ROWS = 300

ALLOWED_SECTION_TYPES = {"flow", "columns", "positioned", "page_break"}
ALLOWED_COMPONENT_TYPES = {
    "heading",
    "paragraph",
    "rich_text",
    "image",
    "table",
    "list",
    "profile_header",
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
BINDING_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)*$")
HEX_COLOR_PATTERN = re.compile(r"^#[0-9A-Fa-f]{6}$")


class DesignValidationError(ValueError):
    def __init__(self, errors: list[dict[str, str]]):
        self.errors = errors
        super().__init__("invalid design_json")


def validate_design(design: dict[str, Any]) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    if getsizeof(str(design)) > MAX_DESIGN_BYTES:
        errors.append(_issue("$", "design_json exceeds 1 MB"))

    if design.get("schema_version") != "1.0":
        errors.append(_issue("schema_version", "schema_version must be 1.0"))

    document = design.get("document")
    if not isinstance(document, dict):
        errors.append(_issue("document", "document must be an object"))
    else:
        _validate_document(document, errors)

    sections = design.get("sections")
    if not isinstance(sections, list) or not sections:
        errors.append(_issue("sections", "sections must be a non-empty array"))
    elif len(sections) > MAX_SECTIONS:
        errors.append(_issue("sections", f"sections must contain at most {MAX_SECTIONS} items"))
    else:
        seen_ids: set[str] = set()
        for index, section in enumerate(sections):
            _validate_section(section, f"sections.{index}", seen_ids, errors, warnings)

    if errors:
        raise DesignValidationError(errors)
    return warnings


def _validate_document(document: dict[str, Any], errors: list[dict[str, str]]) -> None:
    page = document.get("page")
    if not isinstance(page, dict):
        errors.append(_issue("document.page", "page must be an object"))
        return
    if page.get("size") != "A4":
        errors.append(_issue("document.page.size", "only A4 page size is supported"))
    margin = page.get("margin")
    if not isinstance(margin, dict):
        errors.append(_issue("document.page.margin", "margin must be an object"))
        return
    for key in ("top", "right", "bottom", "left"):
        if not isinstance(margin.get(key), int | float):
            errors.append(_issue(f"document.page.margin.{key}", "margin must be numeric"))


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
    components = section.get("components", [])
    if section_type == "page_break":
        return
    if not isinstance(components, list):
        errors.append(_issue(f"{path}.components", "components must be an array"))
        return
    for index, component in enumerate(components):
        _validate_component(component, f"{path}.components.{index}", seen_ids, errors, warnings)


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
    if component_type == "image":
        _validate_image(content, path, errors)
    if component_type in {"table", "quote_table"}:
        rows = content.get("rows", [])
        if isinstance(rows, list) and len(rows) > MAX_TABLE_ROWS:
            errors.append(_issue(f"{path}.content.rows", f"table supports at most {MAX_TABLE_ROWS} rows"))
    _validate_style(component.get("style", {}), f"{path}.style", errors)
    _validate_binding(component.get("binding", {}), f"{path}.binding", errors, warnings)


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
        if key in {"background", "border_color", "color"} and isinstance(value, str):
            if not HEX_COLOR_PATTERN.match(value):
                errors.append(_issue(f"{path}.{key}", "color must be a six-digit hex value"))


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


def _validate_image(content: dict[str, Any], path: str, errors: list[dict[str, str]]) -> None:
    src = content.get("src", "")
    if not isinstance(src, str):
        errors.append(_issue(f"{path}.content.src", "image src must be a string"))
        return
    if src.startswith(("https://", "http://localhost", "http://127.0.0.1", "data:image/")):
        return
    errors.append(_issue(f"{path}.content.src", "image src must be a safe image URL"))


def _issue(path: str, message: str) -> dict[str, str]:
    return {"path": path, "message": message}
```

- [ ] **Step 4: Run schema tests**

Run:

```powershell
python -m pytest tests/test_design_schema.py -v
```

Expected: PASS for all tests in `tests/test_design_schema.py`.

- [ ] **Step 5: Commit after git-history approval**

Suggested commit:

```powershell
git add app/services/design_schema.py tests/test_design_schema.py
git commit -m "feat: 添加设计 JSON 校验"
```

---

### Task 2: Dynamic Design Renderer

**Files:**
- Create: `app/services/design_renderer.py`
- Test: `tests/test_design_renderer.py`

- [ ] **Step 1: Write renderer tests**

Create `tests/test_design_renderer.py`:

```python
from app.services.design_renderer import render_design_to_html


def design_with_components():
    return {
        "schema_version": "1.0",
        "document": {
            "title": "Portfolio",
            "page": {"size": "A4", "margin": {"top": 24, "right": 24, "bottom": 24, "left": 24}},
            "theme": {"font_family": "Noto Sans CJK SC", "primary_color": "#0f766e", "text_color": "#172033"},
        },
        "sample_data": {},
        "sections": [
            {
                "id": "intro",
                "type": "flow",
                "name": "Intro",
                "style": {"padding": 24},
                "components": [
                    {"id": "h1", "type": "heading", "content": {"text": "Fallback"}, "binding": {"text": "profile.name"}, "style": {"level": 1}},
                    {"id": "p1", "type": "paragraph", "content": {"text": "Backend <script>bad</script>"}, "style": {}},
                    {"id": "skills", "type": "skill_tags", "content": {"items": ["FastAPI", "PDF"]}, "style": {}},
                ],
            }
        ],
    }


def test_render_design_to_html_outputs_bound_text_and_escapes_html():
    html = render_design_to_html(design_with_components(), {"profile": {"name": "Alice"}})

    assert "<!doctype html>" in html
    assert "Alice" in html
    assert "Backend &lt;script&gt;bad&lt;/script&gt;" in html
    assert "<script>bad</script>" not in html


def test_render_design_to_html_renders_skill_tags():
    html = render_design_to_html(design_with_components(), {"profile": {"name": "Alice"}})

    assert "FastAPI" in html
    assert "PDF" in html
    assert "skill-tag" in html
```

- [ ] **Step 2: Run the failing tests**

Run:

```powershell
python -m pytest tests/test_design_renderer.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'app.services.design_renderer'`.

- [ ] **Step 3: Implement renderer service**

Create `app/services/design_renderer.py` with these public functions:

```python
from __future__ import annotations

from html import escape
from typing import Any

from app.services.design_schema import validate_design


def render_design_to_html(design: dict[str, Any], data: dict[str, Any]) -> str:
    validate_design(design)
    document = design["document"]
    page = document["page"]
    theme = document.get("theme", {})
    body = "\n".join(_render_section(section, data) for section in design["sections"])
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>{escape(str(document.get("title", "DocForge Design")))}</title>
  <style>
    @page {{
      size: {escape(str(page.get("size", "A4")))};
      margin: {page["margin"]["top"]}px {page["margin"]["right"]}px {page["margin"]["bottom"]}px {page["margin"]["left"]}px;
    }}
    body {{
      font-family: "{escape(str(theme.get("font_family", "Noto Sans CJK SC")))}", Arial, sans-serif;
      color: {escape(str(theme.get("text_color", "#172033")))};
      margin: 0;
      line-height: 1.55;
    }}
    .df-section {{ box-sizing: border-box; break-inside: auto; }}
    .df-section-positioned {{ position: relative; break-inside: avoid; }}
    .df-columns {{ display: grid; grid-template-columns: repeat(var(--cols), 1fr); gap: var(--gap); }}
    .df-component {{ box-sizing: border-box; margin-bottom: 12px; }}
    .skill-tag {{ display: inline-block; padding: 4px 8px; margin: 0 6px 6px 0; border: 1px solid #cbd5e1; border-radius: 4px; }}
    table {{ width: 100%; border-collapse: collapse; }}
    th, td {{ border: 1px solid #d1d5db; padding: 6px; text-align: left; }}
    thead {{ display: table-header-group; }}
  </style>
</head>
<body>
{body}
</body>
</html>"""
```

Add helper functions in the same file:

```python
def _render_section(section: dict[str, Any], data: dict[str, Any]) -> str:
    section_type = section["type"]
    if section_type == "page_break":
        return '<div style="break-after: page;"></div>'
    css = _style_to_css(section.get("style", {}))
    classes = ["df-section"]
    if section_type == "positioned":
        classes.append("df-section-positioned")
    content = "\n".join(_render_component(component, data) for component in section.get("components", []))
    if section_type == "columns":
        cols = int(section.get("style", {}).get("columns", 2))
        gap = int(section.get("style", {}).get("gap", 16))
        content = f'<div class="df-columns" style="--cols:{cols}; --gap:{gap}px;">{content}</div>'
    return f'<section class="{" ".join(classes)}" data-section-id="{escape(section["id"])}" style="{css}">{content}</section>'


def _render_component(component: dict[str, Any], data: dict[str, Any]) -> str:
    component_type = component["type"]
    content = component.get("content", {})
    style = _style_to_css(component.get("style", {}))
    if component_type == "heading":
        level = int(component.get("style", {}).get("level", 2))
        level = min(max(level, 1), 4)
        text = _component_value(component, "text", data)
        return f'<h{level} class="df-component" style="{style}">{escape(text)}</h{level}>'
    if component_type in {"paragraph", "rich_text"}:
        text = _component_value(component, "text", data)
        return f'<p class="df-component" style="{style}">{escape(text)}</p>'
    if component_type == "skill_tags":
        items = _bound_or_content(component, "items", data)
        return '<div class="df-component">' + "".join(f'<span class="skill-tag">{escape(str(item))}</span>' for item in _as_list(items)) + "</div>"
    if component_type in {"table", "quote_table"}:
        return _render_table(component, data, style)
    if component_type == "image":
        src = escape(str(content.get("src", "")))
        alt = escape(str(content.get("alt", "")))
        return f'<img class="df-component" src="{src}" alt="{alt}" style="max-width:100%;{style}">'
    text = _component_value(component, "text", data)
    return f'<div class="df-component" style="{style}">{escape(text)}</div>'
```

Add the remaining helper functions:

```python
def _render_table(component: dict[str, Any], data: dict[str, Any], style: str) -> str:
    headers = _as_list(_bound_or_content(component, "headers", data))
    rows = _as_list(_bound_or_content(component, "rows", data))
    head = "".join(f"<th>{escape(str(header))}</th>" for header in headers)
    body_rows = []
    for row in rows:
        cells = row.values() if isinstance(row, dict) else _as_list(row)
        body_rows.append("<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in cells) + "</tr>")
    return f'<table class="df-component" style="{style}"><thead><tr>{head}</tr></thead><tbody>{"".join(body_rows)}</tbody></table>'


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
            index = int(part)
            current = current[index] if index < len(current) else None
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
        "height": "height",
        "margin": "margin",
        "margin_bottom": "margin-bottom",
        "margin_top": "margin-top",
        "padding": "padding",
        "radius": "border-radius",
        "width": "width",
    }
    parts = []
    for key, css_key in mapping.items():
        if key not in style:
            continue
        value = style[key]
        css_value = f"{value}px" if isinstance(value, int | float) else str(value)
        parts.append(f"{css_key}:{escape(css_value)}")
    return ";".join(parts)
```

- [ ] **Step 4: Run renderer tests**

Run:

```powershell
python -m pytest tests/test_design_renderer.py tests/test_design_schema.py -v
```

Expected: PASS for renderer and schema tests.

- [ ] **Step 5: Commit after git-history approval**

Suggested commit:

```powershell
git add app/services/design_renderer.py tests/test_design_renderer.py
git commit -m "feat: 添加动态设计渲染"
```

---

### Task 3: Designer API and Routes

**Files:**
- Create: `app/api/designer_schemas.py`
- Create: `app/api/designer.py`
- Modify: `app/main.py`
- Test: `tests/test_designer_api.py`

- [ ] **Step 1: Write API tests**

Create `tests/test_designer_api.py`:

```python
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import pytest

from app.db.models import Base, Job, JobStatus
from app.db.session import get_db
from app.main import app
from app.services.design_schema import DESIGN_TEMPLATE_NAME


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    with TestingSessionLocal() as session:
        yield session


@pytest.fixture()
def client(db_session, monkeypatch):
    def override_get_db():
        yield db_session

    enqueued = []

    def fake_enqueue(job_id: str):
        enqueued.append(job_id)

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.api.designer.enqueue_generate_pdf", fake_enqueue)
    with TestClient(app) as test_client:
        test_client.enqueued_jobs = enqueued
        yield test_client
    app.dependency_overrides.clear()


def valid_design():
    return {
        "schema_version": "1.0",
        "document": {
            "title": "Demo",
            "page": {"size": "A4", "margin": {"top": 24, "right": 24, "bottom": 24, "left": 24}},
            "theme": {"font_family": "Noto Sans CJK SC", "primary_color": "#0f766e", "text_color": "#172033"},
        },
        "sample_data": {"profile": {"name": "Alice"}},
        "sections": [
            {
                "id": "section-1",
                "type": "flow",
                "name": "Intro",
                "style": {"padding": 24},
                "components": [{"id": "h1", "type": "heading", "content": {"text": "Hello"}, "style": {"level": 1}}],
            }
        ],
    }


def test_designer_page_returns_html(client):
    response = client.get("/designer")

    assert response.status_code == 200
    assert "DocForge Designer" in response.text


def test_validate_design_reports_success(client):
    response = client.post("/designer/validate", json={"design": valid_design(), "data": {"profile": {"name": "Alice"}}})

    assert response.status_code == 200
    assert response.json() == {"valid": True, "errors": [], "warnings": []}


def test_validate_design_reports_schema_errors(client):
    design = valid_design()
    design["schema_version"] = "9.0"

    response = client.post("/designer/validate", json={"design": design, "data": {}})

    assert response.status_code == 200
    assert response.json()["valid"] is False
    assert response.json()["errors"][0]["path"] == "schema_version"


def test_create_designer_job_persists_dynamic_design(client, db_session):
    response = client.post("/designer/jobs", json={"design": valid_design(), "data": {"profile": {"name": "Alice"}}})

    assert response.status_code == 202
    body = response.json()
    job = db_session.get(Job, body["id"])
    assert body["status"] == JobStatus.queued.value
    assert body["template_name"] == DESIGN_TEMPLATE_NAME
    assert job.template_name == DESIGN_TEMPLATE_NAME
    assert job.input_data["design"]["schema_version"] == "1.0"
    assert job.input_data["data"]["profile"]["name"] == "Alice"
    assert client.enqueued_jobs == [body["id"]]
```

- [ ] **Step 2: Run the failing tests**

Run:

```powershell
python -m pytest tests/test_designer_api.py -v
```

Expected: FAIL with missing route or missing module errors.

- [ ] **Step 3: Add API schemas**

Create `app/api/designer_schemas.py`:

```python
from typing import Any, Literal

from pydantic import BaseModel, Field


class DesignRenderRequest(BaseModel):
    design: dict[str, Any] = Field(description="可导入导出的设计 JSON。")
    data: dict[str, Any] = Field(default_factory=dict, description="导出 PDF 时用于数据绑定的业务数据。")


class DesignValidationIssue(BaseModel):
    path: str
    message: str


class DesignValidationResponse(BaseModel):
    valid: bool
    errors: list[DesignValidationIssue]
    warnings: list[DesignValidationIssue]


class DesignerAssetName(BaseModel):
    name: Literal["styles.css", "app.js"]
```

- [ ] **Step 4: Add designer routes**

Create `app/api/designer.py`:

```python
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.designer_schemas import DesignRenderRequest
from app.api.designer_schemas import DesignValidationResponse
from app.api.schemas import JobCreateResponse
from app.core.paths import resolve_project_path
from app.db.session import get_db
from app.services.design_schema import DESIGN_TEMPLATE_NAME
from app.services.design_schema import DesignValidationError
from app.services.design_schema import validate_design
from app.services.jobs import create_job as persist_job
from app.workers.tasks import enqueue_generate_pdf


router = APIRouter(tags=["designer"])
DESIGNER_DIR = resolve_project_path("app/web/designer")
ALLOWED_ASSETS = {"styles.css", "app.js"}


@router.get("/designer", response_class=FileResponse)
def designer_page():
    return FileResponse(DESIGNER_DIR / "index.html", media_type="text/html")


@router.get("/designer/assets/{asset_name}", response_class=FileResponse)
def designer_asset(asset_name: str):
    if asset_name not in ALLOWED_ASSETS:
        raise HTTPException(status_code=404, detail="asset not found")
    path = DESIGNER_DIR / asset_name
    media_type = "text/css" if path.suffix == ".css" else "application/javascript"
    return FileResponse(path, media_type=media_type)


@router.post("/designer/validate", response_model=DesignValidationResponse)
def validate_designer_payload(payload: DesignRenderRequest):
    try:
        warnings = validate_design(payload.design)
    except DesignValidationError as exc:
        return {"valid": False, "errors": exc.errors, "warnings": []}
    return {"valid": True, "errors": [], "warnings": warnings}


@router.post(
    "/designer/jobs",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobCreateResponse,
    summary="创建动态设计 PDF 任务",
)
def create_designer_job(payload: DesignRenderRequest, db: Session = Depends(get_db)):
    try:
        validate_design(payload.design)
    except DesignValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors) from exc

    job = persist_job(db, DESIGN_TEMPLATE_NAME, {"design": payload.design, "data": payload.data})
    enqueue_generate_pdf(job.id)
    return job
```

- [ ] **Step 5: Include router in FastAPI app**

Modify `app/main.py`:

```python
from fastapi import FastAPI

from app.api.admin import router as admin_router
from app.api.designer import router as designer_router
from app.api.routes import router


app = FastAPI(
    title="DocForge JSON to PDF",
    summary="异步 JSON 转 PDF 任务平台",
    description=(
        "DocForge 提供适合 Agent tool calling 的异步 PDF 转换 API。"
        "典型调用顺序是：创建任务、轮询任务状态、下载 PDF，并按需清理生成文件。"
        "内置模板包括 invoice、report、resume、proposal 和 product_catalog。"
    ),
    version="0.3.0",
)
app.include_router(router)
app.include_router(admin_router)
app.include_router(designer_router)
```

- [ ] **Step 6: Run API tests**

Run:

```powershell
python -m pytest tests/test_designer_api.py tests/test_jobs_api.py::test_health_returns_ok -v
```

Expected: PASS for designer API tests and health test.

- [ ] **Step 7: Commit after git-history approval**

Suggested commit:

```powershell
git add app/api/designer.py app/api/designer_schemas.py app/main.py tests/test_designer_api.py
git commit -m "feat: 添加设计器接口"
```

---

### Task 4: Worker Dynamic Render Branch

**Files:**
- Modify: `app/workers/tasks.py`
- Test: `tests/test_worker_task.py`

- [ ] **Step 1: Add worker test for dynamic design**

Append to `tests/test_worker_task.py`:

```python
def test_generate_pdf_task_renders_dynamic_design(session_factory, tmp_path, monkeypatch):
    design = {
        "schema_version": "1.0",
        "document": {
            "title": "Dynamic",
            "page": {"size": "A4", "margin": {"top": 24, "right": 24, "bottom": 24, "left": 24}},
            "theme": {"font_family": "Noto Sans CJK SC", "primary_color": "#0f766e", "text_color": "#172033"},
        },
        "sample_data": {},
        "sections": [
            {
                "id": "section-1",
                "type": "flow",
                "name": "Intro",
                "style": {"padding": 24},
                "components": [{"id": "h1", "type": "heading", "content": {"text": "Dynamic PDF"}, "style": {"level": 1}}],
            }
        ],
    }
    with session_factory() as session:
        job = Job(template_name="__design__", input_data={"design": design, "data": {}})
        session.add(job)
        session.commit()
    job_id = job.id
    rendered_html = []

    def fake_generate_pdf(html: str, output_path: Path):
        rendered_html.append(html)
        output_path.write_bytes(b"%PDF-1.4\nfake pdf\n")

    monkeypatch.setattr("app.workers.tasks.SessionLocal", session_factory)
    monkeypatch.setattr("app.workers.tasks.generate_pdf", fake_generate_pdf)
    monkeypatch.setattr("app.workers.tasks.generated_pdf_path", lambda value: tmp_path / f"{value}.pdf")

    result = generate_pdf_task(job_id)

    with session_factory() as session:
        refreshed = session.get(Job, job_id)
        assert result == {"job_id": job_id, "status": JobStatus.succeeded.value}
        assert refreshed.status == JobStatus.succeeded.value
        assert "Dynamic PDF" in rendered_html[0]
```

- [ ] **Step 2: Run the failing test**

Run:

```powershell
python -m pytest tests/test_worker_task.py::test_generate_pdf_task_renders_dynamic_design -v
```

Expected: FAIL because the worker still calls fixed template validation for `__design__`.

- [ ] **Step 3: Add render dispatcher**

Modify `app/workers/tasks.py` imports:

```python
from app.services.design_renderer import render_design_to_html
from app.services.design_schema import DESIGN_TEMPLATE_NAME
```

Add helper before the Celery task:

```python
def _render_job_html(template_name: str, data: dict) -> str:
    if template_name == DESIGN_TEMPLATE_NAME:
        return render_design_to_html(data["design"], data.get("data", {}))
    return render_template_to_html(template_name, data)
```

Replace this line inside `generate_pdf_task`:

```python
html = render_template_to_html(job.template_name, template_data)
```

With:

```python
html = _render_job_html(job.template_name, template_data)
```

- [ ] **Step 4: Run worker tests**

Run:

```powershell
python -m pytest tests/test_worker_task.py -v
```

Expected: PASS for all worker tests.

- [ ] **Step 5: Commit after git-history approval**

Suggested commit:

```powershell
git add app/workers/tasks.py tests/test_worker_task.py
git commit -m "feat: 支持动态设计任务渲染"
```

---

### Task 5: Designer UI Static Shell

**Files:**
- Create: `app/web/designer/index.html`
- Create: `app/web/designer/styles.css`
- Create: `app/web/designer/app.js`
- Test: `tests/test_designer_api.py`

- [ ] **Step 1: Extend route tests for static assets**

Append to `tests/test_designer_api.py`:

```python
def test_designer_assets_are_served(client):
    css_response = client.get("/designer/assets/styles.css")
    js_response = client.get("/designer/assets/app.js")

    assert css_response.status_code == 200
    assert "designer-shell" in css_response.text
    assert js_response.status_code == 200
    assert "createDefaultDesign" in js_response.text
```

- [ ] **Step 2: Create HTML shell**

Create `app/web/designer/index.html`:

```html
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>DocForge Designer</title>
  <link rel="stylesheet" href="/designer/assets/styles.css">
</head>
<body>
  <main class="designer-shell">
    <header class="topbar">
      <strong>DocForge Designer</strong>
      <button id="newDesignButton">新建</button>
      <button id="importButton">导入 JSON</button>
      <button id="exportButton">导出 JSON</button>
      <button id="pdfButton">导出 PDF</button>
      <input id="importInput" type="file" accept="application/json" hidden>
    </header>
    <aside class="component-panel">
      <h2>组件</h2>
      <button data-add-section="flow">普通段落区</button>
      <button data-add-section="columns">双栏区</button>
      <button data-add-section="positioned">定位区</button>
      <button data-add-component="heading">标题</button>
      <button data-add-component="paragraph">段落</button>
      <button data-add-component="skill_tags">技能标签</button>
      <button data-add-component="project_card">项目卡片</button>
      <button data-add-component="quote_table">报价表</button>
    </aside>
    <section class="canvas-panel">
      <div id="canvas" class="document-canvas"></div>
    </section>
    <aside class="property-panel">
      <h2>属性</h2>
      <div id="propertyEditor" class="property-editor"></div>
      <pre id="statusBox" class="status-box"></pre>
    </aside>
  </main>
  <script src="/designer/assets/app.js"></script>
</body>
</html>
```

- [ ] **Step 3: Create CSS**

Create `app/web/designer/styles.css`:

```css
* { box-sizing: border-box; }
body { margin: 0; font-family: "Noto Sans CJK SC", "Microsoft YaHei", Arial, sans-serif; color: #172033; background: #eef2f7; }
button, input, textarea, select { font: inherit; }
button { border: 1px solid #8aa0b8; background: #ffffff; color: #172033; border-radius: 4px; padding: 7px 10px; cursor: pointer; }
button:hover { border-color: #0f766e; }
.designer-shell { display: grid; grid-template-columns: 220px minmax(460px, 1fr) 300px; grid-template-rows: 52px calc(100vh - 52px); min-height: 100vh; }
.topbar { grid-column: 1 / 4; display: flex; align-items: center; gap: 8px; padding: 8px 12px; background: #ffffff; border-bottom: 1px solid #cbd5e1; }
.component-panel, .property-panel { overflow: auto; padding: 12px; background: #f8fafc; border-right: 1px solid #cbd5e1; }
.property-panel { border-left: 1px solid #cbd5e1; border-right: 0; }
.component-panel h2, .property-panel h2 { font-size: 14px; margin: 0 0 10px; }
.component-panel button { width: 100%; margin-bottom: 8px; text-align: left; }
.canvas-panel { overflow: auto; padding: 24px; }
.document-canvas { width: 794px; min-height: 1123px; margin: 0 auto; background: #ffffff; box-shadow: 0 10px 30px rgba(15, 23, 42, 0.18); padding: 32px; }
.designer-section { border: 1px dashed #cbd5e1; margin-bottom: 16px; padding: 16px; min-height: 64px; }
.designer-section.selected, .designer-component.selected { outline: 2px solid #0f766e; }
.designer-section.columns { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.designer-section.positioned { position: relative; min-height: 180px; }
.designer-component { padding: 6px; margin-bottom: 8px; cursor: pointer; }
.skill-tag { display: inline-block; padding: 4px 8px; margin: 0 6px 6px 0; border: 1px solid #cbd5e1; border-radius: 4px; }
.property-editor label { display: grid; gap: 4px; margin-bottom: 10px; font-size: 13px; }
.property-editor input, .property-editor textarea { width: 100%; border: 1px solid #94a3b8; border-radius: 4px; padding: 7px; }
.property-editor textarea { min-height: 120px; resize: vertical; }
.status-box { min-height: 120px; white-space: pre-wrap; font-size: 12px; background: #0f172a; color: #dbeafe; padding: 8px; border-radius: 4px; }
@media (max-width: 1000px) {
  .designer-shell { grid-template-columns: 1fr; grid-template-rows: auto auto auto auto; }
  .topbar { grid-column: 1; flex-wrap: wrap; }
  .document-canvas { width: 100%; min-height: 760px; }
}
```

- [ ] **Step 4: Create JavaScript state and import/export**

Create `app/web/designer/app.js`:

```javascript
const state = {
  design: createDefaultDesign(),
  selectedSectionId: "section-cover",
  selectedComponentId: null
};

function createDefaultDesign() {
  return {
    schema_version: "1.0",
    document: {
      title: "DocForge Design",
      page: { size: "A4", margin: { top: 24, right: 24, bottom: 24, left: 24 } },
      theme: { font_family: "Noto Sans CJK SC", primary_color: "#0f766e", text_color: "#172033" }
    },
    sample_data: { profile: { name: "张三", title: "后端工程师" }, skills: ["FastAPI", "PDF", "Docker"] },
    sections: [
      {
        id: "section-cover",
        type: "flow",
        name: "封面",
        style: { padding: 24 },
        components: [
          { id: "heading-1", type: "heading", content: { text: "项目方案 / 作品集" }, style: { level: 1 } },
          { id: "paragraph-1", type: "paragraph", content: { text: "从左侧添加组件，在右侧编辑内容，然后导出 JSON 或 PDF。" }, style: {} }
        ]
      }
    ]
  };
}

function uid(prefix) {
  return `${prefix}-${Math.random().toString(36).slice(2, 8)}`;
}

function renderCanvas() {
  const canvas = document.getElementById("canvas");
  canvas.innerHTML = "";
  for (const section of state.design.sections) {
    const sectionEl = document.createElement("section");
    sectionEl.className = `designer-section ${section.type}`;
    if (section.id === state.selectedSectionId && !state.selectedComponentId) sectionEl.classList.add("selected");
    sectionEl.dataset.sectionId = section.id;
    sectionEl.addEventListener("click", event => {
      event.stopPropagation();
      state.selectedSectionId = section.id;
      state.selectedComponentId = null;
      renderAll();
    });
    for (const component of section.components || []) {
      sectionEl.appendChild(renderComponent(component, section.id));
    }
    canvas.appendChild(sectionEl);
  }
}

function renderComponent(component, sectionId) {
  const el = document.createElement("div");
  el.className = "designer-component";
  if (component.id === state.selectedComponentId) el.classList.add("selected");
  el.dataset.componentId = component.id;
  el.addEventListener("click", event => {
    event.stopPropagation();
    state.selectedSectionId = sectionId;
    state.selectedComponentId = component.id;
    renderAll();
  });
  if (component.type === "heading") {
    const heading = document.createElement("h2");
    heading.textContent = component.content.text || "标题";
    el.appendChild(heading);
  } else if (component.type === "skill_tags") {
    for (const item of component.content.items || []) {
      const tag = document.createElement("span");
      tag.className = "skill-tag";
      tag.textContent = item;
      el.appendChild(tag);
    }
  } else {
    el.textContent = component.content.text || component.type;
  }
  return el;
}

function selectedSection() {
  return state.design.sections.find(section => section.id === state.selectedSectionId);
}

function selectedComponent() {
  const section = selectedSection();
  return section?.components?.find(component => component.id === state.selectedComponentId) || null;
}

function renderProperties() {
  const editor = document.getElementById("propertyEditor");
  const component = selectedComponent();
  const section = selectedSection();
  if (component) {
    editor.innerHTML = `
      <label>组件类型<input value="${component.type}" disabled></label>
      <label>文本 / JSON<textarea id="contentInput">${JSON.stringify(component.content, null, 2)}</textarea></label>
      <button id="saveContentButton">保存组件</button>
      <button id="deleteComponentButton">删除组件</button>
    `;
    document.getElementById("saveContentButton").onclick = () => {
      component.content = JSON.parse(document.getElementById("contentInput").value);
      renderAll();
    };
    document.getElementById("deleteComponentButton").onclick = () => {
      section.components = section.components.filter(item => item.id !== component.id);
      state.selectedComponentId = null;
      renderAll();
    };
    return;
  }
  editor.innerHTML = `
    <label>Section 名称<input id="sectionNameInput" value="${section?.name || ""}"></label>
    <button id="saveSectionButton">保存 Section</button>
  `;
  document.getElementById("saveSectionButton").onclick = () => {
    if (section) section.name = document.getElementById("sectionNameInput").value;
    renderAll();
  };
}

function addSection(type) {
  const section = { id: uid("section"), type, name: type, style: { padding: 24 }, components: [] };
  state.design.sections.push(section);
  state.selectedSectionId = section.id;
  state.selectedComponentId = null;
  renderAll();
}

function addComponent(type) {
  const section = selectedSection();
  if (!section) return;
  const component = { id: uid(type), type, content: defaultContent(type), style: {} };
  section.components.push(component);
  state.selectedComponentId = component.id;
  renderAll();
}

function defaultContent(type) {
  if (type === "skill_tags") return { items: ["FastAPI", "PDF", "Docker"] };
  if (type === "quote_table") return { headers: ["项目", "金额"], rows: [["实施", "68000"]] };
  if (type === "project_card") return { text: "项目名称\n项目描述" };
  return { text: type === "heading" ? "新标题" : "新段落" };
}

function exportJson() {
  const blob = new Blob([JSON.stringify(state.design, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "docforge-design.json";
  link.click();
  URL.revokeObjectURL(url);
}

async function importJson(file) {
  const text = await file.text();
  state.design = JSON.parse(text);
  state.selectedSectionId = state.design.sections[0]?.id || null;
  state.selectedComponentId = null;
  renderAll();
}

async function exportPdf() {
  setStatus("提交 PDF 任务中");
  const response = await fetch("/designer/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ design: state.design, data: state.design.sample_data || {} })
  });
  if (!response.ok) {
    setStatus(await response.text());
    return;
  }
  const job = await response.json();
  await pollJob(job.id);
}

async function pollJob(jobId) {
  for (let index = 0; index < 120; index += 1) {
    const response = await fetch(`/jobs/${jobId}`);
    const job = await response.json();
    setStatus(JSON.stringify(job, null, 2));
    if (job.status === "succeeded") {
      window.location.href = `/jobs/${jobId}/download`;
      return;
    }
    if (job.status === "failed") return;
    await new Promise(resolve => setTimeout(resolve, 1000));
  }
  setStatus("生成超时，请到任务管理页查看。");
}

function setStatus(text) {
  document.getElementById("statusBox").textContent = text;
}

function renderAll() {
  renderCanvas();
  renderProperties();
}

document.querySelectorAll("[data-add-section]").forEach(button => {
  button.addEventListener("click", () => addSection(button.dataset.addSection));
});
document.querySelectorAll("[data-add-component]").forEach(button => {
  button.addEventListener("click", () => addComponent(button.dataset.addComponent));
});
document.getElementById("newDesignButton").onclick = () => {
  state.design = createDefaultDesign();
  state.selectedSectionId = "section-cover";
  state.selectedComponentId = null;
  renderAll();
};
document.getElementById("exportButton").onclick = exportJson;
document.getElementById("importButton").onclick = () => document.getElementById("importInput").click();
document.getElementById("importInput").onchange = event => importJson(event.target.files[0]);
document.getElementById("pdfButton").onclick = exportPdf;
renderAll();
```

- [ ] **Step 5: Run designer route tests**

Run:

```powershell
python -m pytest tests/test_designer_api.py -v
```

Expected: PASS for all designer API and asset tests.

- [ ] **Step 6: Commit after git-history approval**

Suggested commit:

```powershell
git add app/web/designer/index.html app/web/designer/styles.css app/web/designer/app.js tests/test_designer_api.py
git commit -m "feat: 添加设计器页面"
```

---

### Task 6: Documentation and Final Verification

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Add README section**

Add a section after the PDF file management section in `README.md`:

````markdown
## 可视化模板设计器

设计器入口：

```text
http://127.0.0.1:8000/designer
```

第一版设计器不保存模板到数据库。用户可以在页面中添加 section 和组件，导出 `docforge-design.json`，下次再导入该 JSON 还原设计。

导出 PDF 时，页面会调用 `POST /designer/jobs` 创建动态设计任务，然后复用现有任务查询和下载接口：

```text
GET /jobs/<job_id>
GET /jobs/<job_id>/download
```

动态设计任务在数据库中使用保留模板名 `__design__`，固定模板任务仍继续使用 `invoice`、`report`、`resume`、`proposal`、`product_catalog`。
````

- [ ] **Step 2: Run focused tests**

Run:

```powershell
python -m pytest tests/test_design_schema.py tests/test_design_renderer.py tests/test_designer_api.py tests/test_worker_task.py -v
```

Expected: PASS for all listed tests.

- [ ] **Step 3: Run full test suite**

Run:

```powershell
python -m pytest
```

Expected: PASS for the full suite.

- [ ] **Step 4: Optional local smoke with running API**

Start the API:

```powershell
python -m uvicorn app.main:app --reload
```

Open:

```text
http://127.0.0.1:8000/designer
```

Smoke expectations:

- The designer page loads.
- Adding a section changes the canvas.
- Adding a heading shows it on the canvas.
- Export JSON downloads `docforge-design.json`.
- Importing that JSON restores the design.
- Export PDF creates a job and downloads the final PDF when worker is running.

- [ ] **Step 5: Commit after git-history approval**

Suggested commit:

```powershell
git add README.md
git commit -m "docs: 补充设计器使用说明"
```

---

## Implementation Order

1. Task 1: schema validation.
2. Task 2: renderer.
3. Task 3: API routes.
4. Task 4: worker integration.
5. Task 5: UI shell.
6. Task 6: docs and verification.

This order keeps the backend contract stable before wiring the UI. It also lets each task pass focused tests before the next layer depends on it.
