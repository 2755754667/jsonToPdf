import json
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LARGE_SAMPLE_DIR = PROJECT_ROOT / "sample_json_large"


def write_json(path: Path, payload: dict[str, Any]) -> None:
    """按 UTF-8 写入格式化 JSON 文件，保留中文内容便于人工检查。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def repeated_product(index: int) -> dict[str, Any]:
    """生成一个重复结构的商品条目，用于放大商品目录模板的渲染压力。"""
    return {
        "name": f"重复工业传感器 PX-{index:04d}",
        "sku": f"LOAD-PX-{index:04d}",
        "category": "压测重复商品",
        "description": "这是一条用于压测 PDF 渲染和队列并发的重复商品描述，内容刻意保持相似。",
        "unit": "台",
        "price": "¥1,280",
        "specs": [
            {"name": "测量范围", "value": "-20°C 至 80°C"},
            {"name": "通信协议", "value": "Modbus TCP / MQTT"},
            {"name": "防护等级", "value": "IP67"},
            {"name": "安装方式", "value": "导轨 / 壁挂"},
        ],
        "tags": ["重复数据", "压测", "PDF 渲染", "队列观察"],
    }


def repeated_project(index: int) -> dict[str, Any]:
    """生成一个重复结构的简历项目，用于制造多页简历 PDF。"""
    return {
        "name": f"异步任务平台压测项目 {index:03d}",
        "period": "2025.01 - 2026.05",
        "description": "围绕任务队列、PDF 渲染、文件清理和并发观察构建的重复项目经历。",
        "results": [
            "设计任务状态流转，覆盖 queued、running、succeeded 和 failed。",
            "使用 Redis 与 Celery 观察 worker 并发、队列堆积和任务耗时。",
            "通过可控延迟和强制失败模拟慢任务、失败任务和重试策略。",
        ],
    }


def repeated_phase(index: int) -> dict[str, Any]:
    """生成一个重复结构的实施阶段，用于放大方案模板表格。"""
    return {
        "name": f"压测实施阶段 {index:03d}",
        "duration": "1 个工作日",
        "deliverables": ["重复交付物 A", "重复交付物 B", "重复验收记录"],
        "acceptance": "完成任务提交、状态查询、PDF 下载和清理接口的重复验证。",
    }


def build_large_product_catalog() -> dict[str, Any]:
    """构造超大商品目录请求体，主要用于测试长列表渲染。"""
    return {
        "template_name": "product_catalog",
        "options": {"delay_seconds": 3, "fail_mode": "none"},
        "data": {
            "catalog": {
                "title": "超大重复商品目录压测样例",
                "subtitle": "600 条重复商品，用于观察 Playwright PDF 渲染耗时和 worker 队列堆积",
                "version": "load-test-600",
                "effective_date": "2026-05-23",
                "summary": "该文件故意包含大量重复商品条目，不追求业务真实性，主要用于压测。",
                "footer_note": "压测提示：建议先使用 1 个 worker，再扩展到 4 个 worker 对比吞吐。",
            },
            "products": [repeated_product(index) for index in range(1, 601)],
        },
    }


def build_large_resume() -> dict[str, Any]:
    """构造超大简历请求体，主要用于测试多页简历渲染。"""
    return {
        "template_name": "resume",
        "options": {"delay_seconds": 5, "fail_mode": "none"},
        "data": {
            "profile": {
                "name": "压测候选人",
                "role": "异步任务平台性能测试工程师",
                "headline": "该简历包含大量重复项目，用于观察 PDF 多页排版和任务耗时。",
            },
            "contacts": [
                {"label": "邮箱", "value": "loadtest@example.com"},
                {"label": "城市", "value": "上海"},
            ],
            "summary": "这是一份为压测准备的超长简历，内容重复，用于制造稳定的 PDF 渲染负载。",
            "metrics": [
                {"label": "重复项目数", "value": "120"},
                {"label": "实验延迟", "value": "5 秒"},
                {"label": "模板", "value": "resume"},
            ],
            "skill_groups": [
                {"name": "压测技能", "skills": ["Celery", "Redis", "Playwright", "PostgreSQL", "Docker"]},
                {"name": "观察指标", "skills": ["队列长度", "Runtime", "Started", "Succeeded", "Failed"]},
            ],
            "experience": [
                {
                    "company": "DocForge 压测实验室",
                    "role": "性能测试工程师",
                    "location": "本地 Docker 环境",
                    "period": "2026.05 - 至今",
                    "highlights": [
                        "通过大量重复 JSON 数据制造稳定 PDF 渲染负载。",
                        "对比不同 worker 数量和 concurrency 下的任务完成时间。",
                        "观察失败任务、清理任务和下载接口的状态变化。",
                    ],
                }
            ],
            "projects": [repeated_project(index) for index in range(1, 121)],
            "education": [
                {"school": "DocForge 实验大学", "degree": "本科", "major": "异步任务观察", "period": "2022 - 2026"}
            ],
            "languages": [{"name": "中文", "level": "母语"}],
            "certifications": [{"name": "队列压测观察员", "year": "2026"}],
        },
    }


def build_large_proposal() -> dict[str, Any]:
    """构造超大方案请求体，主要用于测试大表格渲染。"""
    return {
        "template_name": "proposal",
        "options": {"delay_seconds": 4, "fail_mode": "none"},
        "data": {
            "proposal_id": "LOAD-PROP-2026-0523",
            "title": "超大重复实施方案压测样例",
            "executive_summary": "该方案包含大量重复阶段和报价行，用于制造稳定且可重复的 PDF 渲染压力。",
            "vendor": {"name": "DocForge 压测实验室", "contact": "loadtest@example.com"},
            "client": {"name": "本地并发观察项目", "contact": "测试负责人"},
            "objectives": [
                {"title": "制造排队", "description": "通过大 JSON 和延迟参数让任务在 worker 前排队。"},
                {"title": "观察并发", "description": "对比不同 worker 数量下的 Started 与 Runtime。"},
                {"title": "验证清理", "description": "生成大量 PDF 后测试批量删除和清理接口。"},
            ],
            "scope": {
                "included": ["任务提交", "状态轮询", "PDF 下载", "文件清理"],
                "excluded": ["真实客户交付", "权限系统", "对象存储"],
            },
            "timeline": [repeated_phase(index) for index in range(1, 221)],
            "pricing": {
                "items": [
                    {
                        "name": f"重复报价项 {index:03d}",
                        "description": "该报价项用于放大表格渲染压力。",
                        "amount": "¥1,000",
                    }
                    for index in range(1, 121)
                ],
                "total": "¥120,000",
            },
            "risks": [{"name": "任务堆积", "mitigation": "调大 worker 数量或缩短实验延迟。"}],
            "payment_terms": ["压测前确认 dry-run", "压测后清理 PDF 文件"],
        },
    }


def main() -> None:
    """生成所有超大重复 JSON 样例文件。"""
    write_json(LARGE_SAMPLE_DIR / "product-catalog-large-600-items.json", build_large_product_catalog())
    write_json(LARGE_SAMPLE_DIR / "resume-large-120-projects.json", build_large_resume())
    write_json(LARGE_SAMPLE_DIR / "proposal-large-220-phases.json", build_large_proposal())


if __name__ == "__main__":
    main()
