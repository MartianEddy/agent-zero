# Agent Zero v2 Blueprint

Status: Complete first version, written 2026-12-09 from the code at that date. Owner: architecture agent.
Convention: **BUILT** means the code exists and was read for this document. **PROPOSED** means it is a target and is not in the code. Where the code and an older document disagree, the code wins and the difference is listed in section 11.

## 0. Product constraints this blueprint serves

| Constraint | Design consequence |
|---|---|
| AI investigates, humans decide | Verdict label is produced by `verdict_policy` (code), not by free model text. Reviewer actions are `NEEDS_REVIEW` status and a user-chosen "Check this" step on WhatsApp. A persisted human-review action is PROPOSED (ADR-013 step 1 says it is not persisted yet). |
| Evidence first | Search results are candidates (leads). Only retrieved pages and validated verbatim passages enter `evidence`. Findings without matching evidence rows are `UNVERIFIED`. |
| Provider independence (ADR-013) | Discovery, reader and model each sit behind a registry and a per-provider circuit breaker (`providers/`, `ModelGateway._structured_call`). |
| One owner per case | `investigations.owner_id` is the account's `users` row on web and WhatsApp (`identity-and-services.md`). |
| WhatsApp first, plus web | Both call `InvestigationService.create`. One pipeline. |
| Kenya first | English, Kiswahili, Sheng patterns in `guardrails.py`; prompts handle mixed language; source registry `source_tiers.json`. |
| Under USD 1 a day (pilot) | Hard per-case caps in `core/config.py` (4 model calls, 3 claims, 5 queries, 8 retrieved sources), daily case caps (10 anonymous, 30 account, 500 global), single small worker. Optional paid providers are off by default. |
| Privacy by default (Kenya DPA 2019) | Identities stored as keyed HMAC plus last 3 digits; the WhatsApp reply route (the number) is kept only Fernet-encrypted in `whatsapp_conversations.recipient_encrypted` and deleted when the conversation expires after 24 h; tracing never carries bodies; stage samples off by default; redaction in `privacy.py`. Retention and deletion policy is NOT decided (open question). |
| Guardrails before and after the model | `guardrails.screen_input` before any model call; `guardrails.guard_model_text` on model-written text. |

## 1. Context diagram

People and external systems around Agent Zero. Everything inside the boundary is one repository and one database.

```mermaid
flowchart LR
  subgraph People
    U1[Person on WhatsApp]
    U2[Person on web browser]
    OP[Operator / owner]
  end
  subgraph Meta
    WA[WhatsApp Cloud API<br/>Graph API]
  end
  subgraph CF[Cloudflare]
    WK[Worker sinaps-wa-webhook<br/>verifies Meta signature]
    TS[Turnstile]
  end
  subgraph AZ[Agent Zero - Render, Singapore]
    WEB[Next.js web]
    API[FastAPI API]
    WRK[Celery worker + beat]
    DB[(PostgreSQL)]
    RD[(Redis / Key Value)]
    OS[(S3-compatible object storage)]
  end
  subgraph Providers[External providers - interchangeable]
    MODEL[Model: OpenAI primary,<br/>optional OpenAI-compatible fallback]
    SEARCH[Search: Exa, OpenAI web search,<br/>optional Google Fact Check, GDELT]
    READ[Page readers: trafilatura local, Jina Reader]
    WEBSITES[Public websites read as sources]
  end
  U1 <--> WA
  WA -->|signed webhook POST| WK
  WK -->|forward, 18 s timeout| API
  API -->|replies, buttons, templates| WA
  U2 --> WEB
  WEB -->|proxy secret + client id| API
  WEB -.->|widget on login| TS
  API -.->|siteverify| TS
  API --- DB
  WRK --- DB
  WRK -->|beat relays outbox rows| RD
  RD --> WRK
  API --- OS
  WRK --- OS
  WRK --> MODEL
  API --> MODEL
  WRK --> SEARCH
  WRK --> READ
  READ --> WEBSITES
  OP -->|Render dashboard, Wrangler| AZ
```

| Actor / system | Direction | What crosses | Notes |
|---|---|---|---|
| Person on WhatsApp | both | Text, button taps, images, login code | Meta session rules: free-form replies only inside 24 h of the person's last message. |
| Person on web | in | Claim text, URL, image, phone number for sign-in | Anonymous allowed; case limits apply. |
| Cloudflare Worker | in | Raw webhook body, `X-Hub-Signature-256` | BUILT (`cloudflare/sinaps-wa-webhook/src/index.js`): verify token on GET, HMAC check, 1 MB cap, strict upstream URL check. Does not store anything. |
| Model provider | out | Redacted-by-design prompts: claim text, evidence excerpts, user question | Primary hosted OpenAI. Fallback is OpenAI-compatible and optional. |
| Search providers | out | Search query text only (not user identity) | Results are leads. |
| Page readers | out | A URL | Jina Reader receives every URL it reads; local trafilatura does not leave our server except to the site. |
| Turnstile | both | Browser token, our secret key | Used on web sign-in. |

## 2. Container diagram

BUILT unless marked. One Docker image (`backend/Dockerfile`) runs both the API and the worker.

```mermaid
flowchart TB
  subgraph Edge
    WK[Cloudflare Worker<br/>sinaps-wa-webhook]
  end
  subgraph Web[agent-zero-web - Next.js, Render free plan]
    PAGES[Pages: investigate, dashboard, investigations/id,<br/>graph, login, account, whatsapp, methodology, privacy]
    PROXY[Route handlers /api/*<br/>add proxy secret and client id]
  end
  subgraph API[agent-zero-api - FastAPI, uvicorn]
    R1[routes: investigations]
    R2[routes: accounts, case_graph]
    R3[routes: channels/whatsapp webhook,<br/>channels/clickcast]
    BG[BackgroundTasks:<br/>WhatsApp turn handling in-process]
    CONV[conversations: guardrails,<br/>understanding, drafts, replies]
    HLTH[health: /health, /ready]
  end
  subgraph WRK[agent-zero-worker - Celery threads x3 + beat]
    BEAT[beat: outbox relay 2 s,<br/>stall sweep 60 s, expiry 900 s]
    PIPE[process_investigation:<br/>orchestrator pipeline]
    NOTIF[send_whatsapp_result_notification]
  end
  DB[(PostgreSQL 16<br/>system of record + job leases + outbox + rate limits)]
  RD[(Redis<br/>Celery broker and result backend only)]
  OS[(Object storage<br/>uploaded media)]
  subgraph PROV[Provider layer - providers/ + ModelGateway]
    DISC[Discovery registry:<br/>Exa, OpenAI web search,<br/>Fact Check, GDELT]
    RDR[Reader chain:<br/>trafilatura, Jina]
    MG[ModelGateway:<br/>primary, optional fallback]
    CB{{circuit breaker per provider<br/>3 failures, 60 s, 1 probe}}
  end
  EXT[(External APIs)]
  WK --> R3
  PAGES --> PROXY --> R1
  PROXY --> R2
  R3 --> BG --> CONV
  R1 --> DB
  R2 --> DB
  CONV --> DB
  CONV --> MG
  R1 --> OS
  BEAT --> DB
  BEAT --> RD
  RD --> PIPE
  RD --> NOTIF
  PIPE --> DB
  PIPE --> OS
  PIPE --> DISC
  PIPE --> RDR
  PIPE --> MG
  DISC --> CB
  RDR --> CB
  MG --> CB
  CB --> EXT
  NOTIF --> EXT
  CONV --> EXT
```

