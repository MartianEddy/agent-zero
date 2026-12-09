# Identity, ownership and how the services fit together

Status: describes what is built (2026-12-09) and the staged path to one unified identity.
Source of the design: [ADR-010](../decisions/ADR-010-account-identity.md). This file records where the
build differs from the ADR and why, so the next change starts from facts.

## 1. One person, three handles

| Handle | Where it lives | What it proves |
|---|---|---|
| Phone reference (`sender_ref` from a typed number) | `account_identities` | The person typed the number and redeemed a code sent to it on WhatsApp |
| Chat reference (`sender_ref` from the Meta webhook) | `account_identities`, `whatsapp_conversations` | A signed webhook came from that sender |
| Browser id | `X-Agent-Zero-Client` header, hashed to an anonymous owner | Nothing about the person, only the browser |

All references are keyed HMACs (`WHATSAPP_IDENTITY_KEY`). Raw numbers are never stored; the account keeps the last 3 digits as a display hint.
An `Account` owns a `users` row. A person's web and WhatsApp handles are linked to one account when they redeem a code, or when a known phone reference messages on WhatsApp.

## 2. Who owns a case

One rule for every channel: **`investigations.owner_id` is the account's own `users` row.**

| Channel | Owner | How the owner is found |
|---|---|---|
| Web, signed in | The account's user | Session cookie -> account |
| Web, anonymous | A per-browser anonymous owner | Hash of the browser id. Adopted by the account at sign-in (only that browser's cases). |
| WhatsApp | The sender's account's user | The sender's keyed reference -> `account_identities` -> account. Created on the first message. |

- Every WhatsApp sender has an account from their first message (`accounts.resolve_chat_account`, called at the start of every turn). It no longer depends on `ACCOUNTS_ENABLED`; that flag now only controls web sign-in.
- The same person seen under two identifiers (a web sign-up by phone number, then a chat under a business-scoped ID) is merged into the older account (`accounts.merge_accounts`): investigations, conversations, notification preferences, case-graph edges, identities, web sessions and login codes move to the kept account. The other account is disabled, not deleted. Merges only run on WhatsApp turns, where Meta's signed webhook supplies both identifiers, never on typed input.
- Conversations and notification preferences are keyed `(owner_id, sender_ref)` with `owner_id` now the account's user.
- Defence in depth: every WhatsApp case query still filters on `sender_ref` as well as the owner (`common.owner_for(session, sender_ref)` plus `Submission.source_metadata['sender_ref']`), so a bug in one rule does not expose another person's cases. Migration 0025 indexes that lookup.
- `WHATSAPP_OWNER_ID` is no longer used by conversations. `investigations/routes.py::readable_by_web_user()` (the earlier read-only bridge) is not dead yet: it still matches rows left under the shared owner (orphans, rows written during a deploy). It only ever matches references linked to the signed-in account, so it cannot expose another person. Delete it once production shows no shared-owner WhatsApp rows.
- ClickCast (`channels/clickcast.py`) is a separate legacy channel with its own `CLICKCAST_OWNER_ID`; it is not changed.

### Moving existing data (runbook)
1. **Back up the database.** Migration 0026 can be reversed (`alembic downgrade 0025_submission_sender_ref_index` restores every moved row from the `account_owner_moves` log), but a backup is still the safe starting point.
2. Deploy. `preDeployCommand: alembic upgrade head` runs 0026 and 0027 while the old API still serves traffic, so the old code can write a few rows under the shared owner before the new code takes over.
3. **After the new code is live, run `python -m app.db.backfill_account_owners` once.** It is idempotent. It moves the stragglers, keeps the fresher reply route when a sender has two conversation rows, and keeps an opt-out found on either preference row.
4. Check that no WhatsApp case is left under the shared owner: `select count(*) from investigations i join users u on u.id=i.owner_id where i.channel='WHATSAPP' and u.external_subject not like 'account:%'` (ClickCast cases are expected to remain; they have their own owner).
Migration 0026 never touches ClickCast cases (`source_metadata.platform = 'clickcast'`). Tested on PostgreSQL 16 with seeded legacy rows: upgrade, downgrade and re-upgrade.

### Concurrency
A merge rewrites rows that other requests may be writing for any of the person's identifiers. `resolve_chat_account` therefore takes the same `ref:` lock as web sign-in, plus a lock on every account about to be merged. A merged-away account keeps `merged_into_id` (migration 0027), so a sign-in or session that raced a merge follows it to the survivor. Case creation resolves the owner again at the write, so a merge during a long turn cannot leave a new case under the dropped account.

## 3. How the services work together

```
Web (Next.js) ──cookie──▶ proxy routes ──secret + client id──▶ API (FastAPI)
WhatsApp ──▶ Cloudflare Worker (verifies Meta signature) ──▶ API /whatsapp webhook
                                                           │
                       accounts: login codes, sessions, identity links
                       conversations: intent, draft, confirm, replies
                       investigations: create -> job queue -> worker pipeline
                                         (search -> retrieve -> evidence ledger ->
                                          verdict_policy -> confidence_detail)
                       case_graph: owner-scoped links between finished cases
                       Postgres (one database) + Redis/Celery + object storage
```

- **accounts** decides who the caller is and which references belong to them. Nothing else issues identity.
- **conversations** turns chat into a confirmed draft, then calls the same `InvestigationService.create` the web uses. One investigation pipeline serves both channels.
- **investigations** runs the pipeline. `verdict_policy` owns the verdict label. `confidence.py` adds a numeric evidence-strength score from the same signals and never overrides the label.
- **case_graph** reads finished cases in the caller's scope (own cases plus linked WhatsApp cases), scores pairs, and stores edges per account owner. It is the only module that links cases to each other.
- Cross-module rule: modules call each other through small functions or ports (for example `RelatedCasesPort`, registered at startup in `main.py`). Conversations never import the graph.

## 4. Graph and identity

- Edges are stored under the account's owner id and the case set is simply that owner's finished cases, so one account has one graph across web and WhatsApp.
- The graph's auto-refresh hook runs for WhatsApp cases too (when `CASE_GRAPH_AUTO_REFRESH` is on). Merging accounts moves the edges with the cases.
- Anonymous visitors have no persistent graph. A graph needs a stable person to belong to.

## 5. What is left on the path to full unification

1. **Done:** accounts, sessions, identity linking, web cases follow the account, daily limits, sender_ref index, WhatsApp cases owned by the sender's account, account merge, migration 0026.
2. Delete `readable_by_web_user()` and its callers once production is verified. Remove `WHATSAPP_OWNER_ID` from `render.yaml`.
3. Add `investigations.account_id` only if an organisation layer needs cases to outlive a user row; today `owner_id` plays that role.
4. Move per-person logic that is still keyed on the channel (WhatsApp's own rolling model-call budget) onto the account, together with credits (ADR-011).
5. Organisations and roles (newsroom seats).

Open risks: a recycled or SIM-swapped number exposes that number's account (accepted for the pilot, ADR-010). Deleting an account removes its identities but keeps its past cases under the old user row, where nobody can reach them (retention is undecided, OPEN-QUESTIONS).
