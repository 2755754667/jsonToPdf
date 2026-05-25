from pathlib import Path
import os


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TEMPLATES_DIR = PROJECT_ROOT / "templates"
DEFAULT_STORAGE_DIR = PROJECT_ROOT / "storage"
DEFAULT_GENERATED_DIR = DEFAULT_STORAGE_DIR / "generated"


def resolve_project_path(value: str | Path) -> Path:
    """把相对路径解析为项目根目录下的绝对路径。"""
    path = Path(value)
    if path.is_absolute():
        return path
    return PROJECT_ROOT / path


def get_templates_dir() -> Path:
    """返回模板目录，优先使用 TEMPLATES_DIR 环境变量覆盖。"""
    return resolve_project_path(os.getenv("TEMPLATES_DIR", DEFAULT_TEMPLATES_DIR))


def get_generated_dir() -> Path:
    """返回 PDF 生成目录，优先使用 GENERATED_DIR 环境变量覆盖。"""
    return resolve_project_path(os.getenv("GENERATED_DIR", DEFAULT_GENERATED_DIR))


def generated_pdf_path(job_id: str) -> Path:
    """根据任务 ID 生成最终 PDF 文件路径，并确保目录存在。"""
    directory = get_generated_dir()
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"{job_id}.pdf"


def stored_generated_pdf_path(path: Path) -> str:
    """把生成目录内的绝对路径转换为跨宿主和容器可共用的相对存储值。"""
    try:
        relative_path = path.resolve().relative_to(PROJECT_ROOT.resolve())
        return relative_path.as_posix()
    except ValueError:
        return str(path)


def resolve_generated_output_path(value: str | Path) -> Path:
    """把数据库中的输出路径解析为当前运行环境可访问的 PDF 路径。"""
    raw_path = str(value)
    path = Path(raw_path)
    if path.exists():
        return path

    normalized_path = raw_path.replace("\\", "/")
    marker = "/storage/generated/"
    if marker in normalized_path:
        suffix = normalized_path.split(marker, 1)[1]
        suffix_path = Path(suffix)
        if not suffix_path.is_absolute() and ".." not in suffix_path.parts:
            return get_generated_dir() / suffix_path

    if not path.is_absolute():
        return resolve_project_path(path)
    return path
