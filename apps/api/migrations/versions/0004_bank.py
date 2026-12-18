"""The bank side: accounts, statement imports, charges, exchange rates and matches.

A match is one row for each pair of receipt and charge. Nothing here limits a charge to one
confirmed receipt. The code does, in one place, so Phase 5 can let several share a payment.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

APP_ROLE = "spendpilot_app"
ORG = "(select nullif(current_setting('app.org_id', true), '')::uuid)"

# Rates and imports are history, so they only grow: a corrected rate is a new row. Only a proposal
# is ever deleted from matches, when a better one takes its place.
GRANTS = {
    "accounts": ("select", "insert", "update"),
    "statement_imports": ("select", "insert"),
    "charges": ("select", "insert", "update"),
    "fx_rates": ("select", "insert"),
    "matches": ("select", "insert", "update", "delete"),
}

START = """
    id uuid primary key default gen_random_uuid(),
    created_at timestamptz not null default now(),
    org_id uuid not null references organizations (id),
"""


def upgrade() -> None:
    op.execute(f"""
        create table accounts ({START}
            name text not null,
            currency char(3) not null,
            last4 char(4),
            holder_user_id uuid references users (id),
            version integer not null default 1,
            constraint uq_accounts_org_id_id unique (org_id, id)
        )
    """)

    op.execute(f"""
        create table statement_imports ({START}
            account_id uuid not null,
            file_sha256 text not null,
            mapping jsonb not null,
            row_count integer not null,
            new_count integer not null,
            constraint uq_statement_imports_org_id_id unique (org_id, id),
            constraint fk_statement_imports_account
                foreign key (org_id, account_id) references accounts (org_id, id)
        )
    """)
    op.execute("""
        create index ix_statement_imports_account_id
            on statement_imports (account_id, created_at)
    """)

    op.execute(f"""
        create table charges ({START}
            account_id uuid not null,
            import_id uuid not null,
            vendor_id uuid,
            posted_on date not null,
            description text not null,
            amount_minor bigint not null,
            currency char(3) not null,
            base_amount_minor bigint,
            fx_rate_used numeric(18, 8),
            fee_minor bigint,
            category text,
            fingerprint text not null,
            constraint uq_charges_org_id_id unique (org_id, id),
            constraint uq_charges_account_id_fingerprint unique (account_id, fingerprint),
            constraint fk_charges_account
                foreign key (org_id, account_id) references accounts (org_id, id),
            constraint fk_charges_import
                foreign key (org_id, import_id) references statement_imports (org_id, id),
            constraint fk_charges_vendor
                foreign key (org_id, vendor_id) references vendors (org_id, id)
        )
    """)
    op.execute("create index ix_charges_org_id_posted_on on charges (org_id, posted_on, id)")

    op.execute(f"""
        create table fx_rates ({START}
            date date not null,
            "from" char(3) not null,
            "to" char(3) not null,
            rate numeric(18, 8) not null,
            source text not null
        )
    """)
    op.execute("create index ix_fx_rates_org_id_date on fx_rates (org_id, date)")

    op.execute(f"""
        create table matches ({START}
            receipt_id uuid not null,
            charge_id uuid not null,
            matched_minor bigint not null,
            score numeric(5, 4) not null,
            reasons jsonb not null,
            state text not null,
            decided_by uuid references users (id),
            fx_rate_used numeric(18, 8),
            fx_rate_date date,
            fx_rate_source text,
            constraint uq_matches_receipt_id_charge_id unique (receipt_id, charge_id),
            constraint ck_matches_state check (state in ('proposed', 'confirmed', 'rejected')),
            constraint fk_matches_receipt
                foreign key (org_id, receipt_id) references receipts (org_id, id),
            constraint fk_matches_charge
                foreign key (org_id, charge_id) references charges (org_id, id)
        )
    """)
    op.execute("create index ix_matches_charge_id on matches (charge_id)")
    op.execute("create index ix_matches_org_id_state on matches (org_id, state)")

    in_org = f"org_id = {ORG}"
    clauses = {
        "select": f"using ({in_org})",
        "insert": f"with check ({in_org})",
        "update": f"using ({in_org}) with check ({in_org})",
        "delete": f"using ({in_org})",
    }
    for table, commands in GRANTS.items():
        op.execute(f"alter table {table} enable row level security")
        for command in commands:
            op.execute(
                f"create policy {table}_{command} on {table} for {command} to {APP_ROLE} "
                f"{clauses[command]}"
            )
        op.execute(f"grant {', '.join(commands)} on {table} to {APP_ROLE}")


def downgrade() -> None:
    op.execute("drop table matches, fx_rates, charges, statement_imports, accounts")
