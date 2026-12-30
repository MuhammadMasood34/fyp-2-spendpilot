"""The second lock, tested without the API: the restricted role, talking straight to Postgres."""

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from psycopg.rows import tuple_row
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.config import SetupError
from app.db import act_as, check_database, make_engine
from app.models import Base
from tests.conftest import MakePerson, Person, Signer, Urls, invite, migrate, prepare_database
from tests.desk import SAMPLES, Desk
from tests.splitter import approve, issue, shares, statement_for
from tests.teller import STATEMENT, bring_in, document, open_account, type_sample_rates

type Sessions = sessionmaker[Session]

# Tables that belong to no single organization, and why.
NOT_TENANT = {
    "users": "a person can be in several organizations",
    "organizations": "its own id is the tenant",
    "alembic_version": "migrations only; the app has no access",
    "procrastinate_jobs": "job queue",
    "procrastinate_events": "job queue",
    "procrastinate_periodic_defers": "job queue",
    "procrastinate_workers": "job queue",
}


@pytest.fixture(scope="module")
def two(
    owner: MakePerson, signer: Signer, app_sessions: Sessions, member_of: Any
) -> tuple[Person, Person]:
    """Organizations A and B, each with one row in every tenant table."""
    both = (owner("Org A"), owner("Org B"))
    for boss in both:
        client = boss.post("/v1/clients", {"name": "Harbor Clinics"}).json()
        made = boss.post(
            "/v1/projects",
            {"name": "Portal", "client_id": client["id"]},
            headers={"Idempotency-Key": "seed"},
        )
        assert made.status_code == 201
        invite(boss, f"{uuid4().hex}@example.com")
        read = Desk(signer, app_sessions).add_and_read(boss, "01-cloudharbor-dec.pdf")
        bring_in(boss, open_account(boss), STATEMENT)
        type_sample_rates(boss)
        # A split, a rule and an issued statement
        project = made.json()["id"]
        opened = document(boss, read["id"])
        approved = approve(boss, opened, shares((project, 10_000)), always=True)
        assert approved.status_code == 200, approved.text
        statement = statement_for(boss, project, opened["bank"]["match"]["charge"]["posted_on"])
        assert issue(boss, statement).status_code == 200
        assert boss.post("/v1/money-finder/dismiss", {"key": "seed"}).status_code == 200
        # A client's payment proof
        desk = Desk(signer, app_sessions)
        proof = "21-paynest-souk-paid.png"
        content = (SAMPLES / "fake-check" / proof).read_bytes()
        added = desk.add(boss, proof, content, kind="payment", project_id=project)
        assert added.status_code == 201, added.text
        desk.read(boss, added.json()["document"]["id"], proof)
        # A payment the payment check flags: the same seller and amount twice in two days
        twice = "Date,Description,Debit (PKR),Credit (PKR)\n" + "".join(
            f"{day}/12/2026,SKYLINE IMPORTS,5000,\n" for day in ("13", "14")
        )
        bring_in(boss, open_account(boss, name="Second card"), twice)
        assert boss.get("/v1/bank-check").json()["flags"]
        # A receipt someone paid with their own money
        tea = Desk(signer, app_sessions).add_and_read(boss, "11-tea-cash.jpg")
        assert boss.post(f"/v1/documents/{tea['id']}/payback").status_code == 201
        # A department with someone in it, and a request sent there
        helper = member_of(boss)
        made = boss.post("/v1/departments", {"name": "Finance"}).json()["departments"][0]
        helper_id = helper.get("/v1/me").json()["id"]
        placed = boss.request(
            "PUT", f"/v1/members/{helper_id}/department", json={"department_id": made["id"]}
        )
        assert placed.status_code == 200, placed.text
        sent = boss.post(
            "/v1/approvals",
            {"title": "Signed contract", "kind": "document", "to_department_id": made["id"]},
        )
        assert sent.status_code == 201, sent.text
    return both


