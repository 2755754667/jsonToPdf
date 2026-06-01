from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session
from starlette.requests import Request

from app.db.models import ClientFailurePenalty, utc_now
from app.services.users import request_user_key


CLIENT_KEY_HEADER = "x-client-key"
FAILURE_THRESHOLD = 5
FAILURE_WINDOW = timedelta(minutes=10)
BLOCK_DURATION = timedelta(minutes=5)
BLOCKED_DETAIL = "失败次数过多，请稍后再试"
PROTECTED_EXPORT_PATHS = {"/jobs", "/designer/jobs"}
CLIENT_FAILURE_STATUS_CODES = {400, 422}


def is_protected_export_request(method: str, path: str) -> bool:
    """Return whether a request should participate in export failure protection."""
    normalized_path = path.rstrip("/") or "/"
    return method.upper() == "POST" and normalized_path in PROTECTED_EXPORT_PATHS


def resolve_client_key(request: Request) -> str:
    """Resolve a temporary identity from user, client key, or IP, in that priority order."""
    user_key = request_user_key(request)
    if user_key is not None:
        return f"user:{_normalize_key_part(user_key)}"
    header_value = request.headers.get(CLIENT_KEY_HEADER)
    if header_value is not None and header_value.strip():
        return f"client:{_normalize_key_part(header_value)}"
    host = request.client.host if request.client is not None else "unknown"
    return f"ip:{_normalize_key_part(host)}"


def get_active_blocked_until(db: Session, client_key: str, now: datetime | None = None) -> datetime | None:
    """Return active block expiry for a client, clearing expired windows opportunistically."""
    current_time = _aware(now or utc_now())
    penalty = db.get(ClientFailurePenalty, client_key)
    if penalty is None:
        return None
    if penalty.blocked_until is not None:
        blocked_until = _aware(penalty.blocked_until)
        if blocked_until > current_time:
            return blocked_until
        clear_client_failures(db, client_key)
        return None
    if _aware(penalty.window_started_at) + FAILURE_WINDOW <= current_time:
        clear_client_failures(db, client_key)
    return None


def record_client_failure(db: Session, client_key: str | None, now: datetime | None = None) -> ClientFailurePenalty | None:
    """Record one failed export attempt and block the client when the window threshold is reached."""
    if client_key is None:
        return None
    current_time = _aware(now or utc_now())
    penalty = db.get(ClientFailurePenalty, client_key)
    if penalty is None:
        penalty = ClientFailurePenalty(
            client_key=client_key,
            failure_count=1,
            window_started_at=current_time,
            last_failure_at=current_time,
            blocked_until=None,
        )
        db.add(penalty)
    elif _aware(penalty.window_started_at) + FAILURE_WINDOW <= current_time:
        penalty.failure_count = 1
        penalty.window_started_at = current_time
        penalty.last_failure_at = current_time
        penalty.blocked_until = None
    else:
        penalty.failure_count += 1
        penalty.last_failure_at = current_time

    if penalty.failure_count >= FAILURE_THRESHOLD:
        penalty.blocked_until = current_time + BLOCK_DURATION
    penalty.updated_at = current_time
    db.commit()
    db.refresh(penalty)
    return penalty


def clear_client_failures(db: Session, client_key: str | None) -> None:
    """Clear failure window after a successful export or an expired block."""
    if client_key is None:
        return
    penalty = db.get(ClientFailurePenalty, client_key)
    if penalty is None:
        return
    db.delete(penalty)
    db.commit()


def _normalize_key_part(value: str) -> str:
    normalized = " ".join(value.strip().split())
    return normalized[:180] or "unknown"


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value
