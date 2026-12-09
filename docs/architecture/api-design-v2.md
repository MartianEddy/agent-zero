# API design v2

Status: DRAFT for review. Owner: data-and-API agent. Date: 2026-12-09.
Scope: the HTTP API as built, its inconsistencies, and a PROPOSED v2 public API with authentication, pagination, errors, quotas, versioning and a compatibility plan that keeps the existing web client working. Companion: `docs/architecture/data-model-v2.md` (tables named here are defined there).

Sources read: `backend/app/modules/investigations/routes.py` and `schemas.py`, `case_graph/routes.py`, `accounts/routes.py`, `channels/whatsapp.py` and `clickcast.py`, `health/routes.py`, `main.py`, `frontend/src/app/api/**/route.ts`, `docs/architecture/identity-and-services.md`, `docs/architecture/algorithms/CONTRACT.md`, ADR-010, 011, 013, work packages. Route line numbers move while other agents edit `routes.py`, so this document names functions and paths, not lines.

## 1. Principles

| # | Principle | Consequence |
|---|---|---|
| 1 | Evidence first | A finding is never returned without its evidence links, confidence detail and limitations. The API has no endpoint that returns a verdict alone |
| 2 | AI investigates, humans decide | Every finding exposes `disposition` (`UNREVIEWED`, `CONFIRMED`, ...) and its version history. Scores describe evidence strength and never claim truth |
| 3 | One owner rule | Every case is owned by the account's `users` row on every channel. All reads and writes filter by it. A case that is not yours answers 404, not 403 (current behaviour, kept) |
| 4 | Provider independence | Responses name the provider and model that answered (`produced_by`), but no field, path or error code depends on a vendor. Vendor failures map to neutral codes |
| 5 | Privacy by default | Lists return ids, titles and statuses. Raw submitted text, media and WhatsApp references are returned only on the single-case read by the owner. Webhooks carry ids, not content |
| 6 | Cheap to run | No new service. Rate limits in Redis, quotas in PostgreSQL, cursors instead of counts, ETags on reads |
| 7 | Additive within a major version | New fields, endpoints and optional parameters are allowed. Clients must ignore unknown fields and unknown enum values |
| 8 | Contract first | A change to the public API is a change to a registered contract (section 7) before it is code |
| 9 | Stable codes, changeable words | Verdict `code` is stable. `label` is presentation and versioned (`label_set`), which settles the INCONCLUSIVE question without a migration (data model section 3.6) |

## 2. Current endpoint inventory (as built)

All paths are under `/api/v1` (`main.py` includes every router with that prefix). "Web proxy" means the call must carry `X-Agent-Zero-Proxy: <WEB_PROXY_SECRET>` and `X-Agent-Zero-Client: <browser id>` (32 to 128 characters of `[A-Za-z0-9_-]`), plus `X-Agent-Zero-Session` when a person is signed in. Dependency: `bind_web_client` (investigations, graph) or `require_web_server` (accounts).

### 2.1 Health

| Method | Path | Auth | Owner scope | Purpose | Notes |
|---|---|---|---|---|---|
| GET | `/health` | none | none | Liveness | `{"status":"ok"}` |
| GET | `/ready` | none | none | Readiness and configuration summary | Returns 503 when not ready. Also reports provider configuration state (for example Exa `configured` or `missing_api_key`) to anyone |

### 2.2 Investigations (case) routes, `investigations/routes.py`

| Method | Path | Auth | Owner scope | Purpose | Response |
|---|---|---|---|---|---|
| POST | `/investigations/triage` | Web proxy | owner; daily case limit | Extract claims with a model, store a draft, pause for human edit | 200, untyped dict |
| POST | `/investigations/{id}/continue` | Web proxy | owner | Confirm edited claims (1 to 3) and queue research | 202 `InvestigationResponse`; 404 if draft gone |
| POST | `/investigations` | Web proxy; optional `Idempotency-Key` | owner; daily case limit | Create a case from text or URL and queue it | 202 `InvestigationResponse` |
| POST | `/investigations/media` | Web proxy; multipart | owner; daily case limit | Create a case from an image or other media | 202; 413 too large, 415 type, 422 invalid, 503 storage |
| GET | `/investigations` | Web proxy | owner plus linked WhatsApp cases (`readable_by_web_user`) | Recent cases, newest first, max 50 | bare array `InvestigationResponse[]` |
| GET | `/investigations/history` | Web proxy | same | Compact history rows (title, verdict, source count), max 50 | bare array `InvestigationHistoryResponse[]` |
| GET | `/investigations/reference/{reference}` | Web proxy | same | Look a case up by its short reference | `InvestigationResponse` |
| GET | `/investigations/{id}` | Web proxy | same | One case: status, stage, failure reason | `InvestigationResponse` |
| POST | `/investigations/{id}/retry` | Web proxy | owner only (no linked-WhatsApp read bridge) | Re-queue a failed case within the model-call budget | 202; 409 with reason text |
| GET | `/investigations/{id}/media-preview` | Web proxy | same as read | Stream the stored image preview | binary; 404 or 503 |
| GET | `/investigations/{id}/results` | Web proxy | same as read | Claims, findings, evidence, sources, confidence detail, brief | untyped dict |
| GET | `/investigations/{id}/export` | Web proxy | same as read | Download the results projection as JSON | file download |

### 2.3 Case graph, `case_graph/routes.py`

| Method | Path | Auth | Owner scope | Purpose | Response |
|---|---|---|---|---|---|
| GET | `/graph?include_rejected=false` | Web proxy | owner | Nodes, edges, clusters | untyped dict |
| POST | `/graph/rebuild` | Web proxy | owner | Recompute edges synchronously | `{cases, created, updated, removed}` |
| POST | `/graph/edges/{edge_id}/review` | Web proxy | owner | Body `{decision: CONFIRMED or REJECTED}` | edge dict; 404 `Link not found` |
| GET | `/investigations/{id}/related` | Web proxy | owner | Ranked related cases with reasons | dict; 404 |

