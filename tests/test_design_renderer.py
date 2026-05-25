from app.services.design_renderer import render_design_to_html


def design_with_components():
    return {
        "schema_version": "1.0",
        "document": {
            "title": "Portfolio",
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
        "sample_data": {},
        "sections": [
            {
                "id": "intro",
                "type": "flow",
                "name": "Intro",
                "style": {"padding": 24},
                "components": [
                    {
                        "id": "h1",
                        "type": "heading",
                        "content": {"text": "Fallback"},
                        "binding": {"text": "profile.name"},
                        "style": {"level": 1},
                    },
                    {
                        "id": "p1",
                        "type": "paragraph",
                        "content": {"text": "Backend <script>bad</script>"},
                        "style": {},
                    },
                    {
                        "id": "skills",
                        "type": "skill_tags",
                        "content": {"items": ["FastAPI", "PDF"]},
                        "style": {},
                    },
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


def test_render_design_to_html_renders_resume_and_business_components():
    design = design_with_components()
    design["template_type"] = "business_document"
    design["sections"][0]["components"] = [
        {
            "id": "work",
            "type": "work_experience",
            "content": {"items": [{"company": "Acme", "role": "Engineer", "summary": "Built APIs"}]},
            "style": {},
        },
        {
            "id": "education",
            "type": "education_history",
            "content": {"items": [{"school": "Example University", "degree": "BS"}]},
            "style": {},
        },
        {
            "id": "project",
            "type": "project_experience",
            "content": {"items": [{"name": "DocForge", "summary": "Designed PDFs"}]},
            "style": {},
        },
        {
            "id": "flow",
            "type": "implementation_flow",
            "content": {"items": [{"title": "Kickoff", "summary": "Align scope"}]},
            "style": {},
        },
        {
            "id": "plan",
            "type": "implementation_plan",
            "content": {"headers": ["Phase", "Owner"], "rows": [["Build", "Team"]]},
            "style": {},
        },
    ]

    html = render_design_to_html(design, {})

    assert "work-experience" in html
    assert "Acme" in html
    assert "education-history" in html
    assert "Example University" in html
    assert "project-experience" in html
    assert "DocForge" in html
    assert "implementation-flow" in html
    assert "Kickoff" in html
    assert "implementation-plan" in html
    assert "Build" in html
