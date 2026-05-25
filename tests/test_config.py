from app.core.config import get_settings


def test_settings_load_default_values_without_pydantic_settings():
    """验证缺少 pydantic-settings 时配置仍能读取默认值。"""
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.app_name == "DocForge"
    assert settings.database_url.startswith("postgresql+psycopg://")
    assert settings.redis_url == "redis://localhost:6379/0"
