"""The receipt check: what a file says about itself, the AI look, and who checked it.

facts are found once, when the file is read: instructions or hidden text inside it, a PDF saved
again after it was made, editing software, Content Credentials from a model. look is one cheap
model's hint about fonts, spacing and alignment, for uploads only. Reasons that can change, such
as sums, copies or the bank amount, are worked out each time the receipt is shown.

Only adds. Nothing is dropped or renamed.

Revision ID: 0009
Revises: 0008
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

APP_ROLE = "spendpilot_app"
ORG = "(select nullif(current_setting('app.org_id', true), '')::uuid)"
IN_ORG = f"org_id = {ORG}"


def upgrade() -> None:
    op.execute("""
        create table file_checks (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            document_id uuid not null,
            facts jsonb not null default '{}',
            look jsonb,
            checked_by uuid references users (id),
            checked_at timestamptz,
            version integer not null default 1,
            constraint uq_file_checks_org_id_id unique (org_id, id),
            constraint uq_file_checks_document_id unique (document_id),
            constraint fk_file_checks_document
                foreign key (org_id, document_id) references documents (org_id, id)
        )
    """)
    op.execute("alter table file_checks enable row level security")
    for command, clause in {
        "select": f"using ({IN_ORG})",
        "insert": f"with check ({IN_ORG})",
        "update": f"using ({IN_ORG}) with check ({IN_ORG})",
    }.items():
        op.execute(
            f"create policy file_checks_{command} on file_checks "
            f"for {command} to {APP_ROLE} {clause}"
        )
    op.execute(f"grant select, insert on file_checks to {APP_ROLE}")
    op.execute(
        f"grant update (facts, look, checked_by, checked_at, version) on file_checks to {APP_ROLE}"
    )


def downgrade() -> None:
    op.execute("drop table file_checks")