def tables(urls: Urls) -> list[str]:
    with psycopg.connect(urls.admin) as connection:
        rows = connection.execute(
            "select tablename::text from pg_tables where schemaname = 'public' order by 1"
        )
        return [row[0] for row in rows]


def tenant_tables(urls: Urls) -> list[str]:
    return [name for name in tables(urls) if name not in NOT_TENANT]


def test_every_tenant_table_has_org_id_and_row_level_security(urls: Urls) -> None:
    names = tenant_tables(urls)
    assert len(names) == 30
    with psycopg.connect(urls.admin) as connection:
        for name in [*names, "users", "organizations"]:
            secured = connection.execute(
                "select relrowsecurity from pg_class where oid = %s::regclass", [name]
            ).fetchone()
            assert secured == (True,), f"{name} has no row-level security"
        for name in names:
            column = connection.execute(
                "select is_nullable from information_schema.columns "
                "where table_schema = 'public' and table_name = %s and column_name = 'org_id'",
                [name],
            ).fetchone()
            assert column == ("NO",), f"{name} needs org_id not null"


def test_with_nothing_set_every_table_looks_empty(
    urls: Urls, app_sessions: Sessions, two: tuple[Person, Person]
) -> None:
    with app_sessions() as session:
        for name in [*tenant_tables(urls), "users", "organizations"]:
            assert session.scalar(text(f"select count(*) from {name}")) == 0, name


def test_organization_a_cannot_read_organization_b(
    urls: Urls, app_sessions: Sessions, two: tuple[Person, Person]
) -> None:
    a, b = two
    with app_sessions() as session:
        act_as(session, org_id=a.org_id)
        for name in tenant_tables(urls):
            mine = session.scalar(
                text(f"select count(*) from {name} where org_id = :org"), {"org": a.org_id}
            )
            theirs = session.scalar(
                text(f"select count(*) from {name} where org_id = :org"), {"org": b.org_id}
            )
            assert theirs == 0, f"{name} leaks between organizations"
            if name != "idempotency_keys":  # that one also needs app.user_id
                assert mine, f"{name} should show its own rows"
        assert session.scalars(text("select name from organizations")).all() == ["Org A"]


