"""Let owners designate one head per department.

Revision ID: 0014
Revises: 0013
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "alter table memberships add column is_department_head boolean not null default false"
    )
    op.execute(
        "alter table memberships add constraint ck_memberships_head_has_department "
        "check (not is_department_head or department_id is not null)"
    )
    op.execute(
        "create unique index uq_memberships_department_head "
        "on memberships (org_id, department_id) where is_department_head"
    )
    op.execute("grant update (is_department_head) on memberships to spendpilot_app")


def downgrade() -> None:
    op.execute("alter table memberships drop column is_department_head")
