"""A sample company is marked, so it can be told apart from a person's own and reset.

Approved by the owner on 19 December 2026: one is_sample column on organizations, false by default,
set only when the organization is created. Nothing in the app changes it afterwards.

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("alter table organizations add column is_sample boolean not null default false")


def downgrade() -> None:
    op.execute("alter table organizations drop column is_sample")
