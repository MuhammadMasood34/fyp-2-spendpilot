"""Run SpendPilot on this Mac for a demo, against a local Supabase instead of the online project.

    python3 scripts/demo.py start    # make demo
    python3 scripts/demo.py stop     # make demo-stop
    python3 scripts/demo.py status

Everything is served at one address, http://localhost:8080: the web app (a production build) passes
/v1 to the API, and sign-in and the two kinds of signed storage links to the local Supabase. The
database and Supabase's gateway are never passed on; see "Fast demo mode" in docs/PROGRESS.md for
how they are kept to this Mac.

Settings live in demo/.env.demo, which git ignores. The first start makes it: the local keys from
`supabase status`, a random password for the restricted app role, and OPENAI_API_KEY and the LLM_
names copied from .env without printing them. .env and the online project are never changed.

Data lives in Docker volumes, so it survives `make demo-stop` and a restart of the Mac.
Logs are in demo/logs. A supervisor restarts the API, the worker or the web app if one stops.
"""

from __future__ import annotations

import json
import os
import secrets
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "demo"
ENV_FILE = DEMO / ".env.demo"
LOGS = DEMO / "logs"
PID_FILE = DEMO / "supervisor.pid"
DB_CONTAINER = "supabase_db_spendpilot-demo"
ADDRESS = "http://localhost:8080"
WEB_DIST = ".next-demo"
SPENDING = {
    "LLM_LEDGER_FILE": str(ROOT / ".openai-spending.jsonl"),
    "LLM_LEDGER_LIMIT_USD": "2",
}
COPIED_FROM_ENV = [
    "OPENAI_API_KEY",
    "LLM_PROVIDER",
    "LLM_READER_MODEL",
    "LLM_STRONG_MODEL",
    "LLM_MONTHLY_LIMIT_USD",
]

# The sample company's three made-up people sign in with this. It is only ever held in memory and
# passed to the API: never written to a file or a log, and never given to the worker or web app.
SAMPLE_LOGIN = "SAMPLE_LOGIN_PASSWORD"

# Receipts by email. Both come from .env, and leaving either out turns it off.
MAIL = ["MAIL_ADDRESS", "MAIL_APP_PASSWORD"]


def say(message: str) -> None:
    print(message, flush=True)


def run(command: list[str], **options) -> subprocess.CompletedProcess:
    return subprocess.run(command, check=True, **options)


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip().removeprefix("export ").strip()
        values[name] = value.strip().strip("\"'")
    return values


# ---- Docker and Supabase -------------------------------------------------------------------


def docker_running() -> bool:
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


def start_docker() -> None:
    if docker_running():
        return
    say("Starting Docker Desktop...")
    subprocess.run(["open", "-a", "Docker"], check=False)
    for _ in range(90):
        if docker_running():
            return
        time.sleep(2)
    sys.exit("Docker Desktop did not start. Open it yourself, then run make demo again.")


def supabase(*arguments: str, capture: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["supabase", *arguments, "--workdir", str(DEMO)],
        check=True,
        capture_output=capture,
        text=True,
    )


def start_supabase() -> dict[str, str]:
    if not (DEMO / "supabase" / "signing_keys.json").exists():
        with open(DEMO / "supabase" / "signing_keys.json", "w") as keys:
            os.chmod(keys.name, 0o600)
            run(
                ["supabase", "gen", "signing-key", "--algorithm", "ES256", "--workdir", str(DEMO)],
                stdout=keys,
                stderr=subprocess.DEVNULL,
            )
    say("Starting the local Supabase (database, sign-in, storage)...")
    supabase("start", capture=True)
    status = json.loads(supabase("status", "-o", "json", capture=True).stdout)
    return {"publishable": status["PUBLISHABLE_KEY"], "secret": status["SECRET_KEY"]}


def psql(sql: str) -> None:
    """Run SQL as the owner inside the database container. The SQL goes on stdin, not argv."""
    run(
        ["docker", "exec", "-i", DB_CONTAINER, "psql", "-U", "postgres", "-v", "ON_ERROR_STOP=1",
         "-q", "-d", "postgres"],
        input=sql.encode(),
        stdout=subprocess.DEVNULL,
    )


# ---- The demo's settings -------------------------------------------------------------------


