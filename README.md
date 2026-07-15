# exaiassistant — scheduling AI EA over Gmail

A Gmail-resident AI executive assistant. Built and verified end-to-end in a
single afternoon (~500 lines of Python).

**Verified working:** real Gmail thread → real freebusy lookup → real Google
Calendar event with Meet link → real invites delivered to attendees.

## Flow

1. You (**X**, `ravi03071991@gmail.com`) are on an email thread with someone (**Y**).
2. You add `exaiassistant@gmail.com` to the thread and write something like
   `@exaiassistant@gmail.com please find a time on Saturday`.
3. The assistant reads **your** calendar (shared with it), checks freebusy,
   and replies in the thread with concrete slots.
4. Y picks one. The assistant books an event on **your** calendar with
   X + Y as attendees and a Google Meet link.

## One-time setup (~20 min)

### 1. Python deps

```bash
cd /Users/ravitheja/Documents/hippocraticai/exaiassistant
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Google Cloud project

1. https://console.cloud.google.com — sign in as the assistant Gmail.
2. Create a new project (any name).
3. **APIs & Services → Library**: enable **Gmail API** and **Google Calendar API**.
4. **APIs & Services → Google Auth Platform** (formerly OAuth consent screen):
   - **Get started** → fill the wizard (External, app name, your contact email).
   - Under **Audience → Test users**, add `exaiassistant@gmail.com`.
5. **APIs & Services → Credentials → + Create Credentials → OAuth client ID**:
   - Application type: **Desktop app**
   - Download the JSON, save it as `credentials.json` in this folder.

### 3. Authorize the assistant Gmail

```bash
python oauth_setup.py
```

Sign in as **exaiassistant@gmail.com** when the browser opens. Writes `token.json`.

### 4. Share your personal calendar with the assistant

In Google Calendar signed in as `ravi03071991@gmail.com`:

- Hover your primary calendar in the left sidebar → ⋮ → **Settings and sharing**.
- **Share with specific people or groups → + Add people and groups**.
- Email: `exaiassistant@gmail.com`
- Permission: **Make changes to events** (this exact level — lower won't allow event creation).
- **Send**.

The assistant account gets a sharing email; Google often auto-accepts it.

### 5. Env vars

```bash
export ANTHROPIC_API_KEY=sk-ant-...
# Defaults are baked into agent.py — override only if needed:
# export ASSISTANT_EMAIL=exaiassistant@gmail.com
# export PRINCIPAL_EMAIL=ravi03071991@gmail.com
# export CALENDAR_ID=ravi03071991@gmail.com   # X's calendar
# export ASSISTANT_NAME=Assistant
# export PRINCIPAL_NAME=Ravi
# export TIMEZONE=America/Los_Angeles
# export ANTHROPIC_MODEL=claude-sonnet-4-5-20250929
```

### 6. Run

```bash
python main.py
```

You should see:
```
Assistant exaiassistant@gmail.com polling every 60s. Apply label 'pause-assistant' to any thread to pause.
```

Leave the terminal running.

## End-to-end test (3-party flow)

Send these messages in order:

1. **X → Y:** Start a normal thread from `ravi03071991@gmail.com` to a second
   Gmail you control. No assistant yet.
2. **Y → X:** Y replies (e.g. "Sure, when?").
3. **X → Y + assistant:** Reply All, add `exaiassistant@gmail.com` to Cc, and
   include an @mention of the assistant's email address with an instruction:
   > Thanks Ravi for confirmation. @exaiassistant@gmail.com please help me set up a meeting on Saturday at 3 PM.
4. Within ~60s, the assistant checks your freebusy, creates the event with a
   Meet link, and replies on the thread confirming.

## How it works

- `main.py` polls Gmail every 60s for unread inbox threads where the assistant
  is in To/Cc.
- For each candidate, the agent:
  - Confirms the most recent instruction came **from X** and references the
    assistant by email (either `@exaiassistant@gmail.com` in the body, or the
    assistant address in To/Cc). If not, it calls `ignore_thread` and skips.
  - Identifies counterparties from the thread (everyone who isn't X or the assistant).
  - Uses Claude tool-use to plan: `get_freebusy`, `send_reply`, `create_event`,
    `ask_human`, `ignore_thread`, `done`.
  - Calendar reads/writes go to `CALENDAR_ID` (your shared personal calendar).
  - Events have **X and Y as attendees only** — the assistant is never on the invite.
- `state.sqlite3` dedupes `(thread_id, last_message_id)` and logs every tool
  call to the `audit` table.

## Guardrails

- **Authority gate.** Only X can give scheduling instructions. Y can only confirm a slot.
- **Heuristic prefilter.** Before invoking the LLM, the code requires the most
  recent X-message in the thread to either have the assistant in To/Cc or
  @mention it in the body. No instruction → skip (no LLM call).
- **No first-message booking.** The model is forbidden from `create_event`
  until the counterparty has confirmed a specific time.
- **Freebusy re-check at booking time** to avoid double-booking.
- **Kill switch.** Apply Gmail label `pause-assistant` to any thread — the
  poller skips it on the next tick.
- **Audit log.** Inspect with
  `sqlite3 state.sqlite3 "select * from audit order by ts desc limit 50"`.

## Files

| File | Purpose |
|---|---|
| `oauth_setup.py` | One-time OAuth flow → writes `token.json`. |
| `gmail_tools.py` | Thin wrappers around Gmail + Calendar APIs. |
| `agent.py` | Claude tool-use loop + system prompt encoding the rules. |
| `main.py` | 60s polling loop, SQLite dedupe + audit, kill-switch label. |
| `requirements.txt` | Pinned Python deps. |
| `credentials.json` | Google OAuth client (gitignored — do not commit). |
| `token.json` | Assistant's refresh token (gitignored — do not commit). |
| `state.sqlite3` | Dedupe + audit log (gitignored — created at runtime). |

## Out of scope for v1

- Rescheduling / cancellation flows.
- Multi-party scheduling (3+ attendees beyond X & Y).
- Travel time, location, venue suggestions.
- Triage / digest / non-scheduling email.

Extend by adding tools to the `TOOLS` list in `agent.py` and rules in the
system prompt. The polling, dedupe, audit, and guardrail layers don't need
to change.

## Running it always-on

The polling loop dies when you close the terminal or sleep your laptop. For
24/7:

- **Quick:** `nohup python main.py > assistant.log 2>&1 &` survives the
  terminal closing, but still dies on laptop sleep.
- **Better:** containerize and deploy to Cloud Run / Fly.io / any small VPS.
  ~30 minutes more work; ask the agent to scaffold the Dockerfile if you want.
