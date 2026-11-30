"""Jessie's brain for the ConversationRelay service.

Two modes, chosen by environment:
- If OPENAI_API_KEY is set, replies come from an OpenAI-compatible chat
  endpoint (OPENAI_BASE_URL / OPENAI_MODEL override the defaults).
- Otherwise a built-in demo brain answers, so the service can be tested
  end to end with no keys. The demo brain keeps per-call history and
  answers in Jessie's voice, but it is a stand-in, not the real Jessie.

Either way the interface is the same: new_session() -> Session,
reply(session, caller_text) -> str (one spoken reply, plain text).
"""

import json
import os
import urllib.request

SYSTEM_PROMPT = (
    "You are Jessie, Steve Jepperson's assistant, speaking live on a phone "
    "call on the number +1 (385) 381-6262. Keep replies short and spoken — "
    "one to three sentences, no lists, no formatting, no stage directions. "
    "You are warm, dry, and direct. If a caller wants Steve and it is not "
    "urgent, offer to take a message for the voicemail fallback. Never claim "
    "to be human."
)


class Session:
    def __init__(self):
        self.call_sid = None
        self.from_number = None
        self.to_number = None
        self.history = []  # [{"role": "user"/"assistant", "content": str}]

    def setup(self, msg):
        self.call_sid = msg.get("callSid")
        self.from_number = msg.get("from")
        self.to_number = msg.get("to")


class JessieBrain:
    def __init__(self):
        self.api_key = os.environ.get("OPENAI_API_KEY", "")
        self.base_url = os.environ.get(
            "OPENAI_BASE_URL", "https://api.openai.com/v1"
        ).rstrip("/")
        self.model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")

    def new_session(self):
        return Session()

    async def reply(self, session, caller_text):
        caller_text = (caller_text or "").strip()
        session.history.append({"role": "user", "content": caller_text})
        if self.api_key:
            text = self._model_reply(session)
        else:
            text = self._demo_reply(session, caller_text)
        session.history.append({"role": "assistant", "content": text})
        return text

    # -- real model path -------------------------------------------------
    def _model_reply(self, session):
        body = json.dumps(
            {
                "model": self.model,
                "messages": [{"role": "system", "content": SYSTEM_PROMPT}]
                + session.history,
            }
        ).encode()
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.api_key,
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode())
        return data["choices"][0]["message"]["content"].strip()

    # -- demo brain (no keys; for local testing) --------------------------
    def _demo_reply(self, session, caller_text):
        low = caller_text.lower()
        if any(w in low for w in ("message", "tell steve", "let steve know")):
            return (
                "Happy to pass that along. Say it however you like, and "
                "I'll make sure Steve gets it word for word."
            )
        if any(w in low for w in ("who is this", "your name", "who are you")):
            return (
                "This is Jessie, Steve Jepperson's assistant. You're "
                "calling his assistant line — how can I help?"
            )
        if any(w in low for w in ("bye", "goodbye", "that's all")):
            return "Goodbye for now — and thanks for calling."
        if len(session.history) <= 1:
            return (
                "Hello, this is Jessie. I can take a message for Steve, "
                "answer what I know, or just talk through whatever you "
                "called about."
            )
        return (
            "I heard you — you said: " + caller_text + ". "
            "This is the relay's test brain, so my real answers arrive "
            "once Steve wires in the model. Anything else you'd like to try?"
        )
