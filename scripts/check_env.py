"""Report which variables in .env are set or missing. Never prints a value.

Usage: python3 scripts/check_env.py

Works with the Python that ships with macOS, so it runs before anything is installed.
Exits with 1 when a needed variable is missing.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Variable names by the phase that first needs them.
NEEDED = {
    "Phase 0": [
        "NEXT_PUBLIC_SUPABASE_URL",
        "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY",
        "NEXT_PUBLIC_API_URL",
        "DATABASE_URL",
        "MIGRATION_DATABASE_URL",
        "SUPABASE_SECRET_KEY",
        "CORS_ORIGINS",
    ],
    "Phase 1": [
        "LLM_PROVIDER",
        "LLM_READER_MODEL",
        "LLM_STRONG_MODEL",
        "OPENAI_API_KEY",
        "LLM_MONTHLY_LIMIT_USD",
    ],
}


def names_with_values(path):
    """Return the names that have a non-empty value. The values are discarded here."""
    found = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        if name.startswith("export "):
            name = name[len("export "):].strip()
        value = value.strip()
        if value.startswith("#"):
            value = ""
        if value.strip("\"'").strip():
            found.add(name)
        else:
            found.discard(name)
    return found


def main(argv):
    path = Path(argv[1]) if len(argv) > 1 else ROOT / ".env"
    if not path.exists():
        print("No .env file yet. Create it with: cp .env.example .env")
        return 1

    found = names_with_values(path)
    for phase, names in NEEDED.items():
        print(phase)
        for name in names:
            print("  {:<8} {}".format("set" if name in found else "MISSING", name))

    needed = [name for names in NEEDED.values() for name in names]
    missing = [name for name in needed if name not in found]
    print()
    if missing:
        print("{} of {} variables missing.".format(len(missing), len(needed)))
        return 1
    print("Every variable is set. This does not check that the values are correct. Run make doctor.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
