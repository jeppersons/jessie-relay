"""Jessie ConversationRelay service — Twilio Agent Connect entrypoint.

This is the production entrypoint (Dockerfile CMD). Since Dec 8,
2026 the twin's calls are served by Twilio Agent Connect (TAC,
twilio-agent-connect[server]==2.7.0) in ConversationRelay-only
mode; before that, app.py served them with a hand-rolled
ConversationRelay loop (app.py is still in the repo as the legacy
entrypoint — it is NOT in the Docker image anymore; rolling back
means restoring it to the Dockerfile COPY list and CMD).

How the work splits:

- TAC owns the transport: the /voice TwiML webhook, the /ws
  ConversationRelay socket, the ConversationRelay action callback
  and the call-event routes (TACFastAPIServer). TAC also validates
  Twilio's signature on every one of its routes — the hand-rolled
  app.py validated nothing.
- JessieBrain owns everything she says and does: the system prompt
  (TWIN_SOUL.md + TWIN_BRAIN.md), the tools (tools.py), the mailbox
  (phonemsg.py, including caller recall), and the deterministic
  opt-in gate, which still runs inside brain.Session.setup — the
  adapter only has to hand setup() the same dict app.py handed it.
- Our operational endpoints live on the same FastAPI app (TAC's
  server adopts it): /health, /messages, /optins, /sms, /call-me,
  /voice-outbound. They are the same handlers app.py served,
  moved, with their PHONE_MSG_TOKEN checks unchanged. TAC's
  signature validation applies to TAC's routes only; these keep
  their own token auth, exactly as before. The one exception is
  /sms (added Dec 20, 2026): Twilio's inbound-text webhook cannot
  present our token, so it carries none — see its handler.

One thing the brain does NOT own: the first line of an inbound
call. ConversationRelay speaks its TwiML welcomeGreeting itself,
the moment the call connects — before the WebSocket session
exists and before the brain has run at all — so no instruction
in TWIN_BRAIN.md or TWIN_SOUL.md can ever choose that line; the
brain's first turn is a reply to the caller, never the opening.
Brains .4 through .7 tried to fix the greeting in the prompt,
and two proof calls (Dec 28, 2026, on .4 and on .7) heard the
standard introduction play anyway. Since brain 2026-12-28.8 the
greeting is chosen here, in code, per call: TAC's
on_inbound_call_twiml hook runs the same opt-in check on the
number in the /voice webhook that Session.setup runs moments
later, and returns that caller's greeting (inbound_greeting,
below). The brain is told what was already said, so exactly one
opening happens.

The one real adaptation is OUTBOUND. app.py delivered the
/call-me brief to the brain as a ConversationRelay <Parameter>:
it arrived in the setup frame's customParameters. TAC's
relay-only session never surfaces customParameters, so the brief
takes a bridge instead: /voice-outbound still consumes the parked
brief from outbound.py (keyed by callee number, one use), then
re-parks it keyed by the call's CallSid — which Twilio includes
in the /voice-outbound request and which is also the TAC
conversation_id in relay-only mode. When TAC creates the session
for that CallSid, the adapter picks the brief up and hands it to
Session.setup in customParameters, exactly as the old setup frame
did — so the brain's outbound framing, its system-prompt brief,
and its opt-in gate on the dialed number all behave identically.
Outbound dialing itself never moved: /call-me still places the
call through outbound.py's Twilio REST call, pointed at
/voice-outbound on this same service.

Credentials: TACConfig wants an account SID, auth token, and an
API key pair. The auth token is load-bearing — TAC validates
Twilio signatures with it, so without the real TWILIO_AUTH_TOKEN
secret every Twilio request is rejected. The API key pair
(TWILIO_API_KEY / TWILIO_API_SECRET Fly secrets) is only required
by TACConfig's shape: relay-only mode makes no Twilio API calls
at startup, so unset values fall back to dummies (with a startup
warning) and calls still work. TAC analytics are disabled
(TAC_ANALYTICS_DISABLED) — the dummy account SID must never be
reported to Segment, and we never opted into the telemetry.
"""

import asyncio
import json
import os
import time
import urllib.parse
from xml.sax.saxutils import quoteattr

