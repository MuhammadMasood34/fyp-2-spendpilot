"""Job queue: Procrastinate's own tables.

They hold no business data, only job names and ids, so they have no org_id. When Procrastinate is
upgraded, add a new migration with the SQL it ships; do not edit this one.

Revision ID: 0002
Revises: 0001
"""

from alembic import op
from procrastinate.schema import SchemaManager

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TABLES = (
    "procrastinate_jobs, procrastinate_events, procrastinate_periodic_defers, procrastinate_workers"
)


def upgrade() -> None:
    cursor = op.get_bind().connection.cursor()
    cursor.execute(SchemaManager.get_schema())
    cursor.close()
    op.execute(f"grant select, insert, update, delete on {TABLES} to spendpilot_app")
    op.execute("""
        grant usage, select on sequence procrastinate_jobs_id_seq, procrastinate_events_id_seq,
            procrastinate_periodic_defers_id_seq, procrastinate_workers_id_seq to spendpilot_app
    """)


def downgrade() -> None:
    op.execute(f"drop table {TABLES} cascade")
    op.execute("""
        do $$ declare f record; begin
            for f in select p.oid::regprocedure as signature from pg_proc p
                join pg_namespace n on n.oid = p.pronamespace
                where n.nspname = 'public' and p.proname like 'procrastinate\\_%'
            loop execute 'drop function ' || f.signature || ' cascade'; end loop;
        end $$
    """)
    op.execute("""
        drop type procrastinate_job_to_defer_v2, procrastinate_job_status,
            procrastinate_job_event_type, procrastinate_lock_mode
    """)
