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
- [Agent Connect entrypoint](#agent-connect-entrypoint-the-production-entrypoint)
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
PORT=8911 TWILIO_AUTH_TOKEN=test-socket-token-not-real .venv/bin/python tac_app.py
.venv/bin/python test_tac_socket.py   # signed simulated Twilio client: SOCKET TEST PASSED
```

Run the test suites (no network, no credentials):

```
python3 test_tools.py      # tool loop, site knowledge, dark-mode behavior
python3 test_phonemsg.py   # message store + end-of-call sweep inputs
python3 test_sweep.py      # the sweep itself
python3 test_texting.py    # opt-in gate: stranger refusal, audit log
python3 test_outbound.py   # allowlist, brief store + CallSid bridge, auth failures
python3 test_recall.py     # caller recall: the Stefan scenario, consent gate
python3 test_tac_client.py # the TAC entrypoint end to end (signed, in-process)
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
   tac_app.py (TAC)  POST /voice ──► TwiML <Connect><ConversationRelay url="wss://<host>/ws">
            │  Twilio opens the WebSocket
            ▼
   tac_app.py (TAC)  WS /ws ── setup frame ──► brain.Session.setup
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
| `tac_app.py` | The production entrypoint, on Twilio Agent Connect (see "Agent Connect entrypoint"): TAC owns the transport (the /voice TwiML, the /ws socket, callbacks, Twilio signature validation); the adapter fronts the unmodified brain; the operational endpoints (/health, /messages, /optins, /call-me, /voice-outbound) live on the same FastAPI app with their token checks unchanged; and the CallSid brief bridge carries outbound briefs into brain sessions. Runs the end-of-call sweep when a call ends. |
| `app.py` | The legacy entrypoint (Nov 30 – Dec 8, 2026): the hand-rolled ConversationRelay service. Kept in the repo for reference and rollback; NOT in the Docker image anymore. |
| `brain.py` | The reply engine. Composes the system prompt from `TWIN_SOUL.md` + `TWIN_BRAIN.md`, plus code-computed fact lines (today's date; the opt-in verdict from setup). Runs the Anthropic tool-use loop and dispatches each tool; falls back to an OpenAI-compatible endpoint, or to a built-in demo brain when no key is set. Also does the extraction-only model pass the sweep can request. |
| `tools.py` | The read-only tools: the Google lookups (`list_upcoming_events`, `search_gmail`) over the relay's own OAuth credentials — deliberately no send/create/delete tool exists. The relay's `GOOGLE_*` credentials landed Dec 4, 2026, so the tools are live (`GET /health` reports `tools: enabled`); if the credentials are ever removed they degrade gracefully to a "not connected yet" answer rather than crashing. Plus `search_project_site`, the site-knowledge tool that answers project and docket questions from the project's own public pages and the Legislative Briefing Dashboard; it needs no credentials. |
| `texting.py` | The opt-in list and link texting. Owns the list (repo seed + live store), the deterministic `check_optin` gate, and `send_link_text` — the only path that can send a text, re-checking consent in code before any network call. See "Texting and the opt-in list" below and `OPTINS.md`. |
| `phonemsg.py` | The twin's mailbox: persists a confirmed phone message (JSONL on the Fly volume), reads the store back for `GET /messages`, and optionally forwards each save to the message sink. |
| `sweep.py` | The end-of-call safety net: when a call's WebSocket closes, mechanically scans the transcript and saves a confirmed message the in-call tool never stored. Saving is the sweep's decision, never the model's. |
| `outbound.py` | Outbound calling: the number allowlist, the Twilio REST call creation, and the one-use brief store that carries "why she's calling" from `/call-me` to `/voice-outbound`. |
| `google_auth.py` | Steve's one-time helper that mints the relay's read-only Google credentials (run by Steve, on his computer, once). |

Outbound calls traverse the same pipe in reverse: `POST /call-me`
(token + allowlist checked in `tac_app.py` / `outbound.py`) →
Twilio places the call → Twilio fetches `/voice-outbound` → the
parked brief is consumed there and bridged into the session by
CallSid (TAC never surfaces `<Parameter>`s — see "Agent Connect
entrypoint") → the same `/ws` + brain loop runs the conversation.

## Inside the brain

The relay's knowledge base lives in `knowledge/`. It is organized as shelves. Each topic shelf holds the source documents of one research notebook, fetched from the documents' own URLs; the fetch log and source-URL list for every shelf are kept in `knowledge-staging/`, so any file can be traced back to the document it came from. `knowledge/INVENTORY.md` is the shelf-by-shelf record; `knowledge/registry.json` is the loader's manifest.

| Shelf | Contents | Files |
|---|---|---|
| `bridge/` | Legislative Bridge summaries (one per topic, dated December 22, 2026) and the Utah legislative docket snapshot (December 22, 2026 edition, 227 numbered items) | 8 |
| `ai_education/` | AI in Utah Education — bills, code sections, State Board rules, studies | 77 |
| `ecd/` | Utah Economic and Community Development — audits, budgets, incentive reviews, agency reports | 51 |
| `homelessness/` | Utah Homelessness — bills, the Gardner Institute report, audit and coalition documents | 22 |
| `land_use/` | Utah Land Use — statutes, court opinions, project-area documents | 63 |
| `nuclear_data/` | Utah's Nuclear and Data Futures — DOE releases and determinations, code sections, project documents | 52 |
| `space_futures/` | Utah Space Futures — spaceport, academy, and Stratos project documents | 23 |
| `tax_policy/` | Utah Tax Policy — code chapters, bill texts, auditor reports | 48 |
| `twain/` | The works of Mark Twain | 70 |

Total: 414 files, 30,888,554 bytes.

Two shelves are compiled material and are labeled as such wherever they appear. The bridge summaries are written by Jessie from the notebooks they summarize; each carries an "Entities tracked" section naming the agencies, authorities, companies, programs, funds, and bills in its notebook. The docket snapshot is compiled from the bill pages on le.utah.gov: every numbered item of the 2027 General Session carries its sponsors, its status, and a plain-language summary built from the highlighted provisions on its own bill page. Everything else on the shelves is the source document itself.

### How the knowledge base is built and kept current

1. **Home notebooks.** Each topic begins as a research notebook built from primary sources: bill texts, the Utah Code, agency releases, audit reports, court opinions.
2. **Bridge summaries.** Each notebook produces one dated summary for the Legislative Bridge notebook. A refresh replaces the previous summary; summaries never stack, so the Bridge holds one current summary per topic. Each summary names the entities it tracks, one by one.
3. **The roster.** The full bill roster is pulled from le.utah.gov: the daily check scans the Legislature's bill list every morning, and the docket snapshot in the bridge shelf is rebuilt from the bill pages, item by item.
4. **The dashboard.** The legislative dashboard is refreshed from the same daily check — news at 5:00 AM, bills and hearings at 5:30 AM, Mountain Time. The hearings capture takes every hearing the Legislature has posted, with no forward cutoff.
5. **The phone.** The same shelves are what the phone twin searches when it answers a call. A caller who asks what a bill does, who sponsors it, or what an authority is gets an answer drawn from these files, with the source named.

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
  and texting; unset = nothing can dial or text. Under the TAC
  entrypoint the auth token is also what Twilio signatures are
  validated against, so it is load-bearing for inbound too.
- `TWILIO_API_KEY`, `TWILIO_API_SECRET` — TACConfig's API key pair.
  Relay-only mode makes no API calls with it; unset = dummy values
  and calls still work (see "Agent Connect entrypoint").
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

The voice is deliberately **not** pinned in `fly.toml`: `tac_app.py`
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
   closes, the end-of-call sweep runs a deterministic transcript
   scan; if the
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
`tac_app.py`):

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
  consumes it and bridges it to the brain session by CallSid:
  under TAC the `<Parameter name="brief">` this used to ride in on
  is never surfaced (relay-only sessions expose no
  `customParameters`), so `/voice-outbound` re-parks the brief
  keyed by the call's CallSid and the TAC adapter hands it to
  `brain.Session.setup()` when the session is created — see
  "Agent Connect entrypoint". `brain.py` stores it on the session
  and folds it into the system prompt ("You placed this call
  yourself. Purpose: …"), and the outbound greeting itself opens
  with the purpose. (Implementation note: the form body is still
  parsed by hand, as it always has been.)
- Tests: `python3 test_outbound.py` — auth failure, allowlist
  rejection, missing-secrets 503, brief store set/consume/expiry,
  the CallSid bridge landing the brief on the adapter-built
  session, and a simulated outbound setup frame reaching the
  brain. The Twilio call is stubbed; no real call is ever placed
  in tests.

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
- **The opt-in form (added Dec 27, 2026, brain 2026-12-27.1):**
  there is now a second door into the same desk — the short form
  at https://mtolympusproject.org/opt-in/. The form forwards the
  person's number to the same inbox (jessie@muse.ai), which
  pings Steve's phone; Jessie verifies every request herself,
  adds the number to the list, and confirms. So the twin can
  offer a caller who has not opted in to text them the form
  link itself — the permission slip: it is the one link
  (`optin_form`, in `texting.OPEN_LINKS`) the send path will
  text without an opt-in, because texting it is how a person
  asks to join the list. Every other link still refuses. And
  the loop closes on the way out: texting STOP (or STOPALL,
  UNSUBSCRIBE, CANCEL, END, QUIT) to the twin's number takes
  the number off the list in code (`texting.remove_optin`,
  called from the inbound SMS door in `phonemsg.py`).
- **Call logging + the welcome link (added Dec 28, 2026, brain
  2026-12-28.1):** every answered call now files a call-log
  record in the message store at call end
  (`phonemsg.save_call_log`, source `call-log`: timestamp,
  caller number, caller name when known, duration in seconds,
  one plain line), so a call that leaves no message is still on
  the record the main Jessie polls; the record is bookkeeping,
  never a caller's message, and recall never returns one. And
  the Welcome Aboard page
  (https://mtolympusproject.org/welcome/) joins the link table
  as `welcome`, the second entry in `texting.OPEN_LINKS` —
  textable without an opt-in, and unpromoted: she sends it
  only when a caller asks for it.
- **Karellen's welcome link (added Dec 28, 2026, brain
  2026-12-28.2):** the Welcome from Karellen page
  (https://mtolympusproject.org/welcome-from-karellen/) joins
  the link table as `karellen_welcome`, the third entry in
  `texting.OPEN_LINKS` — textable without an opt-in, and
  unpromoted: she sends it only when a caller asks for more
  about Karellen.
- **A name on every message, and no giggle (added Dec 28,
  2026, brain 2026-12-28.3):** two field problems from
  Steve's Dec 28 proof call, fixed in the brain material.
  Messages were arriving without a caller's name attached,
  and a message Steve cannot put a name to is a message he
  cannot return — so TAKING MESSAGES in `TWIN_BRAIN.md` now
  splits on whether the line knows the caller: a caller whose
  number is not on the opt-in list is asked who is calling
  and the name goes on the message, every time; a caller on
  the list is not asked again — their identity was checked
  through that number, the setup verdict already states the
  name held for it in her instructions for the call, and she
  can tell them who we have them as if they ask. And Steve
  heard the twin giggle at the end of some sentences on the
  proof call and did not need it: the register line in
  `TWIN_SOUL.md` drops its old "Laughing is fine" license and
  states the delivery flat — warm and friendly in a level
  voice, no giggling or laughing at the ends of sentences.
- **Greeted by name (added Dec 28, 2026, brain
  2026-12-28.4):** she already knows who is calling before
  she says hello — the caller's number is checked against
  the opt-in list in code when the call connects
  (`texting.check_optin`, at call setup), and the verdict
  stated in her instructions for the call
  (`brain._optin_line`) carries the name held for that
  number. So a recognized caller is greeted by name:
  `TWIN_BRAIN.md`'s new HOW A CALL OPENS section has her
  open with "Hello, <name>." when the number is on the
  list and a name is on record. An unrecognized caller
  gets the standard greeting, no name — and the
  2026-12-28.3 name rule at message-taking is unchanged.
  No new plumbing: the name was already in her opening
  context; this round tells her to use it.
- **She knows her clients (added Dec 28, 2026, brain
  2026-12-28.5):** the opening of a call is one decision —
  how much does she know about the person calling? Opted-in
  callers are in effect her clients, and recognition scales
  with past interaction. Three parts. (1) *The precedence
  fix:* live test calls on .4 showed her self-introduction
  outranking the greeting — she was introducing herself as
  Steve's assistant to Steve. The introduction lived in
  `TWIN_SOUL.md`, which `brain.py` loads FIRST, ahead of
  the brain; it is now explicitly the unknown-caller
  branch and defers to `TWIN_BRAIN.md`'s HOW A CALL OPENS,
  which states the decision tree and its precedence: a
  recognized client is greeted, not introduced to.
  (2) *The client brief:* for a recognized caller,
  `phonemsg.client_brief` assembles their recent
  interactions (the message store: messages left, texts
  in, earlier calls), the texts actually sent to them
  (`text-sends.jsonl`: links by label, bill links by bill,
  meeting links by committee), and what the record shows
  they asked about — derived only from those recorded
  sends; there is no interests field anywhere and none is
  invented. `brain._system_prompt` carries it beside the
  opt-in line; it is capped at three interactions and
  three sends, snippets clipped, so it stays a few lines
  on every turn — never a growing history dump. A client
  with no history gets no brief: the greeting stands
  alone. (3) *Name quality:* a greeting is only as good
  as the name behind it — opt-in names are derived from
  email, and a handle like "netvisitorjb" is not a name
  she can greet with. `texting.plausible_name` judges the
  recorded name and the setup verdict carries the flag;
  when it fails, `brain._optin_line` states the ask
  instead of a greetable name, and the new
  `save_caller_name` tool writes the name the caller says
  they go by back through `texting.add_optin` — the same
  append the store's `POST /optins` makes — gated on the
  setup verdict (opted in, name implausible), the number
  taken from the verdict, never from the tool input.
- **The familiar name (added Dec 28, 2026, brain
  2026-12-28.6):** .5's greeting used the full recorded
  name — "Hello, Steve Jepperson" — which reads as a
  summons, not a hello. The greeting now uses the
  familiar form, the first name: `texting.familiar_name`
  takes the recorded name's first token, and the
  greeting name stated in HOW A CALL OPENS, in
  `brain._optin_line` and in the client brief's heading
  is "Hello, Steve." The full name stays whole on the
  record and in message attribution; a single-token
  name ("Stephan") is its own familiar form. The
  handle-name ask is framed the same way: she asks what
  name the caller is comfortable being called — the
  name they are familiar with, the one they are
  comfortable sharing — and `save_caller_name` saves
  what they offer.
- **The secretary's trees (added Dec 28, 2026, brain
  2026-12-28.7):** the greeting tree proved the pattern —
  pre-worked handling, decided in advance — and Steve
  asked for the same treatment for the rest of the call.
  `TWIN_BRAIN.md`'s THE SECRETARY'S TREES carries six.
  *The message tree* completes TAKING MESSAGES: urgency
  is asked in plain words, the message is read back —
  name, callback, message — before it is filed, and an
  urgent message is filed urgent (below). *The open-loop
  tree:* when the client brief shows unfinished business
  — a message left, a link sent — she closes the loop
  early in the call, unprompted, from what the brief
  actually shows and never an invented loop. *The
  gatekeeper tree:* a caller fishing for Steve's private
  information — his personal number, address, where he
  is, his calendar, his household — gets a plain decline
  that neither confirms nor denies particulars, plus the
  replacement offer, a message; the line is that what
  Steve has published is public and what he hasn't, she
  doesn't hand out. *The "Steve, please" tree:* he is
  not on this line and she cannot transfer; she branches
  on what the caller needs — a question she can answer,
  something to tell him (a message), or something only
  Steve can do (a message, stated plainly). *The
  spell-back tree:* a name, bill number or callback
  number that won't resolve cleanly is spelled or read
  back for confirmation instead of guessed — a confirmed
  near-miss beats a confident wrong answer — including
  names recorded on messages. *The sign-off tree:* when
  something was agreed or sent, she closes in a sentence
  or two — what was done, what happens next, the
  callback number on record — so the caller hangs up
  knowing where they stand; it never follows the
  caller's own goodbye. One mechanism rides along:
  `save_phone_message` gains an `urgent` input, and
  `phonemsg.save_message` files an urgent record with
  `"urgent": True` on it, so the flag reaches every
  reader of the store; a repeat save that adds urgency
  updates the one record in place.
- **The greeting, in code (added Dec 28, 2026, brain
  2026-12-28.8):** the opening line of an inbound call
  was never the brain's to give. ConversationRelay
  speaks its TwiML `welcomeGreeting` the moment the call
  connects — before the WebSocket session exists and
  before the model's first turn — and in `tac_app.py`
  that greeting was one static string, the standard
  introduction, set once at boot as the TAC channel
  default. The .4/.5/.6 greeting rules instructed the
  model, whose first turn is a reply; two proof calls
  (.4 and .7) heard the introduction play anyway. Now
  `tac_app.inbound_greeting` computes the opening per
  call from the caller's number — the same
  `texting.check_optin` verdict Session.setup runs,
  taken at TwiML time via TAC's `on_inbound_call_twiml`
  hook: recognized with a plausible name → "Hello,
  <familiar name>."; a handle record or a stranger → the
  standard introduction. The brain is told the greeting
  already happened, so exactly one opening occurs.
  Proven at the code path in `test_tac_client.py`
  section 1, not just in prompt text.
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
  dials or texts. Under the TAC entrypoint the auth token also
  validates Twilio's signatures — without it every Twilio request
  is rejected and the entrypoint logs a loud boot warning.
- `TWILIO_API_KEY`, `TWILIO_API_SECRET` — TACConfig's API key pair
  (see "Agent Connect entrypoint"). Not yet provisioned: relay-only
  mode makes no API calls with it, so the dummy fallback carries
  production until the pair is set.
- `MESSAGE_SINK_URL`, `MESSAGE_SINK_TOKEN` — optional forward of each
  saved phone message (not yet set; PythonAnywhere install pending).
- `WELCOME_GREETING` — optional override

Run command: `python3 tac_app.py` (the TAC entrypoint binds
0.0.0.0:$PORT itself)

### Live wiring

- The Twilio number's voice webhook points at
  `https://jessie-relay.fly.dev/voice` — live and verified by test calls.
- PythonAnywhere still runs SMS send/receive and the greeting+voicemail
  flow, which remains the fallback if the relay is unreachable.

## Agent Connect entrypoint (the production entrypoint)

**This service runs on Twilio's Agent Connect SDK.** `tac_app.py`
is the production entrypoint — the Dockerfile's CMD — built on
**Twilio Agent Connect** (`twilio-agent-connect[server]==2.7.0`,
pinned in `requirements.txt`) in ConversationRelay-only mode. It
was spike-verified on Dec 8, 2026 as an alternate entrypoint and
promoted to production the same night, at Steve's direction: the
point was never to prove the twin could work *without* the SDK —
the SDK is what serves the calls.

**What served before:** `app.py`, a hand-rolled ConversationRelay
service (FastAPI plus a manual WebSocket loop) that carried the
twin from Nov 30 to Dec 8, 2026. It is still in this repo for
reference and rollback, but it is **not in the Docker image
anymore**; rolling back means restoring it to the Dockerfile COPY
list and CMD and redeploying.

How the work splits under TAC:

- **TAC owns the transport** — the `/voice` TwiML webhook (the
  path is unchanged, so the Twilio number's webhook configuration
  never had to move), the `/ws` ConversationRelay socket, the
  ConversationRelay action callback, and the call-event routes —
  and it validates Twilio's signature on every one of its routes.
  The hand-rolled `app.py` validated nothing.
- **The brain stays ours, unmodified** — `brain.py`, `tools.py`,
  `phonemsg.py`, `sweep.py`, `texting.py`, and the two prompt
  files. The adapter is TAC's `on_message_ready` callback plus
  DTMF and teardown handlers; it hands `brain.Session.setup()` the
  same dict `app.py` handed it, so the opt-in gate, the tool loop
  (including caller recall), message saving, the end-of-call
  sweep, and the deterministic hang-up all behave identically.
  Two inherited differences, both documented in `tac_app.py`:
  the opt-in gate runs at the first turn rather than on the setup
  frame (TAC creates its session lazily; nothing is said before
  it either way, since the greeting is TwiML-side), and Twilio
  `error` frames are debug-skipped by TAC's socket loop rather
  than logged-and-ended as `app.py` did — a small diagnostic
  visibility loss, accepted knowingly.
- **Our operational endpoints live on the same FastAPI app**,
  which TAC's server adopts: `/health`, `/messages`, `/optins`,
  `/call-me`, `/voice-outbound`, with the same handlers and the
  same `PHONE_MSG_TOKEN` checks `app.py` served. TAC's signature
  validation covers TAC's routes only; these keep their token
  auth, exactly as before.

**Outbound, and the brief bridge.** Outbound dialing never moved:
`/call-me` still places the call through `outbound.py`'s Twilio
REST call, pointed at `/voice-outbound` on this same service. The
one real adaptation is the brief. Under `app.py` it rode into the
session as a ConversationRelay `<Parameter>` (the setup frame's
`customParameters`); TAC's relay-only session never surfaces
custom parameters, so the brief takes a bridge instead:
`/voice-outbound` consumes the parked brief from `outbound.py`
exactly as before, then re-parks it keyed by the call's
**CallSid** — which Twilio includes in the `/voice-outbound`
request, and which is also the TAC conversation_id in relay-only
mode. When the adapter creates the brain session for that
CallSid, it hands the brief to `Session.setup()` in
`customParameters`, so the brain's outbound framing, its
system-prompt brief, and its opt-in gate on the dialed number are
unchanged. `test_outbound.py` covers the bridge end to end.

**Credentials.** TACConfig requires an account SID, an auth
token, and an API key pair (`TWILIO_API_KEY` /
`TWILIO_API_SECRET`). The auth token is load-bearing in a new
way: TAC validates Twilio signatures with it, so the existing
`TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` Fly secrets must be
set or every Twilio request is rejected (the entrypoint logs a
loud warning at boot in that case). The API key pair is
shape-only in relay-only mode — TAC makes no Twilio API calls at
startup — so unset values fall back to dummy values and calls
still work; provision the real pair as Fly secrets when
convenient. TAC's telemetry is **disabled**
(`TAC_ANALYTICS_DISABLED=true`, set in the entrypoint) as a
deliberate decision: by default TAC reports Segment usage events
including the account SID, and we never opted into that.

**Verification.** The full suite passes against this entrypoint:
the existing suites, caller recall exercised *through* the TAC
path (the Stefan scenario, `test_tac_client.py`), the outbound
bridge (`test_outbound.py`), a signed in-process run and a real
boot over a real signed WebSocket (`test_tac_client.py`,
`test_tac_socket.py`), and an image simulation — only the
Dockerfile-listed files in a clean directory, a fresh install
from `requirements.txt`, then boot, `/health`, a signed TwiML
request, and a signed WebSocket conversation ending in the
farewell end frame.

**The one remaining live check.** TAC sends the hang-up end
frame immediately after the goodbye text; `app.py` waited at
speaking pace (~1.5–8 s) so the goodbye line finished playing
first. Whether ConversationRelay finishes speaking before
honoring `end` can only be settled on a real call. This
entrypoint goes live with Steve's next `flyctl deploy` (until
that deploy lands, the phone line still runs the `app.py` build
deployed earlier on Dec 8); the check after it is one call —
say goodbye, and listen for whether the full goodbye line plays
before the call drops.

Run it locally (demo brain; the socket test's token must match
the one the server booted with):

```
PORT=8911 TWILIO_AUTH_TOKEN=test-socket-token-not-real python3 tac_app.py
python3 test_tac_socket.py
```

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
  it unchanged (the TAC adapter needed no new code). It shipped to
  the live line under `app.py` the same evening — Steve deployed
  it and the Stefan test passed against the real number: Stefan
  left a message, hung up, called back from the same number, and
  she read it back. Under the TAC entrypoint the same tool runs
  unchanged, exercised through the TAC path in
  `test_tac_client.py`. See "Phone messages", step 5.

- **Dec 8, 2026 (late) — Agent Connect is the production
  entrypoint.** At Steve's direction the spike was promoted:
  `tac_app.py` is now the Dockerfile's CMD, `app.py` leaves the
  image (it stays in the repo as the legacy entrypoint),
  `twilio-agent-connect[server]==2.7.0` is pinned in
  requirements, the operational endpoints moved onto the TAC
  server's app unchanged, and the outbound brief gap closed with
  the CallSid bridge. Full suite + image simulation pass against
  the shipped tree. It goes live with Steve's next pull +
  `flyctl deploy` from his PC; until then the line runs the
  `app.py` build from earlier in the evening. See "Agent Connect
  entrypoint" below.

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

- The TAC entrypoint goes live with Steve's next pull +
  `flyctl deploy` from his PC. One live check rides on that
  deploy: the hang-up end-frame timing (see "Agent Connect
  entrypoint") — say goodbye on a real call and confirm the full
  goodbye line plays before the call drops.
- `TWILIO_API_KEY` / `TWILIO_API_SECRET` Fly secrets are not yet
  provisioned. Relay-only TAC makes no API calls with them (the
  dummy fallback is carrying the config), so this is hygiene, not
  a blocker.
- PythonAnywhere message forwarder install (Steve-side; see "Phone
  messages") — until then the relay's own store + `GET /messages` is
  the one live read path for phone messages, and `MESSAGE_SINK_URL`
  stays unset.
- Interrupt handling: under TAC an interrupt cancels the
  in-flight turn (SDK behavior); the brain itself queues nothing.
- Post-hackathon, TAC is also the route to unified voice +
  messaging channels and Conversation Memory (the orchestrated
  mode this entrypoint deliberately does not enable yet).

## License

MIT — see [LICENSE](LICENSE). Copyright Steve Jepperson.