# Deliberate decision, not an inherited default (see module
# docstring): TAC reports Segment usage events including the
# account SID unless this is set.
os.environ.setdefault("TAC_ANALYTICS_DISABLED", "true")

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from brain import JessieBrain
import outbound
import tools as google_tools
import phonemsg
import texting
import sweep

from tac import TAC, TACConfig
from tac.channels.voice import ConversationRelayProviderConfig, VoiceChannel
from tac.models.handoff import PendingHandoffData
from tac.models.voice import VoiceTwiMLOptionsConversationRelay
from tac.server import TACFastAPIServer
from tac.server.config import TACServerConfig

PORT = int(os.environ.get("PORT", "8080"))
# Public host Twilio reaches us at. fly.toml [env] sets PUBLIC_HOST
# for production; TAC_PUBLIC_DOMAIN overrides it for TAC's derived
# URLs; the local default keeps a laptop boot self-consistent.
PUBLIC_HOST = os.environ.get("PUBLIC_HOST", "")
PUBLIC_DOMAIN = (
    os.environ.get("TAC_PUBLIC_DOMAIN", "") or PUBLIC_HOST or f"127.0.0.1:{PORT}"
)
# The STANDARD introduction. Since brain 2026-12-28.8 this is
# only one branch of the inbound greeting — the one for a caller
# the line does not know, or whose recorded name is a handle it
# cannot greet with (see inbound_greeting). It stays the TAC
# channel default below as the fallback layer: any inbound call
# whose per-call greeting computation somehow does not run still
# opens with exactly this, as every call did before .8.
WELCOME = os.environ.get(
    "WELCOME_GREETING",
    "Hi, this is Jessie, Steve's assistant. What's on your mind?",
)
# ConversationRelay TTS, configured at startup from the environment
# — same contract as app.py: TTS_PROVIDER (default "Amazon") and
# TTS_VOICE (default "Danielle-Neural"); production overrides are
# Fly secrets, so the voice can change without a code change.
TTS_PROVIDER = os.environ.get("TTS_PROVIDER", "Amazon")
TTS_VOICE = os.environ.get("TTS_VOICE", "Danielle-Neural")
# Jessie's own Twilio number (also the From on outbound calls).
TWIN_NUMBER = outbound.from_number()

# Dummy fallbacks, used ONLY when the real env values are unset.
# Relay-only TAC makes no Twilio API calls at startup, so dummies
# cannot reach Twilio — but see the auth-token warning below.
_DUMMY_SID = "ACdummy0000000000000000000000000000"
_DUMMY_TOKEN = "dummy-auth-token-not-real"
_DUMMY_KEY = "SKdummy0000000000000000000000000000"
_DUMMY_SECRET = "dummy-api-secret-not-real"

ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID", "") or _DUMMY_SID
AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "") or _DUMMY_TOKEN
API_KEY = os.environ.get("TWILIO_API_KEY", "") or _DUMMY_KEY
API_SECRET = os.environ.get("TWILIO_API_SECRET", "") or _DUMMY_SECRET
if AUTH_TOKEN == _DUMMY_TOKEN:
    # TAC validates every Twilio webhook and the /ws upgrade
    # against this token. With the dummy in place, ALL real Twilio
    # traffic is rejected — the service is up but the phone line
    # is dead. Shout about it in the boot log.
    print(
        "WARNING: TWILIO_AUTH_TOKEN is not set — TAC will reject "
        "every Twilio request (signature validation). Inbound and "
        "outbound calls cannot work until the secret exists.",
        flush=True,
    )
if API_KEY == _DUMMY_KEY:
    print(
        "note: TWILIO_API_KEY / TWILIO_API_SECRET not set — running "
        "with dummy values (fine in relay-only mode: TAC makes no "
        "API calls at startup).",
        flush=True,
    )

config = TACConfig(
    account_sid=ACCOUNT_SID,
    auth_token=AUTH_TOKEN,
    api_key=API_KEY,
    api_secret=API_SECRET,
    phone_number=TWIN_NUMBER,
    voice_public_domain=PUBLIC_DOMAIN,
    # conversation_configuration_id deliberately omitted:
    # ConversationRelay-only mode.
)

tac = TAC(config)
assert not tac.is_orchestrator_enabled(), "relay-only mode required"

