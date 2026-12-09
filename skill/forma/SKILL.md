---
name: forma
description: Fill out a web or PDF form end-to-end for the user - interviews for only the missing pieces, fills, verifies, and learns so the next fill of the same form is nearly instant. Use when the user points at a form URL or a fillable PDF, says "fill out X", "apply for Y", "renew the Z permit", or asks what Forma already knows.
---

# Forma - form filling

Forma is a standalone tool at `~/Developer/forma`. You drive it; you do not
reimplement it. Everything goes through one JSON-in / JSON-out entry point:

```bash
cd ~/Developer/forma
echo '<request json>' | .venv/bin/forma tool
```

## The loop you run

1. **plan** - see what Forma already knows and what it needs.
   ```json
   {"action":"plan","source":"https://city.ca/permit"}
   ```
   Returns `autofill` (what it will fill from the library), `questions` (the
   gaps), and `recognized` (has it filled this form before).

2. **Interview the user** - ask the returned questions **one at a time**, in plain
   conversation. Each question may carry a `suggestion` from the library plus a
   `suggestion_reason`; offer it as the default ("I have hello@example.org on
   file - use that?"). Never invent an answer.

3. **fill (dry run)** - send the answers back and show the user the result.
   ```json
   {"action":"fill","source":"...","answers":{"field_key":"value"}}
   ```
   If anything is still missing you get `{"status":"need_answers", ...}` - go
   back to step 2 rather than guessing.

4. **Confirm, then submit** - show the user the filled summary. Only after the user
   explicitly approves, re-send with BOTH flags:
   ```json
   {"action":"fill","source":"...","answers":{...},
    "submit":true,"approved_by_user":true}
   ```
   `submit` alone is deliberately not enough; the tool downgrades it to a dry
   run. You cannot approve on the user's behalf.

Forma learns automatically on every successful fill - you do not need to record
anything.

## Other actions

| request | what it does |
| --- | --- |
| `{"action":"resolve","source":"..."}` | just list the form's fields |
| `{"action":"harvest","source":"..."}` | read values out of a form the user already filled; returns `review_harvest` proposals. Show them to the user, then re-call with `{"accept":["field_key",...]}` (or `"accept":true`) to learn them. Best first move for a new recurring form. |
| `{"action":"facts"}` | everything the library knows about the user |
| `{"action":"fact_set","key":"person.email","value":"..."}` | teach/correct a fact |
| `{"action":"forms"}` | forms Forma has filled before |
| `{"action":"form_show","key":"<fingerprint or name>"}` | one form's learned mappings |
| `{"action":"doctor"}` | check the install |

## Rules

- **Never submit without the user's explicit, in-conversation approval.** Show the
  filled values first.
- **Never invent an answer.** A `need_answers` response is the system working,
  not an error - ask the user.
- **Authenticated portals**: if you get `{"status":"channel_error"}` mentioning a
  login page, the session is stale. Tell the user to run
  `cd ~/Developer/forma && .venv/bin/forma login <url>` (a headed browser opens,
  the user logs in by hand once). Forma never stores passwords; do not ask for one.
- **Non-fillable PDFs**: if you get `{"status":"not_fillable"}` mentioning
  `--flat`, the PDF has no fillable fields but probably still has a text layer
  (most municipal forms do). Re-call with `"flat": true` and Forma will draw the
  answers onto the page. Tell the user the verification is weaker and that they
  should eyeball the result. A *true scan* (no text layer) is still refused —
  say so plainly. If the user wants it attempted anyway, re-call with
  `"ocr": true` - Forma will OCR the page and recover the lines from pixels -
  but tell them the labels are only as good as the scan and they must check the
  result before sending it.
- **Corrections stick**: if the user fixes a value, set the fact with `fact_set` so
  Forma stops re-asking.

## Field keys

Answers are keyed by the `key` from the plan's questions - use them verbatim
(they include things like `frame1.ins_policy` for fields inside an iframe).
