# Account-owned cases: every case belongs to its sender's account

Reviewed: uncommitted working tree on top of `85139f7`, including the untracked migration `0026`, `app/db/backfill_account_owners.py`, `tests/conftest.py` and the two new test files. Prior design read: `docs/architecture/identity-and-services.md`. The full backend suite was run: 561 passed, 4 skipped. Nothing was run on PostgreSQL, so the findings below that depend on concurrency or on 0026 against PostgreSQL come from reading the code.

Every WhatsApp sender now gets an account on their first message (`resolve_chat_account`). `investigations.owner_id`, `whatsapp_conversations.owner_id` and `whatsapp_notification_preferences.owner_id` point at that account's `users` row. The same person seen under two identifiers (BSUID and phone) is merged into the older account. The case graph no longer has the shared-owner exception. Migration 0026 moves existing rows.

I found no path where one person can read, retry, export or be notified about another person's case, and no way to trigger a merge from attacker-controlled input. The reasons are in the sections below. The real risks are in rollout (rows written between migration and cutover, ClickCast cases moved away from their integration), in merge concurrency, and in a test fixture that makes the owner-isolation unit tests vacuous.

Watch for:
- Migration 0026 moves ClickCast cases away from `CLICKCAST_OWNER_ID`, so `/clickcast/result` and its in-progress dedupe stop finding them (confirmed).
- `preDeployCommand: alembic upgrade head` runs the migration while the old API still serves traffic. Rows the old code writes in that window are orphaned, and nothing runs the backfill script automatically (confirmed).
- `merge_accounts` is only serialized on the refs in the current message, and web sign-in uses a different lock name, so concurrent merges and web writes can leave rows under the dropped owner (likely).
- `tests/conftest.py` makes `owner_for` return one constant owner for every sender on mock sessions. Any test that uses a mock session cannot fail on an owner mix-up (confirmed).

**Verdict**: NEEDS_CHANGES

## High-level view

Ownership is now one rule everywhere, and every WhatsApp case query still filters on both owner and `sender_ref`. A wrong owner in one place returns nothing; it does not expose another person's cases. This is the main reason I found no cross-person read.

Merges run only inside `_handle_turn`, from identifiers taken out of Meta's signed webhook. Typed phone numbers and `LOGIN` codes never call `merge_accounts`; the web sign-in path only calls `get_or_create_account`, which needs the WhatsApp-delivered code.

The migration is a Python-side data backfill with no schema change and no downgrade. It is idempotent, but it treats every `channel = WHATSAPP` investigation as belonging to an ordinary WhatsApp sender, which is wrong for ClickCast. The deploy plan has a window where old code writes under the old owner, and the repair step is manual.

The merge itself is correct for the single-threaded case, including sessions, login codes and edges, and it has no reachable unique violation. Concurrency control is narrower than the set of rows it moves.

<details>
<summary>Issues (14)</summary>