### 2.4 Accounts, `accounts/routes.py` (prefix `/auth`)

All answer 404 unless `ACCOUNTS_ENABLED`. Dependency `require_web_server` checks only the proxy secret. In development and test with no secret set they are open.

| Method | Path | Auth | Purpose | Response |
|---|---|---|---|---|
| POST | `/auth/otp/request` | Web proxy plus Turnstile; headers client, client IP | Send a login code to a WhatsApp number | 202 `OtpRequested`, same body whether or not the number exists |
| POST | `/auth/otp/verify` | Web proxy; headers client, IP, user agent | Check the code, create account if new, open a session | `SessionResponse` (token for the proxy to set as an httpOnly cookie) |
| GET | `/auth/me` | Web proxy plus `X-Agent-Zero-Session` | Current account | `AccountResponse` |
| GET | `/auth/sessions` | same | List devices | `SessionItem[]` |
| DELETE | `/auth/sessions/{session_id}` | same | Sign out one device | 204 |
| POST | `/auth/logout` | same | Sign out | 204 |
| POST | `/auth/logout-others` | same | Sign out other devices | 200 with body |
| DELETE | `/auth/account` | same | Delete account (sessions, identities, codes). Cases stay under the old user | 204 |

### 2.5 Channels

| Method | Path | Auth | Purpose | Notes |
|---|---|---|---|---|
| GET | `/channels/whatsapp/webhook` | `hub.verify_token` compared in constant time | Meta subscription handshake | 404 when WhatsApp is not configured or conversation mode is off |
| POST | `/channels/whatsapp/webhook` | `X-Hub-Signature-256` HMAC-SHA256 of the body with the app secret (Cloudflare Worker verifies and forwards) | Receive messages and status events | Idempotent by `(provider, message_id)` in `whatsapp_inbound_events`. Each turn resolves the sender's account |
| GET | `/channels/clickcast/health` | `Authorization: Bearer <CLICKCAST_API_TOKEN>` | Legacy partner health | Separate owner (`CLICKCAST_OWNER_ID`) |
| POST | `/channels/clickcast/investigations` | Bearer token | Legacy partner creates a case | 202 `InvestigationResponse` |
| POST | `/channels/clickcast/result` | Bearer token | Legacy partner reads a result | 200, a POST used for a read |

### 2.6 Web client surface (Next.js proxy)

`frontend/src/app/api/**/route.ts` forwards to the routes above through `backendFetch`, which adds the proxy headers and the session. Proxied: `auth/{account,logout,logout-others,me,otp/request,otp/verify,sessions,sessions/[id]}`, `graph`, `graph/edges/[edgeId]/review`, `investigations`, `investigations/{history,media,reference,triage}`, `investigations/[id]` and its `continue`, `export`, `media-preview`, `related`, `results`. `retry` and `graph/rebuild` have no proxy route in the repository listing (retry is reachable only if the client calls it another way; verify before relying on it). The proxy returns `{"detail": "..."}` with 503 when the API is unreachable, and the client reads `detail`. This is the contract the compatibility plan protects.

## 3. Inconsistencies found

| # | Finding | Where | Effect | PROPOSED fix |
|---|---|---|---|---|
| A1 | Three authentication mechanisms (proxy headers, Bearer token, HMAC signature), no API key. Accounts use a weaker dependency than cases (no client id check) | `bind_web_client`, `require_web_server`, `clickcast.py` | Newsrooms cannot call the API. Behaviour differs between route groups | One principal resolver (section 5) |
| A2 | Audit events are written with the fixed actor `local-development-user` in retry and triage-confirm | `routes.py` | The audit trail names no one | Actor from the resolved principal; `audit_events.actor_user_id`, `actor_kind` (data model 4.4) |
| A3 | Read bridge asymmetry: reads accept linked WhatsApp cases (`readable_by_web_user`), retry and continue do not | `routes.py` | A person sees a case on the web but cannot retry it | Gone once ownership is unified (migration 0026 done); delete the bridge, then all verbs agree |
| A4 | Resource is called `investigation` in the API, "case" in the UI and docs, "check" in copy | all | Confusion for API users | v2 resource name `cases`; v1 name kept |
| A5 | Same resource has two creators: JSON `POST /investigations` and multipart `POST /investigations/media`; triage is a third path with a different response | `routes.py` | Clients branch on input type | v2: one `POST /cases` accepting JSON or multipart; triage is a `mode` option |
| A6 | Verb paths: `/triage`, `/continue`, `/retry`, `/graph/rebuild`, `/graph/edges/{id}/review` | all | Hard to document or authorise by resource | Sub-resources and actions with scopes (section 4) |
| A7 | `/results`, `/triage`, `/graph`, `/related` return `dict[str, object]` with no `response_model` | `routes.py`, `case_graph/routes.py` | The OpenAPI file has no schema for the most important responses. The web types are hand-written | Define Pydantic models first, then register the contract |
| A8 | Lists are bare arrays, no cursor, hard-coded 50. `/investigations` and `/investigations/history` overlap | `list_recent` | Cannot page, cannot filter | Cursor pagination in v2. v1 stays as is |
| A9 | Status codes: triage (a model call) returns 200 while create returns 202; `/graph/rebuild` is synchronous; `/auth/logout-others` returns a body while other logouts return 204; ClickCast `/result` is a POST for a read | various | Clients cannot rely on a pattern | Section 6.7 (async) and a codes table |
| A10 | Error body is `{detail: string}` for handled errors, but FastAPI validation errors return `detail` as a list. No machine code, no request id | all | Clients parse text such as "daily limit" | Error envelope (section 6.4) that keeps `detail` as a string |
| A11 | Idempotency only on `POST /investigations`, optional, and falls back to a random UUID when the header is absent (so a retry creates a second case). Triage, media, retry have none | `create_investigation` | Double click or network retry creates duplicate cost | Section 6.3 |
| A12 | Limits: the daily case limit runs on triage, create and media. Retry has a model-call budget but no daily check. No per-minute limit on any case route. OTP routes have their own limiter | `enforce_daily_case_limit` | A burst is limited only by the daily count | Per-principal quotas (section 6.5) |
| A13 | `/ready` is unauthenticated and reveals which providers are configured | `health/routes.py` | Information for an attacker | Keep `/health` public. Make `/ready` return only `ready` or `not_ready` publicly, with details behind an internal token |
| A14 | Webhook and legacy channels return 404 when disabled, accounts return 404 when disabled, bad auth returns 401: reasonable, but the 503 "Authentication adapter is not configured" for a missing proxy secret in production hides a deploy error as a service outage | `current_owner_id` | Hard to alert on | Use a distinct `code` (`server_misconfigured`) in the envelope |
| A15 | Verdict vocabulary: stored codes (`INSUFFICIENT_EVIDENCE`, `PARTLY_TRUE`, `NOT_VERIFIABLE`) differ from the approved wording (`UNVERIFIED`, `INCONCLUSIVE`) | `OPEN-QUESTIONS.md` | Docs, UI and API disagree | `verdict.code` plus `verdict.label` and `label_set` |
| A16 | `api-contracts/` is empty and no contract is registered with `seos` | `docs/architecture/api-contracts/` | No consumer can depend on a version | Section 7 |
| A17 | Case path space is split: `/investigations/{id}/related` is served by the graph module under the same prefix as the investigations router | `case_graph/routes.py` | A reader of one router misses a route; contract export mixes owners | In v2, `/cases/{id}/related` documented under graph; keep the module split |

