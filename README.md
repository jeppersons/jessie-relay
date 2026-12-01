# jessie-relay — ConversationRelay service for Jessie's Twilio line

Live two-way voice for +1 (385) 381-6262, built Nov 30, 2026 after Twilio's
Isa Bell confirmed ConversationRelay is the right path and PythonAnywhere
(WSGI-only, no WebSocket servers) cannot host the relay endpoint.

## What it does

- `POST /voice` — TwiML for the number's voice webhook:
  `<Connect><ConversationRelay url="wss://<PUBLIC_HOST>/ws" welcomeGreeting="..."/></Connect>`
- `WS /ws` — the ConversationRelay protocol endpoint. Handles `setup`,
  `prompt` (answers only `last: true`), `interrupt`, `dtmf`, `error`;
  replies with `{"type": "text", "token": ..., "last": true}`.
- `GET /health` — host liveness probe; reports which brain is active
  (`brain: model|demo`), the tool state (`tools: enabled` or
  `tools: dark-pending-auth`), and the message store
  (`messages: store-ready|store-unavailable`).
- `GET /messages` — phone messages the twin has taken for Steve,
  newest first. Protected by the `PHONE_MSG_TOKEN` Fly secret; the
  caller presents it as `Authorization: Bearer <token>` (or an
  `X-Relay-Token` header). See "Phone messages" below.
- `brain.py` — the reply engine. With `OPENAI_API_KEY` set and
  `OPENAI_BASE_URL` pointing at Anthropic (the live configuration), it
  calls Claude through Anthropic's **native Messages API** and offers
  the read-only tools in `tools.py` on every turn. With any other base
  URL it uses that OpenAI-compatible chat endpoint (no tools). Without
  a key it runs a demo brain so the pipe can be tested end to end. The
  demo brain is a stand-in, not the real Jessie.

## Spoken voice (TTS)

Configured in `fly.toml` `[env]` (survives deploys; `app.py` reads
`TTS_PROVIDER` / `TTS_VOICE`):

- **Current (Steve's choice, Nov 30, 2026):** `TTS_PROVIDER=ElevenLabs`,
  `TTS_VOICE=XnHmz6eOCiUa75F6ptsE-v4` — Jessie's ElevenLabs voice (the
  `-v4` model suffix is part of the voice value, per Twilio's
  ConversationRelay voice-configuration docs).
- **Fallback (one line):** `TTS_PROVIDER=Amazon`,
  `TTS_VOICE=Danielle-Neural` — Amazon Polly, the voice the line
  launched with.

Known limit: Twilio ConversationRelay only actually speaks with
ElevenLabs once **Steve registers his ElevenLabs API key on the Twilio
side** (Twilio Console → voice/TTS settings). Until that Steve step is
done, the Fly-side config above is in place but Twilio cannot use the
ElevenLabs voice yet.

Verify after any deploy: `POST https://jessie-relay.fly.dev/voice` —
the returned TwiML should carry `ttsProvider="ElevenLabs"` and
`voice="XnHmz6eOCiUa75F6ptsE-v4"`.

## Phone messages — the twin's mailbox (added Dec 1, 2026)

Before this, "taking a message" was conversational only: the twin
promised "Steve will get it word for word," nothing was stored, and the
message evaporated at hang-up (Steve caught exactly this on a test
call). Now the mailbox is real:

1. On a call, the twin takes the caller's name and message, repeats it
   back, and — once the caller confirms — calls the
   `save_phone_message` tool (`phonemsg.py`). Only when the tool
   reports the message saved may she promise delivery; if the save
   fails, she says the message line is having trouble and suggests
   Steve's own number or a callback. That wording is driven by the
   tool result, not by optimism.
2. Each message is appended as one JSON line to
   `/data/phone-messages.jsonl` on the Fly volume `phone_data`
   (mounted at `/data` in `fly.toml`), with: Denver + UTC timestamps,
   the caller's number from the setup frame, call SID, stated name,
   callback number if offered, and the message as spoken.
3. **End-of-call sweep (`sweep.py`, added Dec 1, 2026):** the tool
   path alone proved unreliable — on a real call the twin "took"
   Steve's message conversationally and hung up without ever calling
   the tool. So saving is now mechanical: when a call's WebSocket
   closes, `app.py` runs a deterministic transcript scan; if the
   caller left a confirmed message that was not already saved
   in-call, the sweep saves it (`source: "end-of-call-sweep"` on the
   record; in-call saves carry `source: "in-call-tool"`). Dedupe is
   via `session.saved_messages`, which `brain._execute_tool` fills
   on every successful tool save. Only when message intent exists
   but the deterministic scan cannot isolate the message does the
   sweep ask the brain for an extraction-only model pass
   (`brain.extract_message_via_model`) — the save itself is always
   the sweep's, never the conversational model's discretion.
   Tests: `test_sweep.py`.
4. Optional forward: if `MESSAGE_SINK_URL` / `MESSAGE_SINK_TOKEN` Fly
   secrets are set, each message is also POSTed there (Bearer header).
   The intended target is `pythonanywhere/jessie_phone_msg.py` on
   Steve's PythonAnywhere — **not yet installed** (a Steve-side step;
   the file's header carries the install steps, including the
   `?which=phone` branch for `jessie-read.py`). The local store is
   written first and is the guaranteed copy either way.