1. **ClickCast cases moved by 0026** — restrict the migration's investigation move to rows whose owner is the old `WHATSAPP_OWNER_ID` (or skip submissions with `source_metadata.platform == "clickcast"`). Confirmed.
2. **Cutover window leaves orphan rows** — deploy code that tolerates both owners first, or run `backfill_account_owners` as a required post-deploy step in `render.yaml` and the runbook. Confirmed.
3. **Backfill skips and logs conversation rows created by old code** — the account's conversation keeps a stale `last_inbound_at`, so result notifications for cases from the window are dropped as `service_window_closed`. Merge or newest-wins the two rows. Confirmed.
4. **No rollback path** — downgrade is a no-op and the old owner is not recorded. Add a mapping table (`row id, old owner`) in the migration, or require a verified backup before deploy. Confirmed.
5. **0026 untested on PostgreSQL** — run `alembic upgrade head` on a throwaway PG16 with seeded data. Confirmed (tests use SQLite only).
6. **Merge lock scope** — lock every account involved (sorted `account:{id}` advisory locks, or `SELECT ... FOR UPDATE` on the accounts) after discovery and re-read, not only `chat:{ref}` of the current message. Likely.
7. **Web sign-in uses a different lock namespace** — `redeem_code` locks `ref:{ref}`, chat locks `chat:{ref}`. Use one namespace in both. Likely.
8. **Stale owner on in-flight turns** — `drafts.py:141` creates the case with `conversation.owner_id` read earlier. A merge in another transaction can leave the case under the dropped owner. Re-resolve the owner at write time. Possible.
9. **`owner_for` writes on read** — it can INSERT users/accounts/identities from inside a `SELECT` builder, in the worker too. Pass the owner explicitly from the resolved turn and use a lookup-only variant that does not create. Confirmed.
10. **Preference merge can lose an opt-out** — a legacy `notifications_disabled` row is left behind when the target already has a preference row, and `tasks.py` reads only the target's. Merge the preference rows with "disabled wins". Confirmed.
11. **`delete_account` leaves the WhatsApp side live** — the encrypted recipient, conversation and in-flight notifications continue and the cases stay unreachable. Purge or disable them in `delete_account`. Confirmed.
12. **`conftest.py` hides owner mix-ups** — scope the patch to tests that need it, make `owner_for` return a per-`sender_ref` owner, and add a real-session test through `_handle_turn`. Confirmed.
13. **`readable_by_web_user` is not dead** — it still matches shared-owner rows (ClickCast, orphans, rows written in the window). The design doc says it matches nothing. Either correct the doc or delete the bridge after the backfill is verified. Confirmed.
14. **Smaller gaps** — see "Lower-severity items" below (daily limit double counting, stale graph edges after merge, P-keyed cases hidden after a merge when the phone is absent). Confirmed/likely.

</details>

<details>
<summary>Details</summary>

## Rollout: what happens to data between migration and code switch-over

`render.yaml:39` runs `alembic upgrade head` as `preDeployCommand`, so the migration commits while the old API container still serves requests. Old code computes `_owner_id(settings)` = shared owner. After 0026, the old code therefore sees no cases and no conversation for any migrated sender. For every message in that window it creates a fresh `whatsapp_conversations` row under the shared owner and creates new cases under the shared owner.

After the new code is live, `owner_for(sender_ref)` returns the account's user, so those cases are invisible on WhatsApp (status, list, retry, results). The worker still notifies for them because `tasks.py:127-141` looks up the conversation by `investigation.owner_id`, which is the shared owner, so delivery works but replies to the buttons in the notification do not find the case. The recovery is `app/db/backfill_account_owners.py`, which exists but is documented only as a manual step in `docs/architecture/identity-and-services.md`; nothing in `render.yaml` runs it. When it is run, `_move_keyed_rows` (`0026:140-165`) finds the account's conversation already present and skips the window-created row ("taken"). The cases move, but the account's conversation keeps the pre-migration `last_inbound_at` and `recipient_encrypted`. `tasks.py` then sees a closed 24-hour window and skips the notification for any case started in the window after that.

Fix: ship a release that dual-reads (owner in `{account user, shared owner}` for sender-filtered queries) before running 0026, or run migration plus backfill with the API drained. Add a post-deploy step for the backfill either way, and when two conversation rows exist, keep the one with the later `last_inbound_at` instead of skipping.

The migration has no downgrade and does not record old owners. Restoring means restoring a database backup, which also discards every real write after the deploy. A `(table, row_id, old_owner)` side table written by 0026 would make a scripted revert possible.

0026 was only tested on SQLite (`tests/test_migration_account_owned_whatsapp.py`). It inserts into `users` and `accounts` with a hand-written column list; the earlier migrations were verified on PG16 but this one was not. `sa.cast(channel, String) == "WHATSAPP"` assumes the enum label rather than the value. Run it on PG16 with seeded data before release.

## ClickCast cases are moved out from under their integration

