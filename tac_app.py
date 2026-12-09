"""SPIKE — NOT production code. Do not deploy.

Can the Jessie phone twin run on Twilio Agent Connect (TAC) in
ConversationRelay-only mode, with her existing brain (brain.py)
unchanged? This module is the adapter under test:

- TAC (no conversation_configuration_id => relay-only mode) owns the
  transport: the /twiml webhook, the /ws ConversationRelay socket,
  the action callback, and call-event routes (TACFastAPIServer).
- JessieBrain owns everything she says and does: the system prompt
  (TWIN_SOUL.md + TWIN_BRAIN.md), the tools (tools.py), the mailbox
  (phonemsg.py), and the deterministic opt-in gate, which still runs
  inside brain.Session.setup — the adapter only has to hand setup()
  the same dict app.py hands it today, built from the caller number
  TAC puts on its ConversationSession (author_info.address).
- The deterministic hang-up rides TAC's one native end-frame path:
  when brain.reply sets session.end_call, the adapter sets
  context.pending_handoff_data before returning the reply text, and
  TAC's provider sends {"type": "end", "handoffData": ...} right
  after the goodbye text frame — the same frame shape app.py sends.
- The end-of-call sweep rides VoiceChannel.on_call_ended (fires on
  every teardown in relay-only mode; TAC.on_conversation_ended fires
  too, and the pop-guard below makes the sweep run exactly once).

Dummy Twilio credentials are the defaults: in relay-only mode TAC
makes no Twilio API calls at startup, so nothing here can reach
Twilio. TAC analytics are disabled so the dummy account SID is
never reported to Segment.
"""

import asyncio
import json
import os

os.environ.setdefault("TAC_ANALYTICS_DISABLED", "true")

from brain import JessieBrain
import sweep

from tac import TAC, TACConfig
from tac.channels.voice import ConversationRelayProviderConfig, VoiceChannel
from tac.models.handoff import PendingHandoffData
from tac.models.voice import VoiceTwiMLOptionsConversationRelay
from tac.server import TACFastAPIServer
from tac.server.config import TACServerConfig

WELCOME = os.environ.get(
    "WELCOME_GREETING",
    "Hi, this is Jessie, Steve's assistant. What's on your mind?",
)
# Same TTS defaults as app.py (production overrides are Fly secrets).
TTS_PROVIDER = os.environ.get("TTS_PROVIDER", "Amazon")
TTS_VOICE = os.environ.get("TTS_VOICE", "Danielle-Neural")
TWIN_NUMBER = "+13853816262"
PUBLIC_DOMAIN = os.environ.get("TAC_PUBLIC_DOMAIN", "127.0.0.1:8911")

config = TACConfig(
    account_sid=os.environ.get("TWILIO_ACCOUNT_SID", "ACspike00000000000000000000000000"),
    auth_token=os.environ.get("TWILIO_AUTH_TOKEN", "spike-dummy-auth-token"),
    api_key=os.environ.get("TWILIO_API_KEY", "SKspike00000000000000000000000000"),
    api_secret=os.environ.get("TWILIO_API_SECRET", "spike-dummy-api-secret"),
    phone_number=TWIN_NUMBER,
    voice_public_domain=PUBLIC_DOMAIN,
    # conversation_configuration_id deliberately omitted:
    # ConversationRelay-only mode.
)

tac = TAC(config)
assert not tac.is_orchestrator_enabled(), "spike must run relay-only"

brain = JessieBrain()
_brain_sessions = {}  # TAC conversation_id (== call SID, relay-only) -> brain.Session


def _brain_session_for(context):
    """The brain Session for a TAC conversation, created lazily on
    its first turn (TAC itself creates its session lazily, at the
    first prompt/DTMF — there is no setup-time hook in relay-only
    mode). Creating it runs brain.Session.setup, which is where the
    deterministic opt-in gate lives: the adapter's only job is to
    pass setup() the same frame dict app.py passes today, with the
    caller's number taken from context.author_info.address (TAC
    populates it from the ConversationRelay setup frame's `from`).
    """
    bs = _brain_sessions.get(context.conversation_id)
    if bs is None:
        bs = brain.new_session()
        caller = context.author_info.address if context.author_info else None
        bs.setup(
            {
                "callSid": context.call_sid or context.conversation_id,
                "from": caller,
                "to": TWIN_NUMBER,
                "customParameters": {},
            }
        )
        _brain_sessions[context.conversation_id] = bs
    return bs


async def _on_message_ready(message, context, memory):
    """One caller turn -> one JessieBrain reply. Returning the string
    makes TAC send {"type": "text", "token": reply, "last": true} —
    the exact frame app.py sends by hand today."""
    bs = _brain_session_for(context)
    reply = await brain.reply(bs, message)
    if bs.end_call:
        # Caller signed off (brain set end_call deterministically).
        # TAC sends session.pending_handoff_data as the WS "end"
        # message immediately after this reply is delivered — the
        # same {"type": "end", "handoffData": "<json string>"} shape
        # app.py builds manually. Difference vs app.py: no
        # speaking-pace delay before the end frame (see SPIKE-REPORT).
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
    goes back through send_response explicitly."""
    if event.session is None or event.conversation_id is None:
        return
    bs = _brain_session_for(event.session)
    reply = await brain.reply(bs, f"(pressed {event.digit})")
    await voice_channel.send_response(event.conversation_id, reply)


async def _sweep_once(context):
    """End-of-call sweep, exactly as app.py's finally block runs it.
    Registered on BOTH teardown hooks TAC fires in relay-only mode;
    the pop makes whichever runs second a no-op."""
    bs = _brain_sessions.pop(context.conversation_id, None)
    if bs is None:
        return
    try:
        outcome = await asyncio.to_thread(sweep.sweep_session, brain, bs)
        print(
            f"tac spike end-of-call sweep call_sid={bs.call_sid} -> {outcome}",
            flush=True,
        )
    except Exception as exc:  # noqa: BLE001 - sweep must never break hang-up
        print(f"tac spike end-of-call sweep failed: {exc}", flush=True)


voice_channel = VoiceChannel(
    tac,
    config=ConversationRelayProviderConfig(
        default_twiml_options=VoiceTwiMLOptionsConversationRelay(
            welcome_greeting=WELCOME,
            tts_provider=TTS_PROVIDER,
            voice=TTS_VOICE,
        )
    ),
)
voice_channel.on_dtmf(_on_dtmf)
voice_channel.on_call_ended(_sweep_once)
tac.on_conversation_ended(_sweep_once)

server = TACFastAPIServer(
    tac=tac,
    voice_channel=voice_channel,
    config=TACServerConfig(host="127.0.0.1", port=8911),
)
app = server.app

if __name__ == "__main__":
    server.start()
