"""Client invoices: a number on issued client statements, and payment proofs linked to one.

An invoice is an issued client statement. Its lines and total are saved when it is made and never
change; the existing trigger keeps a cost on at most one issued statement, and cancelling (voiding)
frees its costs. number is unique per company. A payment proof can point at one invoice; only proofs
whose money arrived in the bank count towards it.

Only adds. Nothing is dropped or renamed.

Revision ID: 0011
Revises: 0010
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

APP_ROLE = "spendpilot_app"


def upgrade() -> None:
    op.execute("alter table client_statements add column number integer")
    op.execute(
        "alter table client_statements add constraint ck_client_statements_number "
        "check (number is null or number > 0)"
    )
    op.execute(
        "create unique index uq_client_statements_org_id_number "
        "on client_statements (org_id, number) where number is not null"
    )
    op.execute("alter table payment_proofs add column statement_id uuid")
    op.execute(
        "alter table payment_proofs add constraint fk_payment_proofs_statement "
        "foreign key (org_id, statement_id) references client_statements (org_id, id)"
    )
    op.execute(
        "create index ix_payment_proofs_org_id_statement_id "
        "on payment_proofs (org_id, statement_id)"
    )
    op.execute(f"grant update (statement_id) on payment_proofs to {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"revoke update (statement_id) on payment_proofs from {APP_ROLE}")
    op.execute("alter table payment_proofs drop column statement_id")
    op.execute("alter table client_statements drop column number")
