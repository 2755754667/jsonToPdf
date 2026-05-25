from pathlib import Path


def generate_pdf(html: str, output_path: Path) -> None:
    """使用 Playwright Chromium 将 HTML 内容渲染为 PDF 文件。"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from playwright.sync_api import sync_playwright
    except ModuleNotFoundError as exc:
        raise RuntimeError("Playwright 未安装，请先运行 python -m playwright install chromium") from exc

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page()
            page.set_content(html, wait_until="networkidle")
            page.pdf(path=str(output_path), format="A4", print_background=True)
        finally:
            browser.close()
