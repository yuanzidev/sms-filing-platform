"""资质记录新增导入行号，用于按导入顺序导出。"""

from alembic import op
import sqlalchemy as sa

revision = "b7c8d9e0f1a2"
down_revision = "ab10cd20ef30"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("qualification_info", sa.Column("import_row_no", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("qualification_info", "import_row_no")
