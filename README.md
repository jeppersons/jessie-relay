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
- `GET /health` — host liveness probe; reports which brain is active.
- `brain.py` — the reply engine. With `OPENAI_API_KEY` set it calls an
  OpenAI-compatible chat endpoint (`OPENAI_BASE_URL`, `OPENAI_MODEL`);
  without a key it runs a demo brain so the pipe can be tested end to end.
  The demo brain is a stand-in, not the real Jessie.

## Local test (verified Nov 30, 2026)

```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app:app --host 127.0.0.1 --port 8911
.venv/bin/python test_client.py   # simulated Twilio client: TEST PASSED
```

## Deploy (Steve's host choice still open)

Any host that serves a persistent secure WebSocket works: Fly.io, Render,
a small VPS. Set:

- `PUBLIC_HOST` — the public hostname (no scheme), e.g. `jessie-relay.fly.dev`
- `OPENAI_API_KEY` (+ optional `OPENAI_BASE_URL`, `OPENAI_MODEL`) — real brain
- `WELCOME_GREETING` — optional override

Run command: `uvicorn app:app --host 0.0.0.0 --port $PORT`

## Go-live wiring (after deploy — needs Steve's go, changes the live line)

1. Point the Twilio number's voice webhook at `https://<PUBLIC_HOST>/voice`.
2. Keep the number's fallback / the PythonAnywhere endpoints as they are:
   PythonAnywhere still runs SMS send/receive and the greeting+voicemail
   flow, which remains the fallback if the relay is unreachable.
3. Test call from Steve's phone before announcing anything.

## Not yet done

- Host selection + account (Steve's decision).
- Real-brain wiring decision: which model endpoint speaks as Jessie.
- Interrupt handling is pass-through (nothing queued to cancel) in v1.
