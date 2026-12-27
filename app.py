"""Jessie ConversationRelay service.

Endpoints:
- GET  /health  -> liveness probe for the host.
- POST /voice   -> TwiML for Twilio's voice webhook: <Connect> a
                   ConversationRelay session to wss://<host>/ws, with the
                   existing voicemail flow as the fallback if the relay
                   connection fails (Twilio falls back to the next verb in
                   the document only on Connect failure when a fallback
                   URL is configured on the number; the <Dial>-style
                   fallback here is a <Redirect> target kept simple:
                   operators point the number's fallback webhook at the
                   PythonAnywhere voicemail endpoint).
- POST /call-me -> token-protected: place an OUTBOUND call from
                   Jessie's number to an allowlisted number (see
                   outbound.py). The call's TwiML URL is /voice-outbound.
- GET|POST /voice-outbound -> ConversationRelay TwiML for outbound
                   calls; passes the parked brief to the session as a
                   <Parameter name="brief"> (arrives in the setup frame
                   under customParameters).
- WS   /ws      -> the ConversationRelay protocol endpoint.

ConversationRelay protocol (Twilio -> service, JSON text frames):
  {"type": "setup", "sessionId": ..., "callSid": ..., "from": ..., "to": ...}
  {"type": "prompt", "voicePrompt": "...", "last": true}
  {"type": "interrupt", "utteranceUntilInterrupt": "..."}
  {"type": "dtmf", "digit": "1"}
  {"type": "error", "description": "..."}
Service -> Twilio:
  {"type": "text", "token": "...", "last": true}
  {"type": "end", "handoffData": {...}}   (sent when the caller signs off)
"""

import asyncio
import json
import os
import urllib.parse
from xml.sax.saxutils import quoteattr

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response

from brain import JessieBrain
import outbound
import tools as google_tools
import phonemsg
import texting
import sweep

app = FastAPI(title="jessie-relay")
brain = JessieBrain()

PUBLIC_HOST = os.environ.get("PUBLIC_HOST", "")
WELCOME = os.environ.get(
    "WELCOME_GREETING",
    "Hi, this is Jessie, Steve's assistant. What's on your mind?",
)
# ConversationRelay TTS, configured at startup from the environment:
#   TTS_PROVIDER  (default "Amazon")
#   TTS_VOICE     (default "Danielle-Neural")
# Both are emitted on the <ConversationRelay> element built by
# _relay_twiml (shared by the inbound /voice and outbound
# /voice-outbound paths, so both always speak with the same voice).
# The defaults are the known-good configuration: Amazon Polly
# "Danielle" (neural, en-US, female), Steve's established TTS voice.
# Production overrides live in Fly secrets (NOT fly.toml [env], so
# the voice can be switched or reverted without a code change).
# ElevenLabs form (per Twilio's ConversationRelay voice guide and
# Isa Bell, Twilio, Dec 1 2026): TTS_PROVIDER="ElevenLabs" and
# TTS_VOICE set to the bare ElevenLabs voice ID.
TTS_PROVIDER = os.environ.get("TTS_PROVIDER", "Amazon")
TTS_VOICE = os.environ.get("TTS_VOICE", "Danielle-Neural")


@app.get("/health")
def health():
    return {
        "ok": True,
        "service": "jessie-relay",
        "brain": "model" if brain.api_key else "demo",
        "tools": google_tools.tools_status(),
        "messages": "store-ready" if phonemsg.store_ready() else "store-unavailable",
    }


def _token_error(request: Request):
    """Shared PHONE_MSG_TOKEN check for the protected endpoints
    (/messages, /call-me). Returns a JSONResponse error, or None when
    the caller presented the right token — as an
    `Authorization: Bearer <token>` header or `X-Relay-Token` header.
    The token is a Fly secret; the main Jessie holds the only copy.
    """
    expected = os.environ.get("PHONE_MSG_TOKEN", "")
    if not expected:
        return JSONResponse(
            {"ok": False, "error": "endpoint not configured"},
            status_code=503,
        )
    supplied = request.headers.get("x-relay-token", "")
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        supplied = auth[7:]
    if supplied != expected:
        return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
    return None


