# Runbook: turning on automatic results and progress updates

Applies to: `WHATSAPP_AUTO_RESULT`, `WHATSAPP_PROGRESS_ENABLED`, the result templates. Everything defaults to off. Turn it on in stages, so a mistake reaches you and not the public.

## Before you start

| Check | How | Status |
|---|---|---|
| Both templates approved | `cd backend && PYTHONPATH=. .venv/bin/python ../scripts/check_whatsapp_templates.py` (needs `WHATSAPP_ACCESS_TOKEN` and `WHATSAPP_BUSINESS_ACCOUNT_ID`) | Active (quality pending) in WhatsApp Manager, confirmed by owner 2026-12-09 |
| Kiswahili text read by a native speaker | A person | Open |
| A way to reach a human | `WHATSAPP_SUPPORT_URL` set, and the business profile shows a support contact. Meta expects "a prompt, clear, and direct escalation path" | Open |
| Meta Business Solution Terms read for any AI-assistant clause | A person | Open |
| Privacy notice mentions that the encrypted reply route is kept a little longer for a running case | A person | Open |
| Billing understood | Utility templates are billed per delivered message; from 2026-10-01 also inside an open window | Open |
| Database backup and migrations 0023 to 0027 applied | `docs/architecture/identity-and-services.md` runbook | Open |

## Shared account warning

The templates in your account include other products (Vyroo tickets, Sinaps meetings) and two Marketing templates. Quality is judged per template, but how often people block or report the number affects the whole number's rating and sending limits. If Agent Zero results are unwelcome to some recipients, that can limit the other products. If the volume grows, give Agent Zero its own number or account.

## Stage 1: configuration, nothing sent

Set on the API and the worker:

```
WHATSAPP_RESULT_TEMPLATES=en:case_result_ready,sw:case_result_ready_swahili
WHATSAPP_RESULT_TEMPLATE_LANGUAGE=en
WHATSAPP_SUPPORT_URL=<your support link>
WHATSAPP_AUTO_RESULT=false
WHATSAPP_PROGRESS_ENABLED=false
```

## Stage 2: canary, only your numbers

```
WHATSAPP_AUTO_DELIVERY_ONLY=2547XXXXXXXX,2547YYYYYYYY
WHATSAPP_AUTO_RESULT=true
WHATSAPP_PROGRESS_ENABLED=true
```

Numbers are compared as keyed hashes, and a plus sign is ignored. A person who writes from a username (no phone number) is matched by their business-scoped id instead. Everyone not listed behaves as before: they ask for `RESULT`.

Test from a listed number:
1. Send a claim and confirm. Expect: a "started" message, at most two progress messages, then the result without asking. Typing and read indicators appear while it works.
2. Send `STOP`, then confirm another claim. Expect: no automatic messages. Send `ALERTS ON` and check they return.
3. Send in Kiswahili. Expect Kiswahili progress and result.
4. Send a self-harm style message from a test number. Expect the care reply and no case.
5. Kill the API process while a message is being handled (staging only). Expect the message to be answered after the sweeper runs (within about 2 minutes).

The template path only matters when a case finishes after the 24-hour window closed (long jobs, or a retry the next day). To test it, send a template directly with the command in `docs/engineering/whatsapp-templates.md`.

## Stage 3: watch

For a few days check:
- Delivery failures by code: `131047` window closed (expected for template-only cases), `131026` undeliverable, `130429` rate limit, `132001` template not approved in that language, `131048` or `131064` number restricted (stop and investigate).
- WhatsApp Manager, template quality for both templates, and the number's quality rating.
- Replies saying STOP after an automatic message. A spike means the wording or timing is unwelcome.

## Stage 4: open to everyone

Clear `WHATSAPP_AUTO_DELIVERY_ONLY`. Keep watching for a week.

## Roll back

Set `WHATSAPP_AUTO_RESULT=false` and `WHATSAPP_PROGRESS_ENABLED=false`. Nothing else needs to change. People can still send `RESULT`.