## 4. PROPOSED v2 resources and endpoints

Surface: `/api/v2` (public surface). Existing `/api/v1` stays as the web surface (section 8). v2 uses the plural resource `cases`, though the table stays `investigations`. All v2 calls return the standard error envelope. "Scope" is the API key scope (section 5.3); a web session has all scopes of its role. "Status" means success code.

### 4.1 Cases

| Method | Path | Scope | Status | Purpose |
|---|---|---|---|---|
| POST | `/cases` | `cases:write` | 202 | Create a case. JSON body (`input_type`, `content`, `options`) or multipart for media. `options.mode`: `direct` (default for API keys) or `triage` (stops at claim confirmation, web default). Requires `Idempotency-Key`. Writes a credit `RESERVE` when billing is on |
| GET | `/cases` | `cases:read` | 200 | Page of cases. Filters in 6.2 |
| GET | `/cases/{case_id}` | `cases:read` | 200 | Status, stage, verdict summary, links. Poll target (6.7) |
| GET | `/cases/{case_id}/results` | `cases:read` | 200 | Claims, findings, evidence, sources, brief. Same content as v1 `/results` with a typed schema |
| POST | `/cases/{case_id}/confirm` | `cases:write` | 202 | Confirm edited claims after triage (v1 `continue`) |
| POST | `/cases/{case_id}/retry` | `cases:write` | 202 | Retry within budget. 409 `retry_unavailable` with `reason` |
| POST | `/cases/{case_id}/recheck` | `cases:write` | 202 | New pipeline run for a stale case. New finding version, old one kept |
| DELETE | `/cases/{case_id}` | `cases:write` | 204 | Soft delete (`deleted_at`). Erased for good after the retention window |
| GET | `/cases/{case_id}/export` | `cases:read` | 200 | JSON download of the results projection |
| GET | `/cases/{case_id}/media/{asset_id}/preview` | `cases:read` | 200 | Stored preview image |

`GET /cases/{id}` shape (additive to v1 `InvestigationResponse`; `id`, `reference`, `status`, `input_type`, `current_stage`, `created_at`, `failure_reason` keep their names):

```json
{
  "id": "uuid", "reference": "AZ-2026-ABC123", "status": "COMPLETE", "current_stage": "DONE",
  "input_type": "TEXT", "channel": "API", "created_at": "2026-12-09T10:00:00Z",
  "organization_id": null, "failure_reason": null,
  "verdict": {"code": "SUPPORTED", "label": "Supported by evidence", "label_set": "2026-12", "disposition": "UNREVIEWED"},
  "links": {"self": "/api/v2/cases/uuid", "results": "/api/v2/cases/uuid/results", "related": "/api/v2/cases/uuid/related"}
}
```

### 4.2 Claims, findings, sources

| Method | Path | Scope | Status | Purpose |
|---|---|---|---|---|
| GET | `/cases/{case_id}/claims` | `cases:read` | 200 | Claims of a case with `claim_type`, `needs_deep_investigation`, `canonical_claim_id` |
| GET | `/claims/{claim_id}` | `cases:read` | 200 | One claim and its findings |
| GET | `/cases/{case_id}/findings` | `cases:read` | 200 | Current finding per claim: `verdict`, `evidence_confidence`, `confidence` (score, interval, drivers), `limitations`, `produced_by`, `current_version` |
| GET | `/findings/{finding_id}` | `cases:read` | 200 | One finding with its evidence list (excerpt, tier, stance, independence group, source) |
| GET | `/findings/{finding_id}/versions` | `cases:read` | 200 | Version history (`finding_versions`) |
| GET | `/findings/{finding_id}/versions/{n}` | `cases:read` | 200 | One frozen version |
| GET | `/cases/{case_id}/sources` | `cases:read` | 200 | Sources with `retrieval_status`, `source_role`, publisher, retrieved time. Filter `retrieval_status`, `role` |
| GET | `/sources/{source_id}` | `cases:read` | 200 | One source and the evidence taken from it |