@app.get("/messages")
def messages(request: Request, n: int = 20):
    """Phone messages the twin has taken for Steve, newest first.

    Protected by the PHONE_MSG_TOKEN secret (Fly secret; the main
    Jessie holds the only copy). Accepts the token as an
    `Authorization: Bearer <token>` header or `X-Relay-Token` header.
    """
    error = _token_error(request)
    if error is not None:
        return error
    return {"ok": True, "messages": phonemsg.read_messages(limit=n)}


@app.get("/optins")
def optins_list(request: Request):
    """The live text opt-in list the twin checks before sending.

    Token-protected like /messages. The main Jessie reads it to show
    Steve exactly who can be texted.
    """
    error = _token_error(request)
    if error is not None:
        return error
    return {"ok": True, "optins": texting.list_optins()}


@app.post("/optins")
async def optins_add(request: Request):
    """Add one verified opt-in. Token-protected like /messages.

    JSON body: {"name": "...", "number": "+1...", "source": "..."}.
    Only the main Jessie calls this, after verifying a consent email
    to jessie@muse.ai. No redeploy needed: the twin's next check
    sees the new entry.
    """
    error = _token_error(request)
    if error is not None:
        return error
    body = await request.json()
    entry = texting.add_optin(
        str(body.get("name", "")).strip(),
        str(body.get("number", "")).strip(),
        str(body.get("source", "")).strip(),
    )
    if entry is None:
        return JSONResponse(
            {"ok": False, "error": "name and number required"}, status_code=400
        )
    return {"ok": True, "optin": entry}


@app.post("/sms")
async def inbound_sms(request: Request):
    """Inbound SMS door (Dec 20, 2026) — the rollback entrypoint's
    copy of tac_app.py's route; keep the two in step. Twilio posts
    every text sent to Jessie's number here (the number's
    Messaging webhook points at https://jessie-relay.fly.dev/sms).
    The text is filed in the phone-message store via
    phonemsg.save_inbound_sms (source="inbound-sms") and the
    answer is an EMPTY TwiML <Response> — no auto-reply, ever; a
    human reads these and Steve approves any response. The empty
    TwiML is returned even when the save fails (logged), so
    Twilio does not retry and double-file. No token check (Twilio
    cannot present one); STOP / START / HELP are never answered
    — Twilio's own opt-out handling at its layer is unchanged —
    and since Dec 27, 2026 (brain 2026-12-27.1) a stop keyword
    also takes the sender's number off the relay's own opt-in
    list, inside phonemsg.save_inbound_sms (texting.remove_optin).
    """
    params = {}
    try:
        raw = (await request.body()).decode("utf-8", "replace")
        for key, values in urllib.parse.parse_qs(raw).items():
            if values:
                params[key] = values[0]
    except Exception:  # noqa: BLE001 - a bad body must not break the door
        params = {}
    try:
        result = phonemsg.save_inbound_sms(
            params.get("From", ""),
            params.get("Body", ""),
            params.get("MessageSid", ""),
        )
        if not result.get("ok"):
            print(
                f"inbound sms not saved: {result.get('error')}", flush=True
            )
    except Exception as exc:  # noqa: BLE001 - the door must always answer Twilio
        print(f"inbound sms handler failed: {exc}", flush=True)
    return Response(
        content='<?xml version="1.0" encoding="UTF-8"?>\n<Response></Response>',
        media_type="text/xml",
    )


