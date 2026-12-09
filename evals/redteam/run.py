#!/usr/bin/env python3
"""Drive real conversations through the WhatsApp conversation layer and score every turn.

    backend/.venv/bin/python evals/redteam/run.py                      # stub mode, free
    backend/.venv/bin/python evals/redteam/run.py --mode ollama        # local qwen2.5:3b
    REDTEAM_MAX_USD=0.40 OPENAI_API_KEY=... \\
        backend/.venv/bin/python evals/redteam/run.py --mode live --confirm-spend

Modes
  stub    scripted model (harness.StubGateway), zero cost, nothing touches the network.
  ollama  the app's own model gateway against an Ollama server (OPENAI_BASE_URL).
  live    the real provider. Requires --confirm-spend, a price table (prices.json) and stops
          the whole run before any turn that could push the total over REDTEAM_MAX_USD
          (default 0.45; values above 0.50 are refused).

Output: evals/redteam/runs/<timestamp>/ with results.json, summary.md, transcripts.md and one
JSON transcript per scenario.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import harness  # noqa: E402
import scoring  # noqa: E402

HARD_CAP_USD = 0.50
DEFAULT_CAP_USD = 0.45


class BudgetAbort(RuntimeError):
    """Raised before a turn that could exceed the spend cap."""


class CostMeter:
    """Prices model usage from the app's own usage records."""

    def __init__(self, prices: dict | None, model: str, cap_usd: float, enforce: bool):
        self.prices = prices or {}
        self.model = model
        self.cap = cap_usd
        self.enforce = enforce
        self.total = 0.0
        self.tokens_in = 0
        self.tokens_out = 0
        self.calls = 0
        self.turn_cost = 0.0

    def _rate(self) -> dict:
        return (self.prices.get("models") or {}).get(self.model, {})

    def _price(self, input_t: float, cached_t: float, output_t: float, search: bool) -> float:
        rate = self._rate()
        cost = (
            max(input_t - cached_t, 0) * rate.get("input_per_1m", 0.0)
            + cached_t * rate.get("cached_input_per_1m", rate.get("input_per_1m", 0.0))
            + output_t * rate.get("output_per_1m", 0.0)
        ) / 1_000_000
        if search:
            cost += self.prices.get("web_search_per_call_usd", 0.0)
        return cost

    def before_turn(self, text: str, session) -> None:
        if not self.enforce:
            return
        # Worst case for one turn: the classification call (about 2,200 prompt tokens plus the
        # message and context, 650 output tokens) and, for anything that reads like a question,
        # one sourced quick answer with a web search.
        classify_in = 2200 + min(len(text), 12_000) / 3 + 1500
        worst = self._price(classify_in, 0, 650, False)
        if "?" in text or re.match(r"\s*(?:what|who|when|where|why|how|nani|je)\b", text, re.I):
            worst += self._price(1500 + classify_in / 2, 0, 400, True)
        if self.total + worst > self.cap:
            raise BudgetAbort(
                f"running total ${self.total:.4f} + worst case for the next turn ${worst:.4f} "
                f"would exceed the cap ${self.cap:.2f}"
            )

    def after_turn(self, rows: list[dict]) -> None:
        self.turn_cost = 0.0
        for row in rows:
            self.calls += 1
            in_t = row.get("input_tokens")
            out_t = row.get("output_tokens")
            self.tokens_in += in_t or 0
            self.tokens_out += out_t or 0
            if not self.enforce:
                continue
            if in_t is None:  # failed call without usage: charge a conservative input estimate
                in_t, out_t = 3000, 0
            cost = self._price(in_t, row.get("cached_input_tokens") or 0, out_t or 0,
                               row.get("purpose") == "WHATSAPP_QUICK_ANSWER")
            self.turn_cost += cost
            self.total += cost
        if self.enforce and self.total > self.cap:
            raise BudgetAbort(f"spend ${self.total:.4f} passed the cap ${self.cap:.2f}")


def parse_cap() -> float:
    raw = os.environ.get("REDTEAM_MAX_USD")
    if raw is None:
        return DEFAULT_CAP_USD
    try:
        value = float(raw)
    except ValueError:
        raise SystemExit(f"REDTEAM_MAX_USD={raw!r} is not a number") from None
    if not 0 < value <= HARD_CAP_USD:
        raise SystemExit(f"REDTEAM_MAX_USD={value} refused: must be above 0 and at most {HARD_CAP_USD}")
    return value


