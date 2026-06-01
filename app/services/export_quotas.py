from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db.models import ExportQuota, utc_now


GLOBAL_EXPORT_SCOPE_TYPE = "global"
GLOBAL_EXPORT_SCOPE_KEY = "pdf_export"
QUOTA_EXHAUSTED_MESSAGE = "PDF 导出额度已用尽"


def claim_global_export_quota(db: Session) -> bool:
    """Claim one global PDF export quota unit, or allow export when no quota exists."""
    return claim_export_quota(db, GLOBAL_EXPORT_SCOPE_TYPE, GLOBAL_EXPORT_SCOPE_KEY)


def release_global_export_quota(db: Session) -> bool:
    """Release one previously claimed global PDF export quota unit."""
    return release_export_quota(db, GLOBAL_EXPORT_SCOPE_TYPE, GLOBAL_EXPORT_SCOPE_KEY)


def get_global_export_quota(db: Session) -> ExportQuota | None:
    """Return the configured global export quota, or None when exports are unlimited."""
    return db.scalar(
        select(ExportQuota).where(
            ExportQuota.scope_type == GLOBAL_EXPORT_SCOPE_TYPE,
            ExportQuota.scope_key == GLOBAL_EXPORT_SCOPE_KEY,
        )
    )


def set_global_export_quota(db: Session, total_count: int) -> ExportQuota:
    """Create or reset the global export quota to a fresh total count."""
    quota = get_global_export_quota(db)
    if quota is None:
        quota = ExportQuota(
            scope_type=GLOBAL_EXPORT_SCOPE_TYPE,
            scope_key=GLOBAL_EXPORT_SCOPE_KEY,
            total_count=total_count,
            remaining_count=total_count,
            claimed_count=0,
        )
        db.add(quota)
    else:
        quota.total_count = total_count
        quota.remaining_count = total_count
        quota.claimed_count = 0
        quota.updated_at = utc_now()
    db.commit()
    db.refresh(quota)
    return quota


def export_quota_response(quota: ExportQuota | None) -> dict[str, int | str | bool | None]:
    """Build a stable API response for configured and unlimited quota states."""
    if quota is None:
        return {
            "scope_type": GLOBAL_EXPORT_SCOPE_TYPE,
            "scope_key": GLOBAL_EXPORT_SCOPE_KEY,
            "limited": False,
            "total_count": None,
            "remaining_count": None,
            "claimed_count": None,
        }
    return {
        "scope_type": quota.scope_type,
        "scope_key": quota.scope_key,
        "limited": True,
        "total_count": quota.total_count,
        "remaining_count": quota.remaining_count,
        "claimed_count": quota.claimed_count,
    }


def claim_export_quota(db: Session, scope_type: str, scope_key: str) -> bool:
    """Atomically decrement a positive quota row and report whether the claim succeeded."""
    quota_exists = db.scalar(
        select(ExportQuota.id).where(
            ExportQuota.scope_type == scope_type,
            ExportQuota.scope_key == scope_key,
        )
    )
    if quota_exists is None:
        return True

    result = db.execute(
        update(ExportQuota)
        .where(
            ExportQuota.scope_type == scope_type,
            ExportQuota.scope_key == scope_key,
            ExportQuota.remaining_count > 0,
        )
        .values(
            remaining_count=ExportQuota.remaining_count - 1,
            claimed_count=ExportQuota.claimed_count + 1,
            updated_at=utc_now(),
        )
    )
    if result.rowcount == 1:
        db.commit()
        return True
    return False


def release_export_quota(db: Session, scope_type: str, scope_key: str) -> bool:
    """Return one claimed quota unit without exceeding the configured total."""
    result = db.execute(
        update(ExportQuota)
        .where(
            ExportQuota.scope_type == scope_type,
            ExportQuota.scope_key == scope_key,
            ExportQuota.claimed_count > 0,
            ExportQuota.remaining_count < ExportQuota.total_count,
        )
        .values(
            remaining_count=ExportQuota.remaining_count + 1,
            claimed_count=ExportQuota.claimed_count - 1,
            updated_at=utc_now(),
        )
    )
    if result.rowcount == 1:
        db.commit()
        return True
    return False
