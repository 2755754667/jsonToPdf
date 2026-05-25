from functools import lru_cache
import os

from pydantic import BaseModel

from app.core.paths import DEFAULT_GENERATED_DIR, DEFAULT_TEMPLATES_DIR


DEFAULT_APP_NAME = "DocForge"
DEFAULT_DATABASE_URL = "postgresql+psycopg://docforge:docforge@localhost:5432/docforge"
DEFAULT_REDIS_URL = "redis://localhost:6379/0"
DEFAULT_CELERY_BACKEND = "redis://localhost:6379/1"


try:
    from pydantic_settings import BaseSettings, SettingsConfigDict
except ModuleNotFoundError:
    BaseSettings = BaseModel
    SettingsConfigDict = None


class Settings(BaseSettings):
    app_name: str = DEFAULT_APP_NAME
    database_url: str = DEFAULT_DATABASE_URL
    redis_url: str = DEFAULT_REDIS_URL
    celery_result_backend: str = DEFAULT_CELERY_BACKEND
    templates_dir: str = str(DEFAULT_TEMPLATES_DIR)
    generated_dir: str = str(DEFAULT_GENERATED_DIR)

    if SettingsConfigDict is not None:
        model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    def __init__(self, **data):
        """初始化配置对象，并在缺少 pydantic-settings 时从环境变量读取默认值。"""
        if SettingsConfigDict is None:
            data = {
                "app_name": os.getenv("APP_NAME", DEFAULT_APP_NAME),
                "database_url": os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL),
                "redis_url": os.getenv("REDIS_URL", DEFAULT_REDIS_URL),
                "celery_result_backend": os.getenv(
                    "CELERY_RESULT_BACKEND",
                    DEFAULT_CELERY_BACKEND,
                ),
                "templates_dir": os.getenv("TEMPLATES_DIR", str(DEFAULT_TEMPLATES_DIR)),
                "generated_dir": os.getenv("GENERATED_DIR", str(DEFAULT_GENERATED_DIR)),
                **data,
            }
        super().__init__(**data)


@lru_cache
def get_settings() -> Settings:
    """返回缓存后的全局配置，避免每次请求重复解析环境变量。"""
    return Settings()
