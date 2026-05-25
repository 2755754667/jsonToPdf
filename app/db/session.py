from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


class LazySessionFactory:
    def __init__(self):
        """初始化延迟创建的 SQLAlchemy sessionmaker 容器。"""
        self._factory: sessionmaker[Session] | None = None

    def _build_factory(self) -> sessionmaker[Session]:
        """根据当前配置创建数据库 engine 和 sessionmaker。"""
        settings = get_settings()
        engine = create_engine(settings.database_url, pool_pre_ping=True, future=True)
        return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def __call__(self) -> Session:
        """返回一个新的数据库会话，并在首次调用时创建 sessionmaker。"""
        if self._factory is None:
            self._factory = self._build_factory()
        return self._factory()


SessionLocal = LazySessionFactory()


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖函数：为每个请求提供并最终关闭数据库会话。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
