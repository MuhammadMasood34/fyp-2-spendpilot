"""Run a command for the web app with only the NEXT_PUBLIC_ variables from .env.

The one .env file also holds server secrets. Next.js must never see those, so this passes on the
public names only, and removes the private ones if the shell already has them.

Usage: python3 scripts/web_env.py <folder> <command> [arguments]
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = "NEXT_PUBLIC_"


def read(path):
    values = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        if name.startswith("export "):
            name = name[len("export "):].strip()
        values[name] = value.strip().strip("\"'")
    return values


def environment(from_file, current):
    """The public names from .env, plus whatever else the shell has that .env does not name."""
    private = {name for name in from_file if not name.startswith(PUBLIC)}
    result = {name: value for name, value in current.items() if name not in private}
    for name, value in from_file.items():
        if name.startswith(PUBLIC) and value:
            result.setdefault(name, value)
    return result


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    # make demo points this at demo/.env.demo; everything else uses the .env at the top.
    env_file = Path(os.environ.get("SPENDPILOT_ENV_FILE") or ROOT / ".env")
    env = environment(read(env_file), dict(os.environ))
    missing = [
        name
        for name in (
            "NEXT_PUBLIC_SUPABASE_URL",
            "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY",
            "NEXT_PUBLIC_API_URL",
        )
        if not env.get(name)
    ]
    if missing:
        print("The web app needs these in .env: " + ", ".join(missing))
        return 1
    if env["NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"].startswith("sb_secret_"):
        print(
            "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY holds the secret key. That value is sent to "
            "every browser. Use the key that starts with sb_publishable_ instead."
        )
        return 1
    os.chdir(ROOT / argv[1])
    os.execvpe(argv[2], argv[2:], env)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
