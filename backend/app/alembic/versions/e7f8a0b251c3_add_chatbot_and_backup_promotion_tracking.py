"""新增 Chatbot 3 字段及备用库批次与 T+1 划转留痕表。"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "e7f8a0b251c3"
down_revision = "d6e7c9a140b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    qual_cols = {c["name"] for c in inspector.get_columns("qualification_info")}

    if "has_chatbot_registration" not in qual_cols:
        op.add_column("qualification_info", sa.Column("has_chatbot_registration", sa.Boolean(), nullable=True))
    if "chatbot_description" not in qual_cols:
        op.add_column("qualification_info", sa.Column("chatbot_description", sa.Text(), nullable=True))
    if "chatbot_category" not in qual_cols:
        op.add_column("qualification_info", sa.Column("chatbot_category", sa.String(length=200), nullable=True))

    if "source_batch_id" not in qual_cols:
        op.add_column("qualification_info", sa.Column("source_batch_id", UUID(as_uuid=True), nullable=True))
        op.create_index("ix_qualification_info_source_batch_id", "qualification_info", ["source_batch_id"])
    if "promoted_from_library" not in qual_cols:
        op.add_column("qualification_info", sa.Column("promoted_from_library", sa.String(length=20), nullable=True))
        op.create_index("ix_qualification_info_promoted_from_library", "qualification_info", ["promoted_from_library"])
    if "promoted_at" not in qual_cols:
        op.add_column("qualification_info", sa.Column("promoted_at", sa.DateTime(timezone=True), nullable=True))
    if "promotion_note" not in qual_cols:
        op.add_column("qualification_info", sa.Column("promotion_note", sa.String(length=200), nullable=True))

    if not inspector.has_table("backup_import_batch"):
        op.create_table(
            "backup_import_batch",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("batch_no", sa.String(length=64), nullable=False, unique=True),
            sa.Column("filename", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("imported_by_id", UUID(as_uuid=True), nullable=True),
            sa.Column("imported_by_name", sa.String(length=100), nullable=False, server_default=""),
            sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("scheduled_promote_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("promoted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
            sa.Column("total_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("new_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("updated_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("skipped_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("promoted_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("remained_count", sa.Integer(), nullable=False, server_default="0"),
        )
        op.create_index("ix_backup_import_batch_batch_no", "backup_import_batch", ["batch_no"])
        op.create_index("ix_backup_import_batch_imported_at", "backup_import_batch", ["imported_at"])
        op.create_index("ix_backup_import_batch_scheduled_promote_at", "backup_import_batch", ["scheduled_promote_at"])
        op.create_index("ix_backup_import_batch_status", "backup_import_batch", ["status"])

    if not inspector.has_table("backup_promotion_log"):
        op.create_table(
            "backup_promotion_log",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("batch_id", UUID(as_uuid=True), nullable=True),
            sa.Column("qualification_id", UUID(as_uuid=True), nullable=False),
            sa.Column("enterprise_name", sa.String(length=200), nullable=False, server_default=""),
            sa.Column("sms_signature", sa.String(length=200), nullable=True),
            sa.Column("import_row_no", sa.Integer(), nullable=True),
            sa.Column("outcome", sa.String(length=32), nullable=False),
            sa.Column("reason", sa.String(length=200), nullable=False, server_default=""),
            sa.Column("trigger_type", sa.String(length=32), nullable=False, server_default="auto_t1"),
            sa.Column("promoted_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_backup_promotion_log_batch_id", "backup_promotion_log", ["batch_id"])
        op.create_index("ix_backup_promotion_log_qualification_id", "backup_promotion_log", ["qualification_id"])
        op.create_index("ix_backup_promotion_log_promoted_at", "backup_promotion_log", ["promoted_at"])


def downgrade() -> None:
    op.drop_table("backup_promotion_log")
    op.drop_table("backup_import_batch")
    op.drop_index("ix_qualification_info_promoted_from_library", table_name="qualification_info")
    op.drop_index("ix_qualification_info_source_batch_id", table_name="qualification_info")
    op.drop_column("qualification_info", "promotion_note")
    op.drop_column("qualification_info", "promoted_at")
    op.drop_column("qualification_info", "promoted_from_library")
    op.drop_column("qualification_info", "source_batch_id")
    op.drop_column("qualification_info", "chatbot_category")
    op.drop_column("qualification_info", "chatbot_description")
    op.drop_column("qualification_info", "has_chatbot_registration")
