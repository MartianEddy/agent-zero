# Plan: accounts, credits and packages

**Date:** 2026-11-26
**Status:** Approved by the product owner for planning. Implementation has not started and starts only after Phase 0 exits.
**Decisions:** [ADR-010 accounts](../../decisions/ADR-010-account-identity.md), [ADR-011 credit ledger and pricing](../../decisions/ADR-011-credit-ledger-and-pricing.md)

## Customers and assumptions

Primary customers are both everyday users and business users (newsrooms, fact-check desks, NGOs, civil society). Packages are designed for each. Assumptions made where the owner has not answered yet (each can be changed without rework):

- A free tier exists (daily quick answers plus a one-time investigation grant).
- M-Pesa first. Cards after the pilot.
- No fixed deadline event. If an election or partnership date appears, Phase 2 moves forward.
- No prices are set. Prices follow measured cost per investigation.

## Packages (draft, prices to be set after cost measurement)

| Package | For | Includes | Billing |
|---|---|---|---|
| Free | Everyone | Limited daily quick answers, 2 starter investigations, read and share all published results | None |
| Pay as you go | Everyday users | Credit packs, 1 credit per investigation, credits do not expire in the pilot | M-Pesa top-up |
| Pass (day or week) | Everyday users and event spikes | Unlimited quick answers and a set number of investigations in the window | M-Pesa, one-off |
| Business | Newsrooms, fact-check desks, NGOs | Monthly credit allowance, seats, shared case workspace, review and sign-off, usage reports, priority queue | Invoice or M-Pesa paybill, monthly |

Rules common to all packages: payment never affects findings; failed system runs are refunded automatically; per-account cost caps always apply.

## Phases

### Phase 0: Stabilize (blocks everything below)

- Free disk space (currently 100% full) with owner-approved cleanup, then rerun backend tests and `sinaps health`.
- Fix the worker model credential (401 on `gpt-6-luna` in the worker), then run a fresh owner journey end to end.
- Confirm replies reach personal (username) accounts in production.
- Apply migrations 0015 to 0019 to the persistent database at a planned point.
- Run the source-injection evaluation.

Exit: golden journey passes, evidence recorded, health not BLOCKED.

### Phase 1: Identity and metering, no charging

Progress (2026-11-28): web-first phone sign-in, account page with device management, account deletion and the WhatsApp `LOGIN` fallback are built and tested (see ADR-010 implementation notes). Web cases now follow the account (adoption of earlier anonymous cases included). WhatsApp-made cases are readable on the web for linked identities, and daily case limits (per browser, per account, global) are in. Remaining: record cost per investigation (p50, p95), cleanup of expired rows, then Phase 2 credits.

- Migrations: `account`, `login_code`, `investigations.account_id` (nullable first), per-investigation cost rollup, `credit_ledger` (empty).
- Account creation on first WhatsApp contact. `LOGIN` code flow and web session.
- Scope all investigation and conversation reads and writes to the account. Flag `ACCOUNTS_ENFORCED`.
- Per-account rate limits and a daily cost cap. Record cost per investigation from existing usage rows.
- Admin report: cost per investigation (p50, p95), failure rate, quick-answer volume.

Exit: no cross-account reads in tests, cost data from real traffic, caps verified.

### Phase 2: Paid pilot

- Ledger service with reserve, settle, refund, and a sweep for stuck reserves. Flag `BILLING_ENABLED`.
- Confirmation preview shows cost and balance. Top-up prompt when balance is short.
- Manual admin top-up first for 10 to 30 invited users, including 2 or 3 newsrooms.
- M-Pesa Daraja STK push adapter with idempotent webhook, after Daraja go-live is granted.
- Pricing set from Phase 1 cost data. Methodology page states that payment does not affect findings.
- Cancellation endpoint with defined refund behavior.

Exit: concurrency tests pass (double `YES`, duplicate webhook, retry after refund), pilot users complete paid journeys, refund path observed in a forced failure.

### Phase 3: Business plans and growth

- Organizations and seats, shared case workspace, human review with reviewer identity and audit, invoicing.
- Shareable result pages and cards.
- WhatsApp inputs: forwarded messages, screenshots, voice notes.
- Claim cache (own ADR): similarity matching, freshness policy, assessment version history.
- Watchlists and alerts.

## Verification

Every phase needs tests that assert its own requirements, a golden journey entry in `docs/verification/`, and evidence files. Money paths need concurrency tests against PostgreSQL, not only unit tests.

## Risks

Credibility of a paid verification service, election-period abuse, Kenya Data Protection Act obligations, Daraja go-live lead time, single model provider. Details are in the conversation summary and the open questions.