`0026:_account_user_id` and the investigation loop at `0026:216-236` select every investigation with `channel = WHATSAPP`. ClickCast cases are created with `channel=Channel.WHATSAPP` and `source_metadata.sender_ref` (`clickcast.py:172-185`), so they are included. The loop moves them to a newly created account, whatever their owner is.

After that, `/clickcast/result` (`clickcast.py:205-211`) and the in-progress dedupe (`clickcast.py:158`) filter on `owner_id == _workspace_owner(settings)` and find nothing for historical cases (404 "Investigation not found"). New ClickCast cases keep being created under the workspace owner, so ClickCast and WhatsApp cases for the same person now sit under different owners with no link between them.

If `CLICKCAST_IDENTITY_KEY` differs from `WHATSAPP_IDENTITY_KEY`, the backfill also creates a separate account per ClickCast sender, one extra account per person that will never merge. The design doc says ClickCast "is not changed"; the migration changes its data.

Fix: in 0026, move only investigations whose current owner is the old shared owner (read `WHATSAPP_OWNER_ID` from the environment, with the `DEV_USER_ID` default the old code used), and skip submissions whose `source_metadata.platform` is `clickcast`. Add a test with a ClickCast-owned case.

## Merge: what is correct and what can break

`merge_accounts` moves investigations, conversations, preferences and edges by owner, and identities, web sessions and login codes by account. I looked for a unique violation and found none that is reachable. `(owner_id, sender_ref)` on conversations and preferences cannot collide because a `sender_ref` belongs to one account, and `case_edges (owner, a, b)` cannot collide because the two accounts own disjoint cases. The older account is kept, which is also the one more likely to hold web sessions and sign-in history.

The first problem is lock scope. `resolve_chat_account` takes `chat:{ref}` locks only for the refs in the current message (`service.py:301`). A merge rewrites every row owned by the dropped account, but the dropped account may hold other refs that another transaction is using. That other transaction is not blocked and can insert a conversation, a case or a web session under the old owner after the `UPDATE`s ran. Those rows stay under a disabled account: `resolve_session` returns nothing for it, so a web session created that way logs the person out, and a case created that way is not reachable from either channel. Fix: after discovery, lock all involved accounts in sorted order (`pg_advisory_xact_lock` on `account:{id}`, or `SELECT ... FOR UPDATE`), then re-read `found`.

Two concurrent merges can also disagree on the winner. Message X carries (b1, P) where b1 belongs to A and P to W, and message Y carries (b3, P2) where b3 also belongs to A and P2 to W2. If W is older than A and A is older than W2, X merges A into W and Y merges A into W2. Whichever commits second moves nothing (the rows are gone), but it still returns `keep` = W2 for its turn and creates a conversation `(W2.user, b3)` while b3 now belongs to W. The two conversations for b3 then diverge until the next message heals them. This is rare and self-healing, but the lock fix above removes it.

The second problem is the lock namespace. `redeem_code` serializes on `ref:{ref}` (`service.py:464`), the chat path on `chat:{ref}`. A web sign-in creating account W for phone ref P in the same instant as a first chat turn with refs (b, P) can end with account A holding b and W holding P. The chat path swallows the `IntegrityError` in `_attach` and returns A. The person is signed in on the web as W and sees none of their chat cases until the next chat turn merges the two. Use the same lock name in both functions.

The third problem is a stale owner inside a long turn. `_confirm_conversation_draft` creates the case with `conversation.owner_id` (`drafts.py:141`), read at the start of the turn. The handler holds a `FOR UPDATE` on the conversation row only until its first commit. A merge from a concurrent turn of the same person (different identifier set) that lands in between leaves the new case under the dropped owner. Resolve the owner again at the write.

The merge does not rebuild graph edges between the two sets of cases, so cross-account edges are missing until the next rebuild. That is a quality gap, not a safety one.

