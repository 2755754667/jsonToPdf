from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db.models import ExportQuota, Job, utc_now


GLOBAL_EXPORT_SCOPE_TYPE = "global"
GLOBAL_EXPORT_SCOPE_KEY = "pdf_export"
QUOTA_EXHAUSTED_MESSAGE = "PDF 导出额度已用尽"


@dataclass(frozen=True)
class ClaimedQuota:
    scope_type: str
    scope_key: str


@dataclass(frozen=True)
class QuotaClaimResult:
    allowed: bool
    claimed: ClaimedQuota | None = None


def claim_global_export_quota(db: Session) -> bool:
    """Claim one global PDF export quota unit, or allow export when no quota exists."""
    return claim_export_quota(db, GLOBAL_EXPORT_SCOPE_TYPE, GLOBAL_EXPORT_SCOPE_KEY)


def release_global_export_quota(db: Session) -> bool:
    """Release one previously claimed global PDF export quota unit."""
    return release_export_quota(db, GLOBAL_EXPORT_SCOPE_TYPE, GLOBAL_EXPORT_SCOPE_KEY)


def get_export_quota(db: Session, scope_type: str, scope_key: str) -> ExportQuota | None:
    """Return a configured quota row for a specific scope."""
    return db.scalar(
        select(ExportQuota).where(
            ExportQuota.scope_type == scope_type,
            ExportQuota.scope_key == scope_key,
        )
    )


def get_global_export_quota(db: Session) -> ExportQuota | None:
    """Return the configured global export quota, or None when exports are unlimited."""
    return get_export_quota(db, GLOBAL_EXPORT_SCOPE_TYPE, GLOBAL_EXPORT_SCOPE_KEY)


def set_global_export_quota(db: Session, total_count: int) -> ExportQuota:
    """Create or reset the global export quota to a fresh total count."""
    return set_export_quota(db, GLOBAL_EXPORT_SCOPE_TYPE, GLOBAL_EXPORT_SCOPE_KEY, total_count)


def set_export_quota(db: Session, scope_type: str, scope_key: str, total_count: int) -> ExportQuota:
    """Create or reset an export quota row to a fresh total count."""
    quota = get_export_quota(db, scope_type, scope_key)
    if quota is None:
        quota = ExportQuota(
            scope_type=scope_type,
            scope_key=scope_key,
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
    return export_quota_response_for_scope(GLOBAL_EXPORT_SCOPE_TYPE, GLOBAL_EXPORT_SCOPE_KEY, quota)


def export_quota_response_for_scope(
    scope_type: str,
    scope_key: str,
    quota: ExportQuota | None,
) -> dict[str, int | str | bool | None]:
    """Build a stable API response for any configured or unlimited quota scope."""
    if quota is None:
        return {
            "scope_type": scope_type,
            "scope_key": scope_key,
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


def claim_job_export_quota(db: Session, job: Job) -> QuotaClaimResult:
    """Claim the job-specific template quota, falling back to global quota when unset."""
    if job.quota_scope_type and job.quota_scope_key:
        scoped_quota = get_export_quota(db, job.quota_scope_type, job.quota_scope_key)
        if scoped_quota is not None:
            if claim_export_quota(db, job.quota_scope_type, job.quota_scope_key):
                return QuotaClaimResult(True, ClaimedQuota(job.quota_scope_type, job.quota_scope_key))
            return QuotaClaimResult(False)

    global_quota = get_global_export_quota(db)
    if global_quota is None:
        return QuotaClaimResult(True)
    if claim_global_export_quota(db):
        return QuotaClaimResult(True, ClaimedQuota(GLOBAL_EXPORT_SCOPE_TYPE, GLOBAL_EXPORT_SCOPE_KEY))
    return QuotaClaimResult(False)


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


def release_claimed_export_quota(db: Session, claimed: ClaimedQuota) -> bool:
    """Release a previously claimed quota scope."""
    return release_export_quota(db, claimed.scope_type, claimed.scope_key)
