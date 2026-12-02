"""资质级别改为仅按短信签名管理。"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "d6e7c9a140b2"
down_revision = "c3e8a6f920d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("global_signature_level"):
        op.create_table(
            "global_signature_level",
            sa.Column("signature", sa.String(length=200), primary_key=True),
            sa.Column("levels", JSONB(), nullable=False, server_default="[]"),
        )
    # 同名签名的旧设置一致时才自动迁移；冲突留给管理界面人工统一。
    op.execute("""
        INSERT INTO global_signature_level (signature, levels)
        SELECT signature, MIN(levels::text)::jsonb
        FROM signature_qualification_level
        GROUP BY signature
        HAVING COUNT(DISTINCT levels::text) = 1
        ON CONFLICT (signature) DO NOTHING
    """)
    op.execute("""
        UPDATE qualification_info AS q
        SET qualification_levels = g.levels
        FROM global_signature_level AS g
        WHERE BTRIM(q.sms_signature) = g.signature AND q.archived = false
    """)


def downgrade() -> None:
    op.drop_table("global_signature_level")
