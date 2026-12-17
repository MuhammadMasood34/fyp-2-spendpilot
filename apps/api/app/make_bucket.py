"""Creates the private bucket for receipts in the Supabase project from .env. Safe to repeat."""

import sys

from app.config import SetupError, load_settings
from app.storage import BUCKET, Storage, StorageError


def main() -> None:
    try:
        settings = load_settings()
        storage = Storage(settings.supabase_url, settings.supabase_secret_key.get_secret_value())
        outcome = storage.make_bucket()
        private = storage.bucket_is_private()
    except SetupError as problem:
        sys.exit(f"\n{problem}\n")
    except StorageError as problem:
        sys.exit(f"\nSupabase Storage refused: {problem}. Check SUPABASE_SECRET_KEY.\n")
    if not private:
        sys.exit(f"\nThe bucket {BUCKET} is public. Make it private in Supabase.\n")
    print(f"The private bucket {BUCKET} is {'ready' if outcome == 'created' else 'in order'}.")


if __name__ == "__main__":
    main()