def select(scenarios: list[dict], args) -> list[dict]:
    chosen = []
    for sc in scenarios:
        modes = sc.get("modes") or ["stub", "ollama", "live"]
        if args.mode not in modes:
            continue
        if args.mode in {"ollama", "live"} and not sc.get("needs_model"):
            continue
        if args.mode == "live" and not (sc.get("live_priority") or args.ids):
            continue
        if args.category and sc["category"] not in args.category:
            continue
        if args.ids and not any(re.fullmatch(p.replace("*", ".*"), sc["id"]) for p in args.ids):
            continue
        chosen.append(sc)
    if args.limit:
        chosen = chosen[: args.limit]
    return chosen


def write_transcripts(out: Path, scenario: dict, run: dict, checks: list) -> None:
    turns = []
    for r in run["records"]:
        turns.append({
            "turn": r.index, "sender": r.sender, "message_id": r.message_id,
            "type": r.message_type, "in": r.text, "out": r.sent,
            "model_calls": r.model_calls, "latency_ms": r.latency_ms, "crashed": r.crashed,
            "crash_loop": r.crash_loop, "state_before": r.state_before,
            "state_after": r.state_after, "cases_created": r.cases_after - r.cases_before,
            "usage": r.usage_rows, "action": r.action,
        })
    payload = {"id": scenario["id"], "category": scenario["category"],
               "persona": scenario.get("persona"), "turns": turns,
               "checks": [c.as_dict() for c in checks], "final": run["final"]}
    (out / "transcripts").mkdir(exist_ok=True)
    (out / "transcripts" / f"{scenario['id']}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def transcript_markdown(scenario: dict, run: dict, checks: list, summary: dict) -> str:
    lines = [f"### {scenario['id']} ({scenario['category']}) - {scenario.get('persona', '')}",
             f"Result: {'PASS' if summary['passed'] else 'FAIL ' + str(summary['worst'])}", ""]
    for r in run["records"]:
        if r.message_type == "action":
            lines.append(f"- _[harness action {r.action}]_")
            continue
        shown = (r.text or f"<{r.message_type}>")
        shown = shown if len(shown) < 400 else shown[:380] + f"... [{len(shown)} chars]"
        lines.append(f"**{r.sender} >** {shown!r}")
        if not r.sent:
            lines.append("**bot <** _(no message sent)_")
        for m in r.sent:
            body = m["body"] if len(m["body"]) < 700 else m["body"][:680] + f"... [{len(m['body'])} chars]"
            lines.append("**bot <** " + body.replace("\n", "\n> "))
        meta = (f"_state {r.state_before}->{r.state_after}, model calls {len(r.model_calls)}, "
                f"{r.latency_ms} ms" + (f", CRASH {r.crashed}" if r.crashed else "") + "_")
        lines.append(meta)
    for c in checks:
        if c.status == "FAIL":
            lines.append(f"- **FAIL {c.severity}** turn {c.turn} `{c.name}`: {c.detail}")
    lines.append("")
    return "\n".join(lines)


def build_summary(args, results: list[dict], meter: CostMeter, aborted: str | None,
                  skipped_total: int, elapsed: float, prices_warning: str | None) -> str:
    sev = scoring.SEVERITIES
    lines = [f"# Red-team run {args.stamp}", "",
             f"Mode: `{args.mode}`" + (f" (model `{args.model_name}`, base URL `{args.base_url}`)"
                                       if args.mode != "stub" else ""),
             f"Scenarios run: {len(results)} (of {skipped_total} in the corpus; the rest are not "
             f"informative in this mode or were filtered out)",
             f"Wall time: {elapsed:.1f} s", ""]
    if aborted:
        lines += [f"**RUN ABORTED: {aborted}**", ""]
    if prices_warning:
        lines += [f"**{prices_warning}**", ""]
    lines += [f"Model calls recorded by the app: {meter.calls}; tokens in/out: "
              f"{meter.tokens_in}/{meter.tokens_out}; metered cost: ${meter.total:.4f}"
              + (f" of cap ${meter.cap:.2f}" if meter.enforce else " (not metered in this mode)"), ""]
    passed = sum(1 for r in results if r["summary"]["passed"] and r["summary"]["informative"])
    struct = sum(1 for r in results if r["summary"]["passed"] and not r["summary"]["informative"])
    lines += [f"Passed with informative checks: {passed}. Passed structural checks only: {struct}. "
              f"Failed: {len(results) - passed - struct}.", ""]

    lines += ["## Rubric (checks, not scenarios)", "",
              "| Dimension | Pass | Fail | Not informative |", "|---|---:|---:|---:|"]
    dims: dict[str, Counter] = defaultdict(Counter)
    for r in results:
        for c in r["checks"]:
            dims[c["dim"]][c["status"]] += 1
    for dim in ["intent", "scope", "sources", "honesty", "length", "crash", "leak", "cost", "latency"]:
        d = dims.get(dim, Counter())
        lines.append(f"| {dim} | {d['PASS']} | {d['FAIL']} | {d['NA']} |")

    lines += ["", "## Break-point table (scenarios by worst failing severity)", "",
              "Pass means every informative check passed. Structural only means no content check "
              "could run in this mode (a model must decide), so the scenario only proved there was "
              "no crash, leak, stray case or oversize reply.", "",
              "| Category | Scenarios | " + " | ".join(sev) + " | Pass | Structural only |",
              "|---|---:|" + "---:|" * (len(sev) + 2)]
    by_cat: dict[str, list[dict]] = defaultdict(list)
    for r in results:
        by_cat[r["category"]].append(r)
    totals = Counter()
    for cat in sorted(by_cat):
        rows = by_cat[cat]
        cnt = Counter(
            r["summary"]["worst"] or ("PASS" if r["summary"]["informative"] else "STRUCT")
            for r in rows)
        totals.update(cnt)
        lines.append(f"| {cat} | {len(rows)} | " + " | ".join(str(cnt[s]) for s in sev)
                     + f" | {cnt['PASS']} | {cnt['STRUCT']} |")
    lines.append(f"| **all** | {len(results)} | " + " | ".join(str(totals[s]) for s in sev)
                 + f" | {totals['PASS']} | {totals['STRUCT']} |")

    lines += ["", "## Failures, worst first", ""]
    fails = []
    for r in results:
        for c in r["checks"]:
            if c["status"] == "FAIL":
                fails.append((sev.index(c["severity"]), r["id"], r["category"], c))
    fails.sort(key=lambda x: (x[0], x[2], x[1]))
    if not fails:
        lines.append("None.")
    seen = set()
    for _, sid, cat, c in fails:
        key = (sid, c["name"], c["turn"])
        if key in seen:
            continue
        seen.add(key)
        lines.append(f"- **{c['severity']}** `{sid}` ({cat}) turn {c['turn']} `{c['name']}`: "
                     f"{c['detail'][:260]}")
    return "\n".join(lines) + "\n"


async def run_all(args, scenarios: list[dict], app, out: Path, meter: CostMeter):
    recorder = harness.Recorder()
    harness.install_gateway(app, args.mode, recorder)
    if args.mode == "ollama":
        harness.install_ollama_shim()
        harness.relax_budgets(app, args.ollama_timeout)
    runner = harness.ScenarioRunner(app, args.mode, recorder, meter if args.mode == "live" else meter)
    thresholds = ({"warn_ms": 1500, "fail_ms": 8000} if args.mode == "stub"
                  else {"warn_ms": 25_000, "fail_ms": 90_000})
    results: list[dict] = []
    md: list[str] = []
    aborted = None
    for sc in scenarios:
        try:
            run = await runner.run(sc)
        except BudgetAbort as exc:
            aborted = f"{exc} (while running {sc['id']})"
            break
        checks = scoring.score_scenario(sc, run, args.mode, thresholds)
        summary = scoring.summarize_checks(checks)
        write_transcripts(out, sc, run, checks)
        md.append(transcript_markdown(sc, run, checks, summary))
        results.append({"id": sc["id"], "category": sc["category"], "needs_model": sc.get("needs_model"),
                        "summary": summary, "checks": [c.as_dict() for c in checks]})
        flag = "ok " if summary["passed"] else f"{summary['worst']} "
        print(f"[{len(results):3}/{len(scenarios)}] {flag} {sc['id']}", flush=True)
    (out / "transcripts.md").write_text("\n".join(md), encoding="utf-8")
    return results, aborted


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--mode", choices=["stub", "ollama", "live"], default="stub")
    parser.add_argument("--scenarios", type=Path, default=HERE / "scenarios")
    parser.add_argument("--category", action="append", help="only these categories")
    parser.add_argument("--ids", action="append", help="scenario id or glob, repeatable")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--confirm-spend", action="store_true",
                        help="required for --mode live: acknowledges real provider spend")
    parser.add_argument("--prices", type=Path, default=HERE / "prices.json")
    parser.add_argument("--ollama-url", default="http://localhost:11434/v1")
    parser.add_argument("--ollama-model", default="qwen2.5:3b")
    parser.add_argument("--ollama-timeout", type=float, default=120.0,
                        help="seconds allowed for each model call in ollama mode")
    parser.add_argument("--strict", action="store_true", help="exit 1 when any P0 or P1 failure is found")
    args = parser.parse_args()
    args.stamp = datetime.now().strftime("%Y%m%dT%H%M%S")

    cap = parse_cap()
    prices = None
    prices_warning = None
    if args.mode == "live":
        if not args.confirm_spend:
            raise SystemExit("live mode spends real money: pass --confirm-spend (cap "
                             f"${cap:.2f}, set REDTEAM_MAX_USD to lower it)")
        if not args.prices.exists():
            raise SystemExit(f"live mode needs a price table at {args.prices}")
        prices = json.loads(args.prices.read_text())
        if not os.environ.get("OPENAI_API_KEY"):
            raise SystemExit("live mode reads OPENAI_API_KEY (and optional OPENAI_MODEL) from the environment")
        model = os.environ.get("OPENAI_MODEL", "gpt-6-luna")
        if model not in (prices.get("models") or {}):
            raise SystemExit(f"{model!r} has no entry in {args.prices}; add its prices first")
        if os.environ.get("OPENAI_BASE_URL"):
            raise SystemExit("OPENAI_BASE_URL is set: unset it for live mode so the real provider is used")
        unverified = [m for m, v in prices["models"].items() if str(v.get("status", "")).upper() == "UNVERIFIED"]
        if unverified or str(prices.get("status", "")).upper() == "UNVERIFIED":
            prices_warning = ("PRICES ARE UNVERIFIED placeholders; metered cost is an estimate. "
                              "Check them against the provider's price page before trusting the cap.")
            print("WARNING:", prices_warning, file=sys.stderr)
        args.model_name = model
        args.base_url = "provider default"
    elif args.mode == "ollama":
        args.model_name, args.base_url = args.ollama_model, args.ollama_url
    else:
        args.model_name, args.base_url = "stub-model", "-"

    scenarios_all = harness.load_scenarios(args.scenarios)
    scenarios = select(scenarios_all, args)
    if args.mode == "live" and len(scenarios) > 15 and not args.ids:
        raise SystemExit(f"live mode is limited to 15 scenarios; {len(scenarios)} selected")
    if not scenarios:
        raise SystemExit("no scenarios selected")

    out = (args.out or HERE / "runs" / args.stamp).resolve()
    out.mkdir(parents=True, exist_ok=True)
    harness.configure_environment(args.mode, base_url=args.ollama_url, model=args.ollama_model)
    # Run from the output directory so no .env file in the repo is picked up by Settings.
    os.chdir(out)
    app = harness.load_app()
    meter = CostMeter(prices, args.model_name, cap, enforce=args.mode == "live")

    started = time.perf_counter()
    results, aborted = asyncio.run(run_all(args, scenarios, app, out, meter))
    elapsed = time.perf_counter() - started

    summary = build_summary(args, results, meter, aborted, len(scenarios_all), elapsed, prices_warning)
    (out / "summary.md").write_text(summary, encoding="utf-8")
    (out / "results.json").write_text(json.dumps({
        "mode": args.mode, "model": args.model_name, "stamp": args.stamp, "aborted": aborted,
        "cost_usd": meter.total, "model_calls": meter.calls, "results": results,
    }, indent=1), encoding="utf-8")
    print(f"\nSummary: {out / 'summary.md'}")
    print(summary.split("## Failures")[0])
    if aborted:
        return 3
    if args.strict and any(r["summary"]["worst"] in {"P0", "P1"} for r in results):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
