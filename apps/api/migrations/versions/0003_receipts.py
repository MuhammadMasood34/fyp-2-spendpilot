"""Receipts: vendors, documents, what happened to them, and what was read from them.

Every table has org_id, row-level security and narrow grants, like the first migration. Links
between tables carry org_id too, so a row can never point into another organization.

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

APP_ROLE = "spendpilot_app"
ORG = "(select nullif(current_setting('app.org_id', true), '')::uuid)"

# What the app may do with each table. Extractions and events are history, so they only grow.
GRANTS = {
    "vendors": ("select", "insert", "update"),
    "documents": ("select", "insert", "update"),
    "document_events": ("select", "insert"),
    "extractions": ("select", "insert"),
    "receipts": ("select", "insert", "update"),
    "receipt_lines": ("select", "insert", "delete"),
}


def upgrade() -> None:
    # Lets a document name a project of its own organization only.
    op.execute("alter table projects add constraint uq_projects_org_id_id unique (org_id, id)")

    op.execute("""
        create table vendors (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            name text not null,
            category text,
            aliases text[] not null default '{}',
            version integer not null default 1,
            constraint uq_vendors_org_id_id unique (org_id, id)
        )
    """)
    op.execute("create index ix_vendors_org_id_created_at on vendors (org_id, created_at, id)")

    op.execute("""
        create table documents (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            storage_path text not null,
            sha256 text not null,
            image_hash text,
            source text not null,
            uploaded_by uuid not null references users (id),
            status text not null default 'uploaded',
            file_name text not null,
            content_type text not null,
            size_bytes integer not null,
            page_count integer not null,
            project_id uuid,
            duplicate_of uuid,
            duplicate_reason text,
            failure_reason text,
            constraint uq_documents_org_id_id unique (org_id, id),
            constraint uq_documents_org_id_sha256 unique (org_id, sha256),
            constraint fk_documents_project
                foreign key (org_id, project_id) references projects (org_id, id),
            constraint fk_documents_duplicate_of
                foreign key (org_id, duplicate_of) references documents (org_id, id),
            constraint ck_documents_status check (status in (
                'uploaded', 'reading', 'checking', 'matching', 'ready', 'needs_check',
                'approved', 'duplicate', 'rejected', 'failed'
            ))
        )
    """)
    op.execute("create index ix_documents_org_id_created_at on documents (org_id, created_at, id)")
    op.execute("""
        create index ix_documents_org_id_uploaded_by on documents (org_id, uploaded_by, created_at)
    """)

    op.execute("""
        create table document_events (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            document_id uuid not null,
            step text not null,
            attempt integer not null,
            message text not null,
            duration_ms integer not null,
            constraint fk_document_events_document
                foreign key (org_id, document_id) references documents (org_id, id),
            constraint uq_document_events_document_id_step_attempt
                unique (document_id, step, attempt)
        )
    """)

    op.execute("""
        create table extractions (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            document_id uuid not null,
            version integer not null,
            provider text not null,
            model text not null,
            prompt_version text not null,
            fields jsonb not null,
            confidence jsonb not null,
            input_tokens integer not null,
            output_tokens integer not null,
            cost_micros bigint not null,
            constraint fk_extractions_document
                foreign key (org_id, document_id) references documents (org_id, id),
            constraint uq_extractions_document_id_version unique (document_id, version)
        )
    """)
    op.execute("""
        create index ix_extractions_org_id_created_at on extractions (org_id, created_at)
    """)

    op.execute("""
        create table receipts (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            document_id uuid not null constraint uq_receipts_document_id unique,
            vendor_id uuid,
            issued_on date,
            currency char(3) not null,
            total_minor bigint,
            tax_minor bigint not null,
            invoice_number text,
            kind text not null,
            version integer not null default 1,
            constraint uq_receipts_org_id_id unique (org_id, id),
            constraint fk_receipts_document
                foreign key (org_id, document_id) references documents (org_id, id),
            constraint fk_receipts_vendor
                foreign key (org_id, vendor_id) references vendors (org_id, id)
        )
    """)
    op.execute("create index ix_receipts_org_id_vendor_id on receipts (org_id, vendor_id)")

    op.execute("""
        create table receipt_lines (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            receipt_id uuid not null,
            text text not null,
            amount_minor bigint,
            suggested_project_id uuid,
            constraint fk_receipt_lines_receipt
                foreign key (org_id, receipt_id) references receipts (org_id, id),
            constraint fk_receipt_lines_suggested_project
                foreign key (org_id, suggested_project_id) references projects (org_id, id)
        )
    """)
    op.execute("""
        create index ix_receipt_lines_receipt_id on receipt_lines (receipt_id, created_at)
    """)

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
    op.execute("""
        drop table receipt_lines, receipts, extractions, document_events, documents, vendors
    """)
    op.execute("alter table projects drop constraint uq_projects_org_id_id")
