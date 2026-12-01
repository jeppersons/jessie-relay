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
  (`brain: model|demo`) and the tool state (`tools: enabled` or
  `tools: dark-pending-auth`).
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
~/.fly/bin/flyctl deploy -a jessie-relay --image ghcr.io/jeppersons/jessie-relay:latest
```

Set as Fly secrets / env:

- `PUBLIC_HOST` — the public hostname (no scheme), e.g. `jessie-relay.fly.dev`
- `OPENAI_API_KEY` (+ optional `OPENAI_BASE_URL`, `OPENAI_MODEL`) — real brain.
  Live configuration: the Anthropic API key, base URL
  `https://api.anthropic.com/v1`, model `claude-haiku-4-5` (native
  Messages API path in `brain.py`).
- `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN` —
  the relay's own read-only Google credentials (see "Read-only tools").
- `WELCOME_GREETING` — optional override

Run command: `uvicorn app:app --host 0.0.0.0 --port $PORT`

## Go-live wiring (done Nov 30, 2026)

1. The Twilio number's voice webhook points at
   `https://jessie-relay.fly.dev/voice` — live and verified by test calls.
2. PythonAnywhere still runs SMS send/receive and the greeting+voicemail
   flow, which remains the fallback if the relay is unreachable.

## Not yet done

- Google OAuth consent (Steve's one step, above) — until then the
  calendar/Gmail tools stay dark by design.
- Interrupt handling is pass-through (nothing queued to cancel) in v1.
