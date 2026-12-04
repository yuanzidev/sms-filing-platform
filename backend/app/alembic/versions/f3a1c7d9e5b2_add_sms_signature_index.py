"""为 qualification_info.sms_signature 补充索引。

签名等值/IN 查询出现在列表筛选、batch-by-signatures、签名级别管理、
导入删除清单等多处，但该列一直没有索引，大表上为全表扫描。
"""

import sqlalchemy as sa
from alembic import op

revision = "f3a1c7d9e5b2"
down_revision = "e7f8a0b251c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    index_names = {index["name"] for index in inspector.get_indexes("qualification_info")}
    if "ix_qualification_info_sms_signature" not in index_names:
        op.create_index(
            "ix_qualification_info_sms_signature",
            "qualification_info",
            ["sms_signature"],
        )


def downgrade() -> None:
    op.drop_index("ix_qualification_info_sms_signature", table_name="qualification_info")
