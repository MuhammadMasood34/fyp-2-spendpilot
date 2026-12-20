"""Client payments: a client's payment proof, and the bank row that shows the money arrived.

A proof is a document of kind 'payment', read like a receipt but into its own form. Only a bank row
makes a payment count as arrived: charge_id must be a money-in row from a bank statement, and one
bank row settles only one payment. Both rules are kept here, in the database.

Only adds. Nothing is dropped or renamed.

Revision ID: 0008
Revises: 0007
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

APP_ROLE = "spendpilot_app"
ORG = "(select nullif(current_setting('app.org_id', true), '')::uuid)"
IN_ORG = f"org_id = {ORG}"


def upgrade() -> None:
    op.execute(
        "alter table documents add column kind text not null default 'receipt' "
        "constraint ck_documents_kind check (kind in ('receipt', 'payment'))"
    )
    op.execute("""
        create table payment_proofs (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            document_id uuid not null,
            project_id uuid not null,
            amount_minor bigint check (amount_minor is null or amount_minor > 0),
            currency char(3),
            paid_on date,
            reference text check (reference is null or length(reference) <= 120),
            sender text check (sender is null or length(sender) <= 200),
            receiver text check (receiver is null or length(receiver) <= 200),
            charge_id uuid,
            chosen_by uuid references users (id),
            version integer not null default 1,
            constraint uq_payment_proofs_org_id_id unique (org_id, id),
            constraint uq_payment_proofs_document_id unique (document_id),
            constraint fk_payment_proofs_document
                foreign key (org_id, document_id) references documents (org_id, id),
            constraint fk_payment_proofs_project
                foreign key (org_id, project_id) references projects (org_id, id),
            constraint fk_payment_proofs_charge
                foreign key (org_id, charge_id) references charges (org_id, id)
        )
    """)
    # One bank row settles only one payment.
    op.execute(
        "create unique index uq_payment_proofs_org_id_charge_id on payment_proofs "
        "(org_id, charge_id) where charge_id is not null"
    )
    op.execute(
        "create index ix_payment_proofs_org_id_created_at on payment_proofs (org_id, created_at)"
    )
    # Only money in, from a bank statement, can settle a payment. Never a screenshot or cash.
    op.execute("""
        create function payment_proofs_bank_row() returns trigger language plpgsql as $$
        begin
            if new.charge_id is not null and not exists (
                select 1 from charges
                where charges.org_id = new.org_id and charges.id = new.charge_id
                  and charges.amount_minor < 0 and charges.import_id is not null
            ) then
                raise exception 'Only a money-in row from a bank statement can settle a payment';
            end if;
            return new;
        end $$
    """)
    op.execute("""
        create trigger payment_proofs_bank_row
            before insert or update of charge_id on payment_proofs
            for each row execute function payment_proofs_bank_row()
    """)
    op.execute("alter table payment_proofs enable row level security")
    for command, clause in {
        "select": f"using ({IN_ORG})",
        "insert": f"with check ({IN_ORG})",
        "update": f"using ({IN_ORG}) with check ({IN_ORG})",
    }.items():
        op.execute(
            f"create policy payment_proofs_{command} on payment_proofs "
            f"for {command} to {APP_ROLE} {clause}"
        )
    op.execute(f"grant select, insert on payment_proofs to {APP_ROLE}")
    op.execute(
        "grant update (amount_minor, currency, paid_on, reference, sender, receiver, charge_id, "
        f"chosen_by, version) on payment_proofs to {APP_ROLE}"
    )


def downgrade() -> None:
    op.execute("drop table payment_proofs")
    op.execute("drop function payment_proofs_bank_row")
    op.execute("alter table documents drop column kind")