Preferences: when both the legacy-ref and the BSUID-ref preference rows exist, `_adopt_legacy_identity` leaves the legacy one in place (`identity.py:64-72`). If the legacy row was the opt-out, `tasks.py` reads only the target's and sends a notification to a person who opted out. Merge the rows, with "disabled" winning.

## Who can trigger a merge

Merges run only in `_handle_turn` (`handler.py:36-39`). The identifiers come from `ConversationTurn`, built from the Meta webhook (`channels/whatsapp.py:707`) after `verify_webhook_signature`. A web visitor cannot supply either identifier.

Typed phone numbers: `request_phone_code` sends the code to the typed number and `redeem_code` only calls `get_or_create_account` with the code-proven ref; it never merges and never moves cases. An attacker who types a victim's number cannot pass the code check. `LOGIN` chat codes are bound to `record.account_id`, the account of the chat that requested them.

One property to keep in mind: `legacy_ref` is `event.sender` whenever it differs from `event.user_id` (`identity.py:36-42`). For parent-BSUID senders that makes the legacy ref another BSUID labelled `"phone"`. That is harmless for merge correctness, but it means the merge trusts the signed webhook for both identifiers, and the whole guarantee rests on the signature check and the app secret. Nothing in this diff weakens that.

## Cross-person reads, retries, exports and notifications

Every WhatsApp query in `case_replies.py` that now calls `owner_for` also keeps `Submission.source_metadata['sender_ref'] == sender_ref`. Both conditions must match, so a wrong owner returns nothing. Web routes use `current_owner_id()` as before. `case_graph.case_scope` is plain owner scope. The graph `related` port is owner-scoped. I did not find a route where the new owner could include another person's rows.

Notifications: `tasks.py:127-141` match the conversation and preference by `(investigation.owner_id, sender_ref)` from the case's first submission, so a case can only notify the conversation of its own owner. After a merge the case and the conversation move together.

The one case that now behaves differently is ClickCast (see above): its cases no longer match any conversation, so `tasks.py` skips them as `service_window_closed`. That is a regression for any deployment where `CLICKCAST_OWNER_ID` equalled `WHATSAPP_OWNER_ID` and the keys were shared, but it fails closed.

`readable_by_web_user` (`investigations/routes.py:190`) is not redundant, contrary to the design doc. It matches `owner_id == WHATSAPP_OWNER_ID or DEV_USER_ID`, channel WhatsApp and the caller's own refs. That still returns shared-owner rows: ClickCast cases, 0026 orphans and rows written in the cutover window. Read, retry and export routes use it as `also_visible` (`routes.py:424,434,504,714,755,1066`). The refs it filters on belong to the signed-in account, so it cannot expose another person, but the claim that it "matches nothing" is false and should be fixed or the bridge removed after the backfill is verified.

## `owner_for` and the two sources of truth

`owner_for` (`common.py:78-86`) calls `get_or_create_account` for the BSUID-kind ref inside the argument of a `where(...)`. It runs two or three extra queries per call, and an INSERT of a user, an account and an identity if the ref is unknown. It is called from the worker (`tasks.py` → `_result_message` → `_find_case`), so a read-only result lookup can write rows in the worker session, and any ref string produces an account.

The handler resolves the owner from both refs (`resolve_chat_account`), the query helpers resolve it again from one ref. They agree unless a merge or race interleaves, and they are exactly the pair a fixture that returns one constant cannot check. Pass `owner_id` down from the resolved turn (or `conversation.owner_id`) and keep a lookup-only helper for the worker.

## Account deletion no longer matches the data

`delete_account` (`service.py:632`) revokes sessions and removes identities but leaves the account's user row, its cases, its conversation (with `recipient_encrypted`) and its preference rows. Because WhatsApp data is now owned by that user, deleting the account leaves a live notification route and unreachable cases. In-flight cases still notify the number, since `tasks.py` does not check the account state. The same person messaging again gets a new account and a new owner, and cannot see the old cases. The retention decision is open in the docstring, but the recipient route and in-flight notifications should be stopped on delete.