### 4.3 Reviews and reports

| Method | Path | Scope | Status | Purpose |
|---|---|---|---|---|
| GET | `/reviews/queue` | `reviews:read` | 200 | Findings awaiting review, ordered by uncertainty then reach. Filters: `organization_id`, `min_uncertainty`, `claim_type` |
| POST | `/findings/{finding_id}/reviews` | `reviews:write` | 201 | Body `{action: CONFIRM, CORRECT, REJECT, PUBLISH, WITHDRAW, COMMENT, REQUEST_RECHECK, status?, note?, expected_version}`. `CORRECT` creates a new finding version. `expected_version` must equal `current_version`, else 409 `version_conflict` |
| GET | `/findings/{finding_id}/reviews` | `reviews:read` | 200 | Reviewer actions, oldest first |
| POST | `/findings/{finding_id}/reports` | `reports:write` | 201 | Publish a citeable report from one finding version. Needs a prior `CONFIRM` or `CORRECT` |
| GET | `/reports/{report_id}` | `reports:read` | 200 | Report JSON. `Accept: application/pdf` returns a PDF |
| DELETE | `/reports/{report_id}` | `reports:write` | 204 | Withdraw. Keeps the row with `withdrawn_at` and reason; the public page shows a withdrawal notice |
| GET | `/public/reports/{slug}` | none | 200 | Public page data. Cacheable (`ETag`, `Cache-Control: public, max-age=300`), rate limited per address, no personal data, no owner fields |

### 4.4 Graph, entities and claim memory

| Method | Path | Scope | Status | Purpose |
|---|---|---|---|---|
| GET | `/graph` | `graph:read` | 200 | Nodes, edges, clusters (same shape as `CONTRACT.md` section 2, so the web graph keeps working). Adds `kind`, `algo_version`, `centrality`. Params `include_rejected`, `cluster_id`, `entity_id` |
| POST | `/graph/rebuilds` | `graph:write` | 202 | Start a rebuild job; poll `GET /graph/rebuilds/{id}`. Idempotent per owner while one is running |
| PATCH | `/graph/edges/{edge_id}` | `graph:write` | 200 | Body `{status: CONFIRMED or REJECTED}` (v1 `review`) |
| GET | `/cases/{case_id}/related` | `graph:read` | 200 | Ranked related cases with reasons |
| GET | `/graph/clusters/{cluster_id}` | `graph:read` | 200 | Cluster summary: size, verdict mix, top shared feature |
| GET | `/entities` | `graph:read` | 200 | Entities of the owner. Filters `kind`, `q` (prefix) |
| GET | `/entities/{entity_id}` | `graph:read` | 200 | Aliases and the cases that mention it |
| POST | `/claim-memory/lookups` | `claims:lookup` | 200 | Body `{text, lang?}`. Returns up to 5 matches: `canonical_claim_id`, `similarity`, `method`, `last_checked_at`, `fresh`, `finding` (code, label, link), `scope` (`OWN` or `PUBLIC`). Never returns text of another owner's private claim. POST because the body is free text, not because it changes state. Counts as a `MEMORY_LOOKUP` usage event |

### 4.5 Accounts, organisations, sessions

| Method | Path | Scope | Status | Purpose |
|---|---|---|---|---|
| GET | `/me` | session or key | 200 | Account, `phone_hint`, organisations and roles, plan, balance |
| GET | `/me/sessions` | session | 200 | Devices (v1 `/auth/sessions`) |
| DELETE | `/me/sessions/{session_id}` | session | 204 | Sign out a device |
| POST | `/me/data-exports` | session | 202 | Start an export (`data_subject_requests`). Poll `GET /me/data-requests/{id}`; result link valid 7 days |
| POST | `/me/erasure-requests` | session, recent sign-in | 202 | Start erasure. Needs a fresh login code. Replaces v1 `DELETE /auth/account` semantics (v1 stays) |
| GET | `/me/data-requests/{id}` | session | 200 | Status, counts, expiry |
| POST | `/organizations` | session | 201 | Create an organisation |
| GET | `/organizations/{org_id}` | `org:read` | 200 | Details and plan |
| GET, POST | `/organizations/{org_id}/members` | `org:admin` | 200, 201 | List, invite |
| PATCH, DELETE | `/organizations/{org_id}/members/{user_id}` | `org:admin` | 200, 204 | Change role, remove |

Login stays on the web surface (`/api/v1/auth/otp/*`) because it depends on the proxy, Turnstile and client headers. It is not a public API.

### 4.6 API keys and webhooks

| Method | Path | Scope | Status | Purpose |
|---|---|---|---|---|
| POST | `/api-keys` | session (ADMIN) | 201 | Create a key with `name`, `scopes`, `expires_at`. The secret appears once in the response |
| GET | `/api-keys` | session | 200 | List: prefix, scopes, last used, expiry. Never the secret |
| POST | `/api-keys/{key_id}/rotate` | session (ADMIN) | 201 | New key; the old key stays valid for 24 hours (`rotated_from_id`) |
| DELETE | `/api-keys/{key_id}` | session (ADMIN) | 204 | Revoke now |
| POST | `/webhook-endpoints` | `webhooks:manage` | 201 | `url` (https), `events[]`. Returns the signing secret once |
| GET, PATCH, DELETE | `/webhook-endpoints/{id}` | `webhooks:manage` | 200, 200, 204 | Read, change events or pause, delete |
| POST | `/webhook-endpoints/{id}/test` | `webhooks:manage` | 202 | Send a `ping` event |
| GET | `/webhook-endpoints/{id}/deliveries` | `webhooks:manage` | 200 | Attempts with status code and next retry |
| POST | `/webhook-endpoints/{id}/deliveries/{delivery_id}/redeliver` | `webhooks:manage` | 202 | Retry a failed delivery |