def test_organization_a_cannot_change_organization_b(
    app_sessions: Sessions, two: tuple[Person, Person]
) -> None:
    a, b = two
    with app_sessions() as session:
        act_as(session, org_id=a.org_id)
        columns = {
            "clients": "name",
            "projects": "name",
            "invitations": "email",
            "vendors": "name",
            "documents": "file_name",
            "receipts": "invoice_number",
            "accounts": "name",
            "charges": "description",
            "matches": "fx_rate_source",
            "client_statements": "state",
            "payment_proofs": "reference",
        }
        changes = [f"{column} = 'taken'" for column in columns.values()]
        changes += ["enabled = false", "is_current = false"]
        for name, change in zip([*columns, "rules", "split_sets"], changes, strict=True):
            result = session.execute(
                text(f"update {name} set {change} where org_id = :org"), {"org": b.org_id}
            )
            assert result.rowcount == 0, name  # type: ignore[attr-defined]
        for name in (
            "receipt_lines",
            "matches",
            "charges",
            "split_sets",
            "split_lines",
            "client_statement_lines",
        ):
            result = session.execute(
                text(f"delete from {name} where org_id = :org"), {"org": b.org_id}
            )
            assert result.rowcount == 0, name  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "statement",
    [
        "insert into projects (org_id, name) values (:b, 'planted')",
        "insert into clients (org_id, name) values (:b, 'planted')",
        "insert into memberships (org_id, user_id, role) values (:b, :user, 'owner')",
        "insert into audit_events (org_id, action, entity, entity_id) values (:b, 'x', 'x', :b)",
        "update projects set org_id = :b",
        "insert into vendors (org_id, name) values (:b, 'planted')",
        "update documents set org_id = :b",
        "update receipts set org_id = :b",
        "insert into document_events (org_id, document_id, step, attempt, message, duration_ms) "
        "values (:b, :b, 'x', 1, 'x', 0)",
        "insert into receipt_lines (org_id, receipt_id, text) values (:b, :b, 'x')",
        "insert into accounts (org_id, name, currency) values (:b, 'planted', 'USD')",
        'insert into fx_rates (org_id, date, "from", "to", rate, source) '
        "values (:b, '2026-12-01', 'USD', 'PKR', 1, 'planted')",
        "update charges set org_id = :b",
        "update matches set org_id = :b",
        "insert into statement_imports (org_id, account_id, file_sha256, mapping, row_count, "
        "new_count) values (:b, :b, 'x', '{}', 0, 0)",
        "insert into extractions (org_id, document_id, version, provider, model, prompt_version, "
        "fields, confidence, input_tokens, output_tokens, cost_micros) "
        "values (:b, :b, 9, 'x', 'x', 'x', '{}', '{}', 0, 0, 0)",
        "insert into rules (org_id, conditions, split) values (:b, '{}', '{}')",
        "insert into split_sets (org_id, charge_id, version, method, reason, is_current) "
        "values (:b, :b, 9, 'equal', 'x', false)",
        "insert into split_lines (org_id, split_set_id, project_id, share_bp, amount_minor, "
        "billing) values (:b, :b, :b, 0, 0, 'internal')",
        "insert into client_statements (org_id, project_id, period, markup_bp) "
        "values (:b, :b, '2026-12-01', 0)",
        "insert into client_statement_lines (org_id, statement_id, split_line_id) "
        "values (:b, :b, :b)",
        "update rules set org_id = :b",
        "update client_statements set org_id = :b",
        "insert into departments (org_id, name) values (:b, 'planted')",
        "insert into approval_requests (org_id, title, kind, sent_by, to_user_id) "
        "values (:b, 'planted', 'other', :user, :user)",
        "insert into approval_steps (org_id, request_id, actor_id, action) "
        "values (:b, :b, :user, 'sent')",
    ],
)
def test_organization_a_cannot_plant_rows_in_organization_b(
    app_sessions: Sessions, two: tuple[Person, Person], statement: str
) -> None:
    a, b = two
    with app_sessions() as session:
        act_as(session, auth_id=a.auth_id, org_id=a.org_id)
        user = session.scalar(text("select id from users where auth_id = :a"), {"a": a.auth_id})
        values = {"b": b.org_id, "user": user}
        with pytest.raises(DBAPIError, match="row-level security"):
            session.execute(
                text(statement), {k: v for k, v in values.items() if f":{k}" in statement}
            )


def test_a_project_cannot_point_at_another_organizations_client(
    urls: Urls, two: tuple[Person, Person]
) -> None:
    a, b = two
    client = b.get("/v1/clients").json()["items"][0]["id"]
    with (
        psycopg.connect(urls.admin) as connection,
        pytest.raises(psycopg.errors.ForeignKeyViolation),
    ):
        connection.execute(
            "insert into projects (org_id, name, client_id) values (%s, 'x', %s)",
            [a.org_id, client],
        )


