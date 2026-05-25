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


def test_validate_design_accepts_template_type_and_domain_components():
    design = minimal_design()
    design["template_type"] = "resume"
    design["sections"][0]["components"] = [
        {
            "id": "work-1",
            "type": "work_experience",
            "content": {"items": [{"company": "Acme", "role": "Engineer"}]},
            "style": {},
        },
        {
            "id": "education-1",
            "type": "education_history",
            "content": {"items": [{"school": "Example University", "degree": "BS"}]},
            "style": {},
        },
        {
            "id": "project-1",
            "type": "project_experience",
            "content": {"items": [{"name": "DocForge", "summary": "PDF designer"}]},
            "style": {},
        },
        {
            "id": "flow-1",
            "type": "implementation_flow",
            "content": {"items": [{"title": "Kickoff", "summary": "Align scope"}]},
            "style": {},
        },
        {
            "id": "plan-1",
            "type": "implementation_plan",
            "content": {"headers": ["Phase", "Owner"], "rows": [["Build", "Team"]]},
            "style": {},
        },
    ]

    assert validate_design(design) == []


def test_validate_design_rejects_unknown_template_type():
    design = minimal_design()
    design["template_type"] = "contract"

    assert_invalid(design, "template_type")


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