def make_env_file(keys: dict[str, str]) -> dict[str, str]:
    """Write demo/.env.demo the first time, and keep its local keys current after that."""
    current = read_env(ENV_FILE)
    password = current.get("SPENDPILOT_APP_PASSWORD") or secrets.token_hex(24)
    from_main = read_env(ROOT / ".env")
    copied = {name: from_main.get(name, "") for name in COPIED_FROM_ENV}
    for name in COPIED_FROM_ENV:  # keep what the file already has if .env lost it
        copied[name] = current.get(name) or copied[name]
    mail = {name: from_main.get(name, "") for name in MAIL}
    if not all(mail.values()):
        mail = dict.fromkeys(MAIL, "")
    values = {
        "NEXT_PUBLIC_SUPABASE_URL": "http://127.0.0.1:54321",
        "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY": keys["publishable"],
        "NEXT_PUBLIC_API_URL": "http://127.0.0.1:8000",
        "NEXT_PUBLIC_SAME_ORIGIN": "1",
        "SPENDPILOT_APP_PASSWORD": password,
        "DATABASE_URL": f"postgresql://spendpilot_app:{password}@127.0.0.1:54322/postgres",
        "MIGRATION_DATABASE_URL": "postgresql://postgres:postgres@127.0.0.1:54322/postgres",
        "SUPABASE_SECRET_KEY": keys["secret"],
        "CORS_ORIGINS": ADDRESS,
        "STORAGE_LINK_BASE": "/storage/v1",
        **copied,
        **mail,
    }
    lines = [
        "# Made by scripts/demo.py for make demo. Git ignores it. Never paste it into a chat.",
        *(f"{name}={value}" for name, value in values.items()),
    ]
    ENV_FILE.parent.mkdir(exist_ok=True)
    fd = os.open(ENV_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    if not copied["OPENAI_API_KEY"]:
        say("Note: .env has no OPENAI_API_KEY, so live uploads will not be read.")
    say(f"Receipts by email: {'on' if all(mail.values()) else 'off'}")
    return values


def prepare_database(values: dict[str, str]) -> None:
    password = values["SPENDPILOT_APP_PASSWORD"]
    # The same restricted role as online: it logs in, owns nothing and skips no security.
    psql(f"""
        do $$ begin
          if not exists (select from pg_roles where rolname = 'spendpilot_app') then
            create role spendpilot_app with login password '{password}';
          else
            alter role spendpilot_app with login password '{password}';
          end if;
        end $$;
    """)
    api_env = {**os.environ, "SPENDPILOT_ENV_FILE": str(ENV_FILE)}
    say("Applying migrations...")
    run(["uv", "run", "--frozen", "alembic", "upgrade", "head"], cwd=ROOT / "apps/api", env=api_env,
        stdout=subprocess.DEVNULL)
    run(["uv", "run", "--frozen", "python", "-m", "app.make_bucket"], cwd=ROOT / "apps/api",
        env=api_env, stdout=subprocess.DEVNULL)


def web_sources_changed() -> bool:
    built = ROOT / "apps/web" / WEB_DIST / "BUILD_ID"
    if not built.exists():
        return True
    since = built.stat().st_mtime
    for folder in ("app", "components", "lib"):
        for path in (ROOT / "apps/web" / folder).rglob("*"):
            if path.is_file() and path.stat().st_mtime > since:
                return True
    for name in ("next.config.ts", "package.json"):
        if (ROOT / "apps/web" / name).stat().st_mtime > since:
            return True
    return (ROOT / "design").exists() and any(
        p.stat().st_mtime > since for p in (ROOT / "design").rglob("*.css")
    )


def build_web() -> None:
    if not web_sources_changed():
        return
    say("Building the web app for production (about a minute)...")
    LOGS.mkdir(parents=True, exist_ok=True)
    with open(LOGS / "build.log", "w") as log:
        result = subprocess.run(
            ["python3", "scripts/web_env.py", "apps/web", "pnpm", "build"],
            cwd=ROOT,
            env={**os.environ, "SPENDPILOT_ENV_FILE": str(ENV_FILE), "NEXT_DIST_DIR": WEB_DIST},
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    if result.returncode != 0:
        sys.exit(f"The web build failed. See {LOGS / 'build.log'}")


# ---- The programs and their supervisor -----------------------------------------------------


def sample_login_password() -> None:
    """Take the sample logins' password from the shell, or ask for it without showing it.

    Enter skips it: the sample people are then there, but nobody can sign in as them.
    """
    if os.environ.get(SAMPLE_LOGIN) or read_env(ENV_FILE).get(SAMPLE_LOGIN):
        return
    if supervisor_pid() is not None or not sys.stdin.isatty():
        return
    import getpass

    typed = getpass.getpass(
        "Password for the three sample logins (Sara, Ali, Hina). Press Enter to skip: "
    )
    if typed:
        os.environ[SAMPLE_LOGIN] = typed  # Only for the programs started below.


def programs() -> dict[str, dict]:
    base = {
        name: value for name, value in os.environ.items() if name != SAMPLE_LOGIN
    } | {"SPENDPILOT_ENV_FILE": str(ENV_FILE)}
    password = {SAMPLE_LOGIN: os.environ[SAMPLE_LOGIN]} if os.environ.get(SAMPLE_LOGIN) else {}
    found = {
        "api": {
            "command": ["uv", "run", "--frozen", "uvicorn", "app.main:create_app", "--factory",
                        "--host", "127.0.0.1", "--port", "8000", "--no-access-log"],
            "cwd": ROOT / "apps/api",
            # Ask uses the model from the API, so it is counted too. make share writes the list.
            "env": {
                **base,
                **SPENDING,
                **password,
                "SIGN_UP_EMAILS_FILE": str(DEMO / "share-emails.txt"),
            },
        },
        "worker": {
            "command": ["uv", "run", "--frozen", "python", "-m", "app.worker"],
            "cwd": ROOT / "apps/api",
            "env": {**base, **SPENDING},
        },
        "web": {
            "command": ["python3", "scripts/web_env.py", "apps/web", "pnpm", "exec", "next",
                        "start", "--hostname", "127.0.0.1", "--port", "8080"],
            "cwd": ROOT,
            "env": {**base, "NEXT_DIST_DIR": WEB_DIST},
        },
    }
    settings = read_env(ENV_FILE)
    if all(settings.get(name) for name in MAIL):
        found["mail"] = {
            "command": ["uv", "run", "--frozen", "python", "-m", "app.mail"],
            "cwd": ROOT / "apps/api",
            "env": base,
        }
    return found


def supervise() -> None:
    """Keep the programs running until told to stop. Runs in the background."""
    LOGS.mkdir(parents=True, exist_ok=True)
    children: dict[str, subprocess.Popen] = {}
    pauses: dict[str, float] = {}
    stopping = False

    def stop(*_: object) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    def launch(name: str, spec: dict) -> None:
        log = open(LOGS / f"{name}.log", "a")
        log.write(f"\n--- started {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
        log.flush()
        children[name] = subprocess.Popen(
            spec["command"], cwd=spec["cwd"], env=spec["env"], stdout=log,
            stderr=subprocess.STDOUT, start_new_session=True,
        )

    specs = programs()
    for name, spec in specs.items():
        launch(name, spec)
    while not stopping:
        time.sleep(1)
        for name, child in list(children.items()):
            if stopping or child.poll() is None:
                continue
            pause = min(pauses.get(name, 2.5) * 2, 60)
            pauses[name] = pause
            with open(LOGS / "supervisor.log", "a") as log:
                log.write(f"{time.strftime('%H:%M:%S')} {name} stopped "
                          f"({child.returncode}); starting it again in {pause:.0f} s\n")
            time.sleep(pause)
            if not stopping:
                launch(name, specs[name])
    for child in children.values():
        try:
            os.killpg(child.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.time() + 10
    for child in children.values():
        try:
            child.wait(max(0.1, deadline - time.time()))
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
    PID_FILE.unlink(missing_ok=True)


def supervisor_pid() -> int | None:
    try:
        pid = int(PID_FILE.read_text())
        os.kill(pid, 0)
        return pid
    except (FileNotFoundError, ValueError, ProcessLookupError, PermissionError):
        return None


def answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            return response.status < 500
    except urllib.error.HTTPError as error:  # 401 from /v1/me still means the API answered
        return error.code < 500
    except Exception:
        return False


def start() -> None:
    start_docker()
    keys = start_supabase()
    values = make_env_file(keys)
    prepare_database(values)
    build_web()
    sample_login_password()
    if supervisor_pid() is None:
        LOGS.mkdir(parents=True, exist_ok=True)
        child = subprocess.Popen(
            [sys.executable, __file__, "supervise"], cwd=ROOT, start_new_session=True,
            stdout=open(LOGS / "supervisor.log", "a"), stderr=subprocess.STDOUT,
        )
        PID_FILE.write_text(str(child.pid))
    say("Waiting for the app to answer...")
    lock_reminder = "Once per Mac restart, run make demo-lock (asks for your Mac password)."
    for _ in range(120):
        if answers(f"{ADDRESS}/v1/me") and answers(f"{ADDRESS}/sign-in"):
            say(f"\nSpendPilot is running at {ADDRESS}\nStop it with: make demo-stop\n"
                f"{lock_reminder}\n")
            return
        time.sleep(1)
    sys.exit(f"The app did not answer in two minutes. See the logs in {LOGS}")


def stop_all() -> None:
    pid = supervisor_pid()
    if pid:
        say("Stopping the web app, API and worker...")
        os.kill(pid, signal.SIGTERM)
        for _ in range(30):
            if supervisor_pid() is None:
                break
            time.sleep(0.5)
    PID_FILE.unlink(missing_ok=True)
    if docker_running():
        say("Stopping the local Supabase. Its data stays for next time...")
        subprocess.run(["supabase", "stop", "--workdir", str(DEMO)], capture_output=True)
    say("Stopped.")


def lock() -> None:
    """Refuse connections from other computers to the database and Supabase's gateway.

    Docker Desktop publishes the local Supabase's ports on every network, and its local keys are
    the same on every Mac. This blocks both ports for everything except this Mac, until restart.
    """
    rule = "block drop in quick on ! lo0 proto tcp to any port { 54321 54322 }\n"
    say("macOS will ask for your Mac password, to change its firewall.")
    subprocess.run(["sudo", "pfctl", "-a", "com.apple/spendpilot-demo", "-f", "-"],
                   input=rule.encode(), check=True)
    subprocess.run(["sudo", "pfctl", "-E"], check=False, capture_output=True)
    say("Done. Other computers can no longer reach the database or Supabase, until the Mac "
        "restarts. The app's own address, port 8080, is unchanged.")


def status() -> None:
    say(f"Supervisor: {'running' if supervisor_pid() else 'stopped'}")
    say(f"App at {ADDRESS}: {'answers' if answers(f'{ADDRESS}/v1/me') else 'no answer'}")


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "start"
    {"start": start, "stop": stop_all, "status": status, "supervise": supervise, "lock": lock}[command]()