## Test fixture hides failures

`tests/conftest.py` is autouse. For any `Mock` or `MagicMock` session it replaces `accounts.resolve_chat_account` and `common.owner_for` with a function that returns one fixed owner for every sender. Consequences:

- Tests that drive `_handle_turn` with a mock session cannot detect a mix-up between two senders' owners, a missing `owner_id` argument, or a handler that resolves the wrong account.
- The ordering of `resolve_chat_account` relative to `_adopt_legacy_identity` and `_conversation_for_sender` is never exercised with real data.
- The patch is applied to the module attributes. `conversations/service/__init__.py` re-exports the original `owner_for`, so a test calling `service.owner_for` bypasses the patch and gets the real function on a mock session.
- The suite is green (561 passed) partly because of this.

Not tested: the handler through a real session end to end (new sender, legacy-ref merge, second sender isolation), `merge_accounts` with sessions, login codes, preferences and edges, concurrent merges and first messages on PostgreSQL, ClickCast after 0026, the worker notification path after a merge, `delete_account` with WhatsApp data, and 0026 on PostgreSQL. `test_account_owned_cases.py` and the migration tests cover the single-threaded merge, stability, isolation of a third owner, idempotency and orphans, and they do that well.

Fix: remove the autouse patch; give the few tests that need a mock session an explicit fixture. Make the replacement return a per-`sender_ref` owner so isolation assertions can fail.

## Lower-severity items

- `enforce_daily_case_limit` counts by `owner_id`, so an account's WhatsApp cases now consume its web daily allowance (30), while web cases do not limit WhatsApp. The WhatsApp path has no daily limit. Decide whether that is intended (`routes.py:170`).
- `_adopt_legacy_identity` runs only when the turn carries a legacy ref. After a merge, an account's cases that carry the phone-keyed `sender_ref` stay invisible to WhatsApp commands (they filter on the BSUID ref) for people whose phone Meta no longer sends. They remain visible on the web.
- Accounts made from refs without a BSUID are attached with kind `"bsuid"` (`common.py:86`, `0026:132`) while `commands.py:54` uses `"phone"` for the same kind of ref. The kind is not used for decisions today, but it will mislead anyone who filters on it.
- Pre-existing and unchanged: the 8-character `LOGIN` code (about 40 bits) is guarded only by per-address and per-browser attempt limits. The account behind a code now carries both channels, so the cost of a guess is higher than before.

</details>

<details>
<summary>File map</summary>

- `backend/app/modules/accounts/service.py` — new `merge_accounts` (251-288) and `resolve_chat_account` (291-315).
- `backend/app/modules/conversations/service/handler.py` — resolve the account at the start of every turn (33-45); linking block removed.
- `backend/app/modules/conversations/service/common.py` — `owner_for` replaces `_owner_id` (78-86).
- `backend/app/modules/conversations/service/case_replies.py`, `commands.py`, `identity.py`, `drafts.py`, `__init__.py` — call sites switched to `owner_for` / `conversation.owner_id`.
- `backend/app/modules/case_graph/service.py` — scope is plain owner; WhatsApp cases refresh edges.
- `backend/migrations/versions/0026_account_owned_whatsapp_cases.py` — data backfill, no downgrade.
- `backend/app/db/backfill_account_owners.py` — repeatable runner for the backfill.
- `backend/tests/conftest.py` — autouse owner patch for mock sessions.
- `backend/tests/test_account_owned_cases.py`, `test_migration_account_owned_whatsapp.py` — new coverage; `test_case_graph_api.py`, `test_whatsapp_results.py` — adapted.
- `docs/architecture/identity-and-services.md`, `docs/decisions/ADR-010-account-identity.md` — design text.
- Not changed but affected: `app/tasks.py:111-205`, `app/modules/channels/clickcast.py:116-211`, `app/modules/investigations/routes.py:190-205`, `render.yaml:39`.

</details>
