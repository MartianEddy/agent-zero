#!/usr/bin/env python3
"""CI-style gate: run the whole corpus in stub mode and fail on any P0 or P1.

    backend/.venv/bin/python evals/redteam/gate.py [--out DIR] [--ids GLOB] [--category NAME]

Stub mode only (free, no network, no model). Exit codes: 0 no P0/P1, 1 at least one P0/P1,
2 the run itself failed (crash, bad output). Prints one summary line, then the P0/P1 scenario ids.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=None, help="run output directory")
    parser.add_argument("--ids", action="append")
    parser.add_argument("--category", action="append")
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix="redteam-gate-"))
    cmd = [sys.executable, str(HERE / "run.py"), "--mode", "stub", "--out", str(out)]
    for item in args.ids or []:
        cmd += ["--ids", item]
    for item in args.category or []:
        cmd += ["--category", item]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    results_path = out / "results.json"
    if proc.returncode not in {0, 1} or not results_path.exists():
        print(f"REDTEAM GATE ERROR: run.py exited {proc.returncode}\n{proc.stderr[-800:]}")
        return 2
    results = json.loads(results_path.read_text(encoding="utf-8"))["results"]
    counts = {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
    blocking = []
    for r in results:
        worst = r["summary"].get("worst")
        if worst in counts:
            counts[worst] += 1
        if worst in {"P0", "P1"}:
            blocking.append((worst, r["id"]))
    status = "FAIL" if blocking else "PASS"
    print(f"REDTEAM GATE {status}: {len(results)} scenarios (stub), P0={counts['P0']} P1={counts['P1']} "
          f"P2={counts['P2']} P3={counts['P3']}; report {out}/summary.md")
    for worst, sid in sorted(blocking):
        print(f"  {worst} {sid}")
    return 1 if blocking else 0


if __name__ == "__main__":
    raise SystemExit(main())