### How the main Jessie reads phone messages

The read door (`jessie_read.py`) does **not** surface these yet — it
reads PythonAnywhere, and the forwarder above isn't installed. Until
it is, the main agent reads them straight from the relay:

```
TOKEN=$(cat ~/workspace/jessie-relay/.phone-msg-token)
curl -s https://jessie-relay.fly.dev/messages -H "Authorization: Bearer $TOKEN"
# optional: ?n=50 for more than the default 20
```

- The token is a relay-side secret Steve never sees. Its only copy
  outside Fly is `~/workspace/jessie-relay/.phone-msg-token`
  (mode 600, gitignored, never printed or committed); the same value
  is the `PHONE_MSG_TOKEN` Fly secret.
- Response: `{"ok": true, "messages": [...]}` newest first; each entry
  is the full record described in step 2. No token → 401; secret unset
  → 503.
- Once the PythonAnywhere forwarder is installed and `jessie-read.py`
  gains its `phone` branch, `jessie_read.py phone 20` becomes the
  second, equivalent read path.

Tests: `python3 test_phonemsg.py` — store write/read, the brain's
tool-loop dispatch (stubbed Anthropic), sink delivery + dead-sink
behavior, and the empty-message refusal. ALL PHONE-MESSAGE TESTS
PASSED before deploy.

## Outbound calls (added Dec 1, 2026)

The twin can now call OUT, not just answer. Built in `outbound.py`,
wired into `app.py`:

- `POST /call-me` — token-protected exactly like `/messages` (the
  `PHONE_MSG_TOKEN` secret, Bearer or `X-Relay-Token` header; no
  token configured → 503, wrong token → 401). JSON body:
  `{"to": "+1...", "brief": "why she's calling / what to ask"}` —
  the brief is optional. On success it returns Twilio's call SID
  and status.
- **Allowlist (hard rule):** only numbers in `ALLOWED_CALL_NUMBERS`
  (env, comma-separated; default is Steve's mobile, +18017079100,
  and nothing else) may be dialed. Anything else gets a 403 before
  Twilio is touched. Widening who Jessie can call means editing
  that one env value — a deliberate act, never a default.
- The call is placed through Twilio's REST API
  (`POST /2010-04-01/Accounts/{SID}/Calls.json`, basic auth) from
  Jessie's number (+13853816262, overridable via
  `TWILIO_FROM_NUMBER`), with the call's TwiML URL pointing at this
  service's `/voice-outbound`.