| Container | Responsibility | Facts from code |
|---|---|---|
| Next.js web | UI and same-origin proxy. Holds no domain logic. | Proxy routes under `frontend/src/app/api/`. Sends `AGENT_ZERO_PROXY_SECRET`; API refuses requests without `WEB_PROXY_SECRET` (`investigations/routes.py`). |
| Cloudflare Worker | Authenticate Meta, bound payload size, forward. | 155 lines. 18 s upstream timeout. Returns 502 if the API is down, so Meta retries. |
| API | HTTP, auth, intake, conversation turns, reads. | WhatsApp turns run in `BackgroundTasks` inside the API process (`_process_events_in_background`), not on the queue. |
| Worker | Pipeline, outbox relay, stall recovery, result notification, conversation expiry. | `--pool=threads --concurrency=3 --beat` in one process (512 MB plan, `render.yaml`). |
| PostgreSQL | All durable state: cases, claims, sources, evidence, findings, jobs, outbox, usage, accounts, rate and daily-limit counts. | Advisory-style locks for count-then-insert limits (`accounts/service.py`). |
| Redis | Celery broker and result backend (`result_expires=3600`). | Health check pings it. No application cache, rate limit or breaker state is stored in Redis today. |
| Object storage | Original uploaded media. | `storage/s3.py`: put, get, head bucket. Credentials are `sync: false` in `render.yaml`; no storage service is defined there (external bucket, PROPOSED to document provider choice). |
| Provider layer | Interchangeable search, reading and model backends. | `providers/discovery.py`, `providers/reader.py`, `providers/health.py`. Breaker state is per process. |

Not built: a separate model-serving container for our own model (PROPOSED, ADR-013 path steps 3 to 5), a Redis-shared breaker, an object-storage service in the Blueprint, `account_id` on investigations.

## 3. Network and deployment

### 3.1 Trust zones and ingress (BUILT, from `render.yaml`, the Worker and the code)

```mermaid
flowchart LR
  subgraph Z0[Zone 0 - untrusted internet]
    BR[Browser]
    PH[WhatsApp user via Meta]
    ATT[Anyone who finds a URL]
  end
  subgraph Z1[Zone 1 - public edge]
    CFW[Cloudflare Worker<br/>/webhook only<br/>HMAC check, 1 MB cap]
    WEBS[agent-zero-web<br/>public HTTPS]
    APIS[agent-zero-api<br/>public HTTPS]
  end
  subgraph Z2[Zone 2 - Render private network, Singapore]
    WORKER[agent-zero-worker<br/>no inbound port]
    PG[(agent-zero-db<br/>ipAllowList empty)]
    KV[(agent-zero-redis<br/>ipAllowList empty)]
  end
  subgraph Z3[Zone 3 - external services we call]
    OBJ[(Object storage bucket)]
    LLM[Model API]
    SRCH[Search APIs]
    RDR[Jina Reader]
    GRAPH[Meta Graph API]
    SITES[Public websites]
  end
  BR -->|HTTPS| WEBS
  WEBS -->|HTTPS + X-proxy-secret + client id| APIS
  PH --> Meta[Meta] -->|signed POST| CFW
  CFW -->|HTTPS, fixed path /api/v1/channels/whatsapp/webhook| APIS
  ATT -.->|direct API calls: rejected without proxy secret<br/>or session cookie| APIS
  APIS --> PG
  APIS --> KV
  WORKER --> PG
  WORKER --> KV
  APIS --> OBJ
  WORKER --> OBJ
  WORKER -->|egress| LLM
  WORKER -->|egress| SRCH
  WORKER -->|egress| RDR
  WORKER -->|egress, SSRF-checked| SITES
  APIS -->|egress| LLM
  APIS -->|egress| GRAPH
  WORKER -->|egress| GRAPH
```

| Boundary | Control (BUILT) | Source |
|---|---|---|
| Internet to WhatsApp webhook | Worker checks `X-Hub-Signature-256` with `WA_APP_SECRET`, verify token on GET, 1 MB cap, upstream URL pinned to `https` and the exact webhook path, redirects not followed. The API checks the signature again with `WHATSAPP_APP_SECRET`. | `cloudflare/.../index.js`, `channels/whatsapp.py::verify_webhook_signature` |
| Internet to web | Public. Web server is the only caller the API accepts for browser traffic. | `render.yaml`, `investigations/routes.py` (proxy secret check) |
| Web to API | Shared secret `WEB_PROXY_SECRET`; browser identity as `X-Agent-Zero-Client`, hashed to an anonymous owner; signed-in sessions by cookie. | `identity-and-services.md` section 1 |
| API to Postgres and Redis | Render internal connection strings; `ipAllowList: []` blocks outside access. | `render.yaml` |
| Egress to source sites | URL validation on the submitted URL and every redirect; connect-time address check refuses non-global IPs (DNS rebinding); 2 MB HTML cap; no cookies. This is for the local reader. Jina Reader fetches on its own network. | `sources/retrieval.py`, `sources/trafilatura_reader.py`, ADR-012 |
| Secrets | All provider keys are `sync: false` (set in the Render dashboard, not in git). The Worker holds `WA_APP_SECRET`, `WA_VERIFY_TOKEN`, `AGENT_ZERO_WEBHOOK_URL` as Wrangler secrets. Keys are `SecretStr` in `core/config.py`. | `render.yaml`, `core/config.py` |
| Web public key | `NEXT_PUBLIC_TURNSTILE_SITE_KEY` is public by design and stored in `render.yaml`. | `render.yaml` |

### 3.2 Render services (from `render.yaml`)

| Service | Type | Plan | Notes |
|---|---|---|---|
| `agent-zero-web` | web, Node | free | Auto-deploys on commit. Render free web services idle and cold-start (Render platform behaviour, not tested here); the first request after idle is slow. |
| `agent-zero-api` | web, Docker | starter | `preDeployCommand: alembic upgrade head`; health check `/api/v1/ready`. |
| `agent-zero-worker` | worker, Docker | starter | One process, 3 threads, Celery beat inside it. A second worker instance would run a second beat and duplicate periodic tasks (the outbox claim uses `skip_locked`, so that case is safe; the stall sweep uses `skip_locked` too). |
| `agent-zero-redis` | keyvalue | starter | Broker only. |
| `agent-zero-db` | PostgreSQL | basic-256mb | The smallest tier; sized for the pilot. |
| Object storage | not in `render.yaml` | n/a | Endpoint and keys are env vars. Local dev uses SeaweedFS from `compose.yaml`. |

State at the time of writing (`.sinaps/state.md`): production API and worker are suspended; migrations 0023 to 0027 are not applied to any persistent database.

### 3.3 Deployment flow

```mermaid
flowchart LR
  DEV[git push] --> CI[GitHub Actions ci.yml:<br/>ruff F, pytest, npm test, build]
  DEV --> RW[Render auto-deploy<br/>web, api, worker on commit]
  RW --> MIG[api preDeploy: alembic upgrade head]
  MIG --> API2[new API instance]
  RW --> WRK2[new worker instance]
  WK2[Wrangler deploy] --> CFW2[Cloudflare Worker]
```

| Risk in the flow | Evidence | Mitigation |
|---|---|---|
| Deploy does not wait for CI (`autoDeployTrigger: commit`). | `render.yaml` | PROPOSED: switch to `autoDeployTrigger: checksPass`. |
| Old API serves traffic while migration runs; old code may write rows the new schema treats differently. | `identity-and-services.md` runbook | Backfill script after deploy (BUILT). |
| Worker restart during a case. | `task_acks_late`, lease | Job lease expires in 180 s, sweep marks it failed, user can retry (BUILT, section 7). |
| `render.yaml` sets `APP_ENV=development`, `AUTH_MODE=disabled`. | `render.yaml` | Gap G3 in section 11. |
| Region is Singapore; Kenyan users and Meta add latency. | `render.yaml` | Acceptable for async work; no change proposed for the pilot. |

### 3.4 Egress allow-list (PROPOSED)
Render has no per-service egress firewall on these plans. The control is in code (SSRF checks) and in the provider registry (only registered hosts are called for search and model). A host allow-list for model and search endpoints belongs in `core/config.py` validation (PROPOSED).

## 4. Investigation pipeline

### 4.1 State machine (BUILT: `domain/investigation.py::ALLOWED_TRANSITIONS`, `orchestrator/pipeline.py`, `tasks.py`)