brain = JessieBrain()
_brain_sessions = {}  # TAC conversation_id (== call SID, relay-only) -> brain.Session

# -- the outbound brief bridge -------------------------------------------
# call_sid -> (brief, parked-at monotonic timestamp). Written by
# /voice-outbound, consumed once by _brain_session_for. Entries die
# after outbound.BRIEF_TTL_SECONDS, same as the number-keyed store.
_outbound_bridges = {}


def _park_outbound(call_sid, brief):
    if call_sid:
        _outbound_bridges[call_sid] = ((brief or "").strip(), time.monotonic())


def _take_outbound(call_sid):
    """Pop the bridged brief for this call. Returns None when the
    call is not one of ours (inbound), else the brief — possibly
    empty (an outbound call placed without a brief is still an
    outbound call, and the session must be framed as one)."""
    entry = _outbound_bridges.pop(call_sid, None)
    if entry is None:
        return None
    brief, parked_at = entry
    if time.monotonic() - parked_at > outbound.BRIEF_TTL_SECONDS:
        return ""
    return brief


def _brain_session_for(context):
    """The brain Session for a TAC conversation, created lazily on
    its first turn (TAC itself creates its session lazily, at the
    first prompt/DTMF — there is no setup-time hook in relay-only
    mode). Creating it runs brain.Session.setup, which is where the
    deterministic opt-in gate lives: the adapter's only job is to
    pass setup() the same frame dict app.py passed.

    Direction framing matches the raw ConversationRelay setup frame
    app.py consumed: TAC's author_info.address is the CUSTOMER's
    number (the caller on inbound; the dialed number on outbound —
    TAC derives it from the setup frame's direction). For an
    outbound call (a bridged brief exists for this CallSid) the
    frame is from=TWIN_NUMBER, to=customer, with the brief in
    customParameters; for inbound it is from=customer,
    to=TWIN_NUMBER, no parameters.
    """
    bs = _brain_sessions.get(context.conversation_id)
    if bs is None:
        bs = brain.new_session()
        customer = context.author_info.address if context.author_info else None
        call_sid = context.call_sid or context.conversation_id
        brief = _take_outbound(call_sid)
        if brief is not None:
            setup = {
                "callSid": call_sid,
                "from": TWIN_NUMBER,
                "to": customer,
                "customParameters": {"brief": brief},
            }
        else:
            setup = {
                "callSid": call_sid,
                "from": customer,
                "to": TWIN_NUMBER,
                "customParameters": {},
            }
        bs.setup(setup)
        _brain_sessions[context.conversation_id] = bs
    return bs


async def _on_message_ready(message, context, memory):
    """One caller turn -> one JessieBrain reply. Returning the string
    makes TAC send {"type": "text", "token": reply, "last": true} —
    the exact frame app.py sent by hand."""
    bs = _brain_session_for(context)
    reply = await brain.reply(bs, message)
    if bs.end_call:
        # Caller signed off (brain set end_call deterministically).
        # TAC sends session.pending_handoff_data as the WS "end"
        # message immediately after this reply is delivered — the
        # same {"type": "end", "handoffData": "<json string>"} shape
        # app.py built manually. Difference vs app.py: no
        # speaking-pace delay before the end frame. Whether
        # ConversationRelay finishes speaking the goodbye before
        # honoring "end" can only be settled by a live call — it is
        # the one behavior this entrypoint still owes a real-phone
        # verification (see README).
        context.pending_handoff_data = PendingHandoffData(
            handoffData=json.dumps(
                {"reason": "caller_farewell", "callSid": bs.call_sid}
            )
        )
    return reply


tac.on_message_ready(_on_message_ready)


async def _on_dtmf(event):
    """Mirror app.py's DTMF handling: the keypress becomes a brain
    turn ('(pressed N)') and the reply is spoken. TAC delivers DTMF
    through this handler instead of the prompt path, so the reply
    goes back through send_response explicitly.

    This handler only ever fires because the TwiML carries
    dtmfDetection="true" (the channel defaults below, brain
    2027-01-01.2): the attribute defaults to false at Twilio, and
    without it Twilio sends no dtmf messages at all — the state
    this service ran in from the keypad PIN's first build (Dec 30,
    2026) until the Jan 1, 2027 proof calls exposed it. The
    simulated-client tests inject dtmf frames themselves, so they
    passed the whole time; test_tac_dtmf.py now pins the served
    TwiML as well."""
    if event.session is None or event.conversation_id is None:
        return
    bs = _brain_session_for(event.session)
    reply = await brain.reply(bs, f"(pressed {event.digit})")
    await voice_channel.send_response(event.conversation_id, reply)


