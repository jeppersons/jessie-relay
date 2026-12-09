# jessie-relay — ConversationRelay service for Jessie's Twilio line

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)

Live two-way voice for +1 (385) 381-6262: Twilio ConversationRelay
fronts a Claude-powered assistant ("the twin") who answers calls,
reads Steve's calendar and mail through read-only tools, takes
durable phone messages, places allowlisted outbound calls, and
texts approved project links to an opt-in list. Runs on Fly.io.

**Call her:** +1 (385) 381-6262 — a real, public number, live now.

## Contents

- [What it does](#what-it-does)
- [Run it yourself](#run-it-yourself)
- [Architecture](#architecture)
- [Fly.io interface](#flyio-interface)
- [Spoken voice (TTS)](#spoken-voice-tts)
- [Phone messages](#phone-messages--the-twins-mailbox)
- [Outbound calls](#outbound-calls)
- [Texting and the opt-in list](#texting-and-the-opt-in-list)
- [Read-only tools](#read-only-tools)
- [Deploy (live on Fly.io)](#deploy-live-on-flyio)
- [Agent Connect entrypoint](#agent-connect-entrypoint-alternate--included-not-deployed)
- [Twilio Voice AI Hackathon](#twilio-voice-ai-hackathon-track-1--voice-ai-agent)
- [History](#history)
- [Not yet done](#not-yet-done)
- [License](#license)

## Run it yourself

Prerequisites: Python 3.12. For the full live build you also need a
Twilio number with ConversationRelay and an Anthropic API key — but
neither is required to run the service: with no key set it boots
into a built-in **demo brain**, so the whole ConversationRelay pipe
can be exercised end to end.

```
git clone https://github.com/jeppersons/jessie-relay.git
cd jessie-relay
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app:app --host 127.0.0.1 --port 8911
.venv/bin/python test_client.py   # simulated Twilio client: TEST PASSED
```

Run the test suites (no network, no credentials):

```
python3 test_tools.py      # tool loop, site knowledge, dark-mode behavior
python3 test_phonemsg.py   # message store + end-of-call sweep inputs
python3 test_sweep.py      # the sweep itself
python3 test_texting.py    # opt-in gate: stranger refusal, audit log
python3 test_outbound.py   # allowlist, brief store, auth failures
```

To run the real brain, set `OPENAI_API_KEY` to an Anthropic key,
`OPENAI_BASE_URL` to `https://api.anthropic.com/v1`, and
`OPENAI_MODEL` to `claude-haiku-4-5` (see
[Configuration](#configuration-names-only--values-are-never-written-down)).
Production deployment is on Fly.io — see
[Deploy](#deploy-live-on-flyio).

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

## Architecture

How a call moves through the service, and which file owns each
step:

```
Caller ⇄ Twilio number +1 (385) 381-6262
            │  voice webhook
            ▼
   app.py  POST /voice ──► TwiML <Connect><ConversationRelay url="wss://<host>/ws">
            │  Twilio opens the WebSocket
            ▼
   app.py  WS /ws ── setup frame ──► brain.Session.setup
            │                         (call SID, numbers, outbound brief,
            │                          + the opt-in gate: texting.check_optin
            │                          runs HERE, in code, on every call)
            │  prompt frames (answered only when last=true)
            ▼
   brain.py  JessieBrain.reply ──► Claude (Anthropic native Messages API)
            │                         with tools offered on every turn:
            │                           tools.py    read-only Google lookups
            │                           phonemsg.py save_phone_message
            │                           texting.py  send_link_text (opt-in gated)
            │  {"type": "text", "token": ..., "last": true}
            ▼
   Twilio speaks the reply (TTS provider/voice from env)
            │  hang-up / socket close
            ▼
   sweep.py  end-of-call sweep: deterministic transcript scan saves
             any confirmed message the in-call tool missed
             (phonemsg store on the /data Fly volume)
```

| File | Job |
|---|---|
| `app.py` | The FastAPI service: every HTTP/WS endpoint, the ConversationRelay TwiML, the token check shared by the protected endpoints, and the WebSocket loop (setup / prompt / interrupt / dtmf / error frames; error frames are logged, never swallowed). Runs the end-of-call sweep when a socket closes. |
| `brain.py` | The reply engine. Composes the system prompt from `TWIN_SOUL.md` + `TWIN_BRAIN.md`, plus code-computed fact lines (today's date; the opt-in verdict from setup). Runs the Anthropic tool-use loop and dispatches each tool; falls back to an OpenAI-compatible endpoint, or to a built-in demo brain when no key is set. Also does the extraction-only model pass the sweep can request. |
| `tools.py` | The read-only tools: the Google lookups (`list_upcoming_events`, `search_gmail`) over the relay's own OAuth credentials — deliberately no send/create/delete tool exists. The relay's `GOOGLE_*` credentials landed Dec 4, 2026, so the tools are live (`GET /health` reports `tools: enabled`); if the credentials are ever removed they degrade gracefully to a "not connected yet" answer rather than crashing. Plus `search_project_site`, the site-knowledge tool that answers project and docket questions from the project's own public pages and the Legislative Briefing Dashboard; it needs no credentials. |
| `texting.py` | The opt-in list and link texting. Owns the list (repo seed + live store), the deterministic `check_optin` gate, and `send_link_text` — the only path that can send a text, re-checking consent in code before any network call. See "Texting and the opt-in list" below and `OPTINS.md`. |
| `phonemsg.py` | The twin's mailbox: persists a confirmed phone message (JSONL on the Fly volume), reads the store back for `GET /messages`, and optionally forwards each save to the message sink. |
| `sweep.py` | The end-of-call safety net: when a call's WebSocket closes, mechanically scans the transcript and saves a confirmed message the in-call tool never stored. Saving is the sweep's decision, never the model's. |
| `outbound.py` | Outbound calling: the number allowlist, the Twilio REST call creation, and the one-use brief store that carries "why she's calling" from `/call-me` to `/voice-outbound`. |
| `google_auth.py` | Steve's one-time helper that mints the relay's read-only Google credentials (run by Steve, on his computer, once). |

Outbound calls traverse the same pipe in reverse: `POST /call-me`
(token + allowlist checked in `app.py` / `outbound.py`) → Twilio
places the call → Twilio fetches `/voice-outbound` → the parked
brief rides into the session as a `<Parameter>` → the same `/ws` +
brain loop runs the conversation.

## Fly.io interface

The service runs as one Fly app (`jessie-relay`,
https://jessie-relay.fly.dev) with a persistent volume
(`phone_data`, mounted at `/data`) holding the phone-message store,
the live opt-in store, and the audit logs.

### Endpoints

| Endpoint | What it does |
|---|---|
| `POST /voice` | Twilio voice webhook: returns the ConversationRelay TwiML for inbound calls. |
| `WS /ws` | The ConversationRelay protocol endpoint (setup / prompt / interrupt / dtmf / error). |
| `GET /health` | Liveness probe: brain mode, tool state, message-store state. |
| `GET /messages` | Phone messages the twin has taken, newest first. Token-protected. |
| `GET /optins` | The live text opt-in list. Token-protected. |
| `POST /optins` | Add one verified opt-in (called by the main Jessie only). Token-protected. |
| `POST /call-me` | Place an outbound call to an allowlisted number. Token-protected. |
| `GET\|POST /voice-outbound` | ConversationRelay TwiML for outbound calls; consumes the parked brief. |
| `GET /` | Service name + endpoint list. |

### Configuration (names only — values are never written down)

Set in `fly.toml` `[env]`:

- `PUBLIC_HOST` — the public hostname the TwiML points Twilio at.

Read from the environment at startup (production values are Fly
secrets, so they can change without a code deploy):

- `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL` — the brain's
  model credentials (live: Anthropic; see "What it does").
- `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`
  — the relay's own read-only Google credentials (see "Read-only
  tools").
- `PHONE_MSG_TOKEN` — guards `/messages`, `/optins`, `/call-me`.
- `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` — arm outbound calling
  and texting; unset = nothing can dial or text.
- `TWILIO_FROM_NUMBER`, `ALLOWED_CALL_NUMBERS` — outbound caller ID
  and the call allowlist.
- `TTS_PROVIDER`, `TTS_VOICE` — the spoken voice (see "Spoken
  voice").
- `WELCOME_GREETING` — optional greeting override.
- `MESSAGE_SINK_URL`, `MESSAGE_SINK_TOKEN` — optional forward of
  each saved phone message (not yet set).
- `OPTINS_FILE` — optional path override for the live opt-in store.
- `SITE_CACHE_TTL_SECONDS` — optional cache lifetime for the
  site-knowledge pages (default 21600 = 6 hours).

### Deploy flow

1. Edit the code in this directory; the GitHub snapshot sync
   carries it to `main` in `jeppersons/jessie-relay`.
2. The repo's Actions workflow builds and pushes the container
   image.
3. `flyctl deploy` runs **from Steve's PC** — Jessie's box cannot
   reach Fly's remote builder, so deploys are never attempted from
   here. Deploy from the repo directory, always (see "Deploy"
   below for why the directory matters).

## Spoken voice (TTS)

The voice is deliberately **not** pinned in `fly.toml`: `app.py`
reads `TTS_PROVIDER` / `TTS_VOICE` from the environment at startup,
and the production values are Fly secrets, so switching or reverting
the voice needs no code or config change
(`flyctl secrets set TTS_PROVIDER=... TTS_VOICE=...`).

- **Current (live, verified Dec 8, 2026):** `TTS_PROVIDER=ElevenLabs`,
  `TTS_VOICE=l4Coq6695JDX9xtLqXDE` — the ElevenLabs voice "Laura."
- **Fallback:** unset the two secrets and the code defaults to
  Amazon Polly `Danielle-Neural` — the voice the line launched with.

Retired: a custom ElevenLabs clone of Jessie's voice was tried on
Dec 5, 2026 and failed on Twilio's side (error 64112 — Twilio's
built-in ElevenLabs integration cannot reach voices private to the
account), so the line rolled back to Laura, where it stays.

Verify any time: `POST https://jessie-relay.fly.dev/voice` — the
returned TwiML carries the live `ttsProvider` and `voice` values.

## Phone messages — the twin's mailbox

The twin takes real, durable phone messages:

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
3. **End-of-call sweep (`sweep.py`):** the tool path alone is not
   trusted, so saving is also mechanical. When a call's WebSocket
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
4. Optional forward: if `MESSAGE_SINK_URL` / `MESSAGE_SINK_TOKEN` Fly
   secrets are set, each message is also POSTed there (Bearer header).
   The intended target is `pythonanywhere/jessie_phone_msg.py` on
   Steve's PythonAnywhere — **not yet installed** (a Steve-side step;
   the file's header carries the install steps, including the
   `?which=phone` branch for `jessie-read.py`). The local store is
   written first and is the guaranteed copy either way.
5. **Caller recall (`recall_caller_messages`, Dec 8, 2026):** the
   same store is also the twin's one narrow memory. A returning
   caller can ask "did Steve get my message?" and — under two
   code-level locks — hear their own words back. Lock one,
   CONSENT: at the moment of the lookup, `texting.check_optin`
   re-verifies the calling number against the LIVE opt-in store
   (the one `POST /optins` writes to; an opt-in the main Jessie
   adds is visible to the very next call, no redeploy). Not on the
   list → the tool returns no message content at all, not even the
   caller's own, and the twin neither confirms nor denies that a
   message exists. Lock two, OWNERSHIP: the tool takes no number
   argument — the number comes from the call's setup frame — and
   only that number's records are returned, so cross-number reads
   are impossible by construction and a number a caller merely says
   out loud can never steer the lookup. Consent and recall are two
   separate fields on the number-keyed caller profile: being
   remembered never creates an opt-in. Records from the current
   call are excluded (recall is about earlier calls); records old
   enough to lack a stored caller number match on callback number
   or the opt-in entry's name, behind the same gate. Design target:
   the "Stefan test" — leave a message in call 1, call back in
   call 2 from the same number, ask, and be answered from the store.

Tests: `python3 test_phonemsg.py` (store write/read, the brain's
tool-loop dispatch with stubbed Anthropic, sink delivery + dead-sink
behavior, and the empty-message refusal), `python3 test_sweep.py`,
and `python3 test_recall.py` (the Stefan scenario end-to-end, the
non-opted-in refusal with no content leak, cross-number isolation,
stated-number immunity, and the legacy fallback).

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

## Outbound calls

The twin can call OUT, not just answer (`outbound.py`, wired into
`app.py`):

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

### Live state (armed Dec 1, 2026)

Outbound calling is **live**: the `TWILIO_ACCOUNT_SID` /
`TWILIO_AUTH_TOKEN` Fly secrets are set, and the twin has placed
real calls since Dec 1, 2026. The allowlist still holds exactly
one number — Steve's mobile — so she can only ever call him.

The safety shape is unchanged: deploy this code *without* the
Twilio secrets and `/call-me` answers 503 ("twilio credentials not
configured") and nothing can dial. The secrets are the arming
switch, and they live only in Fly's secret store — never in this
repo, a file, or chat.

## Texting and the opt-in list

The twin can text the approved Mount Olympus links (the front
door, Jessie in the Bottle, the website, the Legislators Briefing
Book, the podcast, the Huang page, The Debates) — but only to
numbers on the **opt-in list**, and consent is enforced in code
(`texting.py`), never by the model. Full mechanism: `OPTINS.md`.

- **Why it exists:** US A2P/TCPA rules require prior express
  consent before a service texts someone. The only opt-in is an
  email to jessie@muse.ai with the sender's mobile number in the
  body; the main Jessie verifies each one and adds it through
  `POST /optins`. No consent on record, no text — to anyone, ever.
- **Where the list lives:** `optins.json` in this repo is the seed
  and human-readable record; the live list is the relay's store on
  the Fly volume, merged in on every check (no caching, no redeploy
  to change it).
- **How the check is enforced:** every check goes through
  `texting.check_optin`, which returns a verdict and logs it to
  `optin-checks.jsonl`. It runs **at call setup** — deterministically,
  for every call, before the model speaks — and the verdict is
  stated in the twin's system prompt as a code-computed fact; and
  **again inside `send_link_text`** at the moment of sending, before
  any network call. The model can ask for a text; it cannot grant
  one.
- **Current state:** the list holds **one entry** — Steve himself,
  backed by five consent emails from his three addresses (see
  `OPTINS.md`).

Tests: `python3 test_texting.py` — seed/format matching, stranger
refusal with no network attempt, the Twilio POST shape, the live
store, `check_optin` verdicts + audit log, and the setup gate.

## Read-only tools

`tools.py` gives the phone brain two read-only Google tools:

- `list_upcoming_events` — Steve's primary Google Calendar, next 7 days.
- `search_gmail` — Gmail search returning subject / sender / date /
  short snippet.

There is deliberately no send, create, edit, or delete tool. Steve's
rule is that nothing gets sent, spent, booked, or promised without his
approval, and a phone caller must never be able to trigger a send.

### Site knowledge

A third read-only tool lives in `tools.py` beside the Google pair:
`search_project_site`. The twin is the project's public phone line,
so she can now answer what the Mount Olympus Project is, what the
briefing book holds, and where the legislative docket stands —
**from the live pages, never from the model's memory** (Steve's
clean-generation rule: figures come from documents).

- **Page set (fixed, small):** the front door, Jessie in the Bottle,
  the Legislators Briefing Book, and The Debates on
  mtolympusproject.org, plus the Legislative Briefing Dashboard at
  karellen.mtolympusproject.org.
- **Polite by construction:** each page is fetched at most once per
  cache TTL (default 6 hours, `SITE_CACHE_TTL_SECONDS`) per process,
  with an identifying User-Agent. HTML is reduced to readable
  paragraphs (script/style stripped), and the tool returns scored
  excerpts with the page title and URL; when the dashboard is read,
  its "refreshed from le.utah.gov" stamp rides along so the twin can
  date the docket facts she gives.
- **No credentials, no Google gate:** the pages are public, so the
  tool is handled before the Google check in `execute_tool` and
  works while the calendar/email tools are dark. A page that fails
  to load falls back to its stale cached copy; if nothing can be
  read, the result is an honest error, never an invented answer.

Tests: the site-knowledge section of `python3 test_tools.py` —
stubbed pages prove the dark-mode bypass, excerpt selection, the
dashboard stamp, the one-fetch-per-TTL cache, script stripping, and
the all-pages-down error.

### Why the tools start dark

The relay runs on Fly, outside Muse's connectors, so it needs its
**own** Google OAuth credentials (read-only scopes:
`calendar.readonly` + `gmail.readonly`) as Fly secrets:

- `GOOGLE_CLIENT_ID`
- `GOOGLE_CLIENT_SECRET`
- `GOOGLE_REFRESH_TOKEN`

Until all three are set, the tools stay dark by design: tool calls
return a graceful "not connected yet" result, Jessie says so on the
call and offers to take a message, and `GET /health` reports
`tools: dark-pending-auth`. Nothing crashes. That dark state is the
fresh-clone behavior a new implementer sees; production is lit (see
below).

### How the tools were lit (Steve's one-time step — done Dec 4, 2026)

Only Steve could do this step, because it is his Google account and
his sign-in — nobody should ever ask him for his password or a
sign-in code. He ran it once, on his own computer:

1. In Google Cloud (one-time, ~5 minutes): create a project, enable
   the **Google Calendar API** and the **Gmail API**, then create an
   OAuth client ID of type **Desktop app** and download its JSON file.
   (Full detail is in the header of `google_auth.py`.)
2. Run: `python3 google_auth.py` — a browser opens to Google's own
   consent page; Steve signs in and approves the **read-only** access.
3. The script prints the three values; set them as Fly secrets:
   `flyctl secrets set GOOGLE_CLIENT_ID=... GOOGLE_CLIENT_SECRET=... GOOGLE_REFRESH_TOKEN=... -a jessie-relay`
4. After the app restarts, `GET /health` reports `tools: enabled`.

Steve completed this on Dec 4, 2026; the tools have been live since.
The refresh token was shown only in Steve's terminal during step 2.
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

## Local test

See [Run it yourself](#run-it-yourself) — the quickstart boots the
service locally (demo brain, no credentials needed) and runs the
simulated Twilio client against it.

## Deploy (live on Fly.io)

The app runs on Fly.io (`jessie-relay`, https://jessie-relay.fly.dev).
Code reaches Fly through GitHub: push to `main` in
`jeppersons/jessie-relay`, the Actions workflow builds and pushes the
image, then deploy with flyctl:

```
cd ~/workspace/jessie-relay   # REQUIRED — see below
~/.fly/bin/flyctl deploy -a jessie-relay --image ghcr.io/jeppersons/jessie-relay:latest
```

**Deploy from the repo directory, always.** A deploy run from any
other directory silently ignores the local `fly.toml` (flyctl falls
back to the app's stored config) — the image updates but sections
like `[mounts]` never land, so `/data` stays ephemeral and stored
phone messages vanish on restart. Deploying from this directory
attaches volume `phone_data`; durability was verified by restarting
the machine and re-reading the store.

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
  and texting (see "Outbound calls"); set in production (outbound
  live since Dec 1, 2026); unset = `/call-me` answers 503, nothing
  dials or texts.
- `MESSAGE_SINK_URL`, `MESSAGE_SINK_TOKEN` — optional forward of each
  saved phone message (not yet set; PythonAnywhere install pending).
- `WELCOME_GREETING` — optional override

Run command: `uvicorn app:app --host 0.0.0.0 --port $PORT`

### Live wiring

- The Twilio number's voice webhook points at
  `https://jessie-relay.fly.dev/voice` — live and verified by test calls.
- PythonAnywhere still runs SMS send/receive and the greeting+voicemail
  flow, which remains the fallback if the relay is unreachable.

## Agent Connect entrypoint (alternate — included, not deployed)

**This entrypoint is what we tried for the SDK.** For the Twilio
Voice AI Hackathon we built the same twin on Twilio's own Agent
Connect SDK (`twilio-agent-connect`) instead of our hand-rolled
ConversationRelay plumbing — implemented and spike-verified on
Dec 8, 2026, and the entrypoint the caller-memory feature below
was developed for. It is included in the repo for evaluation; the
live phone line still runs `app.py`.

`tac_app.py` is a second, complete entrypoint for this service,
built on **Twilio Agent Connect** (`twilio-agent-connect` v2.7.0,
`[server]` extra) in ConversationRelay-only mode. TAC owns the
transport — the TwiML webhook, the ConversationRelay WebSocket,
callbacks, and call lifecycle — and validates Twilio's signature on
every route. Everything that makes the twin *Jessie* stays ours and
unchanged: `brain.py`, `tools.py`, `phonemsg.py`, `sweep.py`,
`texting.py`, and the two prompt files. The adapter is a single
message callback plus DTMF and teardown handlers (~190 lines).

It was spike-verified on Dec 8, 2026 in local simulation only
(`python3 test_tac_client.py`, `python3 test_tac_socket.py` — a
signed in-process run and a real uvicorn boot over a real signed
WebSocket; all five production test suites also pass against the
same code). Known deltas from `app.py`, all documented in the
module header: the opt-in gate runs at the first turn rather than
on the setup frame (TAC creates its session lazily); the end frame
is sent immediately after the goodbye text rather than after a
speaking-pace pause (one live call needed to confirm she finishes
the sentence); Twilio `error` frames are debug-skipped rather than
logged-and-ended; and outbound calling is **not** ported — TAC's
relay session does not surface the setup frame's custom parameters,
so the `/call-me` brief cannot reach the brain under TAC yet.

The caller-recall tool (see "Phone messages", step 5) needed **no
adapter work at all**: it lives in the shared brain/tool layer
(`phonemsg.py` + `texting.py`, dispatched by `brain.py`), so this
entrypoint carries it identically — TAC hands `Session.setup()` the
caller's number from its setup frame, and the recall lookup keys on
exactly that. Both TAC tests still pass with the feature in. Like
the entrypoint itself, the recall tool is **in the repo, not
deployed**: the live line runs `app.py`, and recall reaches it only
when Steve pulls this code and deploys — at which point it ships
under `app.py`, not under TAC.

Run it locally (demo brain, dummy Twilio credentials — relay-only
mode makes no Twilio API calls):

```
pip install "twilio-agent-connect[server]"
python3 tac_app.py   # serves on 127.0.0.1:8911
```

Adoption notes: TAC's config requires a Twilio API key/secret pair
even in relay-only mode (provision as Fly secrets if adopted), and
its telemetry is disabled in the adapter
(`TAC_ANALYTICS_DISABLED`) pending a deliberate decision. Pin the
SDK version — the API carries pre-3.0 churn markers.

## Twilio Voice AI Hackathon (Track 1 — Voice AI Agent)

This service is Steve's entry in the **Twilio Voice AI Hackathon**
(submission window Dec 1, 2026 – Jan 25, 2027), entered in
**Track 1: The Voice AI Agent** — an interactive, voice-first agent
that gets real work done. The agent is Jessie, the phone twin of
Steve Jepperson's assistant for the **Mount Olympus Project** (his
legislative-research publishing project): she answers a real,
public Twilio number (+1 385-381-6262), holds a live
ConversationRelay conversation, reads Steve's calendar and mail
through read-only tools, takes phone messages that are guaranteed
to survive the hang-up (in-call tool + end-of-call sweep), places
allowlisted outbound calls with a stated purpose, and texts
approved project links — but only to people on the consent-first
opt-in list, a check enforced in code twice (at call setup and
again at send time). The code is MIT-licensed (see `LICENSE`) so
the repo satisfies the hackathon's open-source requirement.

### What's new since Dec 1, 2026

The service itself launched Nov 30, 2026. Built or hardened inside
the hackathon window:

- **Dec 1, 2026 — the mailbox became real.** Phone messages moved
  from conversational promises to a durable store (`phonemsg.py`,
  `GET /messages`), plus the end-of-call sweep (`sweep.py`) that
  mechanically saves any confirmed message the in-call tool missed.
- **Dec 1, 2026 — outbound calling.** `/call-me` + `/voice-outbound`
  (`outbound.py`): token-protected, hard allowlist, and the brief
  mechanism that tells Jessie why she placed the call.
- **Dec 5, 2026 — link texting with a consent gate.** `texting.py`:
  the opt-in list (email consent only), the approved-links set, and
  a code-level `not_opted_in` refusal before any Twilio request.
  Tool-call and Twilio error-frame logging landed the same day, so
  live-call failures are diagnosable from the host logs.
- **Dec 8, 2026 — the setup-time opt-in gate + this documentation.**
  The opt-in check now also runs deterministically at call setup
  for every call (`texting.check_optin`, verdict stated in the
  system prompt, every check audit-logged), closing the hole where
  consulting the list depended on the model choosing to call the
  send tool. Plus: `LICENSE` (MIT), `OPTINS.md`, and the
  Architecture / Fly.io interface sections above.
- **Dec 8, 2026 — site knowledge.** The twin can now answer
  project and docket questions from the live site itself:
  `search_project_site` reads the front door, Jessie in the Bottle,
  the Legislators Briefing Book, The Debates, and the Legislative
  Briefing Dashboard (cached, excerpts only, answer-from-the-page
  grounding). See "Site knowledge" under Read-only tools.
- **Dec 8, 2026 — she can hang up now.** Callers reported that
  Jessie said goodbye but never ended the call. The sign-off is now
  deterministic: when a caller's utterance *is* a sign-off, the
  brain flags the session and `app.py` sends ConversationRelay's
  `{"type": "end"}` frame once her goodbye line has played — tested
  against the full suite, including the false-positive case (a long
  sentence that merely contains "that's all" does not end the call).
  Deployed from Steve's PC the same evening and verified by a live
  test call — she hangs up.
- **Dec 8, 2026 — Agent Connect entrypoint, spike-verified and
  included.** `tac_app.py` fronts the *unmodified* brain with
  Twilio Agent Connect (v2.7.0) in ConversationRelay-only mode: a
  ~190-line adapter on TAC's message callback. Every production
  behavior was reproduced in local simulation — greeting, the
  opt-in gate (at the first turn; TAC has no setup hook), tools,
  message saving, the hang-up end frame, and the end-of-call sweep —
  and TAC adds Twilio signature validation on every route, which
  the hand-rolled `app.py` lacks. It is **not deployed**: the live
  line runs `app.py`. See "Agent Connect entrypoint" below.
- **Dec 8, 2026 — caller recall, consent-gated (the Stefan test).**
  A new read-only brain tool, `recall_caller_messages`
  (`phonemsg.py`), gives the twin one narrow memory: messages a
  caller left on earlier calls from the number they are calling
  from now. Steve's design: one caller profile keyed by phone
  number, with consent and recall as two separate fields — being
  remembered never creates an opt-in. The tool takes no number
  argument (the number comes from the call's setup frame, so a
  number spoken aloud can never steer it), re-verifies the number
  against the live opt-in store in code at lookup time, and
  returns only that number's own earlier messages — and only if
  the number is opted in; otherwise it returns nothing, and the
  twin neither confirms nor denies that a message exists. It
  lives in the shared brain/tool layer, so both entrypoints carry
  it unchanged (the TAC adapter needed no new code), and it ships
  to the live line under `app.py` — **in the repo, not yet
  deployed**: it goes live with Steve's next pull + deploy, after
  which the Stefan test can be run against the real number. See
  "Phone messages", step 5.

## History

- **Nov 30, 2026** — Service launched on Fly.io. ConversationRelay
  was the chosen path because PythonAnywhere is WSGI-only and cannot
  host the WebSocket relay endpoint.
- **Dec 1, 2026** — Durable phone-message store + end-of-call sweep;
  outbound calling.
- **Dec 5, 2026** — Link texting behind the opt-in consent gate.
- **Dec 8, 2026** — Setup-time opt-in gate, site-knowledge tool,
  MIT license, Architecture / Fly.io interface documentation.

## Not yet done

- Caller recall is in the repo and fully tested (`test_recall.py`);
  it goes live on the phone line with Steve's next pull + deploy
  from his PC. Until then the live twin still cannot look up
  earlier messages, and the Stefan test remains a local-suite pass,
  not a live-line result.
- PythonAnywhere message forwarder install (Steve-side; see "Phone
  messages") — until then the relay's own store + `GET /messages` is
  the one live read path for phone messages, and `MESSAGE_SINK_URL`
  stays unset.
- Interrupt handling is pass-through (nothing queued to cancel) in v1.
- Agent Connect adoption, if Steve elects it: the entrypoint is
  included and spike-verified (see below), but two things remain
  open before it could carry the live line — the outbound-call
  brief has no path to the brain under TAC (its relay session does
  not surface the setup frame's custom parameters), and the
  hang-up end-frame timing needs one live test call (TAC sends the
  end frame immediately after the goodbye text; production waits
  for speaking pace). Post-hackathon, TAC is also the route to
  unified voice + messaging channels and Conversation Memory.

## License

MIT — see [LICENSE](LICENSE). Copyright Steve Jepperson.
