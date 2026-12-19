"""Share the demo by one public link, with Tailscale Funnel.

    make share EMAILS="ali@example.com,sara@example.com"   # start, and who may sign up
    make share-stop                                          # take the link down

Only the app's own port, 8080, is published: the web app, which passes /v1 to the API and sign-in
to Supabase. The database and Supabase's gateway are never published (see make demo-lock).

Only the emails listed may sign up. They are kept in demo/share-emails.txt, which git ignores, and
the API reads it when someone new arrives, so changing the list needs no restart. Accounts that
already exist keep working. make share-stop takes the link down and removes the list.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EMAILS_FILE = ROOT / "demo" / "share-emails.txt"
PORT = "8080"
APP = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
EMAIL = re.compile(r"^[^@\s,]+@[^@\s,]+\.[^@\s,]+$")
STEPS = """Tailscale is not installed, or not signed in. Once, on this Mac:
  1. Install it: https://tailscale.com/download/mac (or: brew install --cask tailscale)
  2. Open Tailscale from Applications and sign in.
  3. In the admin page (https://login.tailscale.com/admin/dns) turn on MagicDNS and HTTPS.
  4. Run make share again. The first time, it prints a link to allow Funnel for this Mac:
     open it, press Allow, and run make share once more."""


def say(message: str) -> None:
    print(message, flush=True)


def tailscale() -> str:
    found = shutil.which("tailscale") or (APP if Path(APP).exists() else None)
    if not found:
        sys.exit(STEPS)
    return found


def address(cli: str) -> str:
    done = subprocess.run([cli, "status", "--json"], capture_output=True, text=True)
    if done.returncode != 0:
        sys.exit(STEPS)
    name = (json.loads(done.stdout).get("Self") or {}).get("DNSName", "").rstrip(".")
    if not name:
        sys.exit(STEPS)
    return f"https://{name}"


def write_emails(text: str) -> list[str]:
    emails = sorted({item.strip().lower() for item in text.split(",") if item.strip()})
    wrong = [item for item in emails if not EMAIL.match(item)]
    if wrong:
        sys.exit(f"These don't look like emails: {', '.join(wrong)}")
    fd = os.open(EMAILS_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write("# Who may sign up through make share. One email a line.\n")
        handle.write("".join(f"{email}\n" for email in emails))
    return emails


def kept_emails() -> list[str]:
    if not EMAILS_FILE.is_file():
        return []
    lines = EMAILS_FILE.read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.startswith("#")]


def start() -> None:
    given = os.environ.get("EMAILS", "").strip()
    if not given and not kept_emails():
        sys.exit('Say who may sign up: make share EMAILS="ali@example.com,sara@example.com"')
    cli = tailscale()
    link = address(cli)
    # The list is saved before the link opens, so nobody else can sign up in between.
    emails = write_emails(given) if given else kept_emails()
    if not emails or not EMAILS_FILE.is_file():
        sys.exit("The list of emails could not be saved, so nothing was shared.")
    done = subprocess.run([cli, "funnel", "--bg", PORT], capture_output=True, text=True)
    if done.returncode != 0:
        say((done.stdout + done.stderr).strip())
        sys.exit("Funnel did not start. If a link to allow it is shown above, open it, then run "
                 "make share again.")
    say(f"\nShared at {link}\nOnly these emails may sign up: {', '.join(emails)}")
    say("Make sure make demo is running. Take the link down with: make share-stop\n")


def stop() -> None:
    cli = shutil.which("tailscale") or (APP if Path(APP).exists() else None)
    if cli:
        subprocess.run([cli, "funnel", "--https=443", "off"], capture_output=True)
        subprocess.run([cli, "funnel", "reset"], capture_output=True)
    EMAILS_FILE.unlink(missing_ok=True)
    say("The public link is down. The app still runs on this Mac at http://localhost:8080.")


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "start"
    {"start": start, "stop": stop}[command]()
