"""Pay back the team: a receipt someone paid with their own money.

A member asks; an owner approves (the receipt is then saved as a cash cost, so it counts once) or
declines with a reason. "Mark as paid back" can link the bank transfer that paid the person: that
transfer is never a cost of its own, and one transfer pays back one request.

Only adds. Nothing is dropped or renamed.

Revision ID: 0012
Revises: 0011
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

APP_ROLE = "spendpilot_app"
ORG = "(select nullif(current_setting('app.org_id', true), '')::uuid)"
IN_ORG = f"org_id = {ORG}"


def upgrade() -> None:
    op.execute("""
        create table paybacks (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            document_id uuid not null,
            requested_by uuid not null references users (id),
            state text not null default 'asked'
                check (state in ('asked', 'approved', 'declined', 'paid_back')),
            reason text,
            decided_by uuid references users (id),
            decided_at timestamptz,
            charge_id uuid,
            paid_by uuid references users (id),
            paid_at timestamptz,
            version integer not null default 1,
            constraint uq_paybacks_org_id_id unique (org_id, id),
            constraint uq_paybacks_document_id unique (document_id),
            constraint fk_paybacks_document
                foreign key (org_id, document_id) references documents (org_id, id),
            constraint fk_paybacks_charge
                foreign key (org_id, charge_id) references charges (org_id, id),
            constraint ck_paybacks_declined_has_reason
                check (state <> 'declined' or reason is not null)
        )
    """)
    op.execute(
        "create unique index uq_paybacks_org_id_charge_id on paybacks (org_id, charge_id) "
        "where charge_id is not null"
    )
    op.execute("create index ix_paybacks_org_id_created_at on paybacks (org_id, created_at)")
    op.execute("alter table paybacks enable row level security")
    for command, clause in {
        "select": f"using ({IN_ORG})",
        "insert": f"with check ({IN_ORG})",
        "update": f"using ({IN_ORG}) with check ({IN_ORG})",
    }.items():
        op.execute(
            f"create policy paybacks_{command} on paybacks for {command} to {APP_ROLE} {clause}"
        )
    op.execute(f"grant select, insert on paybacks to {APP_ROLE}")
    op.execute(
        "grant update (state, reason, decided_by, decided_at, charge_id, paid_by, paid_at, "
        f"version) on paybacks to {APP_ROLE}"
    )


def downgrade() -> None:
    op.execute("drop table paybacks")