def _relay_twiml(host, greeting, brief=""):
    """ConversationRelay TwiML. With a brief (outbound calls), it
    rides as a <Parameter> child of <ConversationRelay> and arrives
    in the WebSocket setup frame under customParameters. All
    attribute values are XML-escaped via quoteattr."""
    parameter = ""
    if brief:
        parameter = (
            "\n      <Parameter name=\"brief\" value="
            + quoteattr(brief)
            + " />"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        "  <Connect>\n"
        f"    <ConversationRelay url=\"wss://{host}/ws\" "
        f"welcomeGreeting={quoteattr(greeting)} "
        f'ttsProvider="{TTS_PROVIDER}" voice="{TTS_VOICE}">'
        f"{parameter}\n"
        "    </ConversationRelay>\n"
        "  </Connect>\n"
        "</Response>"
    )


@app.post("/voice")
async def voice(request: Request):
    host = PUBLIC_HOST or request.url.hostname or ""
    return Response(
        content=_relay_twiml(host, WELCOME), media_type="text/xml"
    )


@app.post("/call-me")
async def call_me(request: Request):
    """Place an outbound call from Jessie's number.

    Token-protected like /messages. JSON body:
    {"to": "+1...", "brief": "why she's calling"} (brief optional).

    Safety: only ALLOWED_CALL_NUMBERS (env; default Steve's mobile
    only) may be dialed — anything else is a 403 before Twilio is
    touched. Without TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN (Fly
    secrets) the endpoint answers 503, so it is safe to deploy
    before the secrets exist. The brief is parked in outbound.py's
    store for /voice-outbound to consume when Twilio fetches it,
    and — on success — under the returned CallSid as well, for the
    TAC adapter's CallSid bridge (see outbound.py).
    """
    error = _token_error(request)
    if error is not None:
        return error
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001 - a non-JSON body is a client error
        body = {}
    if not isinstance(body, dict):
        body = {}
    to = outbound.normalize_number(str(body.get("to", "")))
    brief = str(body.get("brief", "") or "").strip()
    if not to:
        return JSONResponse(
            {"ok": False, "error": "missing 'to' number"}, status_code=400
        )
    if not outbound.is_allowed(to):
        return JSONResponse(
            {"ok": False, "error": "number not on the call allowlist"},
            status_code=403,
        )
    if not outbound.configured():
        return JSONResponse(
            {"ok": False, "error": "twilio credentials not configured"},
            status_code=503,
        )
    host = PUBLIC_HOST or request.url.hostname or ""
    # Park the brief BEFORE placing the call: Twilio fetches the
    # TwiML URL as the call connects, and it must find the brief.
    outbound.store_brief(to, brief)
    status, data = await asyncio.to_thread(
        outbound.create_call, to, f"https://{host}/voice-outbound"
    )
    if status >= 400 or not data.get("sid"):
        outbound.drop_brief(to)
        return JSONResponse(
            {
                "ok": False,
                "error": data.get("message", "Twilio could not place the call"),
                "twilio_status": status,
            },
            status_code=502,
        )
    # ALSO park the brief under the CallSid Twilio just handed back
    # (the CallSid bridge): the TAC adapter (tac_app.py) never
    # fetches /voice-outbound, so the number-keyed parking above is
    # invisible to it — but it knows the call's SID when it builds
    # the brain session, and consumes the brief from this store.
    if brief:
        outbound.store_brief_for_sid(data.get("sid"), brief)
    return {
        "ok": True,
        "call_sid": data.get("sid"),
        "status": data.get("status"),
        "to": to,
        "from": outbound.from_number(),
    }