Keys are managed only from a signed-in web session, never with another API key, so a leaked key cannot mint more keys.

### 4.7 Usage and credits

| Method | Path | Scope | Status | Purpose |
|---|---|---|---|---|
| GET | `/usage?from&to&group_by=day or kind` | `usage:read` | 200 | Consumption from `usage_events` for the principal or the organisation |
| GET | `/usage/limits` | `usage:read` | 200 | Current quotas, used, reset times (also sent as headers) |
| GET | `/credits` | `usage:read` | 200 | Balance (sum of the ledger) and the cost of one case |
| GET | `/credits/ledger` | `usage:read` | 200 | Ledger entries, paged |

### 4.8 Meta

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/health` | none | Liveness (unchanged) |
| GET | `/ready` | none (`ready` or `not_ready` only), details with an internal token | Readiness |
| GET | `/openapi.json` | none for the public surface | The registered contract |
| GET | `/changelog` | none | Machine-readable list of changes and deprecations |

### 4.9 Webhook events

| Event | Sent when | Payload (ids and status only) |
|---|---|---|
| `case.completed` | Case reaches `COMPLETE` or `NEEDS_REVIEW` | `case_id`, `reference`, `status`, `verdict.code`, `links.results` |
| `case.failed` | Case reaches `FAILED` | `case_id`, `status`, `failure_code` |
| `finding.updated` | New finding version | `finding_id`, `version`, `status` |
| `review.recorded` | Reviewer action | `finding_id`, `action`, `actor_user_id` |
| `report.published`, `report.withdrawn` | Report state change | `report_id`, `finding_id`, `version` |
| `export.ready`, `erasure.completed` | Data subject request done | `request_id` |
| `ping` | Test | none |

Common envelope: `{id, type, created_at, api_version, data}`. Delivery is at least once; `id` is the outbox event id and is the same on every retry, so receivers de-duplicate on it.

## 5. Authentication and authorisation

### 5.1 Principals

One resolver builds a `Principal` for every request, replacing the separate `bind_web_client` and `require_web_server` logic over time.

| Principal | How it is proven | Owner (user) | Used by |
|---|---|---|---|
| Web user (signed in) | Browser cookie held by the Next.js proxy. Proxy calls the API with `X-Agent-Zero-Proxy` (shared secret, constant-time compare), `X-Agent-Zero-Client`, `X-Agent-Zero-Session`. Session token is stored hashed in `web_sessions`, 30 days, revocable | account's `users` row | Web client |
| Web visitor (anonymous) | Proxy secret plus `X-Agent-Zero-Client`. Owner is `web_owner_for(client token)` | per-browser anonymous user | Web client before sign-in |
| API key | `Authorization: Bearer az_live_<prefix>_<secret>`. Server looks up `key_prefix`, compares SHA-256 of the secret in constant time, checks `revoked_at`, `expires_at`, scopes. Over TLS only | `api_keys.owner_user_id` | Newsroom integrations |
| WhatsApp webhook | `X-Hub-Signature-256` HMAC-SHA256 over the raw body with the Meta app secret. The Cloudflare Worker verifies first and the API verifies again. Sender reference is a keyed HMAC resolved to an account on every turn | sender's account's user | Meta |
| ClickCast partner (legacy) | `Authorization: Bearer` token, own owner id | `CLICKCAST_OWNER_ID` | Existing partner, unchanged |
| Service to service | Worker and cron jobs use the database directly today. PROPOSED for any HTTP call between our own services: `Authorization: Bearer` internal token, scope `internal:*`, served only on `/internal/*` that the public hostname does not route | none | `/ready` details, retention jobs |

Rules:
- An API key never reaches the web-only routes (`/api/v1/auth/*`, key management).
- API keys are never accepted in a query string. Keys are logged only by prefix.
- A suspended account (`disabled_at`) or merged account (`merged_into_id`) fails every principal check; a merged account follows the survivor for sessions only (current behaviour).
- Proxy and API keys are separate credentials with separate rotation. Rotating `WEB_PROXY_SECRET` accepts the old and new value for one deploy.

### 5.2 Authorisation

| Check | Rule |
|---|---|
| Case access | `investigations.owner_id = principal.user_id`, or the case has `organization_id` and the principal is a member whose role grants the action (data model 4.5). Otherwise 404 |
| Defence in depth for WhatsApp cases | Keep the extra filter on `submissions.sender_ref` (becomes a real column, data model J1) |
| Findings and reviews | A reviewer action needs role `REVIEWER` or higher in the owning organisation, or ownership of the case. No account can alter another account's finding |
| Claim memory | Own rows and public (reviewed, published) rows only |
| Key scope | The request must be within the key's scopes and within the intersection with the owner's role. A key can never exceed its creator's role |
| Webhook URLs | https only. Resolve and reject private, loopback and link-local addresses at save and again at send time (SSRF). Do not follow redirects. 5 second timeout, response body not stored beyond 1 KB |

### 5.3 Scopes

| Scope | Allows |
|---|---|
| `cases:read` | Cases, claims, findings, sources, results, export |
| `cases:write` | Create, confirm, retry, recheck, delete cases |
| `reviews:read`, `reviews:write` | Queue and actions |
| `reports:read`, `reports:write` | Reports |
| `graph:read`, `graph:write` | Graph, entities, edge decisions, rebuild |
| `claims:lookup` | Claim memory lookups |
| `webhooks:manage` | Webhook endpoints |
| `usage:read` | Usage, limits, credits |
| `org:read`, `org:admin` | Organisation details, members |

Default key for a newsroom integration: `cases:read cases:write claims:lookup webhooks:manage usage:read`.

## 6. Cross-cutting conventions

### 6.1 Pagination

| Item | Rule |
|---|---|
| Style | Cursor (keyset) on `(created_at DESC, id)`. Needs index I1 (data model) |
| Parameters | `limit` (default 25, max 100), `cursor` (opaque, URL-safe) |
| Response | `{"data": [...], "page": {"next_cursor": "..." or null, "has_more": true}}` |
| Total counts | Not returned (cost). `HEAD` is not supported. A count endpoint is added only on request |
| v1 | Lists stay bare arrays, limit 50 |

### 6.2 Filtering and sorting

Parameters are flat and documented per endpoint. Unknown parameters answer 422 (typos do not silently return everything).

| Resource | Filters | Sort |
|---|---|---|
| `/cases` | `status`, `channel`, `input_type`, `verdict` (code), `disposition`, `created_after`, `created_before`, `organization_id`, `reference` (exact), `claim_type` | `sort=-created_at` (default), `created_at` |
| `/reviews/queue` | `organization_id`, `claim_type`, `min_uncertainty` | uncertainty then reach (fixed) |
| `/cases/{id}/sources` | `retrieval_status`, `role`, `domain` | `-retrieved_at` |
| `/entities` | `kind`, `q` prefix | `canonical_name` |
| `/usage` | `from`, `to`, `group_by` | time |

Timestamps are ISO 8601 UTC. Field selection (`fields=`) is not offered. Lists return summaries, detail endpoints return everything.

### 6.3 Idempotency

| Rule | Detail |
|---|---|
| Header | `Idempotency-Key: <1 to 100 characters>` |
| Required on | `POST /cases`, `/cases/{id}/confirm`, `/cases/{id}/retry`, `/cases/{id}/recheck`, `POST /api-keys`, `/webhook-endpoints`, `/findings/{id}/reviews`, `/findings/{id}/reports`, `/me/data-exports`, `/me/erasure-requests`. Missing key: 400 `idempotency_key_required` for API keys. Web sessions get a server-made key per request body hash within 10 seconds (protects double clicks) |
| Scope | Per principal (`user:<id>` or `key:<id>`) and key. Stored in `idempotency_keys` for 24 hours |
| Same key, same body | Replays the stored status and body, adds `Idempotent-Replayed: true` |
| Same key, different body | 422 `idempotency_key_reused` |
| Same key, still running | 409 `request_in_progress` with `Retry-After: 2` |
| Relation to jobs | `processing_jobs.idempotency_key` stays the job-level guard. The v1 value `f"{owner_id}:{key}"` is the same idea and remains for v1 |
| Credits | A `RESERVE` entry uses the same key, so a replay never charges twice (ADR-011) |

### 6.4 Error format

`application/problem+json` (RFC 9457) with the v1 field `detail` kept as a string, so the existing web client keeps reading `detail`.

```json
{
  "type": "https://docs.agentzero.example/errors/daily_limit_reached",
  "title": "Daily limit reached",
  "status": 429,
  "detail": "You've reached today's limit of 30 checks. Try again in about 5 hours.",
  "code": "daily_limit_reached",
  "request_id": "req_01HZ...",
  "retry_after_seconds": 18000,
  "errors": [{"field": "content", "code": "too_long", "message": "Maximum 20000 characters"}]
}
```

| HTTP | `code` | When |
|---|---|---|
| 400 | `idempotency_key_required`, `bad_cursor` | Malformed request |
| 401 | `unauthenticated`, `invalid_api_key`, `expired_api_key`, `invalid_signature` | No or bad credential |
| 402 | `insufficient_credits` | Reserve failed (billing on) |
| 403 | `scope_missing`, `role_insufficient`, `account_disabled` | Authenticated but not allowed |
| 404 | `not_found` | Missing, or not yours (never distinguishes) |
| 409 | `version_conflict`, `request_in_progress`, `retry_unavailable`, `case_not_ready` | State conflict, with `reason` where useful |
| 410 | `report_withdrawn` | Public report withdrawn |
| 413, 415 | `payload_too_large`, `unsupported_media_type` | Upload limits (existing) |
| 422 | `validation_error`, `idempotency_key_reused`, `unknown_parameter` | Bad input. `errors[]` lists fields |
| 429 | `daily_limit_reached`, `rate_limited`, `quota_exceeded`, `ai_budget_reached` | Limits. Always `Retry-After` |
| 500 | `internal_error` | Unexpected. `request_id` to quote |
| 503 | `provider_unavailable`, `storage_unavailable`, `server_misconfigured` | Dependency down or deploy error. Provider outages use a neutral code, never a vendor name (principle 4) |

Rules: messages are plain language for a non-technical reader, never include stack traces, SQL, keys or another person's data. `request_id` is generated per request (or taken from a valid `X-Request-Id`) and logged.

### 6.5 Per-principal quotas

Checked before any model call, and before a credit reserve. Redis token buckets for per-minute rates, PostgreSQL counts for daily and monthly quotas. Existing values are marked; the rest are PROPOSED defaults to be set from measured cost (ADR-011).

| Principal | Case creation | Reads | Memory lookups | Model-cost backstop |
|---|---|---|---|---|
| Web visitor | 10 per day per browser (`DAILY_CASE_LIMIT_ANONYMOUS`, current), 2 per minute | 60 per minute | 10 per day | Global 500 per day (`DAILY_CASE_LIMIT_GLOBAL`, current) |
| Web account | 30 per day (`DAILY_CASE_LIMIT_ACCOUNT`, current), 3 per minute | 120 per minute | 100 per day | Per-account daily model cost cap (ADR-011) |
| API key, FREE plan | 20 per day, 2 per minute | 60 per minute | 200 per day | same |
| API key, newsroom plan | 300 per day, 10 per minute (plan setting, per key override in `api_keys`) | 600 per minute | 5 000 per day | same |
| WhatsApp sender | Existing rolling model-call budget (30 calls), to move onto the account with credits (identity doc, step 4) | n/a | n/a | same |
| Public report page | none | 60 per minute per address | n/a | n/a |

Response headers on every limited route: `RateLimit-Limit`, `RateLimit-Remaining`, `RateLimit-Reset` (IETF draft), and `Retry-After` on 429. A quota applies to the organisation when the key belongs to one, so a team cannot multiply it by creating keys. Cost caps stay in force for paying accounts (ADR-011). Quota counting uses the `usage_events` table so the number shown by `GET /usage/limits` is the number enforced.

### 6.6 Versioning and deprecation

| Item | Rule |
|---|---|
| Major version in the path | `/api/v1` (web surface) and `/api/v2` (public surface) run side by side |
| Allowed without a new major | New endpoints, new optional request fields and parameters, new response fields, new enum values (documented as open), new error codes |
| Needs a new major | Removing or renaming a field, endpoint or code; changing a type, a default, an ordering guarantee, a status code or the meaning of a value |
| Minor version | The contract version (`2.1.0`) goes up on every published change and is returned in the `Agent-Zero-Api-Version` header |
| Deprecation signal | `Deprecation: true`, `Sunset: <date>` (RFC 8594) and `Link: <changelog>; rel="deprecation"` on the affected route, plus a `/changelog` entry |
| Notice period | Public API: 6 months. Web surface (`/api/v1`, only our own client): one release after the web client has moved, minimum 30 days |
| Verdict wording | Changing `label` text or `label_set` is not a breaking change. Changing a `code` is |
| Webhooks | Events are versioned by `api_version` in the envelope; a new event type is additive; payload changes follow the same rules |

### 6.7 Async job pattern: 202, status, webhook

Used for: case creation and retry, recheck, graph rebuild, data export, erasure.

```text
POST /api/v2/cases            -> 202 Accepted
  Location: /api/v2/cases/{id}
  Retry-After: 5
  {"id": "...", "status": "RECEIVED", "current_stage": "RECEIVED", "links": {"self": "..."}}

GET /api/v2/cases/{id}        -> 200 {"status": "RESEARCHING", "current_stage": "SEARCH", ...}
                                  (poll with backoff, honour Retry-After; ETag and If-None-Match return 304)
...                           -> status COMPLETE | NEEDS_REVIEW | FAILED | CANCELLED
Webhook case.completed        -> POST {receiver url}   (ids and status only)
```

| Rule | Detail |
|---|---|
| States | Existing `InvestigationStatus` values, unchanged. `COMPLETE`, `NEEDS_REVIEW`, `FAILED`, `CANCELLED` are terminal for polling |
| Cancel | `CANCELLED` exists in the enum but no route sets it. PROPOSED `POST /cases/{id}/cancel` (202) once the credit refund rule for cancellation is decided (ADR-011 open question) |
| Poll hint | `Retry-After` on non-terminal reads, 5 seconds at first, doubling to 30 |
| Webhook signing | Header `Agent-Zero-Signature: t=<unix>,v1=<hex HMAC-SHA256 of "t.body">`. Receivers reject if `t` is older than 5 minutes. The secret is per endpoint and shown once |
| Delivery | At least once. Retries at 1 minute, 5 minutes, 30 minutes, 2 hours, 12 hours, then `FAILED`. An endpoint with 20 consecutive failed deliveries becomes `DISABLED` and the owner is told by the web UI |
| Ordering | Not guaranteed. Receivers use `data.version` or fetch the resource |
| Fallback | Polling always works, so a lost webhook loses nothing |
| Dispatch | The existing outbox (`outbox_events`, dispatcher every 2 seconds) feeds a delivery task. No new queue |

## 7. Contract workflow with `seos contract`

`seos contract` commands available: `list`, `show <id>`, `status`, `add <id> --file F --version V [--kind ...] [--owner W]`, `publish <id> --version V [--note N]`, `consume <id> --as NAME [--version V]`. `docs/architecture/api-contracts/` is empty today, so nothing is registered yet.

| Contract id | Kind | File (PROPOSED) | Owner | Consumers |
|---|---|---|---|---|
| `agent-zero-web-api-v1` | openapi | `docs/architecture/api-contracts/web-api-v1.openapi.json` | api-platform | `web-experience` (frontend proxy) |
| `agent-zero-public-api-v2` | openapi | `docs/architecture/api-contracts/public-api-v2.openapi.json` | api-platform | `web-experience`, newsroom SDK or examples |
| `agent-zero-webhooks-v1` | asyncapi (or jsonschema) | `docs/architecture/api-contracts/webhooks-v1.asyncapi.json` | api-platform | Newsroom receivers, docs |

Steps (commands are examples; they are not run by this document):

1. Fix A7 first: give `/results`, `/triage`, `/graph`, `/related` Pydantic response models, so the generated file has real schemas.
2. Generate the file from the app (`app.openapi()` written to the path above). Review the diff by hand.
3. `seos contract add agent-zero-web-api-v1 --file docs/architecture/api-contracts/web-api-v1.openapi.json --version 1.0.0 --kind openapi --owner api-platform` (records the current behaviour as the frozen web contract).
4. `seos contract add agent-zero-public-api-v2 --file docs/architecture/api-contracts/public-api-v2.openapi.json --version 0.1.0 --kind openapi --owner api-platform` while v2 is a draft.
5. Every API change: edit code, regenerate the file, bump the version (patch for docs, minor for additive, major for breaking), then `seos contract publish <id> --version X.Y.Z --note "<what changed>"`. CI fails if the generated file differs from the published file, and fails on a breaking diff without a major bump.
6. Consumers: `seos contract consume agent-zero-public-api-v2 --as web-experience --version 2.0.0` before the web client uses a v2 route, so a breaking change is visible to its owner. The frontend types come from the contract file, not from copies of the route code.
7. `seos contract status` runs in the review checklist of every API pull request.
8. The WhatsApp webhook (Meta's format) and ClickCast routes are registered as kind `other` with a link to the provider document; they are not ours to version.

Ownership: `api-platform` owns the contract files and `routes.py`/`schemas.py`. Other modules (review-workflow, claim-memory, entity-graph, identity-privacy) add their routers and Pydantic models, and ask `api-platform` to publish. They do not edit the contract files themselves.

## 8. Compatibility plan: the existing web client keeps working

What must not change in `/api/v1` until the web client has moved:

| Frozen item | Why |
|---|---|
| Paths, methods and status codes in section 2 | The Next.js proxy routes and the browser code call them |
| Header names `X-Agent-Zero-Proxy`, `-Client`, `-Session`, `-Client-Ip`, `-User-Agent` | Set by `backendFetch` |
| `detail` as the error message string (and `Retry-After` on 429) | The client shows `detail` to people |
| Bare arrays for list endpoints, limit 50 | Client code indexes the array |
| Field names of `InvestigationResponse`, `InvestigationHistoryResponse`, the `/results` dict, graph shape in `CONTRACT.md` | Hand-written client types |
| Optional `Idempotency-Key` on create | Existing behaviour |
| `/api/v1/auth/*` 404 when accounts are disabled | Client hides login |

Stages:

| Stage | Change | Risk to web client | Proof |
|---|---|---|---|
| 0 | Register the current v1 as `agent-zero-web-api-v1` (section 7). Add Pydantic models that serialise to exactly today's JSON | None | Contract file diff is empty against recorded responses |
| 1 | Add the principal resolver as a new dependency used by new routers only. Leave `bind_web_client` and `require_web_server` in place | None | `e2e/web_e2e.mjs` and `e2e/login_e2e.mjs` pass unchanged |
| 2 | Add `/api/v2` routers that call the same services (`InvestigationService`, `case_graph.service`). Database additions follow the expand rule (data model 5.1) | None, v2 is not called yet | New API tests; old tests unchanged |
| 3 | Add fields to v1 responses only where useful and optional: `verdict` object, `organization_id`. The existing fields stay | Clients ignore unknown fields (principle 7) | Web type-check and e2e pass |
| 4 | Replace the hard-coded audit actor with the principal. The audit rows change, not the responses | None | Audit tests |
| 5 | Move the web proxy to v2 route by route, behind a flag in `backend-fetch`: reads first (`/cases`, results, graph), then writes. The proxy maps v2 envelopes to the shape the page expects until the page is updated | Contained to one route per change | Browser test per route |
| 6 | Deprecate the v1 route with `Deprecation` and `Sunset` headers once the proxy no longer calls it. Remove after the notice period | None if no caller remains | Access logs show zero v1 calls for 30 days |

Mapping v1 to v2 (for the proxy and for docs):

| v1 | v2 |
|---|---|
| `POST /investigations` | `POST /cases` (`options.mode=direct`) |
| `POST /investigations/triage` then `/{id}/continue` | `POST /cases` (`options.mode=triage`) then `POST /cases/{id}/confirm` |
| `POST /investigations/media` | `POST /cases` (multipart) |
| `GET /investigations`, `/history` | `GET /cases` (cursor) |
| `GET /investigations/reference/{ref}` | `GET /cases?reference={ref}` |
| `GET /investigations/{id}`, `/results`, `/export`, `/media-preview` | `GET /cases/{id}`, `/results`, `/export`, `/media/{asset}/preview` |
| `POST /investigations/{id}/retry` | `POST /cases/{id}/retry` |
| `GET /graph`, `POST /graph/rebuild`, `POST /graph/edges/{id}/review`, `GET /investigations/{id}/related` | `GET /graph`, `POST /graph/rebuilds`, `PATCH /graph/edges/{id}`, `GET /cases/{id}/related` |
| `/auth/otp/*`, `/auth/me`, `/auth/sessions*`, `/auth/logout*` | Stay on v1 (web only). `GET /me` and `/me/sessions` added in v2 for key holders and the future client |
| `DELETE /auth/account` | v1 unchanged. v2 adds `POST /me/erasure-requests` (full erase job, migration 0032) |

Database compatibility: v1 and v2 read the same tables. Fields new in v2 (`verdict.label`, `disposition`, `organization_id`) come from additive columns with defaults, so the old code that ignores them and the new code that fills them can run together during a Render deploy (data model 5.2).

## 9. Open points

| # | Question | Needed by |
|---|---|---|
| 1 | Approve the v1 (web) and v2 (public) split and the `cases` name | Before contracts are registered |
| 2 | Verdict display labels and `label_set` v1 wording (data model 3.6) | Before `/api/v2` publishes `verdict.label` |
| 3 | Plan quotas and prices (ADR-011: measured cost first) | Before newsroom keys are issued |
| 4 | Cancel and refund rule for `CANCELLED` | Before `POST /cases/{id}/cancel` |
| 5 | Whether `retry` and `graph/rebuild` are reachable from the web client today (no proxy route found) | Before stage 5 |
| 6 | Public report pages: separate hostname or the web app path, and cache policy | Before `GET /public/reports/{slug}` |
| 7 | Statutory response times for export and erase under the Kenya Data Protection Act 2019, for `due_at` and the 202 pattern | Before 0032 |
