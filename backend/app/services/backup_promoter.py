"""备用资质库 T+1 延迟划转与批次统计服务。"""

import logging
import uuid
from datetime import datetime, time, timedelta, timezone
from typing import Literal

from sqlalchemy import text
from sqlmodel import Session, select

from app.core.timezone import get_timezone, utcnow
from app.crud.qualification import qualification_signature_key
from app.models import BackupImportBatch, BackupPromotionLog, QualificationInfo
from app.services.qualification_compliance import (
    auto_compliance_reason,
    compliance_failure_reason,
)

logger = logging.getLogger(__name__)

# 固定咨询锁键，防止多 worker 同时执行 T+1 划转
_PROMOTER_ADVISORY_LOCK_KEY = 78261101


def format_promotion_note(
    promoted_at: datetime, mode: Literal["auto", "manual"] = "auto"
) -> str:
    local_dt = promoted_at.astimezone(get_timezone())
    action = "自动划入主库" if mode == "auto" else "人工划入主库"
    return f"已于 {local_dt.month}月{local_dt.day}日 {action}"


def next_day_midnight_utc(imported_at: datetime) -> datetime:
    local_tz = get_timezone()
    local_dt = imported_at.astimezone(local_tz)
    next_day = local_dt.date() + timedelta(days=1)
    return datetime.combine(next_day, time.min, tzinfo=local_tz).astimezone(timezone.utc)


def today_midnight_utc(now: datetime) -> datetime:
    local_tz = get_timezone()
    local_dt = now.astimezone(local_tz)
    return datetime.combine(local_dt.date(), time.min, tzinfo=local_tz).astimezone(
        timezone.utc
    )


def sync_batch_counts(session: Session, batch_ids: set[uuid.UUID]) -> None:
    for batch_id in batch_ids:
        batch = session.get(BackupImportBatch, batch_id)
        if not batch:
            continue
        items = session.exec(
            select(QualificationInfo).where(
                QualificationInfo.source_batch_id == batch_id,
                QualificationInfo.archived == False,  # noqa: E712
            )
        ).all()
        batch.promoted_count = sum(1 for item in items if item.library == "primary")
        batch.remained_count = sum(1 for item in items if item.library == "backup")
        session.add(batch)


def run_due_backup_promotions(
    session: Session, now: datetime | None = None
) -> dict[str, int]:
    """执行到期的 T+1 备用库自动划转，将前一日及更早入库的 100% 合规资质划入主库。"""
    current = now or utcnow()
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        acquired = session.exec(
            text("SELECT pg_try_advisory_xact_lock(:key)").bindparams(
                key=_PROMOTER_ADVISORY_LOCK_KEY
            )
        ).one()[0]
        if not acquired:
            return {"promoted": 0, "remained": 0, "batches_completed": 0}

    cutoff_utc = today_midnight_utc(current)
    due_items = list(
        session.exec(
            select(QualificationInfo)
            .where(
                QualificationInfo.library == "backup",
                QualificationInfo.archived == False,  # noqa: E712
                QualificationInfo.created_at < cutoff_utc,
            )
            .order_by(
                QualificationInfo.created_at.asc(),
                QualificationInfo.import_row_no.asc(),
            )
        ).all()
    )

    due_batches = list(
        session.exec(
            select(BackupImportBatch).where(
                BackupImportBatch.status == "pending",
                BackupImportBatch.scheduled_promote_at <= current,
            )
        ).all()
    )
    if not due_items and not due_batches:
        return {"promoted": 0, "remained": 0, "batches_completed": 0}

    primary_items = session.exec(
        select(QualificationInfo).where(
            QualificationInfo.library == "primary",
            QualificationInfo.archived == False,  # noqa: E712
        )
    ).all()
    primary_keys = {qualification_signature_key(item) for item in primary_items}

    existing_auto_logs = {
        row.qualification_id
        for row in session.exec(
            select(BackupPromotionLog).where(
                BackupPromotionLog.trigger_type == "auto_t1",
                BackupPromotionLog.outcome == "remained",
            )
        ).all()
    }

    promoted_count = 0
    remained_logged = 0
    touched_batches: set[uuid.UUID] = {batch.id for batch in due_batches}

    for item in due_items:
        if item.source_batch_id:
            touched_batches.add(item.source_batch_id)
        compliance_reason = auto_compliance_reason(
            item.sms_signature, item.enterprise_name, item.signature_type
        )
        key = qualification_signature_key(item)
        if compliance_reason and key not in primary_keys:
            item.library = "primary"
            item.promoted_from_library = "backup"
            item.promoted_at = current
            item.promotion_note = format_promotion_note(current, "auto")
            item.updated_at = current
            session.add(item)
            primary_keys.add(key)
            session.add(
                BackupPromotionLog(
                    batch_id=item.source_batch_id,
                    qualification_id=item.id,
                    enterprise_name=item.enterprise_name,
                    sms_signature=item.sms_signature,
                    import_row_no=item.import_row_no,
                    outcome="promoted",
                    reason=compliance_reason,
                    trigger_type="auto_t1",
                    promoted_at=current,
                )
            )
            promoted_count += 1
        elif item.id not in existing_auto_logs:
            reason = (
                "主库已存在相同资质"
                if compliance_reason
                else compliance_failure_reason(
                    item.sms_signature, item.enterprise_name, item.signature_type
                )
            )
            session.add(
                BackupPromotionLog(
                    batch_id=item.source_batch_id,
                    qualification_id=item.id,
                    enterprise_name=item.enterprise_name,
                    sms_signature=item.sms_signature,
                    import_row_no=item.import_row_no,
                    outcome="remained",
                    reason=reason,
                    trigger_type="auto_t1",
                    promoted_at=current,
                )
            )
            remained_logged += 1

    for batch in due_batches:
        batch.status = "completed"
        batch.promoted_at = current
        session.add(batch)

    session.flush()
    sync_batch_counts(session, touched_batches)
    session.commit()
    return {
        "promoted": promoted_count,
        "remained": remained_logged,
        "batches_completed": len(due_batches),
    }
