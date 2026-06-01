from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.db.models import User


USER_KEY_HEADER = "x-user-key"


def normalize_identity(value: str) -> str:
    """Normalize a caller-provided identity into a compact stable key."""
    normalized = " ".join(value.strip().split())
    return normalized[:180]


def request_user_key(request: Request) -> str | None:
    """Return the optional X-User-Key value for lightweight v0.93 user simulation."""
    header_value = request.headers.get(USER_KEY_HEADER)
    if header_value is None or not header_value.strip():
        return None
    return normalize_identity(header_value)


def get_or_create_user(db: Session, user_key: str) -> User:
    """Return an existing lightweight user or create it on first request."""
    user = db.scalar(select(User).where(User.user_key == user_key))
    if user is not None:
        return user
    user = User(user_key=user_key, display_name=user_key)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        user = db.scalar(select(User).where(User.user_key == user_key))
        if user is None:
            raise
        return user
    db.refresh(user)
    return user
