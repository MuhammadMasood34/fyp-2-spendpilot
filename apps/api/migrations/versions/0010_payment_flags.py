"""The payment check: bank payments going out that a person should look at.

One row per thing found, with a key that stays the same when the check runs again, so a second run
never adds a duplicate. state is open until a person says "This is fine" (cleared for good) or
"Not ours" (kept marked and kept off client bills). decided_by says who.

Only adds. Nothing is dropped or renamed.

Revision ID: 0010
Revises: 0009
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

APP_ROLE = "spendpilot_app"
ORG = "(select nullif(current_setting('app.org_id', true), '')::uuid)"
IN_ORG = f"org_id = {ORG}"


def upgrade() -> None:
    op.execute("""
        create table payment_flags (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            key text not null,
            rule text not null check (rule in ('twice', 'usual', 'new', 'many', 'bank')),
            charge_id uuid not null,
            charge_ids uuid[] not null default '{}',
            words text not null,
            state text not null default 'open' check (state in ('open', 'fine', 'not_ours')),
            decided_by uuid references users (id),
            decided_at timestamptz,
            version integer not null default 1,
            constraint uq_payment_flags_org_id_id unique (org_id, id),
            constraint uq_payment_flags_org_id_key unique (org_id, key),
            constraint fk_payment_flags_charge
                foreign key (org_id, charge_id) references charges (org_id, id)
        )
    """)
    op.execute(
        "create index ix_payment_flags_org_id_charge_id on payment_flags (org_id, charge_id)"
    )
    op.execute("alter table payment_flags enable row level security")
    for command, clause in {
        "select": f"using ({IN_ORG})",
        "insert": f"with check ({IN_ORG})",
        "update": f"using ({IN_ORG}) with check ({IN_ORG})",
    }.items():
        op.execute(
            f"create policy payment_flags_{command} on payment_flags "
            f"for {command} to {APP_ROLE} {clause}"
        )
    op.execute(f"grant select, insert on payment_flags to {APP_ROLE}")
    op.execute(
        f"grant update (state, decided_by, decided_at, version) on payment_flags to {APP_ROLE}"
    )


def downgrade() -> None:
    op.execute("drop table payment_flags")
