#!/usr/bin/env python3
"""Compare confidence_vectors.json with backend/app/modules/investigations/confidence.py.

Imports the pure scoring module only (no DB, no network).

    PYTHONPATH=backend backend/.venv/bin/python evals/calibration/crosscheck_backend.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from app.modules.investigations.confidence import score_confidence
from app.modules.investigations.verdict_policy import EvidenceSignal, assess_verdict

vectors = json.loads((Path(__file__).parent / "confidence_vectors.json").read_text())
bad = 0
for v in vectors:
    sig = [EvidenceSignal(i["id"], i["stance"], i["tier"], i["group"], True, i["fits"], i["stale"]) for i in v["items"]]
    d = score_confidence(v["claim_type"], v["verdict"], sig, confidence_label=v["confidence_label"])
    e = v["expected"]
    got = (d.score, d.p_true if d.p_true is None else round(d.p_true, 2), list(d.interval) if d.interval else None)
    want = (e["score"], e["p_true"] if e["score"] is not None else None, e["interval"] if e["score"] is not None else None)
    ok = got == want
    derived = assess_verdict(v["claim_type"], v["verdict"], sig).confidence
    flag = "" if derived == v["confidence_label"] else f"  [policy label would be {derived}]"
    print(("ok   " if ok else "DIFF ") + v["name"] + ("" if ok else f"\n     backend={got}\n     ref    ={want}") + flag)
    bad += not ok
print(f"{len(vectors) - bad}/{len(vectors)} vectors agree with the backend")
sys.exit(1 if bad else 0)