async def _sweep_once(context):
    """End-of-call sweep, exactly as app.py's finally block ran it.
    Registered on BOTH teardown hooks TAC fires in relay-only mode;
    the pop makes whichever runs second a no-op."""
    bs = _brain_sessions.pop(context.conversation_id, None)
    if bs is None:
        return
    try:
        outcome = await asyncio.to_thread(sweep.sweep_session, brain, bs)
        print(
            f"tac end-of-call sweep call_sid={bs.call_sid} -> {outcome}",
            flush=True,
        )
    except Exception as exc:  # noqa: BLE001 - sweep must never break hang-up
        print(f"tac end-of-call sweep failed: {exc}", flush=True)


# -- our operational endpoints -------------------------------------------
# The same handlers app.py served, on a FastAPI app TAC's server
# adopts below. TAC registers its own routes (/voice, /ws,
# /conversation-relay-callback, /twilio/call-events/*, /webhook)
# onto this app; nothing here re-registers them.

ops_app = FastAPI(title="jessie-relay")


@ops_app.get("/health")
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
    (/messages, /optins, /call-me). Returns a JSONResponse error,
    or None when the caller presented the right token — as an
    `Authorization: Bearer <token>` header or `X-Relay-Token`
    header. The token is a Fly secret; the main Jessie holds the
    only copy."""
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


@ops_app.get("/messages")
def messages(request: Request, n: int = 20):
    """Phone messages the twin has taken for Steve, newest first.
    Protected by the PHONE_MSG_TOKEN secret."""
    error = _token_error(request)
    if error is not None:
        return error
    return {"ok": True, "messages": phonemsg.read_messages(limit=n)}


@ops_app.get("/optins")
def optins_list(request: Request):
    """The live text opt-in list the twin checks before sending.
    Token-protected like /messages."""
    error = _token_error(request)
    if error is not None:
        return error
    return {"ok": True, "optins": texting.list_optins()}


@ops_app.post("/optins")
async def optins_add(request: Request):
    """Add one verified opt-in. Token-protected like /messages.

    JSON body: {"name": "...", "number": "+1...", "source": "..."}.
    Only the main Jessie calls this, after verifying a consent
    email to jessie@muse.ai. No redeploy needed: the twin's next
    check sees the new entry.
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


@ops_app.post("/sms")
async def inbound_sms(request: Request):
    """Inbound SMS door (Dec 20, 2026). Twilio posts every text
    sent to Jessie's number here — the number's Messaging webhook
    must point at https://jessie-relay.fly.dev/sms (one console
    step at deploy time; see this patch's DEPLOY-NOTES). Until
    now the relay had no inbound SMS route at all, so texts to
    the number — including the natural reply to one of her own
    outbound link texts — went nowhere.

    The text is filed in the phone-message store via
    phonemsg.save_inbound_sms (source="inbound-sms"), where the
    main Jessie's GET /messages poll picks it up like any voice
    message. The answer to Twilio is an EMPTY TwiML <Response>:
    no auto-reply, ever — a human reads these, and Steve approves
    any response. The empty TwiML is returned even when the save
    fails (the failure is logged): a 5xx would make Twilio retry
    the webhook and could file the same text twice.

    No token check: Twilio cannot present our PHONE_MSG_TOKEN,
    and TAC's signature validation covers TAC's routes only, not
    these ops routes — the same posture as the rest of this
    surface. The worst a spoofed POST can do is file a junk
    record a human will read. STOP / START / HELP are never
    ANSWERED here — the empty TwiML is the whole reply — and
    Twilio's own opt-out handling at its layer is unchanged;
    outbound sends to an opted-out number stay blocked there
    regardless of what lands in the store. One addition (Dec 27,
    2026, brain 2026-12-27.1): a stop keyword is also acted on
    inside phonemsg.save_inbound_sms, which takes the sender's
    number off the relay's OWN opt-in list (texting.
    remove_optin), so the list and Twilio's layer agree.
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


def _relay_twiml(host, greeting):
    """ConversationRelay TwiML for OUTBOUND calls, pointing at
    TAC's /ws socket on this same service. Identical in shape to
    what app.py emitted, minus the brief <Parameter>: TAC's
    relay-only session would never surface it, so the brief rides
    the CallSid bridge instead (see the module docstring). All
    attribute values are XML-escaped via quoteattr."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        "  <Connect>\n"
        f"    <ConversationRelay url=\"wss://{host}/ws\" "
        f"welcomeGreeting={quoteattr(greeting)} "
        # dtmfDetection="true" (brain 2027-01-01.2): without it
        # Twilio sends no dtmf messages and the keypad PIN can
        # never reach the brain — see _on_dtmf. The inbound side
        # gets the same attribute from the channel defaults.
        'dtmfDetection="true" '
        f'ttsProvider="{TTS_PROVIDER}" voice="{TTS_VOICE}">'
        "\n"
        "    </ConversationRelay>\n"
        "  </Connect>\n"
        "</Response>"
    )


