# WhatsApp message template to submit: "case result ready"

Purpose: let Agent Zero tell a person their check is finished **after** the 24-hour free-form window has closed. Free-form messages are only allowed inside the window, so a late result needs an approved template. Inside the window no template is used: the result is sent as normal text.

The template never contains the result. It tells the person a check is finished and how to read it. Reading it opens a new window, and the result is then sent as ordinary text.

## Submit this

| Field | Value |
|---|---|
| Name | `case_result_ready` |
| Category | **Utility** |
| Languages | English (`en`) and Swahili (`sw`). Either as two language versions of one name, or, as submitted on 2026-12-09, as two names: `case_result_ready` (English) and `case_result_ready_swahili` (Swahili). Both work, see the configuration below |
| Header | none |
| Buttons | none |
| Variables | one body variable, `{{1}}`, the case reference |

### English (`en`)

Body:

```
Your Agent Zero check {{1}} is finished. Reply RESULT to read it here. Reply STOP to stop these messages.
```

Footer (optional):

```
Agent Zero, Sinaps Technology
```

Sample for `{{1}}` (Meta requires one): `AZ-7KQ2F`

### Kiswahili (`sw`)

Body:

```
Ukaguzi wako wa Agent Zero {{1}} umekamilika. Jibu MATOKEO kuusoma hapa. Jibu SIMAMISHA kuacha ujumbe huu.
```

Footer (optional):

```
Agent Zero, Sinaps Technology
```

Sample for `{{1}}`: `AZ-7KQ2F`

The Kiswahili is a draft. A native speaker must read it before it is submitted, because a template can only be edited a limited number of times.

## Why it is written this way

| Choice | Reason |
|---|---|
| Utility, not Marketing | It reports on something the person asked for. Meta treats a message that is specific to a user's own request and not promotional as Utility. A template that reads like marketing is approved as Marketing, which costs more and is judged more strictly |
| No verdict, no claim text | A late message can arrive on a locked screen or a shared phone. The claim and its answer can be sensitive, so they appear only after the person replies. This also keeps the template clearly informational |
| One variable, not at the start or end of the body | Meta rejects bodies that start or end with a variable, and rejects many variables with little text around them |
| "Reply RESULT" and "Reply STOP" | Both words are understood by the agent now (`RESULT` or `MATOKEO` reads the result, `STOP` or `SIMAMISHA` opts out). No quick-reply buttons: a template button arrives as a different message type that the agent does not handle yet |
| No emoji, no links, no offers | Keeps it plainly transactional. Any "check out", "try", or discount wording invites re-categorisation as Marketing |
| Name in lowercase with underscores | The only characters Meta allows in a template name |

## Steps

1. WhatsApp Manager, Message templates, Create template.
2. Category Utility. Name `case_result_ready`. Add language English and paste the body, footer and sample. Submit.
3. Add the Swahili language version under the same name and submit it.
4. Wait for both to show Approved. Review is usually quick, and Meta may take longer for a new business.
5. Set on the worker (and API) service. For the two-name submission:

```
WHATSAPP_RESULT_TEMPLATES=en:case_result_ready,sw:case_result_ready_swahili
WHATSAPP_RESULT_TEMPLATE_LANGUAGE=en
```

If you instead submit Swahili as a second language of the same name, use:

```
WHATSAPP_RESULT_TEMPLATE=case_result_ready
WHATSAPP_RESULT_TEMPLATE_LANGUAGES=en,sw
```

A person gets the template in their own language when it is listed, and the default language otherwise. Listing a language Meta has not approved makes the send fail with error 132001. Do not turn on `WHATSAPP_AUTO_RESULT` until the staged rollout in `docs/operations/runbooks/whatsapp-auto-result-rollout.md`.

Check approval at any time with `scripts/check_whatsapp_templates.py`.

## Check it works (owner-run, uses one real message)

Use your own number, which has to have messaged the business at some point:

```
cd backend && PYTHONPATH=. .venv/bin/python - <<'PY'
from app.modules.channels.whatsapp import send_template_message
print(send_template_message("<your number with country code>", "case_result_ready",
                            language="en", body_parameters=["AZ-TEST1"]))
PY
```

You should receive the template. Reply `RESULT`: with no real case the agent answers that it found no check, which proves the reply path works. Repeat with `language="sw"` once the Swahili version is approved.

## What can go wrong

| Problem | Cause | What to do |
|---|---|---|
| Approved as Marketing | The text reads as promotional | Resubmit with plainer wording, or keep it and accept the Marketing price |
| Error 132001 on send | Template missing or not approved in that language | Check `WHATSAPP_RESULT_TEMPLATE_LANGUAGES` lists only approved languages |
| Error 132000 | Wrong number of variables | The template must have exactly one |
| Error 132015 or 132016 | Template paused or disabled for low quality (many blocks or reports) | Review the wording, and watch quality in WhatsApp Manager |
| Error 131047 | Free-form message outside the window | Expected: the agent never sends free-form outside the window; it uses the template |
| Error 131048 or 131064 | Number restricted for spam or template misuse | Stops all sending; reduce volume, review content |

## Cost and privacy

- Utility templates are billed per delivered message. From 2026-10-01 Meta also bills utility templates sent inside an open window, so check current rates for Kenya in Meta's rate card before enabling.
- To send a template after the window closes, the encrypted reply route must be kept slightly longer for a running or just-finished case (see section 2.7 of `whatsapp-delivery.md`). Make sure the privacy notice says so.
- A person who sends `STOP` or `SIMAMISHA` is never sent a template.

## Status

Submitted for review on 2026-12-09 as `case_result_ready` (English, Utility) and `case_result_ready_swahili` (Swahili, Utility). Both show In review. Still needs: a native-speaker read of the Swahili text, a decision on billing, and the rollout runbook.
