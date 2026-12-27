"""Approvals that move between people and departments, and departments in Team.

A request is sent to a person or a department. Whoever holds it approves (finishing it, or sending
it on for another layer), sends it to someone else, or rejects it with a reason. Every step is kept
in approval_steps, which is never changed. An approval never creates, changes or pays a cost: a
linked receipt or invoice is only a reference.

Sample people: sample_person() lets the app add the sample company's made-up people (emails in the
sample domain only) as users, since row-level security otherwise lets a person add only themselves.

Only adds. Nothing is dropped or renamed.

Revision ID: 0013
Revises: 0012
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

APP_ROLE = "spendpilot_app"
ORG = "(select nullif(current_setting('app.org_id', true), '')::uuid)"
IN_ORG = f"org_id = {ORG}"
SAMPLE_DOMAIN = "northstar.example"


def _policies(table: str, commands: tuple[str, ...]) -> None:
    clauses = {
        "select": f"using ({IN_ORG})",
        "insert": f"with check ({IN_ORG})",
        "update": f"using ({IN_ORG}) with check ({IN_ORG})",
    }
    op.execute(f"alter table {table} enable row level security")
    for command in commands:
        op.execute(
            f"create policy {table}_{command} on {table} for {command} to {APP_ROLE} "
            f"{clauses[command]}"
        )


def upgrade() -> None:
    op.execute("""
        create table departments (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            name text not null check (length(btrim(name)) between 1 and 60),
            version integer not null default 1,
            constraint uq_departments_org_id_id unique (org_id, id)
        )
    """)
    op.execute(
        "create unique index uq_departments_org_id_name on departments (org_id, lower(name))"
    )
    _policies("departments", ("select", "insert", "update"))
    op.execute(f"grant select, insert on departments to {APP_ROLE}")
    op.execute(f"grant update (name, version) on departments to {APP_ROLE}")

    # Each person is in at most one department of a company.
    op.execute("alter table memberships add column department_id uuid")
    op.execute(
        "alter table memberships add constraint fk_memberships_department "
        "foreign key (org_id, department_id) references departments (org_id, id)"
    )
    op.execute(
        "create index ix_memberships_org_id_department_id on memberships (org_id, department_id)"
    )
    op.execute(
        f"create policy memberships_update on memberships for update to {APP_ROLE} "
        f"using ({IN_ORG}) with check ({IN_ORG})"
    )
    op.execute(f"grant update (department_id) on memberships to {APP_ROLE}")

    op.execute("""
        create table approval_requests (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            title text not null check (length(btrim(title)) between 1 and 200),
            kind text not null check (kind in ('payment', 'document', 'other')),
            amount_minor bigint,
            currency text,
            note text check (length(note) <= 2000),
            file_path text,
            file_name text,
            content_type text,
            document_id uuid,
            statement_id uuid,
            sent_by uuid not null references users (id),
            state text not null default 'waiting'
                check (state in ('waiting', 'approved', 'rejected')),
            to_user_id uuid references users (id),
            to_department_id uuid,
            decided_by uuid references users (id),
            decided_at timestamptz,
            reason text check (length(reason) <= 2000),
            version integer not null default 1,
            constraint uq_approval_requests_org_id_id unique (org_id, id),
            constraint fk_approval_requests_document
                foreign key (org_id, document_id) references documents (org_id, id),
            constraint fk_approval_requests_statement
                foreign key (org_id, statement_id) references client_statements (org_id, id),
            constraint fk_approval_requests_department
                foreign key (org_id, to_department_id) references departments (org_id, id),
            constraint ck_approval_requests_amount_only_for_payment check (
                (kind = 'payment' and amount_minor > 0 and currency is not null)
                or (kind <> 'payment' and amount_minor is null and currency is null)
            ),
            constraint ck_approval_requests_waiting_has_one_holder check (
                state <> 'waiting'
                or ((to_user_id is not null) <> (to_department_id is not null))
            ),
            constraint ck_approval_requests_rejected_has_reason
                check (state <> 'rejected' or reason is not null),
            constraint ck_approval_requests_file_has_name
                check ((file_path is null) = (file_name is null))
        )
    """)
    for columns in ("created_at", "sent_by", "to_user_id", "to_department_id"):
        op.execute(
            f"create index ix_approval_requests_org_id_{columns} "
            f"on approval_requests (org_id, {columns})"
        )
    _policies("approval_requests", ("select", "insert", "update"))
    op.execute(f"grant select, insert on approval_requests to {APP_ROLE}")
    op.execute(
        "grant update (state, to_user_id, to_department_id, decided_by, decided_at, reason, "
        f"version) on approval_requests to {APP_ROLE}"
    )
    # A finished request is a record: nothing about it changes again.
    op.execute("""
        create function approval_requests_stay_finished() returns trigger
        language plpgsql as $$
        begin
            if old.state <> 'waiting' then
                raise exception 'A finished approval request cannot be changed.';
            end if;
            return new;
        end $$
    """)
    op.execute("""
        create trigger approval_requests_stay_finished before update on approval_requests
        for each row execute function approval_requests_stay_finished()
    """)

    op.execute("""
        create table approval_steps (
            id uuid primary key default gen_random_uuid(),
            created_at timestamptz not null default now(),
            org_id uuid not null references organizations (id),
            request_id uuid not null,
            actor_id uuid not null references users (id),
            actor_department_id uuid,
            action text not null check (
                action in ('sent', 'forwarded', 'approved', 'approved_and_sent', 'rejected')
            ),
            to_user_id uuid references users (id),
            to_department_id uuid,
            note text check (length(note) <= 2000),
            constraint fk_approval_steps_request
                foreign key (org_id, request_id) references approval_requests (org_id, id),
            constraint fk_approval_steps_actor_department
                foreign key (org_id, actor_department_id) references departments (org_id, id),
            constraint fk_approval_steps_department
                foreign key (org_id, to_department_id) references departments (org_id, id)
        )
    """)
    op.execute(
        "create index ix_approval_steps_org_id_request_id "
        "on approval_steps (org_id, request_id, created_at)"
    )
    op.execute(
        "create index ix_approval_steps_org_id_to_department_id "
        "on approval_steps (org_id, to_department_id)"
    )
    op.execute(
        "create index ix_approval_steps_org_id_to_user_id on approval_steps (org_id, to_user_id)"
    )
    # Steps are only ever added.
    _policies("approval_steps", ("select", "insert"))
    op.execute(f"grant select, insert on approval_steps to {APP_ROLE}")

    # The sample company's made-up people. Only emails in the sample domain, so it can never touch
    # a real person's row. Reused across sample companies; the sign-in id follows the account.
    op.execute(f"""
        create function sample_person(sign_in uuid, address text, full_name text)
        returns uuid
        language plpgsql security definer set search_path = public, pg_temp as $$
        declare
            found uuid;
        begin
            if lower(address) !~ '^[a-z.]+@{SAMPLE_DOMAIN.replace(".", "[.]")}$' then
                raise exception 'Only a sample person can be added this way.';
            end if;
            -- sign_in is null when the person has no login: their row keeps whatever it had.
            if sign_in is not null then
                select id into found from users where auth_id = sign_in;
            end if;
            if found is null then
                select id into found from users where lower(email) = lower(address)
                    order by created_at, id limit 1;
            end if;
            if found is null then
                insert into users (auth_id, email, name)
                    values (coalesce(sign_in, gen_random_uuid()), lower(address), full_name)
                    returning id into found;
            else
                update users set auth_id = coalesce(sign_in, auth_id), email = lower(address),
                    name = full_name where id = found;
            end if;
            return found;
        end $$
    """)
    op.execute("revoke all on function sample_person(uuid, text, text) from public")
    op.execute(f"grant execute on function sample_person(uuid, text, text) to {APP_ROLE}")


def downgrade() -> None:
    op.execute("drop function sample_person(uuid, text, text)")
    op.execute("drop table approval_steps")
    op.execute("drop trigger approval_requests_stay_finished on approval_requests")
    op.execute("drop function approval_requests_stay_finished()")
    op.execute("drop table approval_requests")
    op.execute("drop policy memberships_update on memberships")
    op.execute("alter table memberships drop column department_id")
    op.execute("drop table departments")
