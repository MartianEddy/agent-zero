---
title: WhatsApp delivery, progress and durable inbound handling
status: Draft, implemented behind settings (all new behaviour off by default except durable inbound)
last_updated: 2026-12-09
owner: whatsapp-delivery agent
---

# WhatsApp delivery

Goal: waiting for a result feels alive, and the result arrives without the person asking for it.
This document records (1) what Meta's documentation says, separated from what we infer, and
(2) the design and settings that implement it.

## 1. Research (read 2026-12-09)

"Verified" means the sentence appears on the cited Meta page. "Inferred" means we concluded it
from the page or from our own code, and it should be re-checked before relying on it for a
policy decision. Meta's pages use two URL families (`/docs/whatsapp/cloud-api/...` redirects to
`/documentation/business-messaging/whatsapp/...`).

| Capability | Limit or rule | Source | Status |
|---|---|---|---|
| (a) Free-form (service) messages | Allowed only while a 24-hour customer service window is open. The window opens when the user messages or calls and resets on each new user message. When it closes, only approved template messages can be sent. Service messages need no pre-approval. | https://developers.facebook.com/docs/whatsapp/cloud-api/guides/send-messages | Verified |
| (a) Opt-in | Business may only message users who opted in. | same page; https://whatsappbusiness.com/policy/ section 1 | Verified |
| (a) Known issue | "In rare cases" a message may be received but a reply inside the window may still fail. | same page | Verified. Inferred consequence: a 131047 can occur even when our clock says the window is open, so the sender must treat it as final for that push. |
| (a) Text body size | 4096 characters (already enforced in `send_text_message`). | Meta Messages API reference https://developers.facebook.com/docs/whatsapp/cloud-api/reference/messages ; our code | Inferred (limit not on the fetched page; matches long-standing documented limit) |
| (b) Outside the window | Only template messages. Categories: marketing, utility, authentication. Authentication templates are only for one-time passcodes. | https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/template-categorization | Verified |
| (b) Utility template criteria | Must be non-promotional AND either specific to or requested by the user (order, account, service, transaction) or essential. "Account alerts or updates" and "Order management" are examples. Mixed content or unclear content is treated as marketing. | same page | Verified |
| (b) Re-categorisation | A template submitted as utility that Meta judges to be marketing is approved as marketing (since 2025-04-09). Utility templates later found to be marketing are changed with no notice for flagged businesses. | same page | Verified |
| (b) Our result as a utility template | A template such as "Your Agent Zero check {{reference}} is finished. Reply RESULT to read it." is specific to a user request and non-promotional, so it should qualify. It must not contain a verdict or any suggestion to try other products. Template body must not include the finding itself (policy risk and we cannot control sensitive content outside the window). | categorisation page | Inferred |
| (b) Pricing | Per delivered message since 2025-07-01. Service messages: first 1,000 per business phone number per month free, then billed. Utility templates are billed per delivered message. Per the pricing page, from 2026-10-01 utility templates sent inside an open window are billed too. Non-template AI-generated replies from a third-party model are "service" category. User-to-business messages are free. | https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing | Verified (rates per market are in Meta's CSV rate cards; not recorded here) |
| (b) Template errors | 132001 template missing or not approved in that language; 132015 template paused for low quality; 132016 permanently disabled; 132000 parameter count mismatch; 132012 parameter format. | https://developers.facebook.com/docs/whatsapp/cloud-api/support/error-codes | Verified |
| (c) Typing indicator + read receipt | One call: `POST /{phone_number_id}/messages` with `status: "read"`, `message_id` of the received message, and `typing_indicator: {type: "text"}`. The indicator disappears when we respond or after 25 seconds, whichever comes first. Meta advises showing it only if we will respond. | https://developers.facebook.com/docs/whatsapp/cloud-api/typing-indicators | Verified |
| (c) Typing between progress updates | The indicator is tied to an inbound `message_id`. Meta does not document a way to show typing with no received message to point to, and the 25-second cap means one call covers at most 25 seconds. A call after a long gap re-marks an old message as read (harmless) and re-shows typing. Whether Meta rejects a `message_id` older than some age is not documented. | typing page | Inferred. We therefore re-send typing only before an update that is due within 25 seconds, with the last inbound message id, and ignore failures. |
| (d) Reactions | `type: "reaction"` with `reaction.message_id` and `reaction.emoji`. Triggers only a `sent` status (no delivered or read). Fails with 131009 if the target is over 30 days old, deleted, absent from the thread, or itself a reaction. Works with `recipient` for BSUIDs. | https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/reaction-messages | Verified |
| (d) Reaction appropriateness | Supported and cheap, but the product copy rule is "no emojis". A reaction is an emoji by definition. Shipped as a helper behind `WHATSAPP_ACK_REACTION` (default off); owner decides. | product rule | Inferred |
| (e) Reply buttons | Up to 3 buttons; body max 1024 chars; button id max 256; button title max 20 and unique; footer max 60. | https://developers.facebook.com/docs/whatsapp/cloud-api/messages/interactive-reply-buttons-messages | Verified (matches `send_reply_buttons` checks) |
| (e) Lists | One list button (max 20 chars); body max 4096; optional text header max 60; footer max 60; up to 10 sections and 10 rows; section title and row title max 24; row description max 72; row id max 200. | https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/interactive-list-messages | Verified (the "10 rows" wording is ambiguous on the page; treat as 10 rows total) |
| (f) Automation and AI | "You may use automation when responding during the 24-hour window, but must also have available prompt, clear, and direct escalation paths" (in-chat human transfer, phone, email, web support, store visit, or support form). Businesses must keep a profile with support contact details, and must honour opt-out and block requests. | https://whatsappbusiness.com/policy/ sections 1 and 2 | Verified |
| (f) AI-specific rules | The policy page we could fetch has no AI-provider clause. Meta's pricing page distinguishes third-party AI (billed as service) from Meta Business Agent. Whether Meta's Business Solution Terms restrict general-purpose AI assistants was not found in the pages read. | pricing page; policy page | Not verified. Open owner question. |
| (f) Why the gate exists | The existing `WHATSAPP_SUPPORT_URL` gate is the escalation path the policy asks for. The policy requires escalation to be "available"; it does not say each automated message must carry it. | policy + `tasks.py` history | Inferred |
| (g) Webhook retry | If our endpoint returns anything other than 200 or the webhook cannot be delivered, Meta retries with decreasing frequency for up to 7 days. Retries can produce duplicates. | https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/overview | Verified |
| (g) Webhook timeout | Not stated on the pages read. We return 200 before any model work, so we do not depend on it. | same page | Not documented |
| (g) Consequence for us | We acknowledge with 200 then process in a background task. A restart in between loses the message and Meta has no reason to retry, because we already said 200. This is why inbound events must be stored before the 200. | our code `channels/whatsapp.py` | Inferred (design review P0) |
| (g) Ordering | Webhooks can be late or out of order. Keep the furthest status: sent, delivered, read (played for voice). `failed` must not be overwritten by a late `sent`. `timestamp` has 1 second resolution. Payload up to 3 MB. | webhooks overview | Verified |
| (g) Status payload | `statuses[]`: `id` (wamid), `status` in sent/delivered/read/failed/played, `recipient_id` or `recipient_user_id`, `errors[]` with `code`, `title`, `message`, `error_data.details`, only on failure. `pricing` and `conversation` only on sent/delivered/read. | https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/status | Verified |
| (g) Error 131047 | "More than 24 hours have passed since the recipient last replied to the sender number." Send a template instead. | error codes page | Verified. Not retryable as free-form. |
| (g) Error 131026 | Message undeliverable: recipient not on WhatsApp, has not accepted new terms, or runs an old client. | error codes page | Verified. Not retryable. |
| (g) Other non-retryable | 130403 business has blocked the user (do not retry); 131050 user stopped marketing messages; 131009 invalid parameter. | error codes page | Verified |
| (g) Retryable | 130429 throughput; 131056 too many messages to same recipient (wait); 131000, 131016, 133004, 1, 2 (temporary); 80007 account rate limit. | error codes page | Verified (our retry policy is inferred) |
| (g) Policy blocks | 131048 spam restrictions on the number; 131064 messaging limit due to template classification violations. Both stop all sending. | error codes page | Verified |

### Findings that change the plan

1. Meta does retry when we do not return 200, for up to 7 days, but we always return 200 early, so
   a lost background task is never retried by Meta. Durable storage before the 200 is required.
2. The 24-hour window is the only free-form route. After it, only a template, and only a template
   that Meta accepts as utility (user-requested, non-promotional).
3. Automation is allowed in the window if an escalation path is available. That is a channel-level
   requirement; the current per-message gate is stricter than Meta's wording. The owner decides
   whether a profile-level support contact satisfies it (open question).
4. Typing is capped at 25 seconds per call and needs an inbound message id. Progress messages
   themselves, not the indicator, carry the "alive" feeling across a 60 to 300 second case.

## 2. Design

All new behaviour lives behind settings read through `app.modules.channels.whatsapp.delivery_setting`
(uses the Settings attribute when `config.py` has it, otherwise the environment variable). Safe
defaults mean a deployment that sets nothing behaves as before, except that durable inbound
storage is on (it only adds a row before the 200).

### 2.1 Settings

| Setting (env) | Default | Meaning |
|---|---|---|
| `WHATSAPP_AUTO_RESULT` | `false` | Single switch for automatic result push. When false, the notification record is marked `SKIPPED: auto_result_disabled` and people use `RESULT`. When true the result is pushed to the sender inside the window. `WHATSAPP_SUPPORT_URL`, if set, is added as a help line; it no longer gates the push. |
| `WHATSAPP_RESULT_TEMPLATE` | unset | Name of an approved utility template used when the window is closed. Body takes the case reference as `{{1}}`. Unset means: do not send, record `service_window_closed`. |
| `WHATSAPP_RESULT_TEMPLATE_LANGUAGE` | `en` | Template language code. |
| `WHATSAPP_PROGRESS_ENABLED` | `false` | Started, progress and still-working messages. |
| `WHATSAPP_PROGRESS_MIN_GAP_SECONDS` | `20` | Minimum spacing between any two progress messages. |
| `WHATSAPP_PROGRESS_STILL_WORKING_SECONDS` | `75` | Elapsed time after which a "still working" message is due. |
| `WHATSAPP_PROGRESS_TICK_SECONDS` | `10` | Beat interval of the progress task. |
| `WHATSAPP_ACK_REACTION` | `` (off) | Emoji to react with on the message that started a check. Empty disables. |
| `WHATSAPP_INBOUND_SWEEP_SECONDS` | `60` | Beat interval of the inbound sweeper. |
| `WHATSAPP_INBOUND_STALE_SECONDS` | `90` | An event received but not completed after this long is re-driven. |
| `WHATSAPP_INBOUND_MAX_ATTEMPTS` | `3` | After this many attempts the person gets a plain failure reply. |

### 2.2 Automatic result delivery (`tasks.send_whatsapp_result_notification`)

Order of decisions, first match wins, recorded in the outbox payload (`delivery_state`,
`delivery_reason`):

1. Already `SENT` or in a terminal state: return (idempotent). The outbox id is derived from the job
   id, so there is one record per run; a second task delivery finds a non-PENDING state.
2. Not a WhatsApp case, or superseded by a newer job: `SKIPPED`.
3. `WHATSAPP_AUTO_RESULT` off: `SKIPPED auto_result_disabled`.
4. Sender has `notifications_disabled` (STOP / ALERTS OFF): `SKIPPED notifications_disabled`.
5. No conversation, no encrypted route, or route cannot be decrypted (account deleted, route
   cleared): `SKIPPED recipient_route_unavailable`.
6. Window open (`last_inbound_at` within 24 hours): free-form result using
   `case_replies._result_message` and `_result_buttons`, unchanged.
7. Window closed: if `WHATSAPP_RESULT_TEMPLATE` is set, send the utility template with the case
   reference; else `SKIPPED service_window_closed`. Free-form is never sent outside the window.

A crash between "SENDING" and the final state leaves the record in SENDING. It is not re-sent
automatically, because a possible duplicate result is worse than a missing push; `RESULT` still
works and the person can see the failure in the delivery record. A stale-SENDING reaper is listed
under follow-ups.

Before the push, a read receipt plus typing indicator is sent when the last inbound message id is
known (stored on the conversation's `processed_events`) and the window is open.

### 2.3 Progress (`conversations/progress.py`, `tasks.send_whatsapp_progress`)

`progress.py` is pure: no database, no sending, no clock. `decide(...)` takes the investigation
stage, elapsed seconds, counts, what was already sent and the time of the last message, and
returns what to send now (kind, text) or nothing. Kinds: `started`, `stage` (at most two),
`still_working`. Text exists in English and Kiswahili; no emojis; stage names come from
`InvestigationStatus` values and counts from the database (claims, sources found, sources read).

Rules:
- `started` once, when the case is first seen running.
- At most two `stage` updates, each tied to a real stage change that has a real count to report,
  at least 20 seconds after the previous progress message.
- `still_working` once if elapsed is over 75 seconds and nothing was sent in the last 20 seconds.
- Nothing after the case is finished; the result push replaces it.
- No stage update when its count is zero; honest silence beats an invented figure.

State per case is one `outbox_events` row of type `WHATSAPP_PROGRESS` (created already dispatched,
so `dispatch_outbox` ignores it). The Celery beat task registers itself from `tasks.py` and cannot
slow the investigation: it only reads the database and sends, and every failure is caught.

### 2.4 Durable inbound (`channels/whatsapp.py`, `tasks.sweep_whatsapp_inbound`)

The `whatsapp_inbound_events` table has no payload column and requires a conversation, which is
only known after identity resolution. Without editing models or migrations, the raw event is
stored in an `outbox_events` row (`WHATSAPP_INBOUND`, created dispatched) before the 200 is
returned. The row id is `uuid5(provider, sender, message_id)`, so the same wamid from two
different senders produces two rows and they never see each other's content.

Flow:
1. Webhook: verify signature, parse, store one row per message, return 200 (fast path; same
   background task as today).
2. Background task: process as today; on completion (reply sent or event safely handled) mark the
   row `DONE` and remove the message text from the payload.
3. Sweeper (beat, 60 s): rows `RECEIVED` older than 90 seconds are re-driven through the same
   handler. The handler's existing receipt (`COMPLETED`, `DELIVERED`, `IGNORED`, lease) decides
   whether to answer again, so a re-drive of an answered message sends nothing. Attempts are
   counted on the row; after 3 the person gets one plain failure reply and the row is `FAILED`.
4. The existing unique key `(provider, message_id)` is unchanged.

Same message id from two senders (red-team scenario `rp-same-id-two-senders`): the handler raises
`ValueError("WhatsApp provider event identity collision")` for the second sender. The background
wrapper now catches it, logs `sender_ref` only, replies with nothing, and marks the second row
`REJECTED`. The first sender's saved reply is never read for the second.

### 2.5 Delivery status (`channels/whatsapp.py`)

`parse_status_events` returns `{wamid, status, recipient, timestamp, error_codes}` from the
payload. `record_status_events` matches the wamid against the sent result notification
(`outbox_events.payload.wamid`), applies the status progression (never move backward, `failed` is
sticky against a late `sent`), stores the error code, and marks `delivery_retryable=false` for the
known window-closed and permanent errors (131047, 131026, 130403, 131050, 131051, 132001, 132015,
132016). Nothing in the repo retries a failed push automatically; the flag is what a future
retry job must read.

### 2.6 Typing and read feedback

`_process_events_in_background` already sends read plus typing first. It now does so for every
accepted message type that we will answer, before any model call, and the progress task re-sends
typing before an update that falls within 25 seconds of the last inbound message.

### 2.7 Route retention for the template path

`expire_whatsapp_conversations` deletes a conversation when its 24 hours end, which is also when
the free-form window closes. A template push needs the encrypted reply route, so with
`WHATSAPP_RESULT_TEMPLATE` and `WHATSAPP_AUTO_RESULT` both set, an expired conversation whose owner
has a running case (or one updated in the last 30 minutes) keeps only its route; context, draft and
model usage are cleared. It is deleted on a later sweep. Without both settings nothing changes.
This keeps a phone-number cipher for a few extra minutes to hours; the owner should confirm this
against the privacy notice.

### 2.8 Beat schedule

`tasks.py` adds `send-whatsapp-progress` (10 s) and `sweep-whatsapp-inbound` (60 s) to
`celery_app.conf.beat_schedule` when it is imported, so `worker.py` and `render.yaml` need no change.
The progress task does nothing unless `WHATSAPP_PROGRESS_ENABLED` is true. Beat intervals are read at
import time from the settings above.

## 3. Known gaps

* A result record left in `SENDING` by a crash is not re-sent (a duplicate is judged worse than a
  missing push). `RESULT` still works. A reaper that marks stale `SENDING` rows `FAILED` is not built.
* Nothing retries a failed push yet. `delivery_retryable` is recorded so a later retry job can
  skip window-closed and permanent errors.
* The handler's own "registered" reply (`drafts.py`) and the new `started` message overlap in
  meaning. When `WHATSAPP_PROGRESS_ENABLED` is on, the registered reply should be shortened by its
  owner, or `started` dropped.
* The typing indicator needs an inbound message id; the id used is the most recent stored inbound
  event for the conversation. Meta does not document an age limit for it.
* Existing tests that encode the old gate (`test_whatsapp_notifications.py`, one webhook test in
  `test_whatsapp_cloud_api.py`) need the one-line updates listed in the work-item report.

## 4. Open policy questions for the owner

1. Is a profile-level support contact sufficient as the "prompt, clear, and direct escalation
   path" Meta requires, so `WHATSAPP_SUPPORT_URL` need not gate each push?
2. Does Meta's Business Solution Terms restrict an AI assistant that checks claims for the public?
   Not found on the pages read; check the current terms in the Business Manager.
3. Will you submit a utility template (name, body: reference only) so late results can be pushed?
4. Is a checkmark reaction acceptable given the "no emojis" copy rule?
5. Utility templates are billed per delivered message, and service messages beyond the first
   1,000 per month per number are billed. Confirm the budget for auto-pushes.
