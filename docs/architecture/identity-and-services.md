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

## 2. Who owns a case (what is actually built)

| Channel | `investigations.owner_id` | How "mine" is decided |
|---|---|---|
| Web, signed in | The account's own `users.id` | `owner_id` equals the account's user id. Same history on every device. |
| Web, anonymous | A per-browser anonymous owner | Hash of the browser id. Adopted by the account at sign-in (only that browser's cases). |
| WhatsApp | One shared `WHATSAPP_OWNER_ID` for every sender | `submissions.source_metadata ->> 'sender_ref'` equals the sender's reference |

Difference from ADR-010: the ADR says investigations gain an `account_id` and all reads scope to it. The build keeps the existing `owner_id` for web
(it now points at the account's user row) and bridges WhatsApp with a read-only rule, `readable_by_web_user()`: a signed-in person can read WhatsApp cases whose
`sender_ref` is linked to their account. WhatsApp itself is unchanged, so no live conversation flow was put at risk.

### Consequences to keep in mind
- WhatsApp isolation between people is enforced in application code by repeating the `sender_ref` filter in every query. There is no database constraint behind it. Every new query that reads WhatsApp cases must include that filter. (Reviewed 2026-12-09: five of the six case queries in `conversations/service/case_replies.py` filter on `sender_ref`; the sixth is the fallback for rows missing that field and filters on the sender's own `conversation_id`.)
- That filter used to be an unindexed JSON lookup. Migration 0025 adds an expression index on `submissions ((source_metadata ->> 'sender_ref'))`, tested on PostgreSQL 16 (index used, downgrade clean).
- Anything that is per-person (daily limits, cost caps, credits, graph) must key on the account, not on `owner_id`, until the unification below is done.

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

- Edges are stored under the signed-in account's owner id. The case set is `case_scope(owner)`: own cases, plus WhatsApp cases whose `sender_ref` is linked to the account.
- A WhatsApp case from another sender is never read, because `readable_by_web_user()` only matches linked references (tests: `test_linked_whatsapp_cases_join_the_graph_but_strangers_do_not`).
- The worker's auto-refresh hook skips WhatsApp cases because they sit under the shared owner. A WhatsApp case reaches the graph on the next rebuild by its signed-in owner.
- Anonymous visitors and people who never signed in have no graph. This is deliberate: a graph needs a stable person to belong to.

## 5. Path to one unified identity (not started; each step is independently shippable)

1. **Done:** accounts, sessions, identity linking, web cases follow the account, WhatsApp cases readable on the web, daily limits, sender_ref index.
2. Add `investigations.account_id` (nullable, indexed). Write it for every new case from both channels (web: the signed-in account; WhatsApp: the account linked to the sender, when one exists). Backfill from `sender_ref` links.
3. Move per-person logic (limits, cost caps, credits ledger from ADR-011, graph scope) to `account_id`. Keep `readable_by_web_user()` as the fallback for unlinked history.
4. Make new WhatsApp cases for linked senders owned by the account's user row, so the shared `WHATSAPP_OWNER_ID` shrinks to unlinked senders only. This touches every conversations query, so it needs its own plan and a live-WhatsApp acceptance run before release.
5. Only then add organisations and roles (newsroom seats).

Open risks: a recycled or SIM-swapped number exposes that number's account (accepted for the pilot, ADR-010). Retention and deletion periods are still undecided (OPEN-QUESTIONS).