```mermaid
stateDiagram-v2
  [*] --> RECEIVED: create() writes case, submission, claims,<br/>ProcessingJob QUEUED, OutboxEvent
  RECEIVED --> PROCESSING: worker claims job (lease)
  PROCESSING --> ANALYZING: read URL / media, plan claims + queries
  ANALYZING --> RESEARCHING: fast path for settled facts, then discovery
  RESEARCHING --> CORROBORATING: retrieve pages, validate quotes, persist evidence
  CORROBORATING --> GENERATING_BRIEF: widening lanes, evidence reasoning, verdict policy
  GENERATING_BRIEF --> COMPLETE: brief built
  PROCESSING --> NEEDS_REVIEW: model failed, budget hit,<br/>storage error, pipeline error
  ANALYZING --> NEEDS_REVIEW
  RESEARCHING --> NEEDS_REVIEW
  CORROBORATING --> NEEDS_REVIEW
  GENERATING_BRIEF --> NEEDS_REVIEW
  RECEIVED --> FAILED: stall sweep (queued over 60 min)
  PROCESSING --> FAILED: stall sweep (lease expired)
  ANALYZING --> FAILED
  RESEARCHING --> FAILED
  CORROBORATING --> FAILED
  GENERATING_BRIEF --> FAILED
  NEEDS_REVIEW --> PROCESSING: user retry
  FAILED --> PROCESSING: user retry
  RECEIVED --> CANCELLED
  NEEDS_REVIEW --> CANCELLED
  COMPLETE --> [*]
  CANCELLED --> [*]
```

Notes that follow from the code:
- A stage failure never discards earlier work. Each stage commits its artifacts; retry reuses stored plans, sources, retrieved text and evidence (ADR-006).
- `NEEDS_REVIEW` is the pipeline's own failure state. `FAILED` is set by the sweep when a worker vanished. Both allow retry. The name "NEEDS_REVIEW" does not mean a human reviewer is assigned; no reviewer queue exists (G9).
- Inside a case, the wall-clock budget is `investigation_deadline_seconds` (120 s). Search and reading stop at `deadline - 40 s` (`REASONING_RESERVE_SECONDS`) so evidence reasoning still runs. A step that hits the deadline records a limitation and is cut; it does not fail the case.
- Model call budget is 4 per case (`max_model_calls_per_investigation`), and retry stays inside the lifetime budget.

### 4.2 Sequence: message to result (web or WhatsApp case), with failure paths

```mermaid
sequenceDiagram
  autonumber
  participant C as Channel (web route or WhatsApp turn)
  participant S as InvestigationService.create
  participant DB as PostgreSQL
  participant B as Celery beat (outbox relay, every 2 s)
  participant Q as Redis queue
  participant W as Worker thread
  participant P as Providers (breakers)
  participant N as send_whatsapp_result_notification

  C->>S: confirmed claim text / URL / image
  S->>DB: one transaction: Investigation RECEIVED, Submission, ProcessingJob QUEUED, OutboxEvent
  S-->>C: reference id (case is durable now)
  B->>DB: SELECT undispatched outbox FOR UPDATE SKIP LOCKED (limit 50)
  B->>Q: send_task(process_investigation, task_id = outbox id)
  B->>DB: mark dispatched_at
  Q->>W: deliver job_id (acks_late)
  W->>DB: UPDATE job SET RUNNING, lease_token, generation+1 WHERE status = QUEUED
  alt another worker already claimed it
    W-->>Q: "already_claimed", stop
  end
  loop every 30 s while running
    W->>DB: heartbeat extends lease 180 s (only if token and generation match)
  end
  W->>P: plan claims and queries (model, purpose CLAIM_EXTRACTION)
  W->>P: discovery: every planned provider for each query
  alt a discovery provider fails
    P-->>W: error category, breaker counts it
    W->>DB: record limitation, keep results from the others
  end
  W->>P: read candidate pages (reader chain)
  W->>DB: persist sources, retrieved text, validated evidence passages
  W->>P: evidence reasoning (model, primary only)
  alt model unavailable, budget used, or deadline reached
    W->>DB: case NEEDS_REVIEW, job BLOCKED, error_code, limitations kept
  else success
    W->>DB: findings, verdict_policy label, confidence, brief, COMPLETE
  end
  W->>DB: queue WHATSAPP_RESULT_READY outbox event (WhatsApp cases only)
  B->>Q: dispatch notification task
  Q->>N: send result
  N->>DB: check 24 h window, opt-out, newest run, then send via Graph API
```

Commit fencing: every commit by the worker session first re-checks that its lease token and generation still match (`job_lease._fence_commits`). A worker that lost its lease cannot write, and returns `lease_lost`.

### 4.3 Circuit-breaker behaviour per provider (BUILT: `providers/health.py`)

```mermaid
stateDiagram-v2
  [*] --> CLOSED
  CLOSED --> CLOSED: success resets counter
  CLOSED --> OPEN: 3 consecutive provider failures<br/>(auth, quota, rate limit, timeout,<br/>unavailable, network, server, unexpected reply)
  OPEN --> HALF_OPEN: 60 s cooldown over
  HALF_OPEN --> CLOSED: one probe succeeds
  HALF_OPEN --> OPEN: probe fails
```

| Capability | When breaker is open or call fails | Result shown |
|---|---|---|
| Discovery (Exa, OpenAI search, optional Fact Check, GDELT) | Provider skipped and recorded as "paused"; the others still run. Request-shaped errors never count. | Limitation: incomplete provider coverage. If no provider returns candidates the finding is `UNVERIFIED`, never "false". |
| Reader (trafilatura, Jina) | Chain order from `SOURCE_READER_PROVIDER`; first reader that can read wins. `UNSAFE_URL` stops the chain. | Source marked as retrieval failure; no evidence from it. |
| Model | Primary first. Fallback only for purposes in `MODEL_FALLBACK_PURPOSES` (default: WhatsApp conversation, claim extraction). Evidence reasoning and image analysis stay on primary. With one backend, errors propagate. | Case goes to `NEEDS_REVIEW` with a generic user message, details in logs and audit. |

Limits: breaker state is per process (worker and API each learn separately), and it is lost on restart. A shared breaker in Redis is PROPOSED (G8).

### 4.4 Pipeline stages and caps

| Stage | Module | Cap or rule |
|---|---|---|
| Intake and plan | `orchestrator/planning.py`, `investigator.py` | 3 claims, 5 queries, model input 12,000 chars |
| Settled-fact fast path | `orchestrator/settled_facts.py` | 5 s lookup, 45 s case cap |
| Discovery | `orchestrator/search_stage.py`, `providers/discovery.py` | 5 results per query, Exa call timeout 20 s |
| Retrieval | `search_stage._retrieve_candidates`, `sourcing.py` | 8 retrieved sources (primary lane 6), 12 s default per page, 60,000 chars kept, 6,000 per source into model |
| Evidence | `evidence_review.py`, `sources/evidence_extraction.py` | 2 windows per claim and source, 24,000 chars total, verbatim match required |
| Reasoning and findings | `findings_stage.py`, `verdict_policy.py`, `confidence.py` | model timeout 45 s, 1 retry, label from policy, score is uncalibrated |
| Brief | `findings_stage._build_brief` | No model call |

## 5. WhatsApp conversation

### 5.1 Sequence for one claim (BUILT: `cloudflare/.../index.js`, `channels/whatsapp.py`, `conversations/service/*`)