@pytest.mark.parametrize(
    "statement",
    [
        "update receipts set vendor_id = (select id from vendors where org_id = %(b)s limit 1) "
        "where org_id = %(a)s",
        "update documents set duplicate_of = (select id from documents "
        "where org_id = %(b)s and kind = 'receipt' limit 1) "
        "where org_id = %(a)s",
        "update matches set charge_id = (select id from charges where org_id = %(b)s limit 1) "
        "where org_id = %(a)s",
        "update charges set fingerprint = id::text, account_id = "
        "(select id from accounts where org_id = %(b)s limit 1) where org_id = %(a)s",
        "update documents set project_id = (select id from projects where org_id = %(b)s) "
        "where org_id = %(a)s",
        "insert into split_lines (org_id, split_set_id, project_id, share_bp, amount_minor, "
        "billing) select %(a)s, (select id from split_sets where org_id = %(a)s limit 1), "
        "(select id from projects where org_id = %(b)s), 0, 0, 'internal'",
        "insert into client_statement_lines (org_id, statement_id, split_line_id) select %(a)s, "
        "(select id from client_statements where org_id = %(a)s), "
        "(select id from split_lines where org_id = %(b)s)",
        "update client_statements set project_id = (select id from projects where org_id = %(b)s) "
        "where org_id = %(a)s",
    ],
)
def test_a_receipt_cannot_point_into_another_organization(
    urls: Urls, two: tuple[Person, Person], statement: str
) -> None:
    a, b = two
    with (
        psycopg.connect(urls.admin) as connection,
        pytest.raises(psycopg.errors.ForeignKeyViolation),
    ):
        connection.execute(statement.encode(), {"a": a.org_id, "b": b.org_id})


def test_settings_end_with_the_transaction(
    app_sessions: Sessions, two: tuple[Person, Person]
) -> None:
    with app_sessions() as session:
        act_as(session, org_id=two[0].org_id)
        assert session.scalar(text("select count(*) from projects"))
        session.commit()
        assert session.scalar(text("select count(*) from projects")) == 0


def test_you_see_people_only_in_your_current_organization(
    app_sessions: Sessions, two: tuple[Person, Person]
) -> None:
    a, b = two
    with app_sessions() as session:
        act_as(session, auth_id=a.auth_id, org_id=a.org_id)
        emails = session.scalars(text("select email from users")).all()
        assert a.email in emails
        assert b.email not in emails


def test_an_invitation_hash_opens_only_its_own_invitation(
    app_sessions: Sessions, two: tuple[Person, Person]
) -> None:
    with app_sessions() as session:
        act_as(session, invitation_hash="0" * 64)
        assert session.scalar(text("select count(*) from invitations")) == 0


@pytest.mark.parametrize(
    "statement",
    ["update audit_events set action = 'x'", "delete from audit_events", "truncate audit_events"],
)
def test_the_audit_trail_cannot_be_changed(
    urls: Urls, app_sessions: Sessions, two: tuple[Person, Person], statement: str
) -> None:
    with app_sessions() as session, pytest.raises(DBAPIError, match="permission denied"):
        session.execute(text(statement))
    with (
        psycopg.connect(urls.owner) as connection,
        pytest.raises(psycopg.errors.RaiseException, match="inserts only"),
    ):
        connection.execute(statement.encode())


def test_the_app_role_has_only_the_access_it_needs(urls: Urls) -> None:
    expected = {
        "users": "INSERT SELECT UPDATE",
        "organizations": "INSERT SELECT",
        "memberships": "INSERT SELECT",
        "audit_events": "INSERT SELECT",
        "invitations": "INSERT SELECT UPDATE",
        "clients": "INSERT SELECT UPDATE",
        "projects": "INSERT SELECT UPDATE",
        "idempotency_keys": "DELETE INSERT SELECT",
        "finding_dismissals": "DELETE INSERT SELECT",
        "payment_proofs": "INSERT SELECT",
        "file_checks": "INSERT SELECT",
        "payment_flags": "INSERT SELECT",
        "paybacks": "INSERT SELECT",
        "vendors": "INSERT SELECT UPDATE",
        "documents": "INSERT SELECT UPDATE",
        "document_events": "INSERT SELECT",
        "extractions": "INSERT SELECT",
        "receipts": "INSERT SELECT UPDATE",
        "receipt_lines": "DELETE INSERT SELECT",
        "accounts": "INSERT SELECT",  # and UPDATE of some columns, below
        "statement_imports": "INSERT SELECT",
        "charges": "DELETE INSERT SELECT UPDATE",
        "fx_rates": "INSERT SELECT",
        "matches": "DELETE INSERT SELECT UPDATE",
        "rules": "INSERT SELECT UPDATE",
        "split_sets": "DELETE INSERT SELECT",  # and UPDATE of is_current, below
        "split_lines": "DELETE INSERT SELECT",
        "client_statements": "INSERT SELECT UPDATE",
        "client_statement_lines": "DELETE INSERT SELECT",
        "departments": "INSERT SELECT",  # and UPDATE of some columns, below
        "approval_requests": "INSERT SELECT",  # and UPDATE of some columns, below
        "approval_steps": "INSERT SELECT",
    }
    with psycopg.connect(urls.admin) as connection:
        rows = connection.execute(
            "select table_name::text, string_agg(privilege_type, ' ' order by privilege_type) "
            "from information_schema.role_table_grants "
            "where grantee = 'spendpilot_app' and table_name not like 'procrastinate%' group by 1"
        )
        assert dict(rows.fetchall()) == expected