- `GET|POST /voice-outbound` — the ConversationRelay TwiML for
  outbound calls. The brief can't ride the Twilio API call, so
  `/call-me` parks it in a short-lived in-memory store keyed by the
  callee number (one use, ~10-minute expiry); `/voice-outbound`
  consumes it and passes it as a `<Parameter name="brief">` inside
  `<ConversationRelay>`, which arrives in the WebSocket setup frame
  under `customParameters`. `brain.py` stores it on the session and
  folds it into the system prompt ("You placed this call yourself.
  Purpose: …"), and the outbound greeting itself opens with the
  purpose. (Implementation note: the form body is parsed by hand —
  Starlette's form parser needs python-multipart, which is not in
  requirements.txt.)
- Tests: `python3 test_outbound.py` — auth failure, allowlist
  rejection, missing-secrets 503, brief store set/consume/expiry,
  and a simulated outbound setup frame reaching the brain. The
  Twilio call is stubbed; no real call is ever placed in tests.

### Arming it (the one remaining Steve step)

**Deploying this code is safe right now**: without the Twilio
secrets, `/call-me` answers 503 ("twilio credentials not
configured") and nothing can dial. Live dialing starts only when
these Fly secrets are set:

- `TWILIO_ACCOUNT_SID` — the account SID (a public identifier).
- `TWILIO_AUTH_TOKEN` — the secret. Steve holds the value; it must
  be pasted transiently by him (or set by him) — never read it out
  of any file, vault, or PythonAnywhere, and never commit it.
- Optional: `TWILIO_FROM_NUMBER`, `ALLOWED_CALL_NUMBERS`.

```
~/.fly/bin/flyctl secrets set TWILIO_ACCOUNT_SID=<sid> TWILIO_AUTH_TOKEN=<token> -a jessie-relay
```

Then deploy as usual (push to GitHub `main`, flyctl deploy from
this directory) and place a test call to Steve's phone.

## Read-only tools (added Nov 30, 2026)

`tools.py` gives the phone brain exactly two tools, both **read-only**:

- `list_upcoming_events` — Steve's primary Google Calendar, next 7 days.
- `search_gmail` — Gmail search returning subject / sender / date /
  short snippet.

There is deliberately no send, create, edit, or delete tool. Steve's
rule is that nothing gets sent, spent, booked, or promised without his
approval, and a phone caller must never be able to trigger a send.

### Why the tools start dark

The relay runs on Fly, outside Muse's connectors, so it needs its
**own** Google OAuth credentials (read-only scopes:
`calendar.readonly` + `gmail.readonly`) as Fly secrets:

- `GOOGLE_CLIENT_ID`
- `GOOGLE_CLIENT_SECRET`
- `GOOGLE_REFRESH_TOKEN`

Until all three are set, the tools stay dark: tool calls return a
graceful "not connected yet" result, Jessie says so on the call and
offers to take a message, and `GET /health` reports
`tools: dark-pending-auth`. Nothing crashes.

### The one step only Steve can do (lighting the tools up)

Steve runs the one-time authorization helper **once, on his own
computer, signing in himself** — nobody else can do this step, and
nobody should ever ask him for his Google password or a sign-in code:

1. In Google Cloud (one-time, ~5 minutes): create a project, enable
   the **Google Calendar API** and the **Gmail API**, then create an
   OAuth client ID of type **Desktop app** and download its JSON file.
   (Full detail is in the header of `google_auth.py`.)
2. Run: `python3 google_auth.py` — a browser opens to Google's own
   consent page; Steve signs in and approves the **read-only** access.
3. The script prints the three values; set them as Fly secrets:
   `flyctl secrets set GOOGLE_CLIENT_ID=... GOOGLE_CLIENT_SECRET=... GOOGLE_REFRESH_TOKEN=... -a jessie-relay`
4. After the app restarts, `GET /health` reports `tools: enabled`.

The refresh token is shown only in Steve's terminal during step 2.
Never paste it into chat, email, or any committed file.

### NotebookLM — no integration, on purpose

There is **no NotebookLM API or connector** — Muse's own access runs
through Steve's signed-in browser, and the relay on Fly has no path to
it. Rather than fake one, the twin's instructions carry a graceful
fallback: if a caller asks about a notebook, Jessie says notebook work
runs through her main desk, not the phone line, and offers to take a
message for Steve.

### Tool tests

```
python3 test_tools.py   # no network, no credentials: ALL TOOL TESTS PASSED
```

Covers: tools-dark behavior, the Anthropic tool-use loop (stubbed),
result shaping with fake Google credentials (stubbed HTTP), and the
demo brain's notebook/calendar fallbacks.

## Local test (verified Nov 30, 2026)

```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app:app --host 127.0.0.1 --port 8911
.venv/bin/python test_client.py   # simulated Twilio client: TEST PASSED
```

## Deploy (live on Fly.io)

The app runs on Fly.io (`jessie-relay`, https://jessie-relay.fly.dev).
Code reaches Fly through GitHub: push to `main` in
`jeppersons/jessie-relay`, the Actions workflow builds and pushes the
image, then deploy with flyctl:

```
cd ~/workspace/jessie-relay   # REQUIRED — see below
~/.fly/bin/flyctl deploy -a jessie-relay --image ghcr.io/jeppersons/jessie-relay:latest
```

**Deploy from the repo directory, always.** Dec 1, 2026 lesson: a
deploy run from any other directory silently ignores the local
`fly.toml` (flyctl falls back to the app's stored config) — the image
updated but the `[mounts]` section never landed, so `/data` was
ephemeral rootfs and the first stored phone message vanished on
restart. The fix was a deploy from this directory, which attached
volume `phone_data` to a fresh machine; durability was then verified
by restarting the machine and re-reading the store.

Set as Fly secrets / env:

- `PUBLIC_HOST` — the public hostname (no scheme), e.g. `jessie-relay.fly.dev`
- `OPENAI_API_KEY` (+ optional `OPENAI_BASE_URL`, `OPENAI_MODEL`) — real brain.
  Live configuration: the Anthropic API key, base URL
  `https://api.anthropic.com/v1`, model `claude-haiku-4-5` (native
  Messages API path in `brain.py`).
- `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN` —
  the relay's own read-only Google credentials (see "Read-only tools").
- `PHONE_MSG_TOKEN` — protects `GET /messages` (see "Phone messages").
- `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` — arm outbound calling
  (see "Outbound calls"); unset = `/call-me` answers 503, nothing dials.
- `MESSAGE_SINK_URL`, `MESSAGE_SINK_TOKEN` — optional forward of each
  saved phone message (not yet set; PythonAnywhere install pending).
- `WELCOME_GREETING` — optional override

Run command: `uvicorn app:app --host 0.0.0.0 --port $PORT`

## Go-live wiring (done Nov 30, 2026)

1. The Twilio number's voice webhook points at
   `https://jessie-relay.fly.dev/voice` — live and verified by test calls.
2. PythonAnywhere still runs SMS send/receive and the greeting+voicemail
   flow, which remains the fallback if the relay is unreachable.

## Not yet done

- Outbound calling is built and tested but NOT armed or deployed:
  it needs the `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` Fly
  secrets (Steve's one step, see "Outbound calls") plus a deploy.
- Google OAuth consent (Steve's one step, above) — until then the
  calendar/Gmail tools stay dark by design.
- PythonAnywhere message forwarder install (Steve-side; see "Phone
  messages") — until then the relay's own store + `GET /messages` is
  the one live read path for phone messages.
- Interrupt handling is pass-through (nothing queued to cancel) in v1.