```mermaid
sequenceDiagram
  autonumber
  actor U as Person
  participant M as Meta Cloud API
  participant CW as Cloudflare Worker
  participant A as API webhook (FastAPI)
  participant BT as BackgroundTasks thread
  participant G as guardrails.py
  participant LM as ModelGateway (conversation purpose)
  participant DB as PostgreSQL
  participant Q as Celery worker
  participant N as result notification task

  U->>M: message
  M->>CW: POST /webhook + X-Hub-Signature-256
  CW->>CW: verify HMAC, 1 MB cap
  CW->>A: forward (18 s timeout)
  A->>A: verify HMAC again, parse events
  A-->>CW: 200 {"status":"ok"} before any slow work
  CW-->>M: 200
  A->>BT: add_task(process events)
  BT->>M: typing indicator (optional)
  BT->>DB: resolve account from keyed sender ref, claim inbound event (unique provider+message_id, 3 min lease)
  alt duplicate delivery
    BT->>U: resend the saved reply, no new work
  end
  BT->>G: screen_input(text) - no model
  alt self-harm, emergency, dose question, abuse, private-person accusation
    G-->>BT: fixed safe reply
    BT->>U: safe reply, no claim created
  else greeting or thanks
    BT->>U: canned reply, no model call
  else normal message
    BT->>LM: interpret turn (classify intent, draft claim), turn budget 50 s, classify 25 s
    alt model down or budget used
      BT->>BT: deterministic reply without model
    end
    LM-->>BT: intent + proposed claim
    BT->>G: guard_model_text(reply) - blocks secrets, invented links, phone numbers, verdict wording
    BT->>DB: save draft, state AWAITING_CONFIRMATION, draft expires in 30 min, token
    BT->>U: preview with Submit claim / Edit / Cancel buttons
    U->>M: tap Submit (or typed YES for the latest preview)
    M->>CW: webhook (same path as above)
    BT->>DB: confirm token matches and draft not expired
    BT->>DB: InvestigationService.create (owner = sender's account) + outbox
    BT->>U: "started", reference id, quick settled-fact result if ready within a few seconds
  end
  Note over Q: pipeline as in section 4.2
  Q->>DB: case COMPLETE or NEEDS_REVIEW, outbox WHATSAPP_RESULT_READY
  Q->>N: send_whatsapp_result_notification
  N->>DB: check window, opt-out, newest run
  alt last inbound within 24 h and conversation not expired
    N->>M: result message with buttons + support link
    M->>U: result
  else window closed or notifications off or support URL not set
    N->>DB: delivery_state SKIPPED + reason
    Note over U: person asks "status" or "result" later, reply is a free-form message inside a fresh 24 h window
  end
```

### 5.2 Windows and timers (values read from code)

| Timer | Value | Where | Effect |
|---|---|---|---|
| Cloudflare to API timeout | 18 s | `index.js` `UPSTREAM_TIMEOUT_MS` | 502 back to Meta, which retries the webhook. |
| Draft (preview) expiry | 30 min | `handler.py`, `drafts.py` | Typed YES after expiry is refused with "preview expired". |
| Inbound event lease | 3 min | `service/common.py` | Duplicate delivery while the first runs is ignored; after the lease it can be retaken. |
| Conversation and receipt expiry | 24 h from last message | `service/inbound.py`; beat task every 900 s deletes expired rows | Context and processed-event cache are removed. |
| Result delivery window | last inbound message plus 24 h, and conversation not expired | `tasks.py::send_whatsapp_result_notification` | Outside it, result is not pushed; the case stays readable by asking. |
| Outbound send retries | 2 retries, delays 1 s then 3 s | `channels/whatsapp.py::_send_with_retries` | After that the turn logs a warning; the saved reply is replayed if Meta redelivers. |
| Model calls per conversation | 30 | `max_model_calls_per_whatsapp_conversation` | Beyond it the person gets a model-unavailable reply and the deterministic path. |
| Message length | 20,000 chars | `common.MAX_MESSAGE_CHARS` | Asked to send the key part. |

### 5.3 Guardrail layers

| Layer | When | Model needed | Examples |
|---|---|---|---|
| `screen_input` | Before any model call, text messages only | No | `SELF_HARM`, `EMERGENCY`, `MEDICAL_DOSE`, `ABUSE`, `PRIVATE_PERSON`, `OUT_OF_SCOPE`, `DATA_REQUEST`; patterns include Kiswahili and Sheng. |
| Intent routing | After the model | Yes (fallback model allowed) | Model decides intent; code owns authorization, case creation and every side effect. |
| `guard_model_text` | On model-written reply text | No | Strips system prompt, secrets, unknown phone numbers, unlisted links, internal names, stack traces; blocks verdict wording unless the reply comes from the pipeline. |
| Confirmation gate | Before case creation | No | Case starts only from a button tap or a strict typed approval for the latest preview token. |
| Verdict policy | In the pipeline | No | Label from `verdict_policy`, not from conversation text. |

Not guarded today (PROPOSED, G6): screening of image captions and non-text messages, and an output screen on the pipeline's own brief text beyond the policy rules.

### 5.4 Weak spots seen in this flow
- Turn handling runs in the API process (`BackgroundTasks`). If the API restarts after the 200 to Meta and before the reply, Meta will not retry (it was acknowledged) and the message is lost (G1).
- The reply path calls the model synchronously inside that thread; a slow model holds one API thread for up to the turn budget.

## 6. Data flow

Legend for the diagram: P = personal data (phone number, sender id, account), C = claim text the person sent, S = source text from public pages, M = model prompts and outputs.

```mermaid
flowchart LR
  subgraph In[Inputs]
    WAU[WhatsApp message<br/>P + C]
    WEBU[Web form<br/>C, optional phone number P]
  end
  CFW[Cloudflare Worker<br/>P + C in transit only, nothing stored<br/>logs: invocation logs on, query string redacted]
  subgraph API[API process]
    ID[Identity: HMAC sender ref<br/>Fernet-encrypted reply route]
    GUARD[guardrails]
    CONVO[conversation model call<br/>M: user text + last turns]
    CREATE[InvestigationService.create]
  end
  subgraph WRKR[Worker]
    PLAN[plan: claim + queries<br/>M: C and URL page text]
    DISCO[discovery: query text only]
    READER[reader: URL only]
    EVID[evidence passages S]
    REASON[reasoning<br/>M: claim + excerpts S]
  end
  subgraph Store[Storage]
    PG[(Postgres)]
    OBJ[(Object storage)]
    LOGS[(Render logs, OTLP if configured)]
  end
  subgraph Ext[External processors]
    LLM[Model provider]
    SE[Exa, OpenAI search, Fact Check, GDELT]
    JR[Jina Reader]
    GR[Meta Graph]
  end
  WAU --> CFW --> ID
  WEBU --> ID
  ID -->|account, sender_ref, encrypted route| PG
  ID --> GUARD --> CONVO -->|M| LLM
  CONVO -->|conversation context 24 h| PG
  CONVO --> CREATE -->|C original text, owner, channel| PG
  CREATE -->|uploaded media| OBJ
  PG --> PLAN -->|M| LLM
  PLAN --> DISCO -->|query C-derived| SE
  SE -->|URLs, titles, snippets = leads| PG
  PG --> READER -->|URL| JR
  READER -->|page text S| OBJ
  OBJ --> EVID -->|excerpts, hashes, locators| PG
  EVID --> REASON -->|M| LLM
  REASON -->|findings, confidence, brief| PG
  PG -->|result text| GR
  API -.->|request id, sender_ref hash, status codes - no bodies| LOGS
  WRKR -.->|job ids, categories - no bodies| LOGS
```

### 6.1 Where each kind of data goes

