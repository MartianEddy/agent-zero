# ADR-010: Phone-keyed accounts with WhatsApp one-time-code web login

**Status:** Proposed. Web-first phone sign-in implemented behind `ACCOUNTS_ENABLED` (default off) on 2026-11-28; web cases follow the account and WhatsApp-made cases are readable on the web (2026-11-28); daily case limits added.
**Date:** 2026-11-26

## Context

Identity today is a single configured owner (`DEV_USER_ID`) plus an HMAC of the WhatsApp sender for conversation scoping. The web scopes cases per browser (commit e6e25cf). Neither is tenant isolation. Paid credits, per-account cost caps and private case history all need a durable account that is the same across WhatsApp and web. The open question "Choose an authenticated multi-user identity model" blocks public traffic and cost control.

## Decision

- An **Account** is created on first verified contact. Its key is the same sender HMAC used by conversations (never the raw number). The encrypted recipient route stays in conversation rows as today.
- **WhatsApp** needs no extra login: a signed Meta webhook from a number proves control of that number.
- **Web login** is the primary path and works like any phone-number sign-in: a dedicated `/login` page, the person enters their WhatsApp number, receives a 6-digit code on WhatsApp, and enters it with the same number. Codes expire in 5 minutes, are stored hashed, single use, and die after 5 wrong tries.
- **Chat login** stays as the fallback: sending `LOGIN` in WhatsApp returns an 8-character code that is entered on its own. It is the only path for people whose number is hidden behind a WhatsApp username, and for anyone whose chat window is closed before the Meta template exists.
- Because a typed-in number lets the web trigger a business-initiated WhatsApp message, sending is protected by Cloudflare Turnstile, per-number, per-browser and per-address limits, a global daily cap, and a response that never reveals whether a number has an account or can receive WhatsApp.
- Web sessions are server-side or signed, short-lived, HttpOnly, Secure, SameSite cookies. Investigations gain an `account_id`. All reads and writes are scoped to it. Existing browser-scoped web cases stay readable by that browser until the owner chooses to claim them (no automatic merge).
- Account lifecycle: deletion on request removes the account row, ledger-linked personal fields and conversation data, while retaining anonymised ledger totals needed for accounting. Exact retention periods are an open question (see OPEN-QUESTIONS).
- Email or Google login is deferred. It is added only if web-first users without WhatsApp appear.
- Newsroom seats and roles are deferred to ADR for the workspace phase. This ADR creates an `account` that can later belong to an `organization`.

## Consequences

- Closes the single-owner and shared-`DEV_USER_ID` identity question for the WhatsApp and web channels once implemented.
- A lost or recycled phone number can expose an account. Mitigation: `LOGIN` codes go only to the number on record, and balance-affecting actions are limited to the account holder. SIM-swap risk is accepted for the pilot and documented.
- Requires a data protection posture (Kenya Data Protection Act) before public launch: privacy notice, retention and deletion, ODPC registration decision.
- The login code message is a user-initiated reply inside the 24-hour window, so it needs no paid template.

## Rollback

Feature-flag account enforcement. With the flag off, the system behaves as today (single owner, browser-scoped web). Migrations add nullable `account_id` first, then enforce.

## Implementation notes (2026-11-28)