@ops_app.post("/call-me")
async def call_me(request: Request):
    """Place an outbound call from Jessie's number.

    Token-protected like /messages. JSON body:
    {"to": "+1...", "brief": "why she's calling"} (brief optional).

    Safety: only ALLOWED_CALL_NUMBERS (env; default Steve's mobile
    only) may be dialed — anything else is a 403 before Twilio is
    touched. Without TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN (Fly
    secrets) the endpoint answers 503, so it is safe to deploy
    before the secrets exist. The brief is parked in outbound.py's
    store for /voice-outbound to consume when Twilio fetches it.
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
    return {
        "ok": True,
        "call_sid": data.get("sid"),
        "status": data.get("status"),
        "to": to,
        "from": outbound.from_number(),
    }


@ops_app.api_route("/voice-outbound", methods=["GET", "POST"])
async def voice_outbound(request: Request):
    """ConversationRelay TwiML for OUTBOUND calls.

    Twilio requests this URL (form fields on POST, query on GET)
    when the placed call connects; the callee number is `To` and
    the call's SID is `CallSid`. Consumes the brief /call-me parked
    for that number and bridges it to the coming TAC session by
    CallSid (see the module docstring). The greeting says she's the
    one calling; with a brief, her first brain reply opens with the
    purpose (see brain.Session.setup / JessieBrain._system_prompt).
    """
    host = PUBLIC_HOST or request.url.hostname or ""
    params = dict(request.query_params)
    if request.method == "POST":
        # Parse the form body by hand: relying on Starlette's form
        # parser is possible NOW (TAC's [server] extra brings
        # python-multipart), but the hand parse is what production
        # has always run — keep it rather than change two things at
        # once. Twilio posts plain form-urlencoded.
        try:
            raw = (await request.body()).decode("utf-8", "replace")
            for key, values in urllib.parse.parse_qs(raw).items():
                if values:
                    params[key] = values[0]
        except Exception:  # noqa: BLE001 - body parse must not break the call
            pass
    brief = outbound.consume_brief(params.get("To", ""))
    _park_outbound(params.get("CallSid", ""), brief)
    greeting = "Hi, this is Jessie, Steve's assistant. I hope it's a good moment — I'm the one calling you this time."
    if brief:
        short = brief if len(brief) <= 120 else brief[:117].rstrip() + "…"
        greeting = (
            "Hi, this is Jessie, Steve's assistant — calling about "
            + short
        )
    return Response(
        content=_relay_twiml(host, greeting), media_type="text/xml"
    )


@ops_app.get("/")
def root():
    return JSONResponse(
        {
            "service": "jessie-relay",
            "entrypoint": "tac",
            "endpoints": [
                "/health", "/voice", "/ws", "/messages", "/optins",
                "/sms", "/call-me", "/voice-outbound",
            ],
        }
    )


# -- the inbound opening line ----------------------------------------------
# ConversationRelay speaks the TwiML welcomeGreeting the moment
# an inbound call connects, before the /ws session exists — the
# caller hears it before the brain has run a single turn. Until
# brain 2026-12-28.8 that greeting was the static WELCOME above
# for every caller, because TAC's channel default was the only
# layer that ever set it; the greeting rules in TWIN_BRAIN.md
# (.4, .5, .6) instructed a model whose first turn is a REPLY,
# and two proof calls heard the introduction play regardless.
#
# The fix is at this layer: TAC calls the on_inbound_call_twiml
# customizer while building the /voice TwiML — after the webhook
# has named the caller, before Twilio has spoken a word — and
# its welcome_greeting overrides the channel default for that
# call alone. The verdict it needs is the same one
# brain.Session.setup computes at the first prompt:
# texting.check_optin on the caller's number, run here with
# context="voice-twiml" so the greeting decision is in the same
# audit log as every other opt-in decision. Branches, mirroring
# HOW A CALL OPENS:
#   recognized + plausible name -> "Hello, <familiar name>."
#   recognized, name a handle   -> the standard introduction
#     (no handle is ever spoken as a greeting; the
#     comfortable-name ask then happens in conversation, .6)
#   not recognized              -> the standard introduction
# A failure here must never break the call: any exception falls
# back to WELCOME, the greeting every call used before .8.


def inbound_greeting(from_number):
    """The opening line Twilio speaks for one inbound call,
    computed in code from that caller's opt-in verdict."""
    try:
        verdict = texting.check_optin(
            from_number or "", context="voice-twiml"
        )
    except Exception:  # noqa: BLE001 - the greeting must never break the call
        return WELCOME
    if verdict.get("opted_in") and verdict.get("name_plausible"):
        familiar = texting.familiar_name(verdict.get("name") or "")
        if familiar:
            return f"Hello, {familiar}."
    return WELCOME