| Data | Created at | Stored in | Sent to third parties | Retention today |
|---|---|---|---|---|
| Phone number / WhatsApp id | Meta webhook, web sign-in form | Not stored raw. `account_identities.sender_ref` (keyed HMAC), last 3 digits as hint. Reply route in `whatsapp_conversations.recipient_encrypted` (Fernet). | Meta (it is Meta's own number). Never sent to model, search or reader (guardrail `guard_model_text` blocks numbers the person did not type). | Reply route and conversation: 24 h rolling, deleted by beat task. Identity rows live until account deletion. |
| Claim text and URL | Person's message | `submissions.original_text`, `claims` in Postgres | Model provider (prompts). Search providers get the planned query text, which is derived from the claim. Jina Reader gets URLs. | Kept with the case. No retention rule exists (G5). |
| Uploaded media | Web upload, WhatsApp image | Object storage (`media_assets.storage_key`), metadata in Postgres | A few images go to the model for analysis (`max_images_to_model` = 4) | Kept with the case. Account deletion keeps cases. |
| Source page text | Reader | Object storage (`sources.content_storage_key`), hash in Postgres; excerpts in `evidence` | Excerpts go to the model in the evidence packet (24,000 chars cap) | Kept with the case. Licence question for training (ADR-013). |
| Model prompts and outputs | Gateway | `model_usage_records` holds provider, model, purpose, status, token counts, latency, prompt_version; no prompt body. `stage_samples` holds redacted prompt and output only when `CAPTURE_STAGE_SAMPLES` is on (default off). | The provider sees the full prompt. | Usage rows with the case. Samples: no policy yet (G5). |
| Conversation context | WhatsApp turns | `whatsapp_conversations.context_json`, `processed_events` (reply text up to 3,900 chars, last 50) | Last turns go to the model for the next turn | 24 h rolling. |
| Findings, brief, confidence | Pipeline | Postgres | Sent to the person via WhatsApp or web | With the case. |
| Logs | All processes | Render log stream | None by default. OTLP export only if `OTEL_EXPORTER_OTLP_ENDPOINT` is set; spans carry ids and status, never bodies. | Render log retention (plan dependent, not verified). |

### 6.2 Privacy points the design relies on (and which are tested or not)

| Claim | Basis | Status |
|---|---|---|
| A person cannot read another person's case. | Owner filter plus `sender_ref` filter on WhatsApp queries; independent review 2026-12-09 | Reviewed, no cross-person read found. |
| Claim text is the only personal-ish content sent to search providers. | `search_stage` sends planned queries | BUILT; a query can still contain a name the person typed. A query-level redaction pass is PROPOSED (G5). |
| Redaction before storing training samples. | `privacy.redact_pii` (emails, Kenyan and international numbers, long numbers, ID-like numbers) | BUILT, off by default. Names are not redacted. |
| Data processing agreements with Meta, OpenAI, Exa, Jina, Cloudflare, Render, bucket provider; ODPC registration; DPIA. | Not in the repository | Unknown. Needs the product lead (G5). |
| Cross-border transfer (Singapore region, US providers). | `render.yaml`, provider list | Not documented in repo; Kenya DPA 2019 sections on transfer need a decision (G5). |

## 7. Communication model

### 7.1 Which pattern is used where

```mermaid
flowchart LR
  subgraph Sync[Synchronous HTTP]
    A1[Browser to web to API]
    A2[Cloudflare Worker to API webhook]
    A3[API/worker to model, search, reader, Meta Graph]
  end
  subgraph Async[Asynchronous]
    B1[Outbox row in Postgres<br/>written in the same transaction as the case]
    B2[Beat relay every 2 s to Redis / Celery]
    B3[Celery task: process_investigation]
    B4[Celery task: send_whatsapp_result_notification]
    B5[FastAPI BackgroundTasks:<br/>WhatsApp turn handling in the API process]
  end
  A2 -->|200 first| B5
  A1 -->|create case| B1 --> B2 --> B3 -->|WHATSAPP_RESULT_READY outbox row| B2 --> B4
```

| Interaction | Style | Why | Timeout | Retry |
|---|---|---|---|---|
| Browser to API (create, read, retry) | Sync HTTP via Next.js proxy | Needs an immediate reference id | Not set in this repo for the proxy (G10) | User retry; optional `Idempotency-Key` header |
| Meta to Worker to API | Sync HTTP, acknowledge first | Meta expects a fast 200 | Worker to API 18 s | Meta retries on non-2xx; duplicates are absorbed (7.2) |
| WhatsApp turn processing | In-process background thread (BackgroundTasks) after the 200 | Slow model calls must not hold the webhook | Turn budget 50 s, classify 25 s, answer 25 s | Meta will not retry (already acknowledged); reply send retries 1 s, 3 s |
| Case processing | Async queue via outbox | Case takes up to 120 s and must survive restarts | Case deadline 120 s; job lease cap 540 s | Redelivery by Celery (`acks_late`, `reject_on_worker_lost`); stall sweep; user retry |
| Result push | Async queue via outbox | Must respect the 24 h window and run exactly once | Graph send timeout 8 s (`GRAPH_SEND_TIMEOUT_SECONDS`) | `delivery_state` PENDING, SENDING, SENT, SKIPPED, FAILED. A FAILED push is not retried automatically; the person can ask for the result (polling). |
| Model, search, reader calls | Sync HTTP in the worker or API | Request-response | Model 45 s, Exa 20 s, page read 12 s default, all clipped to the case deadline | One model retry with bounded retry-after (5 s); breaker per provider |

### 7.2 Idempotency, ordering, leases

| Mechanism | Detail (BUILT) | Protects against |
|---|---|---|
| Inbound WhatsApp message id | Unique `(provider, message_id)` in `whatsapp_inbound_events`; 3 min processing lease; saved reply replayed on duplicate | Meta redelivery, double taps |
| Confirmation key | `meta-wa-confirm:{conversation}:{preview_version}` on `ProcessingJob.idempotency_key` (unique) | Two confirms creating two cases |
| Confirmation token | Typed approval accepted only for the latest preview token; draft expires in 30 min | Stale or replayed approval |
| Web create | `ProcessingJob.idempotency_key = {owner}:{Idempotency-Key header}` if the client sends one, else a random value | Only protects clients that send the header. Only `api/investigations/media/route.ts` forwards the header, and no frontend code generates one (searched `frontend/src`), so a double submit on the web creates two cases (G10). |
| Outbox | Rows in the same transaction as the case; relay claims with `FOR UPDATE SKIP LOCKED`, sets Celery `task_id` = outbox id, then `dispatched_at` | Lost enqueue after commit. Crash between `send_task` and commit can publish twice; the job claim makes that safe. |
| Job claim | `UPDATE ... SET RUNNING WHERE status = 'QUEUED'` with new lease token and generation | Duplicate delivery runs the pipeline twice |
| Lease and fencing | 180 s lease, heartbeat every 30 s, hard cap 540 s (`MAX_RUN_SECONDS`), every commit re-checks token and generation | A slow or paused worker writing after another took over |
| Stall watchdog | Beat every 60 s: running job with expired lease, running job with no lease and no update for 10 min, queued job idle 60 min is marked FAILED with `WORKER_STALLED`, then the person is notified (WhatsApp) | Worker loss, thread hang |
| Result notification guard | Skips if not the newest run, notifications disabled, window closed, route unavailable, support URL unset | Duplicate or stale pushes, sending outside the 24 h window |
| Ordering | One case per job; no cross-case ordering guarantee. Within a person, the conversation row is locked per turn (`ConversationTurnInProgress`) | Two messages from one person interleaving state |

### 7.3 Backpressure and cost caps

| Control | Value | Effect when hit |
|---|---|---|
| Worker concurrency | 3 threads | Further cases wait in `QUEUED`. Stall sweep tolerates 60 min queued before failing. |
| Celery prefetch | 1 | Tasks are not hoarded by one thread. |
| Daily cases | 10 anonymous, 30 signed in, 500 global (`DAILY_CASE_LIMIT_*`) | Case creation refused with a plain message. Counted in Postgres under a lock. |
| Per-case model calls | 4 | `ModelCallBudgetExceeded`, case goes to `NEEDS_REVIEW`. Retry stays inside the same lifetime budget. |
| Per-conversation model calls | 30 | Deterministic non-model replies. |
| Sign-in | Turnstile plus attempt limits in `login_attempts` | Refused. |
| Webhook | 1 MB body; a payload with 25 messages (`MAX_MESSAGES_PER_WEBHOOK`) is rejected | 413. |
| Missing: queue depth cap | none | An unbounded backlog is possible; the daily global cap is the only limit (G7). |

### 7.4 What happens when a dependency is down

| Dependency | What the person sees | What the system does | Recovery |
|---|---|---|---|
| Cloudflare Worker | WhatsApp messages not delivered to us; Meta retries for a time | Nothing reaches the API | Redeploy Worker |
| API down or restarting | Web errors. WhatsApp: Worker returns 502 and Meta retries, unless the API had already returned 200 and was killed mid-turn (then the message is lost) | Cases already queued keep processing in the worker | Restart; G1 for the lost-turn case |
| Next.js web down | Web unavailable, WhatsApp still works | None | Restart |
| PostgreSQL down | Everything fails; `/ready` returns 503 | Worker tasks error and Celery redelivers; leases expire; sweep fails stuck cases once the DB returns | Restore DB. No second copy exists. |
| Redis down | New cases are saved and shown as queued, but not dispatched | Outbox rows stay undispatched (`dispatched_at` null); relay errors each 2 s and retries. Nothing is lost. `/ready` returns 503 | Restore Redis; relay catches up in order of `created_at` |
| Redis loses data | Queued Celery messages vanish | Outbox says dispatched; job is still `QUEUED`; after 60 min the sweep fails it and the person can retry (G2: re-dispatch earlier is PROPOSED) | Retry |
| Worker down | Cases stay `QUEUED` | After 60 min queued, or 3 min after lease expiry for running jobs, cases become FAILED with a retry message | Restart worker |
| Object storage down | Image upload fails; cases that need stored page text fail with storage error | `NEEDS_REVIEW` with `STORAGE_FAILED`; `/ready` 503 | Restore bucket; retry |
| Model primary down | WhatsApp: deterministic replies, or fallback model for allowed purposes. Cases: `NEEDS_REVIEW`, generic message | Breaker opens after 3 failures for 60 s; evidence already collected is kept | Retry later |
| Model quota or key revoked | Same as down; usage record shows `authentication_failed` or `quota_exhausted` | Same | Replace key |
| One search provider down | Case completes; result notes incomplete coverage | Provider paused, others used | Automatic after cooldown |
| All search providers down | Case completes with `UNVERIFIED` findings and a limitation, or `NEEDS_REVIEW` if the planner failed | No evidence, no verdict | Retry |
| Reader down (Jina and local) | Sources show retrieval failure; findings `UNVERIFIED` | No evidence admitted from candidates | Retry |
| Meta Graph API down | Replies fail after 3 attempts; result push `FAILED` | Saved reply replayed if the person messages again | Ask "result" later |
| Turnstile down | Web sign-in fails | None | Wait |
| OTLP collector down | Nothing visible | Exporter is best effort; startup is not blocked | None |

## 8. Backend module boundaries

### 8.1 Dependencies as they are today (BUILT; counted from `from app.modules.X` imports under `backend/app/modules`, lazy imports included)

```mermaid
flowchart LR
  conversations -->|15 imports| investigations
  conversations --> accounts
  conversations --> sources
  channels -->|4| investigations
  channels --> conversations
  accounts -->|3| investigations
  accounts --> channels
  accounts --> conversations
  case_graph -->|3| investigations
  case_graph --> conversations
  investigations -->|21| sources
  investigations --> providers
  investigations -.->|routes, lazy| accounts
  investigations -.->|models, usage| conversations
  providers -->|7| sources
  providers -.->|lazy, ports| investigations
  health
```

Cycles that exist now:

| Cycle | Cause | Cost |
|---|---|---|
| investigations and conversations | `investigations/models.py` and `usage.py` import `WhatsAppConversation`; conversations imports investigations models, service, usage, ModelGateway | Neither can be tested or moved without the other. The model call budget for WhatsApp lives in the investigations module. |
| accounts, channels, conversations | `accounts/delivery.py` sends login codes through `channels.whatsapp` and `conversations.messages`; conversations calls `accounts.service` | Sign-in cannot be tested without WhatsApp modules. |
| investigations and accounts | `User` model lives in `investigations/models.py`; accounts imports it; investigations routes import accounts lazily; accounts and case_graph routes import `web_owner_for`, `current_owner_id` from `investigations/routes.py` | Auth helpers sit inside a domain module's route file. |
| providers and investigations | providers import `orchestrator.ports` lazily (to reach shared helpers) while investigations imports providers | Hidden by lazy imports. |

### 8.2 Target graph (PROPOSED, one way only)

```mermaid
flowchart TB
  CORE[core, db, domain, storage]
  SRC[sources: search adapters, retrieval, registry, evidence extraction]
  PRV[providers: registry, breaker, reader chain]
  ID[identity: users, accounts, sessions, identities, owner resolution]
  INV[investigations: lifecycle, orchestrator, ModelGateway, policy, usage]
  GRAPH[case_graph]
  CONV[conversations: guardrails, understanding, drafts, replies]
  CH[channels: whatsapp, clickcast transport]
  HTTP[HTTP routes and app wiring in main.py]
  CORE --> SRC --> PRV --> INV
  CORE --> ID
  ID --> INV
  INV --> GRAPH
  INV --> CONV
  ID --> CONV
  CONV --> CH
  ID --> CH
  GRAPH --> HTTP
  CONV --> HTTP
  CH --> HTTP
  INV --> HTTP
  ID --> HTTP
```

Arrow means "may import". Anything not drawn is forbidden.

### 8.3 Rules (the first four are already followed; the rest are PROPOSED and need a check)

| # | Rule | Status |
|---|---|---|
| 1 | `sources` imports nothing from other modules. | Holds today. |
| 2 | Domain code does not import transport: no module under `investigations/orchestrator`, `sources` or `providers` imports `channels` or `routes`. | Holds today (searched). |
| 3 | The verdict label comes only from `verdict_policy`; `confidence.py` never overrides it; conversations never produce a verdict (`guard_model_text` blocks verdict wording). | Holds by design and tests (`test_verdict_policy.py`, `test_guardrails.py`). |
| 4 | Cross-module calls go through small functions or ports (`RelatedCasesPort` registered in `main.py`). `conversations` does not import `case_graph`. | Holds for the graph; not for investigations. |
| 5 | Models, tables and ports live below the services that use them. `User`/`Account` tables move to an `identity` package under `investigations`. | PROPOSED (G4) |
| 6 | WhatsApp transport (`channels`) is above conversations. `accounts/delivery.py` receives a sender function by injection instead of importing `channels`. | PROPOSED (G4) |
| 7 | Auth helpers (`web_owner_for`, `current_owner_id`, `bind_web_client`) move out of `investigations/routes.py` into the identity package. | PROPOSED (G4) |
| 8 | `providers` takes its helpers by constructor argument, not lazy import of `orchestrator.ports`. | PROPOSED |
| 9 | Each module owns its tables. Others read them only through that module's functions. The `sender_ref` defence-in-depth filter in conversation queries is kept. | PROPOSED for new code |
| 10 | Enforce 5 to 9 in CI with an import-linter contract (the CI today only runs `ruff --select F` and pytest). | PROPOSED (G4) |
| 11 | Every external call goes through a registry entry with a breaker and records provider and model on the usage or trace row. | BUILT for discovery, reader, model; ClickCast and Meta Graph sends have no breaker. |
| 12 | New provider = one registry entry, no stage edits (ADR-013 rule 7). | BUILT |

### 8.4 What each module owns

| Module | Owns | Does not own |
|---|---|---|
| `accounts` | Accounts, identities, login codes, sessions, merges, daily case limits for sign-in | Case content |
| `investigations` | Case lifecycle, orchestrator, ModelGateway, usage, evidence ledger, verdict policy, confidence, media analysis, outbox and jobs | Who the person is (should not, but `User` is here today) |
| `sources` | Search adapters, reading, registry and tiers, evidence extraction | Orchestration |
| `providers` | Registry, breaker, health snapshot for discovery and reader | Provider adapters themselves (in `sources`) |
| `conversations` | WhatsApp dialogue state, drafts, guardrails, copy, replies | Case creation rules (calls `InvestigationService.create`) |
| `channels` | Meta webhook parsing, signature check, sending, ClickCast legacy intake | Dialogue logic |
| `case_graph` | Edges between finished cases, review of edges | Cases themselves |
| `health` | Liveness and readiness | |

## 9. Scaling plan

### 9.1 Capacity facts from the code

| Fact | Value | Source |
|---|---|---|
| Case slots | 3 threads in one worker process | `render.yaml` |
| Time per case | Up to 120 s deadline; settled facts finish in seconds | `investigation_deadline_seconds`, fast path |
| Cases per hour at the ceiling | About 3 slots x 3,600 s / 120 s = 90 (more if cases are fast) | Derived |
| Conversation turns | Run inside API threads, up to 50 s each | `TURN_BUDGET_SECONDS` |
| Outbox relay | 50 rows per 2 s tick = 1,500 per minute | `tasks.dispatch_outbox`, `worker.py` |
| Daily case caps | 10 anonymous per owner, 30 per account, 500 global | `core/config.py` |
| Breaker state | Per process | `providers/health.py` |
| Rate and daily counters | In Postgres, under a transaction lock | `accounts/service.py` |
| Redis role | Celery only | grep of `app/` |
| Database | `basic-256mb`; maximum connections of that tier not verified here | `render.yaml` |

### 9.2 What breaks first

Assumption: "concurrent users" means people with an active chat or case in the same 10 minutes. Most are chatting, a fraction have a case running.

| Load | What breaks first | Symptom | Cheapest fix (cost) |
|---|---|---|---|
| **10** | Nothing structural. Cost per case is the first limit: Exa is about USD 7 per 1,000 searches (ADR-012) and a case can run 5 queries, so a full case can cost about USD 0.035 in search alone. The USD 1 a day target is passed at about 28 full cases a day, before model cost. Fixed Render list prices for starter API, starter worker, Key Value and the smallest database may already add up to roughly USD 1 a day (list prices from memory, to verify). | Spend, not errors | Lower `DAILY_CASE_LIMIT_GLOBAL` to match budget (config). Run cheap-first: fact-check and GDELT before paid search (ADR-012 order). Record per-case cost (state.md lists it as next work) and cap by money, not by count. Check whether the free web plan and one shared Redis are enough. |
| **100** | Worker slots. 100 people with a case each need about 100 x 120 s / 3 = 67 min to drain. Cases wait in `QUEUED`; WhatsApp people wait with no progress message. Second: API threads, since each WhatsApp turn holds a thread for up to 50 s on model calls and the API is a single starter instance. Third: DB connections (3 case threads plus heartbeats plus API sessions on the smallest tier). | Result delay of an hour; "still working" with no ETA; slow web | (a) Add queue-depth and age to `/ready` details and send an honest "N cases ahead" line (code, no cost). (b) Raise worker threads only after measuring RAM; the 512 MB plan was sized for 3. (c) Move WhatsApp turn handling to a Celery queue so the API thread is not held (G1, fixes message loss too). (d) Short-circuit duplicates: reuse a finished case for the same normalized claim in the same window (the case graph and reference lookups exist; the reuse is PROPOSED). |
| **1,000** | Postgres connections and size, then provider rate limits (Exa, OpenAI), then Redis memory for results, then Meta messaging limits and template costs. Per-process breakers mean every process rediscovers an outage. Hot tables: `outbox_events` (never pruned), `audit_events`, `search_traces`, `model_usage_records`. | 5xx from DB pool exhaustion; provider 429; slow list queries | Add PgBouncer or SQLAlchemy pool cap per process; scale worker horizontally (beat must stay single: run beat as its own service, since a second beat duplicates tasks; the relay and sweep use `skip_locked`, so duplicates are safe but wasteful); share breaker state in Redis; prune outbox and traces (retention job); index checks on `sender_ref` already done (migration 0025); add a result cache keyed by normalized claim; negotiate provider quotas; consider own model for conversation and claim extraction (ADR-013) to cut cost. |

### 9.3 Scaling order (cheapest first)

| Step | Change | Effort | Cost |
|---|---|---|---|
| 1 | Tune caps (`DAILY_CASE_LIMIT_*`, `max_search_queries`) to the budget | Config | Saves money |
| 2 | Queue depth in `/ready` and in the WhatsApp "status" reply | Small | None |
| 3 | WhatsApp turns on a Celery queue (G1) | Medium | None; needs the worker to take extra load |
| 4 | Prune old outbox, trace and audit rows | Small job | None |
| 5 | Same-claim result reuse | Medium | Saves model and search cost |
| 6 | Separate beat service, scale worker instances | Config | One more starter instance |
| 7 | Shared breaker state in Redis | Small, inside `providers/health.py` only (ADR-013) | None |
| 8 | Bigger Postgres tier or PgBouncer | Config | Monthly step up |
| 9 | Own model for low-risk purposes after the evaluation gate | Large | GPU server |

### 9.4 Tests to run before claiming any of this
Not done: no load test exists in `e2e/` or `backend/tests`. Before a pilot, run one: 100 simulated webhook messages and 30 cases against a staging stack with provider fakes, and record queue age, API thread use, DB connections and RAM of the worker (G7).

## 10. Observability

Sized for one to three people with no on-call rota. Rule: everything that can be answered from Postgres or free dashboards is not built as new infrastructure.

### 10.1 What exists (BUILT)

| Signal | State | Source |
|---|---|---|
| Logs | Plain text to stdout: time, level, `request_id`, logger, message. Render keeps them. Not JSON. Sender references are hashed in logs; message bodies are not logged by the webhook handler. | `core/logging.py`, `channels/whatsapp.py` |
| Request id | UUID per HTTP request, returned as `X-Request-ID`. Not propagated into Celery jobs (jobs log `job_id`). | `main.py`, `core/request_context.py` |
| Traces | OpenTelemetry spans, only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set (off by default). Spans: `http.server`, `investigation.process`, model call (`gen_ai.*`, purpose), source retrieval. No bodies. | `core/tracing.py`, `main.py`, `investigator.py`, `retrieval.py` |
| Metrics | No metrics library or endpoint. | grep of `backend/app` |
| Durable facts in Postgres | `investigations` (status, timestamps, failure_reason), `processing_jobs` (status, attempts, error_code, lease), `model_usage_records` (provider, model, purpose, status, failure_category, tokens, latency_ms, prompt_version), `search_traces` (per provider), `investigation_usage` (counters, limitations), `audit_events`, `outbox_events` (dispatched_at, delivery_state in payload) | `investigations/models.py` |
| Health | `/api/v1/health` (liveness), `/api/v1/ready` (DB, Redis, bucket, OpenAI key configured). Does not report queue age or provider breaker state. | `health/routes.py` |
| Cloudflare Worker | Observability on: invocation logs at 100 %, traces at 10 % sampling, query strings redacted. | `wrangler.jsonc` |
| CI | ruff `F` rules, pytest, frontend tests and build. | `.github/workflows/ci.yml` |

### 10.2 Service level objectives (PROPOSED, for the pilot; measure for four weeks before committing)

| SLI | Definition | Source of truth | Pilot target |
|---|---|---|---|
| Webhook availability | Share of Meta webhook POSTs answered 2xx within 5 s | Worker logs | 99 % |
| Acknowledgement | A WhatsApp message gets a first reply within 60 s | `whatsapp_inbound_events` completion time vs receipt | 95 % |
| Case completion | Share of started cases ending `COMPLETE` (not `NEEDS_REVIEW` or `FAILED`) within 5 min | `investigations` | 85 % |
| Case latency | p50 and p90 of `COMPLETE` minus `created_at` | `investigations` | p50 under 90 s, p90 under 4 min |
| Result delivery | WhatsApp cases whose push is `SENT`, or `SKIPPED` for a reason that was the person's (window closed, opted out) | `outbox_events.payload.delivery_state` | 95 % of the pushable ones |
| Provider health | Failure rate per provider and purpose over 1 h | `model_usage_records`, `search_traces` | Alert at 30 % |
| Spend | Model calls and search calls per day against budget | `model_usage_records`, `investigation_usage` | USD 1 a day pilot ceiling (money is not recorded yet, G7) |
| Unsafe output | Replies blocked by `guard_model_text` per day; guardrail screens by kind | Logs `output guard blocked`, `guardrail screen kind` | Reviewed weekly |

### 10.3 Alerts (PROPOSED; email or one WhatsApp message to the owner, no pager)

| Alert | Condition | Query or source | Action |
|---|---|---|---|
| Queue stuck | Oldest `processing_jobs` in `QUEUED` older than 10 min | SQL | Check worker; restart |
| Outbox lag | `outbox_events` with `dispatched_at` null older than 1 min | SQL | Check Redis and beat |
| Stall sweep fired | Any `WORKER_STALLED` in the last hour | `processing_jobs.error_code` | Check worker memory (512 MB plan) |
| Provider down | A provider with 3 or more failures in 10 min | `model_usage_records.failure_category`, `search_traces` | Check key and quota |
| No cases completing | Zero `COMPLETE` in 6 h during waking hours while cases were started | SQL | Smoke test |
| Daily spend near cap | Global daily cases above 80 % of `DAILY_CASE_LIMIT_GLOBAL` | SQL | Raise or hold |
| Uptime | External HTTP check on `/api/v1/health` and `/api/v1/ready` every 5 min | Free uptime service (PROPOSED) | Investigate |
| Render health | Render service-failure emails | Render dashboard | Investigate |

### 10.4 Build order for observability (cheapest first)

| Step | Change | Effort |
|---|---|---|
| 1 | One SQL report (cron on beat or a script) emailing the SLIs above daily | Small |
| 2 | Add `queue_oldest_age_seconds` and breaker states to `/api/v1/ready` details, behind the proxy secret | Small |
| 3 | JSON log lines with `job_id`, `investigation_id`, `provider`, `purpose`, `category`; put the originating `request_id` into the outbox payload so a case links to the HTTP request | Small |
| 4 | Free uptime checks and Render alerts | Config |
| 5 | Turn on OTLP to a free-tier backend only if the daily report is not enough | Config |
| 6 | Cost per case recorded in `investigation_usage` (tokens times price, search count times price) | Medium (state.md lists it as next work) |

### 10.5 Privacy limits on telemetry
Spans and logs carry ids, categories and counts only. Do not add claim text, source text, prompts or phone numbers to logs, spans or alert emails. Hash sender references with the existing keyed function if one is needed.

## 11. Gaps between this blueprint and the code

Priority: **P0** blocks a pilot with real people or can lose or expose data. **P1** affects reliability or cost in the pilot. **P2** is structural debt. Each row says what the blueprint assumes and what the code does.

| ID | Pri | Gap | Evidence | Cheapest fix |
|---|---|---|---|---|
| G3 | P0 | **API fails open when `WEB_PROXY_SECRET` is unset.** `bind_web_client` returns without checking anything when the secret is empty, and `current_owner_id` then returns the shared `DEV_USER_ID` because `render.yaml` sets `APP_ENV=development` and `AUTH_MODE=disabled`. `core/config.py` rejects `AUTH_MODE=disabled` outside development, so the blueprint ships as "development". Every anonymous caller would share one owner and read each other's cases. | `investigations/routes.py` (`bind_web_client`, `current_owner_id`), `render.yaml`, `core/config.py` lines 126-127 | Refuse to start (or answer 503) when `APP_ENV` is deployed and `WEB_PROXY_SECRET` is empty; add a startup check and a test. Add a real `APP_ENV` value for the pilot that keeps these guards. |
| G1 | P0 | **WhatsApp turns run in the API process after the 200 to Meta.** A restart or crash between acknowledgement and reply loses the message; Meta does not retry. The blueprint's other flows are queue-backed, this one is not. | `channels/whatsapp.py::receive_webhook`, `_process_events_in_background` | Persist the inbound event first (the idempotency row already exists) and dispatch the turn through the outbox and Celery; the existing 3-minute inbound lease already supports redelivery. |
| G5 | P0 | **Privacy governance is not in the repository.** No retention rule for cases, source text, uploads, `stage_samples` or logs; account deletion keeps past cases; no record of processing agreements, cross-border transfer basis (Singapore region, US providers) or a Data Protection Impact Assessment under the Kenya DPA 2019; search queries can carry a name the person typed. | `docs/OPEN-QUESTIONS.md` (retention open), `accounts/service.py::delete_account`, section 6 | Product lead decides retention periods and processors list; add a purge job on beat; add a query-redaction pass before discovery. |
| G2 | P1 | **Lost Redis data leaves a case `QUEUED` for 60 minutes.** The outbox says dispatched, the queue forgot it, and only the sweep rescues it. | `tasks.dispatch_outbox`, `QUEUED_STALL_MINUTES` | Re-dispatch jobs `QUEUED` for over 5 minutes (safe: claim is idempotent) before the 60-minute failure. |
| G7 | P1 | **Cost is capped by counts, not money; no load test; no queue-depth signal.** Per-case cost is not recorded. Search alone can pass USD 1 a day at about 28 full cases (section 9). Fixed Render prices may already approach the daily budget (to verify). No backpressure beyond the global daily cap. | `core/config.py`, `.sinaps/state.md` ("record cost per investigation" is next work) | Record cost per case; lower the global daily cap to the budget; run the load test in 9.4. |
| G11 | P1 | **Deploy is not gated by CI.** `autoDeployTrigger: commit` ships before tests run; the pre-deploy migration runs while the old API serves. CI runs `ruff --select F` only, not the full lint configured in `pyproject.toml`. | `render.yaml`, `.github/workflows/ci.yml` | `autoDeployTrigger: checksPass`; run the project's ruff config in CI. |
| G10 | P1 | **Web case creation is not idempotent in practice.** The server supports `Idempotency-Key` but the frontend does not send one (only the media route forwards it). The proxy's own timeout is not set in this repo. | `investigations/routes.py`, `frontend/src/app/api/investigations/route.ts` | Generate a key per submit in the browser and forward it; set a timeout on the proxy fetch. |
| G8 | P1 | Breaker state is per process and resets on restart. The Meta Graph send and ClickCast have no breaker. | `providers/health.py`, ADR-013 "Limits" | Move state into Redis inside `providers/health.py` only; wrap Graph sends. |
| G6 | P1 | Guardrails screen text messages only. Image captions, voice notes and non-text events skip `screen_input`. Pipeline brief text has verdict-policy rules but no separate output screen. | `handler.py` (`if event.message_type == "text"`) | Screen captions and transcripts through the same function; add a final screen on pipeline-written replies. |
| G12 | P1 | **Failed result pushes are not retried.** `FAILED` delivery stays `FAILED`; the person must ask. Pushes outside the 24 h window are skipped; no approved template is used for results (only for the login code). | `tasks.send_whatsapp_result_notification` | One delayed retry inside the window; decide on a result template if late delivery matters. |
| G9 | P2 | **"Humans decide" has no human step in the system.** `NEEDS_REVIEW` means "pipeline stopped"; there is no reviewer queue, no persisted reviewer action, no label capture. ADR-013 training path step 1 depends on it. | `domain/investigation.py`, ADR-013 | Add a persisted review action on findings (accept, correct, reject) with actor and time; expose to the owner on web. |
| G4 | P2 | Module cycles and auth helpers inside `investigations/routes.py`; no import contract in CI (section 8). | Import counts in section 8.1 | Move `User` and auth helpers to an identity package; add import-linter. |
| G13 | P2 | Observability: no metrics, text logs, no request id across the queue, no ops report (section 10). | `core/logging.py`, `tasks.py` | The four small steps in 10.4. |
| G14 | P2 | Object storage is not defined in `render.yaml`, so its provider, region and access policy are undocumented. | `render.yaml`, `storage/s3.py` | Name the provider in `docs/operations/` and add a bucket lifecycle rule. |
| G15 | P2 | `case_graph`, `confidence.py` and the Cloudflare Worker are built but design docs for confidence and graph were not written (state.md). Confidence score is uncalibrated (40 labelled cases of about 200 needed). | `.sinaps/state.md` | Write the two docs; keep the score out of user-facing claims until calibrated. |
| G16 | P2 | Production API and worker are suspended; migrations 0023 to 0027 are not applied to any persistent database; the account backfill must run after deploy. | `.sinaps/state.md`, `identity-and-services.md` | Owner decision to resume; follow the runbook. |
| G17 | P2 | No own-model path built: no shadow mode, no model server container, no reviewer labels (ADR-013 steps 2 to 5). | ADR-013 | After G9, build the evaluation gate first. |

### Documents that disagree with the code

| Document | Statement | Code today |
|---|---|---|
| `architecture.md` module table | Modules `ingestion`, `claims`, `evidence`, `media` | Code has `accounts`, `case_graph`, `channels`, `conversations`, `health`, `investigations`, `providers`, `sources`; claims, evidence and media live inside `investigations` |
| `architecture.md` | OpenAI is the only model provider through `ModelGateway` | ADR-013: optional fallback backend by purpose |
| ADR-004 / ADR-012 | Providers additive with no fallback; ADR-012 "nothing is wired in, every provider off" | `providers/discovery.py` registers Fact Check and GDELT (off unless configured); `providers/reader.py` chains trafilatura and Jina; breakers added by ADR-013 |
| ADR-010 | `account_id` on cases | Not built; `owner_id` is the account's user (`identity-and-services.md` section 5) |
| ADR-005 | Superseded failover design (Gemini, Groq, OpenRouter) | Not present in code |

### Verification limits of this document
Written from reading code and configuration only. Not run: tests, services, migrations, load, or the Render and Meta consoles. Render plan prices, free-plan idle behaviour, database connection limits and log retention are stated from general knowledge or marked "to verify". Exa price per search is quoted from ADR-012, not checked.

