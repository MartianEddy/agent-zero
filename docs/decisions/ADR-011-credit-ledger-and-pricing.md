# ADR-011: Credit ledger, reserve/settle/refund, and pricing approach

**Status:** Proposed. Approved in principle by the product owner on 2026-11-26. Prices are not set; they follow measured cost (see Pricing).
**Date:** 2026-11-26

## Context

The product will charge for on-demand investigations. Failures have occurred in production-like runs (worker provider 401, timeout, job dispatch defects), so charging must never keep money for a run that did not deliver a result. Public reading of finished results remains free.

## Decision

**What is charged.** Investigations (the confirmed case created by `YES`). Quick answers are metered by a daily free allowance and not priced per use at first. Reading published results is free. Payment buys compute and time. It never influences findings, and the methodology page must say so.

**Credits.** One investigation costs a configured number of credits (initially 1). The cost is shown in the confirmation preview with the current balance.

**Ledger.** An append-only `credit_ledger` table, one row per movement: `account_id`, `entry_type` (`GRANT`, `PURCHASE`, `RESERVE`, `SETTLE`, `REFUND`, `ADJUSTMENT`), signed `amount`, `investigation_id` (nullable), `idempotency_key` (unique), `reason`, `created_at`. Balance is a derived sum, optionally cached, never the source of truth. Rows are never updated or deleted.

**Reserve, settle, refund.**
1. On `YES`, inside the existing confirmation transaction that creates the Investigation, job and outbox event, write a `RESERVE` entry. If balance is insufficient, no Investigation is created and the user is shown how to top up.
2. When the investigation reaches a delivered result, write the settlement (the reserve becomes final).
3. If the run ends `FAILED` for a system-side cause (provider authentication, quota, timeout, worker crash, retrieval infrastructure failure), write a `REFUND` automatically. A user-requested retry of a saved case reuses the original reservation and charges nothing extra.
4. A result of `UNVERIFIED` after a completed run is a delivered result and is settled. The product sells the investigation, not a verdict.
5. A reserve that is never settled or refunded (stuck job) is reconciled by a scheduled sweep after a timeout.

**Free allowance.** A free tier is accepted: a daily quick-answer allowance and a one-time investigation grant on account creation (initial value 2). Both are config values. Grants are ledger entries.

**Payments.** Provider adapter interface with M-Pesa Daraja STK push first. Cards for international users come second, behind the same adapter. Payment webhooks are authenticated, idempotent by provider transaction ID, and write `PURCHASE` entries only after confirmation. A manual admin top-up (`ADJUSTMENT` with reason) supports the invitation-only pilot before Daraja go-live.

**Abuse backstops.** A per-account daily model-cost cap and request rate limits apply regardless of balance. Existing model-usage tables provide the cost record. Cost caps stay in force even for paying accounts.

**Pricing approach.** No price is fixed yet. Steps: (1) record cost per investigation (model tokens, searches, retrievals) from existing usage rows; (2) compute p50 and p95 over pilot traffic; (3) price a credit at a multiple of the p95 cost including a failure and retry allowance and payment fees; (4) check Meta business-initiated template pricing, M-Pesa and card fees before setting the smallest pack. Tiers: Free, pay-as-you-go packs, time-boxed passes, and newsroom/NGO plans (later phase).

**Claim cache (separate follow-up ADR).** A near-duplicate claim with a reviewed, fresh result can be served at reduced or zero credit cost. Requires claim-similarity matching, a freshness policy, and assessment version history. Not part of this ADR's implementation.

## Consequences

- Money correctness rests on the ledger plus idempotency, so concurrency tests (double `YES`, duplicate webhook, retry after refund) are required before any real payment.
- Finance records need retention that outlives conversation expiry. Retention is an open question.
- Cancellation (an open question) becomes a billing concern: a cancelled run must define whether its reserve is refunded.
- Business registration and a paybill or till are needed for Daraja production access. This is external lead time, not code.

## Rollback

Feature flag `BILLING_ENABLED`. When off, the reserve step is skipped and investigations are free as today. Ledger tables remain and are not dropped without separate approval.