def test_some_columns_can_never_change(urls: Urls) -> None:
    """An account's kind, and a split's lines, never change once made."""
    with psycopg.connect(urls.admin) as connection:
        rows = connection.execute(
            "select table_name::text, string_agg(column_name::text, ' ' order by column_name) "
            "from information_schema.column_privileges "
            "where grantee = 'spendpilot_app' and privilege_type = 'UPDATE' "
            "and table_name in ('accounts', 'split_sets', 'split_lines', 'memberships', "
            "'departments', 'approval_requests', 'approval_steps') group by 1"
        )
        assert dict(rows.fetchall()) == {
            "accounts": "holder_user_id last4 name version",
            "split_sets": "is_current",
            "memberships": "department_id is_department_head",
            "departments": "name version",
            # Who made it, what it asks and its steps never change.
            "approval_requests": "decided_at decided_by reason state to_department_id "
            "to_user_id version",
        }


@pytest.mark.parametrize("role", ["anon", "authenticated", "service_role"])
def test_supabase_browser_roles_have_no_access(urls: Urls, role: str) -> None:
    with psycopg.connect(urls.admin) as connection:
        row = connection.execute(
            "select count(*) from information_schema.role_table_grants "
            "where grantee = %s and table_schema = 'public'",
            [role],
        ).fetchone()
        assert row == (0,)


def test_the_models_match_the_migrations(urls: Urls) -> None:
    engine = make_engine(urls.owner, variable="MIGRATION_DATABASE_URL", pool_size=1)

    def ours(item: Any, name: str | None, kind: str, reflected: bool, _: Any) -> bool:
        return not (kind == "table" and reflected and (name or "").startswith("procrastinate"))

    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection, opts={"include_object": ours, "compare_type": True}
        )
        assert compare_metadata(context, Base.metadata) == []
    engine.dispose()


def test_migrations_go_down_and_up_again(admin_url: str) -> None:
    urls = prepare_database(admin_url, "spendpilot_down")
    migrate(urls.owner)
    migrate(urls.owner, "base", down=True)
    with psycopg.connect(urls.admin, row_factory=tuple_row) as connection:
        left = connection.execute(
            "select relname::text from pg_class where relnamespace = 'public'::regnamespace "
            "and relkind = 'r'"
        ).fetchall()
        assert left == [("alembic_version",)]
    migrate(urls.owner)


@pytest.mark.parametrize("pick", [lambda urls: urls.owner, lambda urls: urls.admin])
def test_the_app_refuses_a_role_that_skips_row_level_security(
    urls: Urls, pick: Callable[[Urls], str]
) -> None:
    engine = make_engine(pick(urls), variable="DATABASE_URL", pool_size=1)
    with pytest.raises(SetupError, match="bypasses row-level security"):
        check_database(engine)
    engine.dispose()


def test_the_app_says_when_tables_are_missing(admin_url: str) -> None:
    urls = prepare_database(admin_url, "spendpilot_empty")
    engine = make_engine(urls.app, variable="DATABASE_URL", pool_size=1)
    with pytest.raises(SetupError, match="make migrate"):
        check_database(engine)
    engine.dispose()
