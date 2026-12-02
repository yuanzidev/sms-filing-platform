"""按单位与签名管理资质级别。"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "c3e8a6f920d1"
down_revision = "b7c8d9e0f1a2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("signature_qualification_level"):
        return
    op.create_table(
        "signature_qualification_level",
        sa.Column("identity", sa.String(length=200), primary_key=True),
        sa.Column("signature", sa.String(length=200), primary_key=True),
        sa.Column("levels", JSONB(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    op.drop_table("signature_qualification_level")
