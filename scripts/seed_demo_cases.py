#!/usr/bin/env python3
"""Seed demo cases for the case graph into a LOCAL or throwaway database.

Creates 4 related finished cases (same Central Bank notice, same claim, minutes apart, so the
graph shows one cluster and a claim burst) and 2 unrelated finished cases, all owned by ONE
account. Each case's submission carries ``source_metadata = {"demo": true, ...}``.

    python scripts/seed_demo_cases.py --database-url postgresql+psycopg://u:p@localhost/db \
        --owner-id 5b1c0a52-0000-0000-0000-000000000001 [--dry-run]

Refuses to run unless the database host is localhost or 127.0.0.1, or you pass
--i-know-this-is-not-production. The owner user is created if missing. Running twice does not
duplicate demo cases (existing demo cases of that owner are detected by their metadata).
Run from the repository root with the backend virtualenv (it imports ``backend/app``).
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

LOCAL_HOSTS = {"localhost", "127.0.0.1"}
CLAIM = "Central Bank of Kenya has banned mobile loans from Safaricom this week"
NOTICE = "https://www.cbk.go.ke/notice/12"

# (claim text, source urls, verdict, minutes after the first case)
DEMO_CASES: list[tuple[str, list[str], str, int]] = [
    (CLAIM, [NOTICE], "CONTRADICTED", 0),
    ("Is it true " + CLAIM, ["https://cbk.go.ke/notice/12?utm_source=wa"], "CONTRADICTED", 12),
    (CLAIM + ".", [NOTICE, "https://www.nation.africa/business/cbk-loans"], "CONTRADICTED", 25),
    ("Fact check: " + CLAIM, ["https://cbk.go.ke/notice/12"], "CONTRADICTED", 40),
    ("Marathon in Kisumu moved to March", ["https://example.org/kisumu-run"], "SUPPORTED", 300),
    ("New Nairobi expressway toll opens Monday", ["https://example.org/toll"], "UNVERIFIED", 600),
]


def host_of(database_url: str) -> str:
    from sqlalchemy.engine import make_url

    return (make_url(database_url).host or "").lower()


def is_local(database_url: str) -> bool:
    return host_of(database_url) in LOCAL_HOSTS


def redacted(database_url: str) -> str:
    from sqlalchemy.engine import make_url

    return make_url(database_url).render_as_string(hide_password=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--database-url", required=True)
    ap.add_argument(
        "--owner-id", required=True, type=UUID, help="the account (users.id) that owns the cases"
    )
    ap.add_argument(
        "--dry-run", action="store_true", help="print what would be created, write nothing"
    )
    ap.add_argument(
        "--i-know-this-is-not-production",
        action="store_true",
        help="allow a database whose host is not localhost or 127.0.0.1",
    )
    return ap.parse_args(argv)


def seed(session, owner_id: UUID, *, now: datetime | None = None) -> list[str]:
    """Create the demo cases for ``owner_id``; returns the new references. Idempotent."""
    from sqlalchemy import select

    from app.domain.investigation import Channel, InputType, InvestigationStatus
    from app.modules.investigations import models

    base = (now or datetime.now(UTC)) - timedelta(hours=12)
    if session.get(models.User, owner_id) is None:
        session.add(models.User(id=owner_id, external_subject=f"demo-{owner_id}"))
        session.flush()
    already = {
        s.source_metadata.get("demo_key")
        for s in session.scalars(
            select(models.Submission)
            .join(
                models.Investigation, models.Investigation.id == models.Submission.investigation_id
            )
            .where(models.Investigation.owner_id == owner_id)
        )
        if isinstance(s.source_metadata, dict) and s.source_metadata.get("demo")
    }
    created: list[str] = []
    for index, (text, urls, verdict, minutes) in enumerate(DEMO_CASES):
        key = f"graph-demo-{index}"
        if key in already:
            continue
        when = base + timedelta(minutes=minutes)
        inv = models.Investigation(
            id=uuid4(),
            reference=f"DEMO-{uuid4().hex[:10].upper()}",
            owner_id=owner_id,
            channel=Channel.WEB,
            input_type=InputType.TEXT,
            status=InvestigationStatus.COMPLETE,
            current_stage="COMPLETE",
            created_at=when,
        )
        session.add(inv)
        session.flush()
        session.add(
            models.Submission(
                investigation_id=inv.id,
                channel=Channel.WEB,
                input_type=InputType.TEXT,
                original_text=text,
                received_at=when,
                source_metadata={"demo": True, "demo_key": key, "seeded_by": "seed_demo_cases.py"},
            )
        )
        claim = models.Claim(investigation_id=inv.id, text=text, normalized_text=text.lower())
        session.add(claim)
        session.flush()
        for url in urls:
            session.add(models.Source(investigation_id=inv.id, url=url))
        session.add(
            models.Finding(
                investigation_id=inv.id,
                claim_id=claim.id,
                status=verdict,
                statement="Demo case. Not a real investigation.",
            )
        )
        created.append(inv.reference)
    session.flush()
    return created


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not is_local(args.database_url) and not args.i_know_this_is_not_production:
        print(
            f"Refusing: database host {host_of(args.database_url) or '(none)'!r} is not localhost "
            "or 127.0.0.1. Pass --i-know-this-is-not-production only for a throwaway database.",
            file=sys.stderr,
        )
        return 2
    print(f"Database: {redacted(args.database_url)}\nOwner:    {args.owner_id}")
    if args.dry_run:
        print("Dry run. Would create (4 related + 2 unrelated, all marked demo):")
        for i, (text, _urls, verdict, minutes) in enumerate(DEMO_CASES):
            kind = "[related]  " if i < 4 else "[unrelated]"
            print(f"  {kind:<11} +{minutes:>3} min  {verdict:<12} {text}")
        return 0
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    engine = create_engine(args.database_url)
    with Session(engine) as session:
        refs = seed(session, args.owner_id)
        session.commit()
    print(f"Created {len(refs)} demo cases: {', '.join(refs) or '(already present)'}")
    print("Now rebuild the graph for this account (POST /api/v1/graph/rebuild).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