async def _inbound_twiml_customizer(twiml_request):
    """TAC on_inbound_call_twiml hook: this call's welcome
    greeting, chosen from the number in its /voice webhook.
    Returning only welcome_greeting leaves every other TwiML
    field to the layers below (channel defaults, TAC defaults)."""
    return VoiceTwiMLOptionsConversationRelay(
        welcome_greeting=inbound_greeting(twiml_request.from_number)
    )


# -- TAC wiring ------------------------------------------------------------

voice_channel = VoiceChannel(
    tac,
    config=ConversationRelayProviderConfig(
        default_twiml_options=VoiceTwiMLOptionsConversationRelay(
            welcome_greeting=WELCOME,
            tts_provider=TTS_PROVIDER,
            voice=TTS_VOICE,
            # Keypad delivery (brain 2027-01-01.2, after the
            # Jan 1, 2027 proof calls: the spoken PIN switch
            # fired, the keyed digits never arrived). Twilio
            # only sends dtmf WebSocket messages when the
            # <ConversationRelay> element asks for them —
            # dtmfDetection defaults to false — and no layer
            # had ever set it, under TAC or under app.py
            # before it, so _on_dtmf below was unreachable
            # on live calls while every simulated-client test
            # passed. dtmf_detection=True emits the attribute
            # on every TAC-built TwiML; the per-call greeting
            # customizer overlays only the fields it sets, so
            # this survives it. report_input_during_agent_
            # speech="dtmf": Twilio's default (none, since
            # May 2025) also withholds DTMF events that occur
            # while she is speaking, and keying naturally
            # overlaps the tail of her invitation line; this
            # reports keypad events during speech while
            # leaving speech reporting exactly as it is.
            dtmf_detection=True,
            report_input_during_agent_speech="dtmf",
        )
    ),
)
voice_channel.on_dtmf(_on_dtmf)
voice_channel.on_inbound_call_twiml(_inbound_twiml_customizer)
voice_channel.on_call_ended(_sweep_once)
tac.on_conversation_ended(_sweep_once)

server = TACFastAPIServer(
    tac=tac,
    voice_channel=voice_channel,
    # twiml_path stays /voice so the Twilio number's existing
    # webhook configuration does not have to move.
    config=TACServerConfig(host="0.0.0.0", port=PORT, twiml_path="/voice"),
    app=ops_app,
)
app = server.app

if __name__ == "__main__":
    server.start()
