"""Single source for the Agent Zero v2 work streams.

Writes, next to this file:
  agent-zero-v2.orchestration.json   a SEOS orchestration manifest (schema v1), for
                                     `seos orchestrate plan`
  work-packages.md                   the same work streams in human-readable form

Run:  python3 docs/engineering/agents/generate.py
Validate: python3 docs/engineering/agents/generate.py --validate   (needs jsonschema)
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
CHANGE_ID = "agent-zero-v2"
PYTEST = "backend/.venv/bin/pytest"
RUFF = "backend/.venv/bin/ruff check"

COMMON_PROHIBITED = [".sinaps/**", "backend/migrations/versions/00[0-2][0-7]_*.py", ".env*"]

ARTIFACTS = {
    "plan": ("document", "docs/product/agent-zero-v2-vision-and-plan.md"),
    "arch": ("architecture", "docs/architecture/blueprint-v2.md"),
    "data": ("architecture", "docs/architecture/data-model-v2.md"),
    "api": ("api_contract", "docs/architecture/api-design-v2.md"),
    "algo": ("document", "docs/architecture/algorithms/algorithms-v2.md"),
    "sec": ("document", "docs/architecture/security-privacy-v2.md"),
    "ux": ("document", "docs/ux/human-centered-design-v2.md"),
    "adr13": ("decision", "docs/decisions/ADR-013-provider-layer-and-model-independence.md"),
    "ident": ("architecture", "docs/architecture/identity-and-services.md"),
    "redteam": ("document", "docs/engineering/plans/break-testing-and-hardening.md"),
}


def art(*keys):
    return [{"kind": ARTIFACTS[k][0], "path": ARTIFACTS[k][1]} for k in keys]


def ws(
    id_, role, objective, acceptance, tests, owned, shared=(), deps=(), artifacts=(), blockers=()
):
    return {
        "id": id_,
        "role": role,
        "assignee": f"agent:{id_}",
        "objective": objective,
        "acceptance": acceptance,
        "required_tests": tests,
        "authority": {
            "may_edit_owned_paths": True,
            "may_change_scope": False,
            "may_merge": False,
            "may_modify_seos_state": False,
        },
        "status": "PENDING",
        "blockers": [
            {"id": b[0], "reason": b[1], "blocks_stages": ["BUILD"]} for b in blockers
        ],
        "branch": None,
        "worktree": None,
        "base_commit": None,
        "dependencies": [
            {"workstream_id": d, "satisfied_by": "INTEGRATED"} for d in deps
        ],
        "owned_paths": list(owned),
        "shared_paths": list(shared),
        "prohibited_paths": COMMON_PROHIBITED,
        "context_packet": None,
        "handoff": None,
        "relevant_artifacts": art("plan", *artifacts),
        "review": {"status": "PENDING"},
        "review_history": [],
        "integration": {"status": "NOT_INTEGRATED"},
    }


WORKSTREAMS = [
    ws(
        "platform-live-proof",
        "Platform engineer",
        "Prove the system works live: back up, resume production, apply migrations 0023 to 0027, "
        "run one real case end to end on web and WhatsApp, and confirm the worker credential fix.",
        [
            "A database backup exists and a restore was rehearsed on a throwaway database",
            "Migrations 0023 to 0027 applied on production, then python -m app.db.backfill_account_owners run once",
            "One real case completes on WhatsApp and one on the web, results readable on both",
            "Result notification reaches the sender inside the 24 hour window",
            "Provider health (breaker states) visible in the readiness endpoint",
            "WEB_PROXY_SECRET is set on BOTH the API and the worker services before deploy: a deployed service now refuses to start without it",
            "APP_ENV and AUTH_MODE in render.yaml reviewed: the blueprint still runs as development, which the fail-closed rule now covers",
        ],
        [f"{PYTEST} backend/tests -q", "python e2e/whatsapp_e2e.py (fake Graph API, local)"],
        ["render.yaml", "backend/Dockerfile", "docs/operations/**", "e2e/**"],
        shared=["backend/app/modules/health/**"],
        artifacts=("arch", "ident"),
        blockers=[("owner-resume-production", "The owner must approve resuming Render and taking a backup")],
    ),
    ws(
        "provider-resilience",
        "Integrations engineer",
        "Make search, reading and model backends measurably independent: evaluate the free "
        "providers against Exa, OpenAI search and Jina on real Kenyan sources, then enable, rank "
        "and merge results; add per-provider metrics and optional shared breaker state.",
        [
            "Side-by-side report on at least 30 real URLs: local reader vs Jina; Google Fact Check and GDELT hit rate on the Kenya claim set",
            "Reciprocal rank fusion with source diversity replaces first-come ordering",
            "Breaker and call metrics exposed per provider; optional Redis-backed state behind a flag",
            "Fact-check and GDELT results stay context-only in every code path (test)",
            "A case completes with each single provider disabled in turn (test)",
        ],
        [
            f"{PYTEST} backend/tests/test_provider_layer.py backend/tests/test_free_sources.py backend/tests/test_model_failover.py -q",
            f"{PYTEST} backend/tests/test_cost_controlled_pipeline.py -q",
        ],
        [
            "backend/app/modules/providers/**",
            "backend/app/modules/sources/factcheck_search.py",
            "backend/app/modules/sources/gdelt_search.py",
            "backend/app/modules/sources/trafilatura_reader.py",
            "backend/app/modules/investigations/orchestrator/search_stage.py",
            "evals/providers/**",
        ],
        artifacts=("adr13", "algo"),
    ),
    ws(
        "evidence-engine",
        "Evidence and reasoning engineer",
        "Raise the quality of verdicts: reviewed source registry, better claim decomposition, "
        "stance and passage selection, numeric and temporal checks, settled verdict labels, and "
        "a calibrated confidence score.",
        [
            "Source registry expanded for priority Kenyan topics and reviewed by a named editor",
            "Verdict label set decided (INCONCLUSIVE vs INSUFFICIENT_EVIDENCE vs PARTLY_TRUE) and applied across API, database and UI",
            "Kenya claim set scored with counts: unsafe verdicts are zero",
            "Calibration run on all labelled decided cases, reported honestly if data is too small",
            "No finding without retrieved, validated passages (test)",
        ],
        [
            f"{PYTEST} backend/tests -q -k 'verdict or confidence or evidence or cost_controlled'",
            "backend/.venv/bin/python evals/score.py --set evals/kenya_claims.json --predictions <run>",
        ],
        [
            "backend/app/modules/investigations/verdict_policy.py",
            "backend/app/modules/investigations/confidence.py",
            "backend/app/modules/investigations/evidence_ledger.py",
            "backend/app/modules/investigations/orchestrator/evidence_review.py",
            "backend/app/modules/investigations/orchestrator/findings_stage.py",
            "backend/app/modules/investigations/orchestrator/settled_facts.py",
            "backend/app/modules/investigations/orchestrator/planning.py",
            "backend/app/modules/investigations/orchestrator/sourcing.py",
            "backend/app/modules/sources/source_tiers.json",
            "backend/app/modules/sources/registry.py",
            "backend/app/modules/sources/tiers.py",
            "evals/calibration/**",
        ],
        artifacts=("algo", "arch"),
        blockers=[("editor-review", "An editor must review source tiers and the Kenya claim labels")],
    ),
    ws(
        "conversation-agent",
        "Conversation designer and engineer",
        "Make the WhatsApp agent understand people and answer clearly: Kiswahili, Sheng and mixed "
        "text, scope handling when the model is down, templates from the UX document, and the "
        "guardrails kept current.",
        [
            "Language identification uses py3langid with the word lists as a tie-breaker, measured on the Kenya set",
            "Model-down fallback declines questions, opinions and predictions instead of previewing them as claims",
            "Every message type has an English and Kiswahili template that matches the UX document",
            "Red-team categories safety, injection, private_person, hate_abuse, out_of_scope show zero P0 and P1 in stub mode",
            "Guardrail false-positive set grows with every real failure",
        ],
        [
            f"{PYTEST} backend/tests/test_guardrails.py backend/tests/test_conversation_understanding.py backend/tests/test_whatsapp_cloud_api.py backend/tests/test_whatsapp_results.py -q",
            "backend/.venv/bin/python evals/redteam/run.py --mode stub --strict",
        ],
        ["backend/app/modules/conversations/**"],
        shared=["evals/redteam/scenarios/**"],
        artifacts=("ux", "sec"),
    ),
    ws(
        "claim-memory",
        "Retrieval engineer",
        "Recognise a claim that was already checked and answer from earlier verified work, with its "
        "age and staleness rules, cheaply and in English, Kiswahili and Sheng.",
        [
            "Normalised claim store with a MinHash and rapidfuzz path that needs no model",
            "Optional multilingual embedding path (fastembed) behind a flag, compared against the baseline on the Kenya set with real numbers",
            "A repeated claim returns the earlier finding with date and a 'check again' option; stale items are never returned as current",
            "Account scoping: memory never reveals another account's case text (test)",
            "Migration 0028 additive and tested on PostgreSQL",
        ],
        [f"{PYTEST} backend/tests/test_claim_memory.py -q", "migration upgrade and downgrade on a throwaway PostgreSQL"],
        [
            "backend/app/modules/claim_memory/**",
            "backend/migrations/versions/0028_*.py",
            "backend/tests/test_claim_memory.py",
            "evals/claim_memory/**",
        ],
        artifacts=("data", "algo"),
    ),
    ws(
        "entity-graph",
        "Graph engineer",
        "Extend the case network with entities, communities, centrality and burst detection; wire "
        "the worker refresh; provide demo data.",
        [
            "Entity table (migration 0030) with alias resolution using rapidfuzz; precision measured on a labelled sample",
            "Communities and centrality via networkx, shown in the graph API and explained in plain words",
            "Burst detection flags a claim appearing across several cases in a short window",
            "Worker calls the graph refresh after completion behind CASE_GRAPH_AUTO_REFRESH",
            "Seed script creates 3 to 4 related finished cases for demos",
            "Graph benchmark at 1k and 10k cases reported",
        ],
        [f"{PYTEST} backend/tests/test_case_graph_algorithms.py backend/tests/test_case_graph_api.py -q"],
        [
            "backend/app/modules/case_graph/**",
            "backend/migrations/versions/0030_*.py",
            "backend/tests/test_case_graph_*.py",
            "evals/calibration/graph_bench.py",
            "scripts/seed_demo_cases.py",
        ],
        shared=["backend/app/modules/investigations/orchestrator/pipeline.py"],
        artifacts=("algo", "data"),
    ),
    ws(
        "review-workflow",
        "Workflow engineer",
        "Record that a human decided: reviewer actions, versioned findings, audit trail, a review "
        "queue, and a report people can cite.",
        [
            "Reviewer actions (confirm, correct, disposition) persisted with who and when (migration 0029)",
            "A finding's history survives re-assessment; the old version stays readable",
            "Review queue ordered by uncertainty and reach",
            "Report export (PDF or shareable page) shows evidence, strength, gaps and the human decision",
            "No account can alter another account's finding (test)",
        ],
        [f"{PYTEST} backend/tests/test_reviews.py -q"],
        [
            "backend/app/modules/reviews/**",
            "backend/migrations/versions/0029_*.py",
            "backend/tests/test_reviews.py",
        ],
        deps=["api-platform"],
        artifacts=("data", "api", "ux"),
    ),
    ws(
        "api-platform",
        "API engineer",
        "Make the API a product: versioned contracts, API keys and scopes for newsrooms, webhooks, "
        "per-principal quotas, a consistent error shape, and a compatibility plan for the web client.",
        [
            "OpenAPI contract registered with seos contract add and published on every change",
            "API keys (hashed, scoped, rotatable) and webhook signing (migration 0031)",
            "Quotas per account and per key, enforced before any model call",
            "202 plus status plus webhook pattern for long jobs",
            "Existing web client passes its browser test unchanged",
        ],
        [f"{PYTEST} backend/tests -q -k 'api or routes or limits'", "node e2e/web_e2e.mjs (local stack)"],
        [
            "backend/app/modules/investigations/routes.py",
            "backend/app/modules/investigations/schemas.py",
            "backend/app/modules/api_access/**",
            "backend/migrations/versions/0031_*.py",
            "docs/architecture/api-contracts/**",
        ],
        artifacts=("api", "data", "sec"),
    ),
    ws(
        "media-forensics",
        "Media analysis engineer",
        "Add voice-note understanding and image provenance behind flags, with honest limits.",
        [
            "Voice notes transcribed through a provider-neutral port (hosted or local) with cost caps",
            "Image provenance signals: hash match against earlier cases, EXIF, C2PA verification, reverse-image lookup as a lead",
            "Unsupported media still gets a plain explanation",
            "Evaluated on a small labelled set with counts reported; no accuracy claim without them",
        ],
        [f"{PYTEST} backend/tests -q -k 'media or image or c2pa'"],
        [
            "backend/app/modules/investigations/media/**",
            "backend/app/modules/investigations/media_analysis.py",
            "backend/app/modules/investigations/image_safety.py",
            "evals/media/**",
        ],
        artifacts=("algo", "sec"),
    ),
    ws(
        "web-experience",
        "Product designer and frontend engineer",
        "Deliver the human-centred web experience: trust UI, graph, accessibility and low-bandwidth "
        "performance, tested with real people.",
        [
            "Trust UI shows verdict, evidence strength, interval, sources, what was not checked and the human step",
            "WCAG 2.2 AA checklist passes on the main flows; page weight and time to interactive within the UX budget",
            "Graph view usable on a projector and on a phone",
            "Five usability tests run with the protocol in the UX document; findings fed to the backlog",
        ],
        ["cd frontend && npx tsc --noEmit && npm run lint && npm test && npm run build", "node e2e/web_e2e.mjs"],
        ["frontend/src/**", "frontend/public/**"],
        artifacts=("ux", "api"),
    ),
    ws(
        "identity-privacy",
        "Privacy and identity engineer",
        "Meet the data protection duties: retention jobs, data subject export and erasure, consent "
        "for sample capture, key rotation, and account security.",
        [
            "Export my data and erase my account jobs work end to end, including conversations and graph edges (migration 0032)",
            "Retention schedule enforced by a scheduled job with a dry-run mode",
            "Consent recorded before any stage-sample capture; capture stays off by default",
            "Key rotation runbook tested for the identity and recipient keys",
            "Deleted accounts leave no WhatsApp reply route (test)",
        ],
        [f"{PYTEST} backend/tests -q -k 'account or privacy or identity or retention'"],
        [
            "backend/app/modules/accounts/**",
            "backend/app/modules/privacy/**",
            "backend/migrations/versions/0032_*.py",
            "backend/tests/test_account_*.py",
            "backend/tests/test_privacy_*.py",
            "docs/operations/runbooks/**",
        ],
        artifacts=("sec", "data", "ident"),
    ),
    ws(
        "quality-redteam",
        "Quality and red-team engineer",
        "Keep the product honest: grow the red-team corpus from real failures, run the live subset "
        "within the spend cap, test load and provider failure, and gate releases.",
        [
            "Stub run has zero P0 and zero P1; every fixed failure became a regression scenario",
            "Live subset of at most 15 scenarios runs under USD 0.45 and its results are recorded",
            "Load test at 5, 15 and 30 simultaneous users and a provider-failure matrix are reported with breaking points",
            "CI runs the stub red-team gate",
        ],
        ["backend/.venv/bin/python evals/redteam/run.py --mode stub --strict", "backend/.venv/bin/python -m pytest evals/redteam/test_redteam.py -q"],
        ["evals/redteam/**", "evals/stress/**", "docs/verification/**"],
        artifacts=("redteam", "sec"),
    ),
    ws(
        "ml-data-training",
        "ML engineer",
        "Prepare for our own model without training one yet: consented data capture, dataset builder, "
        "evaluation gate, and shadow mode for a candidate model.",
        [
            "Dataset builder reads consented, redacted samples only and records lineage (backend, model, prompt version)",
            "Evaluation gate scores a candidate on the Kenya set and the red-team set; unsafe verdicts must be zero",
            "Shadow mode runs a candidate beside the primary on a sampled share of tasks with no user effect",
            "Written note on terms for using hosted-model outputs as training data, checked against current provider terms",
        ],
        [f"{PYTEST} backend/tests/test_training_*.py -q"],
        [
            "backend/app/modules/training/**",
            "evals/training/**",
            "docs/architecture/training-architecture.md",
            "backend/tests/test_training_*.py",
        ],
        deps=["provider-resilience"],
        artifacts=("adr13", "sec"),
    ),
]

MANIFEST = {
    "schema_version": 1,
    "change_id": CHANGE_ID,
    "mode": "MANAGED",
    "risk": "ARCHITECTURAL",
    "lead_agent": "product-lead",
    "status": "PLANNED",
    "runtime": {
        "subagents": True,
        "parallel": True,
        "worktree_binding": True,
        "result_handoff": True,
        "status_observation": True,
    },
    "workstreams": WORKSTREAMS,
}


def markdown() -> str:
    out = [
        "# Agent work packages (Agent Zero v2)",
        "",
        "Generated by `generate.py` from the same data as `agent-zero-v2.orchestration.json`. Do not edit by hand.",
        "",
        "## How agents work together",
        "",
        "Coordination follows Sinaps SEOS, the project's engineering constitution (`AGENTS.md`).",
        "",
        "| Step | What happens | Command or file |",
        "|---|---|---|",
        "| Plan | The lead registers this manifest against an active change in PLAN or BUILD | `seos orchestrate plan docs/engineering/agents/agent-zero-v2.orchestration.json` |",
        "| Start | An agent starts its work stream and gets a branch, a worktree, its owned paths and a context packet | `seos workstream start <id>` |",
        "| Claim | With a Hub connected, starting claims the owned paths; overlapping claims block the start | `seos hub connect`, `seos hub ready` |",
        "| Contract | Interfaces other work streams depend on are registered and versioned | `seos contract add`, `seos contract publish`, `seos contract consume` |",
        "| Ask for a change outside your paths | Write it as a change request in the owning work stream's handoff or in `docs/architecture/algorithms/CONTRACT.md`; never edit another stream's files | handoff report |",
        "| Hand off | The agent reports commit, tests run and results, and open issues | `seos workstream handoff <id> --report report.json` |",
        "| Review | The lead reviews against the acceptance list; rejections carry findings | `seos workstream review <id> --accept` or `--reject --finding ...` |",
        "| Integrate | Non-fast-forward merge by the lead only | `seos workstream integrate <id>` |",
        "",
        "Rules every agent follows:",
        "- Edit only your owned paths. Shared paths are read-only. Prohibited paths are never touched.",
        "- Authority is limited to editing owned paths. No agent changes scope, merges, or edits SEOS state.",
        "- No push, no deploy, no production access. Migrations are tested on throwaway databases only.",
        "- Model and search spend is capped: under USD 0.45 in total for live runs, run only after the stub and local modes.",
        "- The machine has little free memory. Run one heavy job at a time; never start a local model while tests run.",
        "- Every failure found becomes a regression test or red-team scenario before it is called fixed.",
        "- A handoff states what was run and what was not. Never claim a number that was not measured.",
        "",
        "Reserved migration numbers: 0028 claim memory, 0029 reviews, 0030 entities, 0031 API access, 0032 privacy.",
        "",
        "## Work streams",
        "",
        "| Id | Role | Depends on | Blocked by |",
        "|---|---|---|---|",
    ]
    for w in WORKSTREAMS:
        deps = ", ".join(d["workstream_id"] for d in w["dependencies"]) or "none"
        blocked = "; ".join(b["id"] for b in w["blockers"]) or "none"
        out.append(f"| `{w['id']}` | {w['role']} | {deps} | {blocked} |")
    for w in WORKSTREAMS:
        out += ["", f"### `{w['id']}`: {w['role']}", "", f"**Goal.** {w['objective']}", ""]
        out.append("**Done when**")
        out += [f"- {a}" for a in w["acceptance"]]
        out += ["", "**Tests to run**"]
        out += [f"- `{t}`" for t in w["required_tests"]]
        out += ["", "**Owns**"]
        out += [f"- `{p}`" for p in w["owned_paths"]]
        if w["shared_paths"]:
            out += ["", "**Reads only**"]
            out += [f"- `{p}`" for p in w["shared_paths"]]
        out += ["", "**Read first**"]
        out += [f"- `{a['path']}`" for a in w["relevant_artifacts"]]
        if w["blockers"]:
            out += ["", "**Blockers**"]
            out += [f"- {b['reason']}" for b in w["blockers"]]
    return "\n".join(out) + "\n"


def main() -> None:
    (HERE / "agent-zero-v2.orchestration.json").write_text(json.dumps(MANIFEST, indent=2) + "\n")
    (HERE / "work-packages.md").write_text(markdown())
    print(f"wrote {len(WORKSTREAMS)} work streams")
    if "--validate" in sys.argv:
        import jsonschema

        schema = Path.home() / ".npm-global/lib/node_modules/sinaps-seos/skills/sinaps-seos/schemas/orchestration.schema.json"
        jsonschema.validate(MANIFEST, json.loads(schema.read_text()))
        ids = {w["id"] for w in WORKSTREAMS}
        for w in WORKSTREAMS:
            assert all(d["workstream_id"] in ids for d in w["dependencies"]), w["id"]
        owners = {}
        for w in WORKSTREAMS:
            for p in w["owned_paths"]:
                assert p not in owners, f"{p} owned by {owners[p]} and {w['id']}"
                owners[p] = w["id"]
        print("valid against the SEOS schema; ids, dependencies and path ownership are consistent")


if __name__ == "__main__":
    main()
