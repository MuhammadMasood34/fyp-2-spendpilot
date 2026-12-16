"""Foundation: people, organizations, clients, projects, invitations and the audit trail.

Every tenant table has org_id and a row-level security policy. The app connects as the restricted
role spendpilot_app, which owns nothing, and tells Postgres who it is acting for with three
settings that last for one transaction:

  app.auth_id          the verified Supabase user, before we know our own user id
  app.user_id          our user id
  app.org_id           the organization, set only after membership is checked
  app.invitation_hash  the hash of an invitation link the caller is holding

With none of them set, every table looks empty.

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

APP_ROLE = "spendpilot_app"

ORG = "(select nullif(current_setting('app.org_id', true), '')::uuid)"
USER = "(select nullif(current_setting('app.user_id', true), '')::uuid)"
AUTH = "(select nullif(current_setting('app.auth_id', true), '')::uuid)"
INVITATION = "(select nullif(current_setting('app.invitation_hash', true), ''))"


def upgrade() -> None:
    op.execute(f"""
        do $$ begin
            if not exists (select from pg_roles where rolname = '{APP_ROLE}') then
                raise exception 'The role {APP_ROLE} does not exist. Create it first: see '
                    '"In Supabase", step 5, in docs/PROGRESS.md.';
            end if;
        end $$
    """)

    # Supabase grants its browser-facing roles access to everything in public by default.
    # The browser never reads this database, so take that away for these and future tables.
    op.execute("""
        do $$ declare r text; begin
            foreach r in array array['anon', 'authenticated', 'service_role'] loop
                if exists (select from pg_roles where rolname = r) then
                    execute format('revoke all on all tables in schema public from %I', r);
                    execute format('revoke all on all sequences in schema public from %I', r);
                    execute format(
                        'alter default privileges in schema public revoke all on tables from %I',
                        r);
                    execute format(
                        'alter default privileges in schema public revoke all on sequences from %I',
                        r);
                end if;
            end loop;
        end $$
    """)

    op.execute("""
        create table users (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            auth_id uuid not null constraint uq_users_auth_id unique,
            name text not null,
            email text not null
        )
    """)
    op.execute("""
        create table organizations (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            name text not null,
            base_currency char(3) not null,
            timezone text not null,
            plan text not null default 'free'
        )
    """)
    op.execute("""
        create table memberships (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            user_id uuid not null references users (id),
            role text not null,
            constraint uq_memberships_org_id_user_id unique (org_id, user_id),
            constraint ck_memberships_role
                check (role in ('owner', 'finance', 'project_lead', 'member'))
        )
    """)
    op.execute("create index ix_memberships_user_id on memberships (user_id)")
    op.execute("""
        create table invitations (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            email text not null,
            role text not null,
            token_hash text not null constraint uq_invitations_token_hash unique,
            expires_at timestamptz not null,
            accepted_at timestamptz,
            revoked_at timestamptz,
            invited_by uuid not null references users (id),
            constraint ck_invitations_role
                check (role in ('owner', 'finance', 'project_lead', 'member')),
            constraint ck_invitations_email_lowercase check (email = lower(email)),
            constraint ck_invitations_one_ending check (accepted_at is null or revoked_at is null)
        )
    """)
    op.execute("""
        create index ix_invitations_org_id_created_at on invitations (org_id, created_at, id)
    """)
    op.execute("""
        create table clients (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            name text not null,
            default_markup_bp integer not null default 0,
            version integer not null default 1,
            constraint uq_clients_org_id_id unique (org_id, id),
            constraint ck_clients_default_markup_bp check (default_markup_bp between 0 and 10000)
        )
    """)
    op.execute("create index ix_clients_org_id_created_at on clients (org_id, created_at, id)")
    # The two-column foreign key means a project can never point at another organization's client.
    op.execute("""
        create table projects (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            client_id uuid,
            name text not null,
            budget_minor bigint,
            monthly_fee_minor bigint,
            headcount integer,
            color_slot integer,
            archived_at timestamptz,
            version integer not null default 1,
            constraint fk_projects_client
                foreign key (org_id, client_id) references clients (org_id, id),
            constraint ck_projects_budget_minor check (budget_minor >= 0),
            constraint ck_projects_monthly_fee_minor check (monthly_fee_minor >= 0),
            constraint ck_projects_headcount check (headcount >= 0),
            constraint ck_projects_color_slot check (color_slot between 1 and 3)
        )
    """)
    op.execute("create index ix_projects_org_id_created_at on projects (org_id, created_at, id)")
    op.execute("""
        create unique index uq_projects_org_id_color_slot on projects (org_id, color_slot)
        where color_slot is not null
    """)
    op.execute("""
        create table audit_events (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            actor_id uuid references users (id),
            action text not null,
            entity text not null,
            entity_id uuid not null,
            before jsonb,
            after jsonb
        )
    """)
    op.execute("""
        create index ix_audit_events_org_id_entity
        on audit_events (org_id, entity, entity_id, created_at)
    """)
    op.execute("""
        create table idempotency_keys (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            user_id uuid not null references users (id),
            key text not null,
            endpoint text not null,
            request_hash text not null,
            status_code integer not null,
            response jsonb not null,
            expires_at timestamptz not null,
            constraint uq_idempotency_keys_org_id_user_id_key unique (org_id, user_id, key)
        )
    """)
    op.execute("create index ix_idempotency_keys_user_id_key on idempotency_keys (user_id, key)")

    # The audit trail only grows. The grants below already stop the app; this stops everyone.
    op.execute("""
        create function audit_events_are_permanent() returns trigger language plpgsql as $$
        begin
            raise exception 'audit_events accepts inserts only';
        end $$
    """)
    op.execute("""
        create trigger audit_events_no_change before update or delete or truncate on audit_events
        for each statement execute function audit_events_are_permanent()
    """)

    for table in (
        "users",
        "organizations",
        "memberships",
        "invitations",
        "clients",
        "projects",
        "audit_events",
        "idempotency_keys",
    ):
        op.execute(f"alter table {table} enable row level security")

    def policy(table: str, command: str, *, using: str = "", check: str = "") -> None:
        clauses = (f" using ({using})" if using else "") + (
            f" with check ({check})" if check else ""
        )
        op.execute(
            f"create policy {table}_{command} on {table} for {command} to {APP_ROLE}{clauses}"
        )

    in_org = f"org_id = {ORG}"

    # People: yourself, and those who share the current organization.
    policy(
        "users",
        "select",
        using=f"auth_id = {AUTH} or id in (select user_id from memberships where {in_org})",
    )
    policy("users", "insert", check=f"auth_id = {AUTH}")
    policy("users", "update", using=f"auth_id = {AUTH}", check=f"auth_id = {AUTH}")

    # Organizations: the current one, and those you belong to, so you can choose between them.
    policy(
        "organizations",
        "select",
        using=f"id = {ORG} or id in (select org_id from memberships where user_id = {USER})",
    )
    policy("organizations", "insert", check=f"id = {ORG}")

    policy("memberships", "select", using=f"{in_org} or user_id = {USER}")
    policy("memberships", "insert", check=in_org)

    # An invitation can be found by someone holding the link, before they are a member.
    policy("invitations", "select", using=f"{in_org} or token_hash = {INVITATION}")
    policy("invitations", "insert", check=in_org)
    policy("invitations", "update", using=in_org, check=in_org)

    for table in ("clients", "projects"):
        policy(table, "select", using=in_org)
        policy(table, "insert", check=in_org)
        policy(table, "update", using=in_org, check=in_org)

    policy("audit_events", "select", using=in_org)
    policy("audit_events", "insert", check=in_org)

    # Your own keys only. Creating an organization looks one up before any organization is set.
    mine = f"user_id = {USER}"
    policy("idempotency_keys", "select", using=mine)
    policy("idempotency_keys", "insert", check=f"{mine} and {in_org}")
    policy("idempotency_keys", "delete", using=mine)

    for grant in (
        "select, insert, update on users",
        "select, insert on organizations, memberships, audit_events",
        "select, insert, update on invitations, clients, projects",
        "select, insert, delete on idempotency_keys",
    ):
        op.execute(f"grant {grant} to {APP_ROLE}")


def downgrade() -> None:
    op.execute("""
        drop table idempotency_keys, audit_events, projects, clients, invitations, memberships,
            organizations, users
    """)
    op.execute("drop function audit_events_are_permanent()")
