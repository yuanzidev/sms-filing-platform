"""记录资质导入人并增加第二个引流号码。"""

import uuid

import sqlalchemy as sa
from alembic import op

revision = "b8d21e6f09a3"
down_revision = "f3a1c7d9e5b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("qualification_info", sa.Column("diversion_number_2", sa.String(100), nullable=True))
    op.add_column("qualification_info", sa.Column("imported_by_id", sa.Uuid(), nullable=True))
    op.add_column("qualification_info", sa.Column("imported_by_name", sa.String(100), nullable=True))
    op.create_index("ix_qualification_info_imported_by_id", "qualification_info", ["imported_by_id"])
    connection = op.get_bind()
    connection.execute(sa.text(
        "UPDATE export_group_field SET field_label = '引流号码1' "
        "WHERE field_name = 'diversion_number' AND field_label = '引流号码'"
    ))
    rows = connection.execute(sa.text(
        "SELECT DISTINCT ON (group_id) group_id, sort_order FROM export_group_field "
        "WHERE field_name = 'diversion_number' ORDER BY group_id, sort_order"
    )).all()
    for group_id, sort_order in rows:
        exists = connection.execute(sa.text(
            "SELECT 1 FROM export_group_field WHERE group_id = :group_id "
            "AND field_name = 'diversion_number_2'"
        ), {"group_id": group_id}).first()
        if exists:
            continue
        connection.execute(sa.text(
            "UPDATE export_group_field SET sort_order = sort_order + 1 "
            "WHERE group_id = :group_id AND sort_order > :sort_order"
        ), {"group_id": group_id, "sort_order": sort_order})
        connection.execute(sa.text(
            "INSERT INTO export_group_field (id, group_id, field_name, field_label, sort_order) "
            "VALUES (:id, :group_id, 'diversion_number_2', '引流号码2', :sort_order)"
        ), {"id": uuid.uuid4(), "group_id": group_id, "sort_order": sort_order + 1})


def downgrade() -> None:
    op.execute("DELETE FROM export_group_field WHERE field_name = 'diversion_number_2'")
    op.execute("UPDATE export_group_field SET field_label = '引流号码' WHERE field_name = 'diversion_number' AND field_label = '引流号码1'")
    op.drop_index("ix_qualification_info_imported_by_id", table_name="qualification_info")
    op.drop_column("qualification_info", "imported_by_name")
    op.drop_column("qualification_info", "imported_by_id")
    op.drop_column("qualification_info", "diversion_number_2")
