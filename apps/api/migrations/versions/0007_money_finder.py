"""Money Finder: the findings a person dismissed.

A finding is worked out each time from charges and splits; only a dismissal is stored, by the
finding's key. Bringing it back deletes the row. Each change also writes an audit event.

Revision ID: 0007
Revises: 0006
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

APP_ROLE = "spendpilot_app"
ORG = "(select nullif(current_setting('app.org_id', true), '')::uuid)"
IN_ORG = f"org_id = {ORG}"


def upgrade() -> None:
    op.execute("""
        create table finding_dismissals (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            key text not null check (length(key) between 1 and 400),
            dismissed_by uuid not null references users (id),
            constraint uq_finding_dismissals_org_id_key unique (org_id, key)
        )
    """)
    op.execute("alter table finding_dismissals enable row level security")
    for command, clause in {
        "select": f"using ({IN_ORG})",
        "insert": f"with check ({IN_ORG})",
        "delete": f"using ({IN_ORG})",
    }.items():
        op.execute(
            f"create policy finding_dismissals_{command} on finding_dismissals "
            f"for {command} to {APP_ROLE} {clause}"
        )
    op.execute(f"grant select, insert, delete on finding_dismissals to {APP_ROLE}")


def downgrade() -> None:
    op.execute("drop table finding_dismissals")