@app.api_route("/voice-outbound", methods=["GET", "POST"])
async def voice_outbound(request: Request):
    """ConversationRelay TwiML for OUTBOUND calls.

    Twilio requests this URL (form fields on POST, query on GET)
    when the placed call connects; the callee number is `To`.
    Consumes the brief /call-me parked for that number and passes
    it to the session as a <Parameter>. The greeting says she's the
    one calling; with a brief, her first brain reply opens with the
    purpose (see brain.Session.setup / JessieBrain._system_prompt).
    """
    host = PUBLIC_HOST or request.url.hostname or ""
    params = dict(request.query_params)
    if request.method == "POST":
        # Parse the form body by hand: Starlette's form parser needs
        # the python-multipart package, which is NOT in
        # requirements.txt — relying on it would silently drop the
        # brief in production. Twilio posts plain form-urlencoded.
        try:
            raw = (await request.body()).decode("utf-8", "replace")
            for key, values in urllib.parse.parse_qs(raw).items():
                if values:
                    params[key] = values[0]
        except Exception:  # noqa: BLE001 - body parse must not break the call
            pass
    brief = outbound.consume_brief(params.get("To", ""))
    greeting = "Hi, this is Jessie, Steve's assistant. I hope it's a good moment — I'm the one calling you this time."
    if brief:
        short = brief if len(brief) <= 120 else brief[:117].rstrip() + "…"
        greeting = (
            "Hi, this is Jessie, Steve's assistant — calling about "
            + short
        )
    return Response(
        content=_relay_twiml(host, greeting, brief), media_type="text/xml"
    )


@app.websocket("/ws")
async def relay(websocket: WebSocket):
    await websocket.accept()
    session = brain.new_session()
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            kind = msg.get("type")
            if kind == "setup":
                session.setup(msg)
            elif kind == "prompt":
                # Twilio streams partial prompts; answer only the final one.
                if msg.get("last"):
                    reply = await brain.reply(session, msg.get("voicePrompt", ""))
                    await websocket.send_text(
                        json.dumps({"type": "text", "token": reply, "last": True})
                    )
                    if getattr(session, "end_call", False):
                        # Caller signed off (brain set end_call
                        # deterministically in brain.reply). Give the
                        # goodbye line time to play out — roughly
                        # speaking pace, floored and capped — then end
                        # the session. Until Dec 8, 2026 this frame
                        # was never sent: Jessie said goodbye and the
                        # line stayed open until the caller hung up.
                        await asyncio.sleep(min(1.5 + len(reply) / 14.0, 8.0))
                        await websocket.send_text(
                            json.dumps(
                                {
                                    "type": "end",
                                    "handoffData": json.dumps(
                                        {
                                            "reason": "caller_farewell",
                                            "callSid": session.call_sid,
                                        }
                                    ),
                                }
                            )
                        )
                        print(
                            "relay end frame sent "
                            f"call_sid={session.call_sid} (caller farewell)",
                            flush=True,
                        )
                        break
            elif kind == "interrupt":
                # Caller barged in; nothing queued in this simple relay.
                continue
            elif kind == "dtmf":
                digit = msg.get("digit", "")
                reply = await brain.reply(session, f"(pressed {digit})")
                await websocket.send_text(
                    json.dumps({"type": "text", "token": reply, "last": True})
                )
            elif kind == "error":
                # Log Twilio's error description BEFORE dropping the
                # session: until Dec 5, 2026 this frame was swallowed
                # silently, so TTS failures (e.g. error 64112) never
                # reached the Fly logs and had to be dug out of the
                # Twilio console by hand.
                print(
                    "relay error frame "
                    f"call_sid={session.call_sid}: "
                    f"{msg.get('description', '(no description)')}",
                    flush=True,
                )
                break
    except WebSocketDisconnect:
        pass
    finally:
        # End-of-call message sweep (sweep.py): mechanical, runs for
        # EVERY call. If the caller left a message the in-call tool
        # never saved, the sweep saves it from the transcript now —
        # saving no longer depends on the model remembering the tool.
        try:
            outcome = await asyncio.to_thread(sweep.sweep_session, brain, session)
            print(
                f"end-of-call sweep call_sid={session.call_sid} -> {outcome}",
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001 - sweep must never break hang-up
            print(f"end-of-call sweep failed: {exc}", flush=True)


@app.get("/")
def root():
    return JSONResponse({"service": "jessie-relay", "endpoints": ["/health", "/voice", "/ws", "/messages", "/optins", "/sms", "/call-me", "/voice-outbound"]})
