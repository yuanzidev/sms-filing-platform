"""Backup qualification import batch and promotion trace models."""

import uuid
from datetime import datetime

from sqlmodel import Field, SQLModel

from app.core.timezone import utcnow


class BackupImportBatch(SQLModel, table=True):
    __tablename__ = "backup_import_batch"
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    batch_no: str = Field(max_length=64, unique=True, index=True)
    filename: str = Field(default="", max_length=255)
    imported_by_id: uuid.UUID | None = Field(default=None)
    imported_by_name: str = Field(default="", max_length=100)
    imported_at: datetime = Field(default_factory=utcnow, index=True)
    scheduled_promote_at: datetime = Field(index=True)
    promoted_at: datetime | None = Field(default=None)
    status: str = Field(default="pending", max_length=20, index=True)
    total_count: int = Field(default=0)
    new_count: int = Field(default=0)
    updated_count: int = Field(default=0)
    skipped_count: int = Field(default=0)
    promoted_count: int = Field(default=0)
    remained_count: int = Field(default=0)


class BackupPromotionLog(SQLModel, table=True):
    __tablename__ = "backup_promotion_log"
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    batch_id: uuid.UUID | None = Field(default=None, index=True)
    qualification_id: uuid.UUID = Field(index=True)
    enterprise_name: str = Field(default="", max_length=200)
    sms_signature: str | None = Field(default=None, max_length=200)
    import_row_no: int | None = Field(default=None)
    outcome: str = Field(max_length=32)  # "promoted" | "remained"
    reason: str = Field(default="", max_length=200)
    trigger_type: str = Field(default="auto_t1", max_length=32)
    promoted_at: datetime = Field(default_factory=utcnow, index=True)


class BackupImportBatchPublic(SQLModel):
    id: uuid.UUID
    batch_no: str
    filename: str
    imported_by_name: str
    imported_at: datetime
    scheduled_promote_at: datetime
    promoted_at: datetime | None = None
    status: str
    total_count: int
    new_count: int
    updated_count: int
    skipped_count: int
    promoted_count: int
    remained_count: int


class BackupImportBatchesPublic(SQLModel):
    data: list[BackupImportBatchPublic]
    total: int
    page: int
    page_size: int


class BackupPromotionItemPublic(SQLModel):
    qualification_id: uuid.UUID
    import_row_no: int | None = None
    enterprise_name: str
    sms_signature: str | None = None
    responsible_name: str | None = None
    library: str
    outcome: str  # "pending" | "promoted" | "remained"
    reason: str
    promoted_at: datetime | None = None
    promotion_note: str | None = None


class BackupImportBatchDetail(SQLModel):
    batch: BackupImportBatchPublic
    items: list[BackupPromotionItemPublic]