- Tables (migration `0022_accounts_and_login`): `accounts`, `account_identities`, `login_codes`, `web_sessions`, `login_attempts`. Each account owns a `users` row, so it can own investigations later without a new key.
- Identities: a person can have a phone reference (typed on the web) and a business-scoped WhatsApp reference (from chat). Both are keyed HMACs (same formula conversations use) linked to one account. On every chat turn, when accounts are on, a known phone reference pulls in the chat reference, so a web sign-up is recognised in WhatsApp. Raw numbers are never stored; the account keeps only the last 3 digits as a display hint.
- Accounts are created when a code is redeemed, not when one is requested, so request spam creates no accounts.
- Phone codes: 6 digits, stored as keyed hashes bound to the number, 5 wrong tries kill the code. Chat codes: 8 characters from a 31-character alphabet.
- Limits: 3 codes per number per 10 minutes, 5 code requests per browser and per address per 10 minutes, 10 wrong codes per number, browser and address per 10 minutes, and `LOGIN_OTP_DAILY_CAP` (300) requests per day. These count-then-write checks are serialised with PostgreSQL advisory locks; without the locks, 12 parallel requests got 9 codes instead of 3.
- Delivery: the approved Meta authentication template named by `WHATSAPP_LOGIN_TEMPLATE` when set, otherwise a plain message, which Meta only delivers inside the 24-hour window.
- Sessions: random 32-byte token stored hashed, 30 days, revocable, with device label and last-used time. Account management: list devices, sign out one or all other devices, sign out, delete account (sessions revoked, identities and codes removed, number can start fresh; past investigations are kept, retention is open).
- Web: `/login` (country selector, live number validation, Turnstile, auto-submit on 6 digits, resend countdown, chat-code fallback), `/account`, header link that appears only when the feature is on. The session token lives in an httpOnly cookie; page scripts never see it. `libphonenumber-js` (web) and `phonenumbers` (API) normalise numbers. No third-party auth framework: it would add a dependency without supporting WhatsApp codes, and the session model here is small and fully tested.
- Routes `/api/v1/auth/*` answer 404 unless `ACCOUNTS_ENABLED`, require the web proxy secret, and return 503 in production without Turnstile.
- Cases follow the account on the web: with a valid session the account's user owns new cases, so the same history shows on every signed-in device. On sign-in, cases the same browser made anonymously are moved onto the account (only that browser's, never another's). Sign out returns to an anonymous, empty browser history. The change is in `bind_web_client`; with `ACCOUNTS_ENABLED` off, sessions are ignored and nothing changes. Existing storage keys are stored per object, so moving ownership does not break media.
- WhatsApp cases on the web: a signed-in person can open, list, export and read results and media of cases made on WhatsApp, matched by the sender references linked to their account (`readable_by_web_user()`). It is read-only: retry and continue stay with the owner, so those cases still belong to the WhatsApp owner and the WhatsApp flow is unchanged. A reference is only matched if it is linked to that account; linking requires proving the number by code or messaging from it after sign-up.
- Daily case limits (soft, counted from case rows in the last 24 hours, `0` turns one off): `DAILY_CASE_LIMIT_ANONYMOUS` (10 per browser), `DAILY_CASE_LIMIT_ACCOUNT` (30 per signed-in person), `DAILY_CASE_LIMIT_GLOBAL` (500 for everyone). They apply to web case creation and claim review (checked before any model call), not to WhatsApp, which keeps its own 30-call rolling budget. Refusals are HTTP 429 with a plain message, the wait, and `Retry-After`; anonymous visitors are told signing in raises the limit when accounts are on. Cases adopted at sign-in count toward the account.
- Not done: credits, and WhatsApp-side per-account caps; purge of expired codes, sessions and attempts (add to the existing cleanup schedule); linking existing browser-scoped web cases; deleting a deleted account's past investigations.
- Template: the existing approved Authentication template `login_code` (English, body `*{{1}}* is your verification code. For your security, do not share this code.`) is used (`WHATSAPP_LOGIN_TEMPLATE=login_code`, language `en`, set in `render.yaml`). The Cloudflare Worker has nothing to do with templates; it only verifies and forwards webhooks. If Meta rejects the template, delivery falls back to a plain message.
- Turnstile: widget `Agent Zero sign-in` created in the Cloudflare account on 2026-11-28 (managed mode; domains `agent-zero-web.onrender.com` and `localhost`). The public site key is in `render.yaml`; the secret is not in the repository.
- Wording: sign-in copy says what happens (enter your WhatsApp number, receive a 6-digit code, an account is created the first time) and no longer says "one-time code" or "no password". WhatsApp message: `*{code}* is your Agent Zero login code.`
- Needs the owner before go-live: set `TURNSTILE_SECRET_KEY` on Render, confirm the template button, set `ACCOUNTS_ENABLED=true` with the full WhatsApp configuration, and resume the suspended API.


## Implementation note (2026-12-09): ownership is by account for every channel

Investigations did not gain an `account_id`. Instead `investigations.owner_id` is the account's own `users` row for web and WhatsApp alike. Every WhatsApp sender gets an account on their first message, accounts for the same person are merged, and migration 0026 moved existing WhatsApp cases to their senders' accounts (an earlier step the same day kept them under a shared owner behind a read-only bridge; that bridge is now redundant). Details, the merge rules and the remaining steps are in [identity-and-services.md](../architecture/identity-and-services.md).
