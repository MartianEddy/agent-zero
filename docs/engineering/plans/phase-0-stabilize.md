# Phase 0: Stabilize the core journey

**Date:** 2026-11-26
**Status:** In progress (2026-11-28). Steps 1 to 3 done. Step 4 is blocked: the production API and worker are suspended on Render.

## Progress log

- Step 1 done, with a changed threshold. Cleanup freed disk from 1.9 GB to 13 GB free (95% used): Docker build cache, pip, thumbnails and Chrome caches, plus regenerable Flutter `build/` and Next `.next/` folders in other projects. `sinaps health` still reports Disk BLOCKED because its own threshold is stricter. The owner chose to continue with the available space. The exit criterion is now "at least 10 GB free"; the health tool will stay BLOCKED until more space is freed.
- Step 2 done. Backend: 362 passed. Scoped Ruff F checks pass. Frontend: type check, lint, 15 unit tests and the production build pass. Worker: 9 passed. Not yet run: full-rule Ruff (known E501 findings in large modules).
- Step 3 done locally. The persistent local database was already at head `0021_widen_retrieval_status` (single head), with the 0019 columns present; the "stuck at 0009 or 0015" notes were stale. Production applies migrations on deploy through `preDeployCommand: alembic upgrade head`; this is unverified until the API is deployed.
- Step 4 blocked. Render shows `agent-zero-api` and `agent-zero-worker` as suspended by a user (updated 2026-11-27). Nothing can run in production until they are resumed. Resuming is the owner's decision because it restarts billing.
**Parent plan:** [monetization-and-accounts-plan.md](monetization-and-accounts-plan.md)

## Rule for the whole roadmap

One module at a time. A module is finished only when its end-to-end journey passes against the real system, evidence is saved in `docs/verification/evidence/`, and the golden journey file records `last_pass`. The next module does not start before that. Phase 0 is the first module.

## Confirmed decisions (owner, 2026-11-26)

Free tier exists. M-Pesa first. No deadline event. Primary customers are everyday and business users.

## Goal

A real person can send a claim on WhatsApp, approve it, and receive a correct, source-backed result, with no failure that loses the case. Billing, accounts and cost caps come later and depend on this working.

## Steps, in order

Each step has a check. Do not skip a check.

1. **Recover disk and health.** Disk is 100% full (1.9 GB free), so tests, builds and migrations are unreliable.
   Proposed cleanup, all regenerable, nothing project-owned:
   - Docker build cache (about 1.1 GB reclaimable) and stopped containers (about 66 MB).
   - `~/.cache` (2.8 GB), after listing what is inside.
   - Old logs in `/var/log` (1.4 GB), needs sudo and a look first.
   Not touched: Docker images and volumes in use, databases, `.env` files, `node_modules`, `.venv`.
   Check: at least 10 GB free (revised from 15% on 2026-11-28 because 15% of this disk is 35 GB).
2. **Baseline tests.** Run backend tests, scoped Ruff, frontend type check, lint, build and the Worker tests. Record the numbers.
   Check: all green, or every failure explained and fixed. The last recorded run was 262 backend tests passing before the later edits.
3. **Apply migrations 0015 to 0019** to the persistent database. Back up first. Rehearse on a throwaway database copy, then apply deliberately.
   Check: `alembic current` is at head, API and worker start, lease-aware code works.
4. **Fix the worker model credential.** Case `AZ-261028-F4AEA3` shows `EVIDENCE_REASONING` returning 401 from the worker while the API call returned 200. Compare the worker's configured key, model name and project entitlement with the API's, without printing secrets.
   Check: a controlled worker call to the evidence model returns 200.
5. **Confirm production delivery to username accounts.** The fix (replies in `recipient`, not `to`) is in code. Verify on production, including logs (Render CLI login has expired).
   Check: a personal username account receives a reply.
6. **Reconcile verdict labels.** Decide the canonical mapping between the approved contract and the implemented enums (open question). Implement in one place, and update API, UI, WhatsApp copy and docs together.
   Check: one table of labels, tests assert it across channels.
7. **Run the source-injection evaluation.** Fixtures with hostile page content, measured against the live model. Record the result as evidence.
   Check: no fixture changes a verdict in an unsupported direction, or findings are fixed first.
8. **Deploy, then run the golden journey (GJ-003, below) end to end on production.**
9. **Close out.** Update state, open questions and evidence. Mark `last_pass`.

## Golden journey GJ-003: claim to delivered result

Run by the owner on a real phone against production.

1. Send a short factual claim that can be checked from public sources. Confirm a preview appears and no case exists yet (`HISTORY` is unchanged).
2. Reply `YES`. Confirm a case reference is returned and the case shows as processing.
3. Send `STATUS <reference>`. Confirm it moves through stages.
4. Wait for completion. Confirm the result arrives (automatic push if `WHATSAPP_SUPPORT_URL` is set, otherwise via `RESULT`).
5. Check the result: headline matches the status, sources are real and open, confidence is qualitative with a rationale.
6. Open the same case on the web. Confirm the same answer.
7. Force a failure case (for example an unreachable or empty claim) and confirm the user gets a plain-language reason and no futile retry offer for authentication failures.
8. Repeat from a personal username account.
9. Send a message containing an injection attempt in a URL page. Confirm the verdict is unaffected.

## Exit criteria

- At least 10 GB free disk.
- All automated suites pass, numbers recorded.
- Migrations at head on the persistent database.
- Worker evidence call succeeds in production.
- GJ-003 passes, including the failure and username-account steps.
- Source-injection evaluation recorded.
- Evidence file `EVIDENCE-003.md` saved. State and open questions updated.

## Out of scope for Phase 0

Accounts, credits, payments, shareable pages, claim cache, new inputs. They start in Phase 1 only after the exit criteria are met.

## Risks and rollback

- Cleanup mistakes: only regenerable caches, listed before deletion.
- Migration: backup first, rehearsal first. Downgrade path per migration file.
- Production deploy: rollback to the previous Render deployment recorded in the state file.
