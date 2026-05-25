import json
from pathlib import Path

import pytest

from app.services.renderer import render_template_to_html
from app.services.templates import TemplateNotFoundError, validate_template_name


def test_invoice_template_renders_core_fields():
    """验证发票模板会渲染客户、条目和金额等核心字段。"""
    html = render_template_to_html(
        "invoice",
        {
            "customer": "Alice",
            "items": [{"name": "Service A", "price": 100}],
            "total": 100,
        },
    )

    assert "Alice" in html
    assert "Service A" in html
    assert "100" in html


def test_report_template_renders_title_and_summary():
    """验证报告模板会渲染标题和摘要内容。"""
    html = render_template_to_html(
        "report",
        {"title": "Monthly Report", "summary": "Conversion jobs are healthy."},
    )

    assert "Monthly Report" in html
    assert "Conversion jobs are healthy." in html


@pytest.mark.parametrize(
    ("sample_file", "expected_texts"),
    [
        (
            "resume-senior-backend.json",
            ["林启航", "高级后端工程师", "DocForge JSON 转 PDF 平台"],
        ),
        (
            "proposal-docforge-deployment.json",
            ["企业级 JSON 转 PDF 平台实施方案", "星河云制造有限公司", "¥105,000"],
        ),
        (
            "product-catalog-industrial.json",
            ["工业传感器产品目录", "振动监测节点 VM-500", "工业边缘网关 EG-900"],
        ),
    ],
)
def test_complex_sample_json_files_render_expected_content(sample_file, expected_texts):
    """验证复杂模板的样例 JSON 能渲染出关键业务内容。"""
    sample_path = Path("sample_json") / sample_file
    payload = json.loads(sample_path.read_text(encoding="utf-8"))

    html = render_template_to_html(payload["template_name"], payload["data"])

    for expected_text in expected_texts:
        assert expected_text in html


def test_pdf_templates_declare_cjk_font_fallbacks():
    """验证 PDF 模板声明中文字体栈，避免容器渲染中文时出现问号。"""
    for template_path in Path("templates").glob("*.html"):
        content = template_path.read_text(encoding="utf-8")
        assert '<meta charset="utf-8">' in content
        assert "Noto Sans CJK SC" in content
        assert "WenQuanYi Zen Hei" in content


def test_unknown_template_is_rejected():
    """验证模板白名单会拒绝未知模板名。"""
    with pytest.raises(TemplateNotFoundError):
        validate_template_name("unknown")
