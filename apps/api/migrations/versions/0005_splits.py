"""Splits, rules and client statements, and cash.

A split set is one version of how a charge is shared between projects. Its contents never change:
a new split is a new version, and only one version per charge is current. A deferred trigger checks
that the current version adds up to the charge's booked amount and to 10,000 basis points.

A cash receipt becomes a charge on a Cash account, already confirmed. Such a charge has no
statement import, and a trigger keeps it that way: an empty import only on a cash account.

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

APP_ROLE = "spendpilot_app"
ORG = "(select nullif(current_setting('app.org_id', true), '')::uuid)"
IN_ORG = f"org_id = {ORG}"

START = """
    id uuid primary key default gen_random_uuid(),
    created_at timestamptz not null default now(),
    org_id uuid not null references organizations (id),
"""

# Only a charge on a cash account may be deleted, when "Paid in cash" is undone. Its split goes
# with it, and so does a voided statement's mention of that split. Nothing else is ever deleted.
CASH_CHARGE = "import_id is null"
OF_CASH_CHARGE = (
    "exists (select 1 from charges where charges.org_id = split_sets.org_id "
    "and charges.id = split_sets.charge_id and charges.import_id is null)"
)
IN_CASH_SET = (
    "exists (select 1 from split_sets join charges on charges.org_id = split_sets.org_id "
    "and charges.id = split_sets.charge_id where split_sets.org_id = split_lines.org_id "
    "and split_sets.id = split_lines.split_set_id and charges.import_id is null)"
)
OF_VOIDED_STATEMENT = (
    "exists (select 1 from client_statements where client_statements.org_id = "
    "client_statement_lines.org_id and client_statements.id = client_statement_lines.statement_id "
    "and client_statements.state = 'voided')"
)


def _secure(table: str, commands: dict[str, str], grants: str) -> None:
    op.execute(f"alter table {table} enable row level security")
    for command, clause in commands.items():
        op.execute(
            f"create policy {table}_{command} on {table} for {command} to {APP_ROLE} {clause}"
        )
    op.execute(f"grant {grants} on {table} to {APP_ROLE}")


def _standard(extra_delete: str | None = None) -> dict[str, str]:
    commands = {
        "select": f"using ({IN_ORG})",
        "insert": f"with check ({IN_ORG})",
        "update": f"using ({IN_ORG}) with check ({IN_ORG})",
    }
    if extra_delete:
        commands["delete"] = f"using ({IN_ORG} and {extra_delete})"
    return commands


def upgrade() -> None:
    # Cash

    op.execute("""
        alter table accounts add column kind text not null default 'bank',
            add constraint ck_accounts_kind check (kind in ('bank', 'cash'))
    """)
    # The app can never turn a bank account into a cash one, or the other way.
    op.execute(f"revoke update on accounts from {APP_ROLE}")
    op.execute(f"grant update (name, last4, holder_user_id, version) on accounts to {APP_ROLE}")
    # One Cash account per organization and currency, even when two requests make one at once.
    # Approved by the owner on 18 December 2026.
    op.execute("""
        create unique index uq_accounts_org_id_currency_cash on accounts (org_id, currency)
            where kind = 'cash'
    """)

    op.execute("alter table charges alter column import_id drop not null")
    op.execute("""
        create function charges_import_fits_account() returns trigger language plpgsql as $$
        declare
            account_kind text;
        begin
            select kind into account_kind from accounts
                where org_id = new.org_id and id = new.account_id;
            if account_kind = 'cash' and new.import_id is not null then
                raise exception 'A charge on a cash account comes from no statement';
            end if;
            if account_kind is distinct from 'cash' and new.import_id is null then
                raise exception 'A charge on a bank account needs its statement import';
            end if;
            return new;
        end
        $$
    """)
    op.execute("""
        create trigger charges_import_fits_account
            before insert or update of import_id, account_id on charges
            for each row execute function charges_import_fits_account()
    """)
    op.execute(f"create policy charges_delete on charges for delete to {APP_ROLE} "
               f"using ({IN_ORG} and {CASH_CHARGE})")  # fmt: skip
    op.execute(f"grant delete on charges to {APP_ROLE}")

    # Two approved columns

    op.execute("""
        alter table projects add column billing text not null default 'billable',
            add constraint ck_projects_billing check (billing in ('billable', 'included'))
    """)
    op.execute("alter table vendors add column monthly boolean not null default false")

    # Rules

    op.execute(f"""
        create table rules ({START}
            priority integer not null default 0,
            conditions jsonb not null,
            split jsonb not null,
            enabled boolean not null default true,
            version integer not null default 1,
            constraint uq_rules_org_id_id unique (org_id, id)
        )
    """)
    op.execute("create index ix_rules_org_id_priority on rules (org_id, priority, created_at)")
    _secure("rules", _standard(), "select, insert, update")

    # Splits

    op.execute(f"""
        create table split_sets ({START}
            charge_id uuid not null,
            version integer not null,
            method text not null,
            rule_id uuid,
            reason text not null,
            is_current boolean not null,
            constraint uq_split_sets_org_id_id unique (org_id, id),
            constraint uq_split_sets_charge_id_version unique (charge_id, version),
            constraint ck_split_sets_method
                check (method in ('percentage', 'amount', 'equal', 'headcount', 'by_line')),
            constraint fk_split_sets_charge
                foreign key (org_id, charge_id) references charges (org_id, id),
            constraint fk_split_sets_rule
                foreign key (org_id, rule_id) references rules (org_id, id)
        )
    """)
    op.execute("""
        create unique index uq_split_sets_charge_id_current on split_sets (charge_id)
            where is_current
    """)
    op.execute("create index ix_split_sets_org_id_charge_id on split_sets (org_id, charge_id)")
    # A version's contents never change. Only which version is current does.
    _secure(
        "split_sets",
        {**_standard(OF_CASH_CHARGE)},
        "select, insert, delete",
    )
    op.execute(f"grant update (is_current) on split_sets to {APP_ROLE}")

    op.execute(f"""
        create table split_lines ({START}
            split_set_id uuid not null,
            project_id uuid not null,
            share_bp integer not null,
            amount_minor bigint not null,
            billing text not null,
            constraint uq_split_lines_org_id_id unique (org_id, id),
            constraint ck_split_lines_billing
                check (billing in ('billable', 'included', 'internal')),
            constraint fk_split_lines_split_set
                foreign key (org_id, split_set_id) references split_sets (org_id, id),
            constraint fk_split_lines_project
                foreign key (org_id, project_id) references projects (org_id, id)
        )
    """)
    op.execute("create index ix_split_lines_split_set_id on split_lines (split_set_id)")
    op.execute("create index ix_split_lines_org_id_project_id on split_lines (org_id, project_id)")
    commands = _standard(IN_CASH_SET)
    del commands["update"]
    _secure("split_lines", commands, "select, insert, delete")

    # The current version of a split adds up to the charge's booked amount and to 100%. Checked
    # when the transaction commits, because a new version is written in several steps.
    op.execute("""
        create function splits_add_up() returns trigger language plpgsql as $$
        declare
            target uuid;
            current_set uuid;
            booked bigint;
            amounts numeric;
            shares numeric;
            lines integer;
            odd integer;
        begin
            if tg_table_name = 'split_lines' then
                select charge_id into target from split_sets
                    where id = coalesce(new.split_set_id, old.split_set_id);
            elsif tg_table_name = 'split_sets' then
                target := coalesce(new.charge_id, old.charge_id);
            else
                target := coalesce(new.id, old.id);
            end if;
            select id into current_set from split_sets where charge_id = target and is_current;
            if current_set is null then
                return null;
            end if;
            select base_amount_minor into booked from charges where id = target;
            select coalesce(sum(amount_minor), 0), coalesce(sum(share_bp), 0), count(*),
                   count(*) filter (where share_bp < 0 or share_bp > 10000)
                into amounts, shares, lines, odd
                from split_lines where split_set_id = current_set;
            if booked is null or amounts <> booked or shares <> 10000 or lines = 0 or odd > 0 then
                raise exception 'The split of charge % must add up to its booked amount and 100%%',
                    target;
            end if;
            return null;
        end
        $$
    """)
    for table, events in (
        ("split_lines", "insert or update or delete"),
        ("split_sets", "insert or update"),
        ("charges", "update of base_amount_minor"),
    ):
        op.execute(f"""
            create constraint trigger {table}_split_adds_up after {events} on {table}
                deferrable initially deferred for each row execute function splits_add_up()
        """)

    # Client statements

    op.execute(f"""
        create table client_statements ({START}
            project_id uuid not null,
            period date not null,
            state text not null default 'draft',
            markup_bp integer not null,
            total_minor bigint,
            share_token_hash text,
            version integer not null default 1,
            constraint uq_client_statements_org_id_id unique (org_id, id),
            constraint ck_client_statements_state check (state in ('draft', 'issued', 'voided')),
            constraint fk_client_statements_project
                foreign key (org_id, project_id) references projects (org_id, id)
        )
    """)
    op.execute("""
        create index ix_client_statements_org_id_project_id
            on client_statements (org_id, project_id, period)
    """)
    _secure("client_statements", _standard(), "select, insert, update")

    op.execute(f"""
        create table client_statement_lines ({START}
            statement_id uuid not null,
            split_line_id uuid not null,
            constraint fk_client_statement_lines_statement
                foreign key (org_id, statement_id) references client_statements (org_id, id),
            constraint fk_client_statement_lines_split_line
                foreign key (org_id, split_line_id) references split_lines (org_id, id)
        )
    """)
    op.execute("""
        create index ix_client_statement_lines_statement_id
            on client_statement_lines (statement_id)
    """)
    op.execute("""
        create index ix_client_statement_lines_split_line_id
            on client_statement_lines (split_line_id)
    """)
    commands = _standard(OF_VOIDED_STATEMENT)
    del commands["update"]
    _secure("client_statement_lines", commands, "select, insert, delete")

    # A split line is on at most one issued statement. Checked at commit, one organization at a
    # time, so two statements issued at once still see each other.
    op.execute("""
        create function statement_lines_once() returns trigger language plpgsql as $$
        declare
            mine uuid;
            organization uuid;
        begin
            if tg_table_name = 'client_statements' then
                mine := new.id;
            else
                mine := new.statement_id;
            end if;
            organization := new.org_id;
            perform pg_advisory_xact_lock(
                hashtextextended('issued-statements:' || organization, 0)
            );
            if exists (
                select 1
                from client_statement_lines here
                join client_statements this on this.id = here.statement_id
                join client_statement_lines there on there.split_line_id = here.split_line_id
                    and there.statement_id <> here.statement_id
                join client_statements that on that.id = there.statement_id
                where here.statement_id = mine and this.state = 'issued' and that.state = 'issued'
            ) then
                raise exception 'A split line can be on only one issued client statement';
            end if;
            return null;
        end
        $$
    """)
    op.execute("""
        create constraint trigger client_statements_lines_once
            after insert or update of state on client_statements
            deferrable initially deferred for each row execute function statement_lines_once()
    """)
    op.execute("""
        create constraint trigger client_statement_lines_once
            after insert on client_statement_lines
            deferrable initially deferred for each row execute function statement_lines_once()
    """)


def downgrade() -> None:
    op.execute(
        "drop table client_statement_lines, client_statements, split_lines, split_sets, rules"
    )
    op.execute("drop trigger charges_split_adds_up on charges")
    op.execute("drop function statement_lines_once(), splits_add_up()")
    op.execute("drop trigger charges_import_fits_account on charges")
    op.execute("drop function charges_import_fits_account()")
    op.execute(f"revoke delete on charges from {APP_ROLE}")
    op.execute("drop policy charges_delete on charges")
    op.execute(
        "delete from matches where charge_id in (select id from charges where import_id is null)"
    )
    op.execute("delete from charges where import_id is null")
    op.execute("alter table charges alter column import_id set not null")
    op.execute("drop index uq_accounts_org_id_currency_cash")
    op.execute(f"revoke update (name, last4, holder_user_id, version) on accounts from {APP_ROLE}")
    op.execute(f"grant update on accounts to {APP_ROLE}")
    op.execute("delete from accounts where kind = 'cash'")
    op.execute("alter table accounts drop column kind")
    op.execute("alter table projects drop column billing")
    op.execute("alter table vendors drop column monthly")
