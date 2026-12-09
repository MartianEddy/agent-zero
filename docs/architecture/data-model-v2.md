# Data model v2

Status: DRAFT for review. Owner: data-and-API agent. Date: 2026-12-09.
Scope: the PostgreSQL schema as built through migration 0027, its problems, and a PROPOSED v2 design that fits the reserved migrations 0028 to 0032. Nothing here is implemented unless it says "current". Everything labelled PROPOSED is a sketch for the owning work package to refine.

Sources read: `backend/app/modules/*/models.py`, `backend/migrations/versions/0001` to `0027`, `docs/architecture/identity-and-services.md`, ADR-006, 010, 011, 013, `docs/architecture/algorithms/CONTRACT.md`, `docs/engineering/agents/work-packages.md`.

Product constraints that shape every choice below: one case owner (the account's `users` row) on web and WhatsApp; evidence first; no hard dependence on one provider; privacy by default under the Kenya Data Protection Act 2019; very low running cost (one PostgreSQL on Render, Redis for queue and limits, pgvector optional); append-only records for anything a person may later have to defend.

## 1. Current schema (through 0027)

```mermaid
erDiagram
    users ||--o| accounts : "accounts.user_id (unique)"
    accounts ||--o{ account_identities : has
    accounts ||--o{ login_codes : "account_id (nullable)"
    accounts ||--o{ web_sessions : has
    accounts |o--o{ accounts : "merged_into_id"
    users ||--o{ investigations : "owner_id"
    users ||--o{ whatsapp_conversations : "owner_id"
    users ||--o{ whatsapp_notification_preferences : "owner_id"
    users ||--o{ case_edges : "owner_id"
    whatsapp_conversations ||--o{ whatsapp_inbound_events : "CASCADE"
    whatsapp_conversations ||--o{ model_usage_records : "conversation_id CASCADE"
    investigations ||--o{ submissions : ""
    investigations ||--o{ media_assets : ""
    investigations ||--o{ claims : ""
    investigations ||--o{ sources : ""
    investigations ||--o{ source_relationships : ""
    investigations ||--o| investigation_usage : "unique"
    investigations ||--o{ model_usage_records : "investigation_id CASCADE"
    investigations ||--o{ search_traces : ""
    investigations ||--o{ evidence : ""
    investigations ||--o{ media_analysis_runs : ""
    investigations ||--o{ findings : ""
    investigations ||--o| verification_briefs : "unique"
    investigations ||--o{ processing_jobs : ""
    investigations ||--o{ outbox_events : "aggregate_id"
    investigations ||--o{ audit_events : ""
    investigations ||--o{ case_edges : "case_a_id, case_b_id"
    media_assets |o--o{ media_assets : "parent_asset_id"
    media_assets ||--o{ media_analysis_runs : ""
    media_assets ||--o{ evidence : "nullable"
    media_analysis_runs ||--o| evidence : "unique, nullable"
    search_traces |o--o{ sources : "discovery_trace_id SET NULL"
    sources ||--o{ evidence : "nullable"
    sources ||--o{ source_relationships : "source_id, related_source_id"
    model_usage_records ||--o{ stage_samples : "CASCADE"
    claims ||--o{ claim_evidence : ""
    evidence ||--o{ claim_evidence : ""
    claims ||--o{ findings : "claim_id"
    findings ||--o{ finding_evidence : ""
    evidence ||--o{ finding_evidence : ""

    users {
        uuid id PK
        string external_subject UK
    }
    accounts {
        uuid id PK
        uuid user_id FK
        string phone_hint
        timestamptz disabled_at
        uuid merged_into_id FK
    }
    investigations {
        uuid id PK
        string reference UK
        uuid owner_id FK
        enum channel
        enum status
        string current_stage
    }
    claims {
        uuid id PK
        uuid investigation_id FK
        text text
        text normalized_text
        string claim_type
    }
    findings {
        uuid id PK
        uuid investigation_id FK
        uuid claim_id FK
        string status
        string evidence_confidence
        jsonb confidence_detail
    }
    evidence {
        uuid id PK
        uuid investigation_id FK
        uuid source_id FK
        string source_tier
        string stance
        string independence_group_id
    }
```

Notes on the diagram:
- `account_owner_moves` (created and dropped by migration 0026, no ORM model) is a reversal log for the WhatsApp owner move. It is not part of the steady-state schema and is omitted.
- `evidence.run_id` is a plain UUID with an index. It points at nothing (no run table exists), so it is not drawn.
- Enums: `investigations.channel` (`WEB`, `WHATSAPP`, `API`), `input_type` (`TEXT`, `URL`, `IMAGE`, `VIDEO`, `AUDIO`, `DOCUMENT`) and `status` (`RECEIVED`, `PROCESSING`, `ANALYZING`, `RESEARCHING`, `CORROBORATING`, `GENERATING_BRIEF`, `COMPLETE`, `NEEDS_REVIEW`, `FAILED`, `CANCELLED`) are PostgreSQL native enum types (`Enum(..., name=...)`). Adding a value needs `ALTER TYPE ... ADD VALUE`.

## 2. Table catalogue (current)

Legend. PD = personal data. "Index" lists secondary indexes beyond the primary key. Retention "today" is what code enforces; "PROPOSED" is the target for the privacy work package (0032). Encryption: all data is encrypted at rest by the Render PostgreSQL volume; "app" means application-level encryption or keyed hashing is also needed.

### 2.1 Identity and access (`accounts` module, migration 0022, 0027)

| Table | Purpose | Keys and constraints | Indexes | Retention today / PROPOSED | PD | Encryption |
|---|---|---|---|---|---|---|
| `users` | Case owner row. One per account, plus one per anonymous browser (`external_subject` = hashed browser id) | PK `id`; unique `external_subject` | unique `external_subject` | Today: kept forever, including anonymous rows. PROPOSED: delete anonymous users with no cases after 90 days | Indirect (pseudonymous key) | Subject is already a keyed HMAC (app) |
| `accounts` | A person. Owns one `users` row | PK; unique `user_id` FK; `merged_into_id` FK to `accounts` (0027) | unique `user_id` | Today: `disabled_at` on delete or merge, row stays. PROPOSED: erase job blanks `phone_hint` and sets `erased_at` (0032) | Yes (`phone_hint`, last digits only) | Hint only, no full number (app) |
| `account_identities` | Keyed HMAC of phone or business-scoped id linked to an account | PK; unique `identity_ref`; `kind` is `phone` or `bsuid` | unique `identity_ref`; FK `account_id` | Deleted when the account is deleted | Yes (pseudonymous, re-identifiable by whoever holds the key) | Keyed HMAC (`WHATSAPP_IDENTITY_KEY`), key rotation needed |
| `login_codes` | One-time WhatsApp login codes, hashed | PK; unique `code_hash` | `(identity_ref, created_at)` | Today: not purged (identity doc says "add to cleanup schedule"). PROPOSED: delete 24 h after `expires_at` | Yes (identity ref, phone hint) | Code is hashed (app) |
| `web_sessions` | Server-side web sessions | PK; unique `token_hash` | `account_id` (verify), unique `token_hash` | Today: expired and revoked rows stay. PROPOSED: delete 30 days after `expires_at` or `revoked_at` | Yes (`user_agent`, timing) | Token hashed (app) |
| `login_attempts` | Rate-limit counters, keyed by hash of number, browser or address | PK | `(key_hash, created_at)` | Today: not purged. PROPOSED: delete after 24 h (limits use 10 minute windows plus a daily cap). Candidate to move to Redis | Yes (hashed address) | Keyed hash (app) |

### 2.2 WhatsApp conversation (`conversations` module, migrations 0016 to 0018)

| Table | Purpose | Keys and constraints | Indexes | Retention | PD | Encryption |
|---|---|---|---|---|---|---|
| `whatsapp_conversations` | Short-lived chat state, draft claim, reply route | PK; unique `(owner_id, sender_ref)`; FK `owner_id` to `users` (no cascade) | `owner_id`, `sender_ref`, `expires_at` | Deleted by task `expire_whatsapp_conversations` every 15 min when `expires_at` passed. Cascades to inbound events and usage rows | Yes (`context_json`, `draft_text`, `proposed_claims`, `recipient_encrypted`) | `recipient_encrypted` is app-encrypted. Message text is not. PROPOSED: encrypt `context_json` and `draft_text` or shorten expiry |
| `whatsapp_notification_preferences` | Opt-out per sender | PK; unique `(owner_id, sender_ref)` | `owner_id`, `sender_ref` | Kept (needed to honour opt-out). PROPOSED: delete with account erase, keep a salted opt-out hash | Yes (pseudonymous) | Keyed ref (app) |
| `whatsapp_inbound_events` | Webhook receipts for idempotency and reply replay | PK; unique `(provider, message_id)`; FK conversation CASCADE | `expires_at` | Removed with the conversation. Own `expires_at` is not purged separately (see section 3) | Yes (`reply_text`, `sender_ref`) | Not encrypted. PROPOSED: do not store `reply_text` beyond the lease |

### 2.3 Case core (`investigations` module, migrations 0001 to 0021, 0024, 0025)

| Table | Purpose | Keys and constraints | Indexes | Retention | PD | Encryption |
|---|---|---|---|---|---|---|
| `investigations` | A case (one submission and its result). `owner_id` is the account's user | PK; unique `reference`; FK `owner_id` | `owner_id` | Kept forever. No delete endpoint, no `deleted_at` | Indirect (links to a person) | None needed beyond disk |
| `submissions` | The original input and channel metadata | PK; FK investigation CASCADE | `investigation_id`, `channel`; expression index on `source_metadata->>'sender_ref'` (0025) | Kept with the case | Yes (`original_text`, `source_metadata.sender_ref`) | None. PROPOSED: field-level encryption of `original_text` when the submitter is a private person |
| `media_assets` | Uploaded or derived files (original and derived, parent link) | PK; unique `storage_key`; checks on role and artifact; unique constraint on derived artifact per parent | `sha256`, `investigation_id` | Row kept. The object in storage is never deleted by any job | Yes (images and audio of people, EXIF in `metadata_json`) | Object storage at rest. PROPOSED: strip EXIF from stored derivative, keep the original only on request |
| `claims` | Claims extracted from the submission | PK; FK investigation CASCADE; check `claim_type_slice1_valid` | `investigation_id` | Kept with the case | Possibly (text of the claim) | None |
| `sources` | URLs found and their retrieval state | PK; FK investigation CASCADE; FK `discovery_trace_id` SET NULL | `investigation_id` | Kept with the case | No (public pages) | None |
| `source_relationships` | Links between sources (same publisher, syndication) | PK; unique constraint on the pair and type | `investigation_id`, `source_id`, `related_source_id` | Kept with the case | No | None |
| `search_traces` | Raw search calls: query, provider, returned sources and citations | PK; FK investigation CASCADE | `investigation_id` | Kept forever. Unbounded JSON | Possibly (query text can echo the claim) | None |
| `evidence` | One validated excerpt from a source or media run, with tier and stance | PK; unique `media_analysis_run_id`; check on source or media origin | `investigation_id`, `run_id` | Kept with the case | No (public text) | None |
| `media_analysis_runs` | A cached analyser run per asset | PK; unique `cache_key`; check on status | `investigation_id`, `media_asset_id` | Kept with the case | Possibly (`observations_json`) | None |
| `claim_evidence` | Claim to evidence link with relationship | PK; unique `(claim_id, evidence_id)` | `claim_id`, `evidence_id` | Kept with the case | No | None |
| `findings` | The verdict per claim, confidence label and detail | PK; FKs CASCADE; checks `finding_verdict_slice1_valid`, `finding_confidence_slice1_valid` | `investigation_id`, `claim_id` | Kept forever. Overwritten on retry (no history) | No | None |
| `finding_evidence` | Finding to evidence link | PK; unique `(finding_id, evidence_id)` | `finding_id`, `evidence_id` | Kept with the case | No | None |
| `verification_briefs` | Human-readable summary | PK; unique `investigation_id` | unique `investigation_id` | Kept with the case | No | None |
| `processing_jobs` | Queue lease and retry state | PK; unique `idempotency_key` | `investigation_id`, `status`, `lease_expires_at` | Kept forever | No | None |
| `outbox_events` | Transactional outbox for dispatch | PK; FK `aggregate_id` CASCADE | `aggregate_id`, `event_type` | Dispatched rows never deleted | No | None |
| `audit_events` | Append-only intent, but deleted when the case is deleted | PK; FK investigation CASCADE | `investigation_id`, `event_type` | Kept with the case | `actor` is a free string (`local-development-user` in routes today) | None |
| `investigation_usage` | Aggregate counters per case | PK; unique `investigation_id` | unique `investigation_id` | Kept with the case | No | None |
| `model_usage_records` | One row per model call: provider, model, purpose, tokens, latency | PK; check: exactly one of `investigation_id`, `conversation_id` | `investigation_id`, `conversation_id` | Kept forever | No | None |
| `stage_samples` | Redacted prompt and output per stage, for future training. Off by default (`CAPTURE_STAGE_SAMPLES=false`) | PK; FK usage record CASCADE | `usage_record_id`, `purpose` | Kept forever when on. No consent column | Yes (`input_text`) | None. Must stay off until consent exists (0032) |

### 2.4 Case graph (`case_graph` module, migration 0023)

| Table | Purpose | Keys and constraints | Indexes | Retention | PD | Encryption |
|---|---|---|---|---|---|---|
| `case_edges` | Owner-scoped link between two cases, with score, reasons and review state | PK; unique `(owner_id, case_a_id, case_b_id)`; checks: not self, strength, status; FKs to both cases CASCADE; FK `owner_id` | `owner_id`, `case_a_id`, `case_b_id` | Kept. `REJECTED` rows are kept on purpose so the pair is never re-suggested | No | None |

## 3. Problems found in the current design

Severity: H = fix before v2 features rely on it, M = fix in the migrations below, L = note.

### 3.1 Missing or weak indexes

| # | Table and query | Problem | Fix (PROPOSED) | Sev |
|---|---|---|---|---|
| I1 | `investigations`: list and history by owner, daily case limit (`owner_id` plus `created_at` in the last 24 h) | Only single column `owner_id` index; sort and window filter scan every case of the owner | `CREATE INDEX CONCURRENTLY ix_investigations_owner_created ON investigations (owner_id, created_at DESC)` | M |
| I2 | `outbox_events`: dispatcher selects `WHERE dispatched_at IS NULL ORDER BY created_at LIMIT 50` every 2 seconds | No index on `dispatched_at`, table grows forever | Partial index `(created_at) WHERE dispatched_at IS NULL`; purge dispatched rows after 7 days | H |
| I3 | `audit_events` read per case ordered by time | Index on `investigation_id` and `event_type` separately | `(investigation_id, created_at)` | L |
| I4 | `model_usage_records`: cost reports per provider, model and day; per-account budget (ADR-011) | Only owner FKs indexed | `(created_at)` and `(provider, model, created_at)` | M |
| I5 | `login_codes`, `login_attempts`, `web_sessions`: purge by expiry | Purge by `created_at` or `expires_at` has no index | Indexes on `login_attempts(created_at)`, `login_codes(expires_at)`, `web_sessions(expires_at)` | L |
| I6 | `sources` by `canonical_url`, `domain` (graph shared-URL features, claim memory, source reputation) | Not indexed; graph reads them per owner by loading all cases | `(domain)`, `(canonical_url)` hash or `(lower(...))` expression index; `(investigation_id, retrieval_status)` | M |
| I7 | `claims.normalized_text` lookup | No index and no stable signature, so duplicate-claim lookup is a scan | Claim memory tables (section 4.1) | H |
| I8 | `processing_jobs` recovery task (`status` plus `lease_expires_at`) | Two separate single column indexes | Composite `(status, lease_expires_at)` | L |
| I9 | `whatsapp_inbound_events.expires_at` | Indexed, but nothing deletes by it except cascade from the conversation | Add purge to the existing 15 minute task | L |

### 3.2 JSON blobs that should be columns

| # | Field | Problem | Fix (PROPOSED) |
|---|---|---|---|
| J1 | `submissions.source_metadata` holds `sender_ref`, `conversation_id`, `platform` | Ownership defence and the ClickCast exclusion in migration 0026 query inside JSON. 0025 needed an expression index to cope | Real columns `sender_ref`, `platform`, `conversation_id` on `submissions`; backfill; keep the JSON for the rest |
| J2 | `findings.confidence_detail` (score, interval, p_true) | Review queue ordering by uncertainty (work package `review-workflow`) cannot use an index | Columns `confidence_score smallint`, `p_true real`, `interval_low real`, `interval_high real`; keep JSON for `drivers` |
| J3 | `findings.explanation_json` (sentence citations) | Cannot answer "which findings cite this evidence sentence" | Keep as JSON for rendering. `finding_evidence` already carries the link; add `sentence_index` there only if needed |
| J4 | `whatsapp_conversations.processed_events` | List that grows per turn. Superseded by `whatsapp_inbound_events` (0017) | Stop writing, drop the column after one release |
| J5 | `search_traces.sources`, `citations` | Unbounded per row, duplicates `sources` rows | Cap rows (top 20) or move to object storage after 30 days |
| J6 | Dates as strings: `sources.published_at`, `modified_at` (String 80), `evidence.published_date` | Cannot sort or compute staleness in SQL. The stale flag is stored instead (`evidence.is_stale`) | Add `published_at_ts timestamptz` with a lenient parser, keep the raw string |
| J7 | Status-like strings without checks: `sources.source_type`, `source_role`, `retrieval_status`, `evidence.stance`, `source_tier`, `claim_evidence.relationship`, `investigations.current_stage` | A typo writes silently. Migration 0020 and 0021 already had to fix constraints that were too tight, so checks need a plan | Add `CHECK ... NOT VALID` then `VALIDATE` once per column, after listing the values in the code (`algorithms.md`) |

### 3.3 Missing foreign keys and ownership gaps

| # | Gap | Effect | Fix (PROPOSED) |
|---|---|---|---|
| F1 | `evidence.run_id` is a UUID with no table | Cannot tell which pipeline run produced evidence; training lineage cannot join | `pipeline_runs` table (section 4.9), FK nullable first |
| F2 | `findings` has no unique key per claim | A retry writes a second finding for the same claim, or overwrites; both lose history | Versioned findings (section 4.4): `(claim_id, version)` unique |
| F3 | `verification_briefs` has a `version` column but `investigation_id` is unique | Version can never exceed 1 | Replace unique on `investigation_id` with unique `(investigation_id, version)` |
| F4 | `investigations.owner_id`, `case_edges.owner_id`, conversation and preference `owner_id` have no `ON DELETE` rule | Deleting a user row fails or orphans. Account deletion today keeps cases under a user nobody can reach (identity doc, open risks) | Erase job deletes in dependency order (section 4.8); no cascade from `users` on purpose, to avoid one wrong delete wiping cases |
| F5 | `case_edges` do not check that both cases belong to `owner_id` | A bug could link another person's case | Enforce in service (done) and add a trigger-free check job that reports violations. A composite FK needs `(id, owner_id)` unique on `investigations` (cheap, PROPOSED) |
| F6 | `submissions.channel` and `investigations.channel` duplicate each other | Drift possible | Keep one source (`investigations.channel`), drop later |
| F7 | `media_assets` objects have no deletion path | Erasure leaves files behind | Erase job lists `storage_key` rows and deletes objects first |

### 3.4 Tables that grow without a bound

| Table | Growth driver | Estimate at 1 000 cases per day | PROPOSED rule |
|---|---|---|---|
| `outbox_events` | 2 to 3 per case | about 3 000 per day | Delete dispatched rows older than 7 days |
| `audit_events` | 5 to 15 per case | about 10 000 per day | Keep, partition by month (section 5.5), archive after 24 months |
| `model_usage_records` | 5 to 20 per case | about 12 000 per day | Roll up to a daily table after 90 days, archive raw rows |
| `stage_samples` | one per model call when capture is on | same as above, with full text | Off by default; when on, 180 day cap and consent check |
| `search_traces` | 3 to 10 per case with JSON | large rows | Truncate JSON after 30 days |
| `processing_jobs` | 1 to 3 per case | small | Delete finished rows older than 90 days |
| `login_attempts`, `login_codes`, `web_sessions` | every sign-in | small but unbounded | Purge schedule (section 2.1) |
| `users` | one per anonymous browser | unbounded | Purge anonymous users with no cases |
| Object storage for `media_assets` | every upload | grows with files | Retention by case age, deleted by erase job |

### 3.5 Deletion and soft-delete gaps

| # | Gap | Fix (PROPOSED) |
|---|---|---|
| D1 | `investigations` has no `deleted_at`. The only deletion is a hard cascade, which also removes `audit_events` | Add `deleted_at`, `erased_at` (section 4.8). Hide soft-deleted cases from every query through one repository filter. Audit rows for an erased case keep ids and event types but drop metadata |
| D2 | Account delete (`DELETE /auth/account`) removes identities and sessions but keeps cases under the old user | Add export and erase jobs (0032). Case disposition at erase: delete, or detach to an anonymised owner if the case was published or reviewed |
| D3 | `case_edges` `REJECTED` is a soft delete by design | Keep. Erase removes edges where `owner_id` is the erased user |
| D4 | `accounts.disabled_at` and `merged_into_id` mean "gone" in two ways | Add `status` view or column: `ACTIVE`, `MERGED`, `DISABLED`, `ERASED` |
| D5 | Finance records (ADR-011) must outlive account erase | Ledger rows keep `account_id` but erase blanks personal fields on the account only (ADR-010 says the same) |

### 3.6 Verdict label open question: INCONCLUSIVE or INSUFFICIENT_EVIDENCE

Facts in the code:
- The stored values, enforced by `finding_verdict_slice1_valid` (migration 0013), are `SUPPORTED`, `CONTRADICTED`, `PARTLY_TRUE`, `INSUFFICIENT_EVIDENCE`, `NOT_VERIFIABLE`. Migration 0013 maps the old `INCONCLUSIVE` to `PARTLY_TRUE` and `UNVERIFIED` to `NOT_VERIFIABLE` or `INSUFFICIENT_EVIDENCE` on upgrade.
- The approved result contract in the product docs still names `UNVERIFIED` and `INCONCLUSIVE` (`docs/OPEN-QUESTIONS.md` line 13; vision plan line 55).
- `verdict_policy.py` maps mixed support and contradiction to `PARTLY_TRUE`. So "INCONCLUSIVE" today would have to mean two different things: not enough evidence, and evidence that conflicts.

| Option | Stored value | Reader sees | Cost |
|---|---|---|---|
| A. Keep `INSUFFICIENT_EVIDENCE` as the code (PROPOSED) | `INSUFFICIENT_EVIDENCE` | Label chosen at the API: "Not enough evidence yet" | None in the database. API returns `verdict.code` and `verdict.label` separately, so wording can change without a migration |
| B. Rename to `INCONCLUSIVE` | `INCONCLUSIVE` | "Inconclusive" | Drop and recreate the check, rewrite rows, update eval sets and clients. Loses the distinction from conflicting evidence |
| C. Both codes | Two values | Two meanings | Needs a rule the policy does not have today |

PROPOSED: option A. Stored codes are internal and stable; labels are presentation and versioned (`label_set` in the API response). If the owner prefers "Inconclusive" for display, change the label map, not the column. Add a `verdict_label_version` to the report so old reports keep the wording they were published with. Decision needed from the product owner; tracked in `docs/OPEN-QUESTIONS.md`.

## 4. PROPOSED v2 design

Rules for every new table:
- New columns that hold a status or kind are `text` with a `CHECK`, not a PostgreSQL enum, so a new value is a constraint change and not `ALTER TYPE`.
- UUID primary keys generated by the application (as today). Timestamps are `timestamptz`.
- Case-scoped rows reference `investigations(id)`. Person-scoped rows reference `users(id)` (the account's user), keeping the single owner rule.
- Anything private by default carries `owner_id`. Anything shared across accounts is a separate, explicit, reviewed row (section 4.1).
- Append-only tables have no `updated_at` and no `UPDATE` in code. A trigger that rejects `UPDATE` and `DELETE` (except by the retention role) is optional and PROPOSED for `finding_versions`, `reviewer_actions`, `credit_ledger`.

### 4.1 Claim memory (migration 0028)

Goal: recognise a claim that was already checked, answer from the earlier finding with its date, never leak another account's case text, and cost nothing when the baseline path (MinHash plus rapidfuzz) is enough.

Design choices:
| Choice | Decision | Why |
|---|---|---|
| Identity of "the same claim" | `canonical_claims` row. Many `claims` rows point to one canonical claim | A claim repeated across cases gets one history |
| Matching without a model | `signature` = 64 MinHash values over word 3-grams of `normalized_text`, stored as `bytea` (512 bytes), plus a 16 character `lsh_band` string per band for equality lookup | Works in plain PostgreSQL with B-tree indexes, no extension |
| Matching with a model | Optional `claim_embeddings(vector(384))` in its own table, created only when pgvector is available. HNSW index. Behind a flag | The base schema never depends on pgvector. Render can add the extension later |
| Privacy | `canonical_claims.owner_id` is the user who first checked it. `NULL` owner means public, and only a reviewer publish (0029) creates or promotes a public row. A lookup searches own rows first, then public rows. Lookup never returns the text of another owner's private row | Meets "memory never reveals another account's case text" |
| Freshness | `last_checked_at` and `fresh_until` per canonical claim. Past `fresh_until` the memory answer is shown as "checked on DATE, check again", never as current | Stale items are not returned as current |

```sql
-- 0028_claim_memory (additive; old code ignores all of it)
ALTER TABLE claims
  ADD COLUMN lang                 text,            -- 'en', 'sw', 'mixed', null = unknown
  ADD COLUMN signature_version    smallint,
  ADD COLUMN signature            bytea,           -- 64 x uint64 MinHash, null until backfilled
  ADD COLUMN canonical_claim_id   uuid;            -- FK added after backfill (see 5.2)

CREATE TABLE canonical_claims (
  id                  uuid PRIMARY KEY,
  owner_id            uuid REFERENCES users(id),   -- null = public (reviewed and published only)
  normalized_text     text NOT NULL,
  lang                text,
  claim_type          text NOT NULL,
  signature_version   smallint NOT NULL,
  signature           bytea NOT NULL,
  text_sha256         char(64) NOT NULL,           -- exact-match fast path
  first_seen_at       timestamptz NOT NULL,
  last_checked_at     timestamptz NOT NULL,
  fresh_until         timestamptz,
  latest_finding_id   uuid REFERENCES findings(id) ON DELETE SET NULL,
  merged_into_id      uuid REFERENCES canonical_claims(id),
  check_count         integer NOT NULL DEFAULT 1,
  CONSTRAINT canonical_not_self_merged CHECK (merged_into_id IS NULL OR merged_into_id <> id)
);
CREATE INDEX ix_canonical_claims_owner_sha  ON canonical_claims (owner_id, text_sha256);
CREATE INDEX ix_canonical_claims_public_sha ON canonical_claims (text_sha256) WHERE owner_id IS NULL;

CREATE TABLE claim_lsh_bands (                      -- candidate lookup without a scan
  canonical_claim_id  uuid NOT NULL REFERENCES canonical_claims(id) ON DELETE CASCADE,
  band_no             smallint NOT NULL,
  band_hash           bigint NOT NULL,
  PRIMARY KEY (canonical_claim_id, band_no)
);
CREATE INDEX ix_claim_lsh_bands_lookup ON claim_lsh_bands (band_no, band_hash);

CREATE TABLE claim_memory_hits (                    -- audit of every reuse (needed for credits, ADR-011)
  id                  uuid PRIMARY KEY,
  claim_id            uuid NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  canonical_claim_id  uuid NOT NULL REFERENCES canonical_claims(id),
  method              text NOT NULL CHECK (method IN ('EXACT','MINHASH','FUZZY','EMBEDDING')),
  similarity          real NOT NULL,
  served              boolean NOT NULL,            -- false when stale or below threshold
  created_at          timestamptz NOT NULL
);
CREATE INDEX ix_claim_memory_hits_claim ON claim_memory_hits (claim_id);

-- Optional, only when the pgvector extension exists (guarded in the migration, flag CLAIM_EMBEDDINGS):
-- CREATE EXTENSION IF NOT EXISTS vector;
-- CREATE TABLE claim_embeddings (
--   canonical_claim_id uuid PRIMARY KEY REFERENCES canonical_claims(id) ON DELETE CASCADE,
--   model              text NOT NULL,            -- provider independence: model id is recorded
--   embedding          vector(384) NOT NULL
-- );
-- CREATE INDEX ix_claim_embeddings_hnsw ON claim_embeddings USING hnsw (embedding vector_cosine_ops);
```

Backfill: a script (not the migration) computes `signature`, `lang`, `canonical_claim_id` for existing `claims` in batches of 500, oldest first, and is safe to re-run. Public rows are created only from findings a reviewer has confirmed (section 4.4).

### 4.2 Entities and links (migration 0030)

Entities are people, organisations, places, handles and domains named in claims and sources. They are private to the owner unless promoted. Aliases carry the match method so precision can be measured.

```sql
-- 0030_entities
CREATE TABLE entities (
  id               uuid PRIMARY KEY,
  owner_id         uuid NOT NULL REFERENCES users(id),
  kind             text NOT NULL CHECK (kind IN ('PERSON','ORG','PLACE','HANDLE','DOMAIN','EVENT','OTHER')),
  canonical_name   text NOT NULL,
  normalized_name  text NOT NULL,
  merged_into_id   uuid REFERENCES entities(id),
  created_at       timestamptz NOT NULL,
  UNIQUE (owner_id, kind, normalized_name)
);
CREATE TABLE entity_aliases (
  id          uuid PRIMARY KEY,
  entity_id   uuid NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
  alias       text NOT NULL,
  normalized  text NOT NULL,
  method      text NOT NULL CHECK (method IN ('EXACT','RAPIDFUZZ','REVIEWER')),
  score       real,
  UNIQUE (entity_id, normalized)
);
CREATE INDEX ix_entity_aliases_normalized ON entity_aliases (normalized);
CREATE TABLE entity_mentions (
  id               uuid PRIMARY KEY,
  entity_id        uuid NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
  investigation_id uuid NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
  claim_id         uuid REFERENCES claims(id) ON DELETE CASCADE,
  source_id        uuid REFERENCES sources(id) ON DELETE CASCADE,
  span_start       integer,
  span_end         integer,
  extractor        text NOT NULL,                  -- 'rules-v1', model id, 'reviewer'
  confidence       real,
  CHECK (claim_id IS NOT NULL OR source_id IS NOT NULL)
);
CREATE INDEX ix_entity_mentions_entity ON entity_mentions (entity_id, investigation_id);
CREATE INDEX ix_entity_mentions_case   ON entity_mentions (investigation_id);
```

### 4.3 Graph extension (migration 0030)

Existing `case_edges` stay as they are. New tables add communities, centrality and bursts, all recomputable, so they can be rebuilt and are never the source of truth.

```sql
ALTER TABLE case_edges
  ADD COLUMN kind          text NOT NULL DEFAULT 'SIMILARITY',   -- 'SIMILARITY','SHARED_ENTITY','SAME_CANONICAL_CLAIM','REVIEWER'
  ADD COLUMN algo_version  text;
CREATE TABLE graph_clusters (
  id           uuid PRIMARY KEY,
  owner_id     uuid NOT NULL REFERENCES users(id),
  label        text NOT NULL,                          -- top shared feature, plain words
  algo_version text NOT NULL,
  size         integer NOT NULL,
  computed_at  timestamptz NOT NULL
);
CREATE TABLE graph_cluster_members (
  cluster_id       uuid NOT NULL REFERENCES graph_clusters(id) ON DELETE CASCADE,
  investigation_id uuid NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
  centrality       real,
  PRIMARY KEY (cluster_id, investigation_id)
);
CREATE INDEX ix_graph_cluster_members_case ON graph_cluster_members (investigation_id);
CREATE TABLE claim_bursts (                           -- same canonical claim in several cases in a short window
  id                 uuid PRIMARY KEY,
  owner_id           uuid REFERENCES users(id),        -- null = across public memory only
  canonical_claim_id uuid NOT NULL REFERENCES canonical_claims(id) ON DELETE CASCADE,
  window_start       timestamptz NOT NULL,
  window_end         timestamptz NOT NULL,
  case_count         integer NOT NULL,
  detected_at        timestamptz NOT NULL
);
CREATE INDEX ix_claim_bursts_owner_time ON claim_bursts (owner_id, detected_at DESC);
```

### 4.4 Findings as versions, and the audit trail (migration 0029)

Today `findings` is overwritten on retry. v2 keeps `findings` as the stable "current" row and adds an append-only version table. The API shows `current_version` and, on request, the history.

```sql
-- 0029_reviews
CREATE TABLE finding_versions (                      -- append-only
  id                 uuid PRIMARY KEY,
  finding_id         uuid NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
  version            integer NOT NULL,
  origin             text NOT NULL CHECK (origin IN ('PIPELINE','REVIEWER','IMPORT')),
  status             text NOT NULL,                  -- same checked values as findings.status
  evidence_confidence text NOT NULL,
  statement          text NOT NULL,
  confidence_score   smallint,
  p_true             real,
  interval_low       real,
  interval_high      real,
  confidence_detail  jsonb,
  evidence_ids       uuid[] NOT NULL DEFAULT '{}',   -- frozen set used at the time
  pipeline_run_id    uuid,                           -- FK to pipeline_runs (section 4.9)
  verdict_label_version text,
  created_by_user_id uuid REFERENCES users(id),      -- null for PIPELINE
  created_at         timestamptz NOT NULL,
  UNIQUE (finding_id, version)
);
ALTER TABLE findings
  ADD COLUMN current_version  integer NOT NULL DEFAULT 1,
  ADD COLUMN disposition      text NOT NULL DEFAULT 'UNREVIEWED'
      CHECK (disposition IN ('UNREVIEWED','CONFIRMED','CORRECTED','REJECTED','PUBLISHED','WITHDRAWN')),
  ADD COLUMN reviewed_at      timestamptz,
  ADD COLUMN confidence_score smallint,              -- promoted from confidence_detail (J2)
  ADD COLUMN p_true           real;
CREATE INDEX ix_findings_review_queue ON findings (disposition, confidence_score)
  WHERE disposition = 'UNREVIEWED';

CREATE TABLE reviewer_actions (                      -- append-only
  id                 uuid PRIMARY KEY,
  investigation_id   uuid NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
  finding_id         uuid NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
  finding_version    integer NOT NULL,
  actor_user_id      uuid NOT NULL REFERENCES users(id),
  organization_id    uuid,                           -- FK added in 0031
  action             text NOT NULL CHECK (action IN
                       ('CONFIRM','CORRECT','REJECT','PUBLISH','WITHDRAW','COMMENT','REQUEST_RECHECK')),
  from_status        text,
  to_status          text,
  note               text,
  created_at         timestamptz NOT NULL
);
CREATE INDEX ix_reviewer_actions_finding ON reviewer_actions (finding_id, created_at);
CREATE INDEX ix_reviewer_actions_actor   ON reviewer_actions (actor_user_id, created_at DESC);

ALTER TABLE verification_briefs DROP CONSTRAINT verification_briefs_investigation_id_key;  -- name verified in the migration
ALTER TABLE verification_briefs ADD CONSTRAINT uq_brief_case_version UNIQUE (investigation_id, version);

CREATE TABLE reports (                               -- the citeable output
  id                 uuid PRIMARY KEY,
  investigation_id   uuid NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
  finding_id         uuid NOT NULL REFERENCES findings(id),
  finding_version    integer NOT NULL,
  public_slug        text UNIQUE,                    -- null while private
  verdict_label_version text NOT NULL,
  published_by       uuid REFERENCES users(id),
  published_at       timestamptz,
  withdrawn_at       timestamptz,
  withdrawn_reason   text
);

-- Audit trail: make audit_events survive case erasure and name a real actor.
ALTER TABLE audit_events
  ADD COLUMN actor_user_id uuid,                     -- no FK: must survive user erasure
  ADD COLUMN actor_kind    text,                     -- 'SYSTEM','USER','API_KEY','REVIEWER'
  ADD COLUMN api_key_id    uuid;
```

Rules: a retry or re-assessment inserts a `finding_versions` row and bumps `findings.current_version`. A reviewer action never edits an earlier version. A published report points at one `(finding_id, finding_version)` so later work cannot change what was cited. An account cannot act on a finding unless `investigations.owner_id` is its user, or it holds a reviewer role in the owning organisation (section 4.5). Disposition `PUBLISHED` is the only path that creates a public `canonical_claims` row.

### 4.5 Organisations and roles (migration 0031)

Ownership stays `investigations.owner_id`. The identity document says to add `account_id` only if cases must outlive a user row; for newsrooms the cleaner move is a nullable `organization_id`, because a case then belongs to a team while the creator remains its owner.

```sql
-- 0031_api_access (part 1)
CREATE TABLE organizations (
  id           uuid PRIMARY KEY,
  name         text NOT NULL,
  slug         text NOT NULL UNIQUE,
  plan         text NOT NULL DEFAULT 'FREE',
  created_by   uuid NOT NULL REFERENCES users(id),
  created_at   timestamptz NOT NULL,
  disabled_at  timestamptz
);
CREATE TABLE organization_members (
  organization_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  user_id         uuid NOT NULL REFERENCES users(id),
  role            text NOT NULL CHECK (role IN ('OWNER','ADMIN','REVIEWER','ANALYST','VIEWER')),
  invited_by      uuid REFERENCES users(id),
  created_at      timestamptz NOT NULL,
  removed_at      timestamptz,
  PRIMARY KEY (organization_id, user_id)
);
ALTER TABLE investigations ADD COLUMN organization_id uuid REFERENCES organizations(id);  -- nullable, additive
CREATE INDEX CONCURRENTLY ix_investigations_org_created ON investigations (organization_id, created_at DESC)
  WHERE organization_id IS NOT NULL;
ALTER TABLE reviewer_actions ADD CONSTRAINT fk_reviewer_actions_org FOREIGN KEY (organization_id)
  REFERENCES organizations(id) NOT VALID;
```

| Role | Read org cases | Create cases | Review and publish | Manage members, keys, webhooks |
|---|---|---|---|---|
| VIEWER | yes | no | no | no |
| ANALYST | yes | yes | no | no |
| REVIEWER | yes | yes | yes | no |
| ADMIN | yes | yes | yes | yes |
| OWNER | yes | yes | yes | yes, plus billing and delete |

### 4.6 API keys, webhooks and idempotency (migration 0031)

```sql
-- 0031_api_access (part 2)
CREATE TABLE api_keys (
  id               uuid PRIMARY KEY,
  organization_id  uuid REFERENCES organizations(id),
  owner_user_id    uuid NOT NULL REFERENCES users(id),      -- principal for case ownership
  name             text NOT NULL,
  key_prefix       char(8) NOT NULL UNIQUE,                 -- shown in lists, for lookup
  key_hash         char(64) NOT NULL,                       -- SHA-256 of the secret part; secret shown once
  scopes           text[] NOT NULL,                         -- e.g. {cases:read, cases:write, claims:lookup, webhooks:manage}
  rate_limit_per_min integer NOT NULL DEFAULT 60,
  daily_quota      integer,                                 -- null = plan default
  expires_at       timestamptz,
  last_used_at     timestamptz,
  rotated_from_id  uuid REFERENCES api_keys(id),
  revoked_at       timestamptz,
  created_at       timestamptz NOT NULL
);
CREATE TABLE webhook_endpoints (
  id               uuid PRIMARY KEY,
  organization_id  uuid REFERENCES organizations(id),
  owner_user_id    uuid NOT NULL REFERENCES users(id),
  url              text NOT NULL,                           -- https only, checked against private ranges at save and at send
  secret_encrypted text NOT NULL,                           -- app-encrypted; signs the body with HMAC-SHA256
  events           text[] NOT NULL,                         -- e.g. {case.completed, case.failed, finding.updated}
  status           text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','PAUSED','DISABLED')),
  consecutive_failures integer NOT NULL DEFAULT 0,
  created_at       timestamptz NOT NULL
);
CREATE TABLE webhook_deliveries (
  id               uuid PRIMARY KEY,
  endpoint_id      uuid NOT NULL REFERENCES webhook_endpoints(id) ON DELETE CASCADE,
  event_id         uuid NOT NULL,                           -- the outbox event; stable across retries
  event_type       text NOT NULL,
  attempt          integer NOT NULL,
  status_code      integer,
  error            text,
  next_attempt_at  timestamptz,
  delivered_at     timestamptz,
  created_at       timestamptz NOT NULL,
  UNIQUE (endpoint_id, event_id, attempt)
);
CREATE INDEX ix_webhook_deliveries_due ON webhook_deliveries (next_attempt_at) WHERE delivered_at IS NULL;
CREATE TABLE idempotency_keys (
  principal        text NOT NULL,                           -- 'user:<id>' or 'key:<id>'
  key              text NOT NULL,
  request_hash     char(64) NOT NULL,
  response_status  integer,
  response_body    jsonb,
  created_at       timestamptz NOT NULL,
  expires_at       timestamptz NOT NULL,
  PRIMARY KEY (principal, key)
);
CREATE INDEX ix_idempotency_expires ON idempotency_keys (expires_at);
```

Notes: `processing_jobs.idempotency_key` stays for job creation. `idempotency_keys` covers every mutating API call and replays the stored response when the key and body match (409 or 422 when the body differs). Webhook delivery rows reuse the existing `outbox_events` as the event source, so there is one dispatcher pattern.

### 4.7 Usage ledger and credits (ADR-011; migration 0031, or 0033 if billing ships on its own)

ADR-011 defines `credit_ledger`. This section adds the shape and a separate usage table, because quotas and credits are different things: a quota stops abuse, a credit is money.

```sql
CREATE TABLE credit_ledger (                         -- append-only, balance is a SUM
  id               uuid PRIMARY KEY,
  account_id       uuid NOT NULL REFERENCES accounts(id),   -- no cascade: finance outlives erase
  organization_id  uuid REFERENCES organizations(id),
  entry_type       text NOT NULL CHECK (entry_type IN ('GRANT','PURCHASE','RESERVE','SETTLE','REFUND','ADJUSTMENT')),
  amount           integer NOT NULL,                        -- signed credits
  investigation_id uuid REFERENCES investigations(id) ON DELETE SET NULL,
  api_key_id       uuid REFERENCES api_keys(id),
  idempotency_key  text NOT NULL UNIQUE,
  reason           text,
  provider_txn_id  text,                                    -- M-Pesa or card reference; unique per provider
  created_at       timestamptz NOT NULL
);
CREATE INDEX ix_credit_ledger_account_time ON credit_ledger (account_id, created_at DESC);
CREATE UNIQUE INDEX uq_credit_ledger_provider_txn ON credit_ledger (provider_txn_id) WHERE provider_txn_id IS NOT NULL;

CREATE TABLE usage_events (                          -- what a principal consumed, for quotas and bills
  id               uuid PRIMARY KEY,
  principal        text NOT NULL,                           -- 'user:<id>' or 'key:<id>'
  account_id       uuid REFERENCES accounts(id),
  kind             text NOT NULL CHECK (kind IN ('CASE_CREATED','MEMORY_LOOKUP','MEMORY_SERVED','REPORT_EXPORT','WEBHOOK_SENT')),
  units            integer NOT NULL DEFAULT 1,
  investigation_id uuid REFERENCES investigations(id) ON DELETE SET NULL,
  created_at       timestamptz NOT NULL
);
CREATE INDEX ix_usage_events_principal_time ON usage_events (principal, created_at DESC);
```

Per-minute counters live in Redis (cheap, expire by themselves). `usage_events` is the durable daily and monthly truth and rolls up to a daily table after 90 days. A claim-memory hit served at reduced cost writes a `SETTLE` with a smaller amount and a `MEMORY_SERVED` usage event, so the ADR-011 follow-up on claim cache has what it needs.

### 4.8 Retention, export and erase (migration 0032)

```sql
-- 0032_privacy
CREATE TABLE data_subject_requests (
  id            uuid PRIMARY KEY,
  account_id    uuid NOT NULL REFERENCES accounts(id),
  kind          text NOT NULL CHECK (kind IN ('EXPORT','ERASE')),
  status        text NOT NULL DEFAULT 'REQUESTED'
                  CHECK (status IN ('REQUESTED','RUNNING','DONE','FAILED','CANCELLED')),
  requested_at  timestamptz NOT NULL,
  due_at        timestamptz NOT NULL,            -- legal deadline to be confirmed with counsel
  completed_at  timestamptz,
  result_key    text,                            -- export file in object storage, expires after 7 days
  counts        jsonb,                           -- rows exported or removed per table, no content
  error         text
);
CREATE TABLE consents (
  id            uuid PRIMARY KEY,
  account_id    uuid NOT NULL REFERENCES accounts(id),
  purpose       text NOT NULL CHECK (purpose IN ('STAGE_SAMPLE_CAPTURE','TRAINING_USE','PUBLISH_CASE','NEWSROOM_SHARING')),
  text_version  text NOT NULL,
  granted_at    timestamptz NOT NULL,
  withdrawn_at  timestamptz
);
CREATE INDEX ix_consents_account_purpose ON consents (account_id, purpose);
CREATE TABLE retention_runs (
  id            uuid PRIMARY KEY,
  table_name    text NOT NULL,
  dry_run       boolean NOT NULL,
  rows_matched  integer NOT NULL,
  rows_deleted  integer NOT NULL,
  started_at    timestamptz NOT NULL,
  finished_at   timestamptz
);
ALTER TABLE accounts  ADD COLUMN erased_at timestamptz;
ALTER TABLE investigations
  ADD COLUMN deleted_at timestamptz,
  ADD COLUMN erased_at  timestamptz;
ALTER TABLE stage_samples ADD COLUMN consent_id uuid REFERENCES consents(id);
```

Retention schedule (PROPOSED; periods need the owner's and counsel's approval, and each job has a dry-run mode that only writes `retention_runs`):

| Data | Keep | Action | Note |
|---|---|---|---|
| WhatsApp conversation, draft, inbound events | `expires_at` (current) | delete (exists) | Add inbound events purge by their own `expires_at` |
| Login codes, attempts | 24 h after expiry | delete | |
| Web sessions | 30 days after expiry or revoke | delete | |
| Anonymous users without cases | 90 days | delete | |
| Outbox events dispatched | 7 days | delete | |
| Processing jobs finished | 90 days | delete | |
| Model usage records | 90 days raw | roll up, archive | Totals kept for cost and ADR-011 |
| Stage samples | 180 days, and only with consent | delete | Consent withdrawn means delete within 30 days |
| Search traces JSON | 30 days | truncate JSON | |
| Cases (private) | until the owner deletes or 24 months idle | soft delete, then erase after 30 days | Owner is told before idle delete |
| Published reports and public canonical claims | until withdrawn | keep | Withdrawal hides the page and sets `withdrawn_at` |
| Credit ledger | 7 years (tax and audit; confirm) | keep | Personal fields live only on `accounts` |
| Audit events | 24 months | archive, then delete | Erase keeps ids and types, drops `event_metadata` |

Export job: collects, for one account, `accounts` (hint only), identities (references, not numbers), cases with submissions, claims, findings and versions, evidence excerpts, reviewer actions, graph edges, conversations if still alive, consents, ledger entries. Output is one JSON file plus the media objects, zipped, stored in object storage with a 7 day expiry, downloaded through an authenticated link.

Erase job order (each step idempotent, resumable, counts recorded in `data_subject_requests.counts`):
1. Mark `accounts.disabled_at`, revoke sessions and API keys, pause webhooks.
2. Delete media objects listed in `media_assets.storage_key` and `sources.content_storage_key` for the owner's cases.
3. Delete conversations, preferences, identities, login codes (this removes the WhatsApp reply route; test required by the work package).
4. For each case: if it has a published report, detach it to an anonymised owner and keep the report; otherwise set `deleted_at`, then hard delete after 30 days, which cascades to claims, evidence, findings and versions.
5. Delete `case_edges`, `entities`, `graph_clusters`, private `canonical_claims` of the owner.
6. Blank `accounts.phone_hint`, set `erased_at`. Keep the row and the ledger.
7. Write an `audit_events` row of kind `ERASED` with counts only.

### 4.9 Provider and model run records, dataset snapshots, evaluation runs (training lineage)

ADR-013 rule 5: every output records who answered. Today `model_usage_records` has provider, model and purpose, and `search_traces` has the provider. Missing: which pipeline run, which prompt bundle, whether the answer came from the primary or the fallback, and whether it was a shadow run. These are needed before any dataset can be filtered by source.

```sql
-- 0028 (lineage columns are additive and small, so they ship with claim memory)
CREATE TABLE pipeline_runs (
  id                  uuid PRIMARY KEY,
  investigation_id    uuid NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
  trigger             text NOT NULL CHECK (trigger IN ('CREATE','RETRY','CONTINUE','RECHECK','SHADOW')),
  code_version        text NOT NULL,                       -- git sha
  prompt_bundle       text,                                -- hash of all prompt versions used
  policy_version      text,                                -- verdict_policy and confidence method versions
  started_at          timestamptz NOT NULL,
  finished_at         timestamptz,
  outcome             text
);
CREATE INDEX ix_pipeline_runs_case ON pipeline_runs (investigation_id, started_at DESC);
ALTER TABLE model_usage_records
  ADD COLUMN pipeline_run_id   uuid,
  ADD COLUMN route             text,                       -- 'PRIMARY','FALLBACK'
  ADD COLUMN provider_model_version text,                  -- as returned by the provider
  ADD COLUMN provider_request_id    text,
  ADD COLUMN is_shadow         boolean NOT NULL DEFAULT false,
  ADD COLUMN cost_micro_usd    integer;                    -- computed from a price table in code
ALTER TABLE search_traces  ADD COLUMN pipeline_run_id uuid;
ALTER TABLE evidence       ADD CONSTRAINT fk_evidence_run FOREIGN KEY (run_id) REFERENCES pipeline_runs(id) NOT VALID;
```

Dataset and evaluation tables depend on consent (0032) and on reviewer labels (0029), and the reserved numbers do not include them. PROPOSED as the next free migration after 0032 (called 0033 here, to be allocated by the lead engineer):

```sql
-- 0033_datasets_and_evals (PROPOSED, number not reserved)
CREATE TABLE dataset_snapshots (
  id            uuid PRIMARY KEY,
  name          text NOT NULL,
  purpose       text NOT NULL CHECK (purpose IN ('EVAL','FINE_TUNE','SHADOW_SAMPLE')),
  filter_spec   jsonb NOT NULL,                  -- exact query: dates, providers allowed, consent purpose, labels
  item_count    integer NOT NULL,
  content_sha256 char(64) NOT NULL,              -- hash of the sorted item list
  created_by    uuid NOT NULL REFERENCES users(id),
  created_at    timestamptz NOT NULL
);
CREATE TABLE dataset_items (
  snapshot_id       uuid NOT NULL REFERENCES dataset_snapshots(id) ON DELETE CASCADE,
  finding_id        uuid NOT NULL REFERENCES findings(id),
  finding_version   integer NOT NULL,
  label_status      text NOT NULL,               -- the reviewer-confirmed verdict
  consent_id        uuid REFERENCES consents(id),
  redacted_input    text,                        -- redacted, never raw chat text
  PRIMARY KEY (snapshot_id, finding_id, finding_version)
);
CREATE TABLE evaluation_runs (
  id            uuid PRIMARY KEY,
  snapshot_id   uuid NOT NULL REFERENCES dataset_snapshots(id),
  candidate     text NOT NULL,                   -- provider and model id, or pipeline code version
  baseline      text,
  started_at    timestamptz NOT NULL,
  finished_at   timestamptz,
  metrics       jsonb NOT NULL DEFAULT '{}',     -- includes wrong_direction_count, which the gate requires to be 0
  passed_gate   boolean
);
CREATE TABLE evaluation_results (
  evaluation_run_id uuid NOT NULL REFERENCES evaluation_runs(id) ON DELETE CASCADE,
  finding_id        uuid NOT NULL,
  finding_version   integer NOT NULL,
  predicted_status  text NOT NULL,
  expected_status   text NOT NULL,
  wrong_direction   boolean NOT NULL,
  model_usage_record_id uuid REFERENCES model_usage_records(id) ON DELETE SET NULL,
  PRIMARY KEY (evaluation_run_id, finding_id, finding_version)
);
```

A dataset item is allowed only when its case owner has an active `consents` row for the stated purpose, the producing `model_usage_records.provider` is allowed by the snapshot filter (hosted-output terms, ADR-013 cautions), and the label comes from a `reviewer_actions` row. The filter and the hash make a snapshot reproducible.

### 4.10 Where each PROPOSED table lands

| Migration | Contents | Work package |
|---|---|---|
| 0028 | `claims` columns, `canonical_claims`, `claim_lsh_bands`, `claim_memory_hits`, optional `claim_embeddings`, `pipeline_runs`, lineage columns on `model_usage_records` and `search_traces` | `claim-memory` (lineage columns agreed with the lead) |
| 0029 | `finding_versions`, `reviewer_actions`, `reports`, `findings` columns, `verification_briefs` unique change, `audit_events` columns | `review-workflow` |
| 0030 | `entities`, `entity_aliases`, `entity_mentions`, `case_edges` columns, `graph_clusters`, `graph_cluster_members`, `claim_bursts` | `entity-graph` |
| 0031 | `organizations`, `organization_members`, `investigations.organization_id`, `api_keys`, `webhook_endpoints`, `webhook_deliveries`, `idempotency_keys`, `credit_ledger`, `usage_events` | `api-platform` (credits move to 0033 if billing is separate) |
| 0032 | `data_subject_requests`, `consents`, `retention_runs`, `accounts.erased_at`, `investigations.deleted_at` and `erased_at`, `stage_samples.consent_id` | `identity-privacy` |
| 0033 (not reserved) | `dataset_snapshots`, `dataset_items`, `evaluation_runs`, `evaluation_results` | lead to allocate |
| Cleanup (not reserved) | indexes I1 to I9, columns J1, J2, J6, checks J7, drop J4 | lead to allocate, can be split across the numbers above |

## 5. Migration strategy

### 5.1 Expand, backfill, enforce

Every change follows three releases. Nothing is renamed or dropped in the release that introduces its replacement.

| Step | What happens | Old code still works? | Example |
|---|---|---|---|
| 1. Expand | Add nullable columns, new tables, new indexes (`CONCURRENTLY`). No `NOT NULL`, no new `CHECK` on existing rows | Yes, it ignores them | 0028 adds `claims.signature`, `canonical_claim_id` |
| 2. Dual write and backfill | New code writes both shapes. A re-runnable script fills old rows in batches (pattern: `app.db.backfill_account_owners`, migration 0026) | Yes | Backfill `claims.signature`; copy `sender_ref` into a real column |
| 3. Enforce | Add `FOREIGN KEY ... NOT VALID`, then `VALIDATE CONSTRAINT`. Add `CHECK ... NOT VALID`, then `VALIDATE`. Then `SET NOT NULL` (PostgreSQL 12 and later uses the validated check and skips the scan) | Only after all writers are new | `claims.canonical_claim_id` FK validated after backfill |
| 4. Contract | Drop the old column or table one release later | n/a | Drop `whatsapp_conversations.processed_events` |

### 5.2 Zero-downtime rules for Render

Render runs `preDeployCommand: alembic upgrade head` while the old API and worker still serve traffic (identity doc, runbook step 2). So every migration must be safe for the previous release.

| Rule | Reason |
|---|---|
| Set `SET lock_timeout = '5s'` and `statement_timeout = '60s'` at the start of each migration, and retry the deploy on a lock timeout | A queued `ALTER TABLE` blocks all readers behind it |
| Build indexes with `CREATE INDEX CONCURRENTLY` inside `op.get_context().autocommit_block()`; check `pg_index.indisvalid` afterwards and drop a failed invalid index before retrying | Plain `CREATE INDEX` blocks writes |
| Add columns as nullable with no default, or with a constant default (PostgreSQL 11 and later does not rewrite) | A volatile default or type change rewrites the table |
| No column rename, no type change, no `DROP COLUMN` in the same release as the code that stops using it | Old code is still running during the deploy |
| Add foreign keys `NOT VALID`, validate in a later step (validation takes a weaker lock) | Avoids a long `SHARE ROW EXCLUSIVE` lock |
| Do not add values to native enums in a transaction block with other statements; new status columns use `text` plus `CHECK` | `ALTER TYPE ... ADD VALUE` restrictions |
| Backfills run as a separate command after the deploy, in batches of 500 to 1 000 rows with a short sleep, idempotent, resumable by `id` | Migrations should stay fast; the deploy must not time out |
| Each migration has a tested `downgrade()` on a throwaway PostgreSQL 16 and states what data a downgrade loses (0026 is the model: a move log makes it reversible) | The work packages require upgrade and downgrade tests |
| pgvector: the extension is created by a separate, optional migration step guarded by a check on `pg_available_extensions`. Tables that need it are created only if it exists, and the feature flag is off otherwise | Keeps the base schema portable and cheap; SQLite test runs skip it |
| A migration never reads or writes `source_metadata` text for personal data into logs | Privacy; 0026 logs counts only |

### 5.3 Order of work

1. 0028 and 0029 first. They are pure additions and unblock claim memory and reviews. `pipeline_runs` goes in with 0028 so findings and model records can reference a run from day one.
2. Cleanup indexes I1, I2 (outbox partial index), I4. Cheap and safe.
3. 0030 after claim memory, because `case_edges.kind = 'SAME_CANONICAL_CLAIM'` and `claim_bursts` need `canonical_claims`.
4. 0031 and 0032 can ship in parallel. 0032's erase job must know every table that holds person data, so it is built last and tested against a database that has all tables from 0028 to 0031.
5. Constraint enforcement (step 3 above) for the new columns only after production shows zero null rows.

### 5.4 Test matrix per migration

| Check | How |
|---|---|
| Upgrade from 0027 and downgrade to 0027 on PostgreSQL 16 with seeded legacy rows | Throwaway database, as done for 0026 |
| Old application code against the new schema | Run the existing test suite against the migrated database before changing code |
| Idempotent backfill | Run twice, assert second run changes zero rows |
| Lock behaviour | Run a long read in one session during migration, assert it is not blocked |
| Isolation | Claim memory and entity lookups never return another owner's private row (test in each work package) |

### 5.5 Archiving append-only tables

Targets: `audit_events`, `model_usage_records`, `outbox_events` (dispatched), `finding_versions` (never archived, they are the record), `credit_ledger` (never archived or deleted).

| Option | Cost | When to use |
|---|---|---|
| A. Batch job: select rows older than the cut-off in batches, write gzip JSONL to object storage under `archive/<table>/<yyyy>/<mm>/`, verify row count and SHA-256, then delete the batch | Only storage cost, no schema change | Default. Start here |
| B. Monthly range partitions (`PARTITION BY RANGE (created_at)`), detach and dump old partitions | Needs the partition key in the primary key, so tables must be rebuilt (create new partitioned table, copy in batches, swap names in a short lock) | Only when a table passes about 5 million rows or deletes become slow |

Rules: archive objects are encrypted and have their own retention (24 months, then deleted). An erase request applies to archives too, so archive files carry no personal data other than ids and the `actor_user_id`, and the erase job rewrites or drops archive months that contain the erased user's rows when the content is personal. Audit archives therefore store event types and ids, not message text.

## 6. Backup and restore

| Item | PROPOSED rule |
|---|---|
| Managed backups | Use Render PostgreSQL backups. The retention window and point-in-time recovery depend on the plan; confirm the plan's window before launch and record it in `docs/operations/` |
| Logical backup | Nightly `pg_dump -Fc` of the database to object storage, encrypted with a key kept outside the platform (age or GPG). Keep 14 daily and 6 monthly copies. This also covers moving provider |
| Object storage | Media and archives need their own lifecycle rule and a copy in a second bucket. Database restore alone does not restore files |
| Targets | RPO 24 hours (nightly dump) or 5 minutes if PITR is on; RTO 4 hours for the pilot |
| Restore drill | Monthly: restore the newest dump into a throwaway database, run `alembic current`, `alembic upgrade head`, the ownership query from the identity runbook, and a row count comparison. Record the result |
| Before a migration | Take a manual backup first (identity runbook step 1). For 0029, 0031 and 0032 also record row counts of the touched tables |
| Erasure and backups | A restored backup can contain erased data. `data_subject_requests` (kept in a separate, small export outside the main backup chain, or re-read from the audit archive) lets operations replay erasures right after a restore, before traffic returns. Backups expire in at most 35 days, so erased data leaves them on a known date. State this in the privacy notice |
| Secrets | `WHATSAPP_IDENTITY_KEY`, the recipient encryption key and the webhook secret key are not in the dump. Losing them makes `account_identities` unusable, so they are escrowed separately. Key rotation needs a re-keying job for identities and recipients (identity-privacy work package) |
| Redis | Treated as disposable (queue and counters). After a Redis loss the outbox re-dispatches undispatched events, and job leases expire and recover (`recover_stalled_investigations`). No restore needed |

## 7. Open points for the lead engineer and product owner

| # | Question | Needed by |
|---|---|---|
| 1 | Verdict label: keep `INSUFFICIENT_EVIDENCE` as code with a display label (option A, section 3.6) | Before the API contract is published |
| 2 | Allocate numbers for the cleanup migration and for 0033 (datasets and evaluations) | Before 0029 starts |
| 3 | Retention periods in section 4.8 and the statutory response times for access and erasure requests under the Kenya Data Protection Act 2019, confirmed by counsel | Before 0032 |
| 4 | Whether credits ship in 0031 or in a separate migration | Before 0031 |
| 5 | Whether public canonical claims need a second reviewer before publish | Before 0029 |
| 6 | Render plan: backup window, PITR, pgvector availability | Before launch |
