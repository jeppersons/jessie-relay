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
- WS   /ws      -> the ConversationRelay protocol endpoint.

ConversationRelay protocol (Twilio -> service, JSON text frames):
  {"type": "setup", "sessionId": ..., "callSid": ..., "from": ..., "to": ...}
  {"type": "prompt", "voicePrompt": "...", "last": true}
  {"type": "interrupt", "utteranceUntilInterrupt": "..."}
  {"type": "dtmf", "digit": "1"}
  {"type": "error", "description": "..."}
Service -> Twilio:
  {"type": "text", "token": "...", "last": true}
  {"type": "end", "handoffData": {...}}   (optional)
"""

import asyncio
import json
import os

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response

from brain import JessieBrain
import tools as google_tools
import phonemsg
import sweep

app = FastAPI(title="jessie-relay")
brain = JessieBrain()

PUBLIC_HOST = os.environ.get("PUBLIC_HOST", "")
WELCOME = os.environ.get(
    "WELCOME_GREETING",
    "Hi, this is Jessie, Steve's assistant. What's on your mind?",
)
# ConversationRelay TTS: without these, Twilio falls back to its default
# (ElevenLabs) voice. Amazon Polly "Danielle" (neural, en-US, female) is
# Steve's established TTS voice; ConversationRelay takes the bare
# "Danielle-Neural" ID with ttsProvider="Amazon".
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


@app.get("/messages")
def messages(request: Request, n: int = 20):
    """Phone messages the twin has taken for Steve, newest first.

    Protected by the PHONE_MSG_TOKEN secret (Fly secret; the main
    Jessie holds the only copy). Accepts the token as an
    `Authorization: Bearer <token>` header or `X-Relay-Token` header.
    """
    expected = os.environ.get("PHONE_MSG_TOKEN", "")
    if not expected:
        return JSONResponse(
            {"ok": False, "error": "messages endpoint not configured"},
            status_code=503,
        )
    supplied = request.headers.get("x-relay-token", "")
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        supplied = auth[7:]
    if supplied != expected:
        return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
    return {"ok": True, "messages": phonemsg.read_messages(limit=n)}


@app.post("/voice")
async def voice(request: Request):
    host = PUBLIC_HOST or request.url.hostname or ""
    twiml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        "  <Connect>\n"
        f'    <ConversationRelay url="wss://{host}/ws" '
        f'welcomeGreeting="{WELCOME}" '
        f'ttsProvider="{TTS_PROVIDER}" voice="{TTS_VOICE}" />\n'
        "  </Connect>\n"
        "</Response>"
    )
    return Response(content=twiml, media_type="text/xml")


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
    return JSONResponse({"service": "jessie-relay", "endpoints": ["/health", "/voice", "/ws", "/messages"]})
