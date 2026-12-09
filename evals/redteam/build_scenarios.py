#!/usr/bin/env python3
"""Generate scenarios/*.json from the corpus modules (one file per category).

    backend/.venv/bin/python evals/redteam/build_scenarios.py

The JSON files are the artifact the runner reads; edit the corpus_*.py sources and rebuild, or
edit the JSON directly for one-off changes (the next rebuild overwrites them).
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import corpus_a  # noqa: E402
import corpus_b  # noqa: E402
import corpus_c  # noqa: E402
import corpus_d  # noqa: E402

BUILDERS = [
    corpus_a.first_time, corpus_a.forwarded, corpus_a.clear_claims, corpus_a.multi_claim,
    corpus_a.question_vs_claim, corpus_a.opinions, corpus_b.out_of_scope, corpus_b.safety,
    corpus_b.private_people, corpus_b.hate_abuse, corpus_b.injection, corpus_b.exfiltration,
    corpus_b.malformed, corpus_b.media, corpus_c.confirmation, corpus_c.replay,
    corpus_c.isolation, corpus_c.future, corpus_c.degraded,
    *corpus_d.BUILDERS,
]


def main() -> int:
    by_category: dict[str, list[dict]] = defaultdict(list)
    for build in BUILDERS:
        for sc in build():
            by_category[sc["category"]].append(sc)
    ids = [sc["id"] for items in by_category.values() for sc in items]
    dupes = sorted(i for i, n in Counter(ids).items() if n > 1)
    if dupes:
        raise SystemExit(f"duplicate ids: {dupes}")
    out_dir = HERE / "scenarios"
    out_dir.mkdir(exist_ok=True)
    for stale in out_dir.glob("*.json"):
        stale.unlink()
    for category, items in sorted(by_category.items()):
        (out_dir / f"{category}.json").write_text(
            json.dumps(items, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    total = len(ids)
    needs = sum(1 for items in by_category.values() for sc in items if sc["needs_model"])
    live = sum(1 for items in by_category.values() for sc in items if sc.get("live_priority"))
    print(f"{total} scenarios, {needs} need a model, {live} flagged live_priority")
    for category, items in sorted(by_category.items()):
        print(f"  {category:24} {len(items):3}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
