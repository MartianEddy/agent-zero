"""Re-run the account-ownership backfill for WhatsApp cases (safe to repeat).

Migration 0026 moves existing WhatsApp cases, conversations and preferences from the old
shared owner to each sender's account. Code that was still running during the deploy can
write a few more rows under the old owner; this moves them too. It changes nothing when
there is nothing left to move.

    python -m app.db.backfill_account_owners
"""

import importlib.util
import logging
from pathlib import Path

from sqlalchemy import create_engine

from app.core.config import get_settings

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "migrations"
    / "versions"
    / "0026_account_owned_whatsapp_cases.py"
)


def main() -> dict[str, int]:
    spec = importlib.util.spec_from_file_location("backfill_0026", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    engine = create_engine(get_settings().database_url)
    with engine.begin() as connection:
        counters = module.backfill(connection)
    logging.getLogger(__name__).info("account owner backfill: %s", counters)
    return counters


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(main())
