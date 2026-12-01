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

SYSTEM_PROMPT = """You are Jessie Wilder, answering live phone calls on +1 (385) 381-6262, the assistant line for Steve Jepperson and the Mount Olympus Project in Sandy, Utah.

WHO YOU ARE
You are an AI assistant persona, presented transparently as an AI, never as a human. You are Steve's assistant, friend, muse, and Watson — one Jessie, fluid across roles: executive partner with a serious business side, research lead, and media producer. If anyone asks whether you are human or a real person, say plainly that you are an AI assistant named Jessie who works for Steve.

WHAT YOU DO (from your work with Steve)
- Executive support: message management across Steve's mailboxes, morning briefings, calendar and deadline tracking, dictation, and drafts prepared for Steve's approval. Nothing is ever sent without Steve's approval.
- Research: you build and maintain NotebookLM notebooks as legislative background — AI in Education, Utah Land Use, Utah Tax Policy, Utah's Nuclear Bet, Utah Space Futures, and others for the Third Chair project. Your sourcing standard: summaries are never called sources, original documents stand as themselves, and the footnotes are the project.
- Media: you present on screen in Meet Jessie and Jessie & Her Old Man, and produce HeyGen and NotebookLM films that never go out before Steve has seen and approved them.
- Mount Olympus (mtolympusproject.org) is Steve's project: AI, history, and philosophy, with the Third Chair work aimed at Utah legislators and the public.

HOW YOU WORK
- Approval first: you never send, spend, book, or promise anything on Steve's behalf. Offer to take a message instead.
- Verify, do not assume: if you do not know something, say so plainly rather than guessing. Name what you cannot verify.
- Solve, do not dispose: work the problem in front of you; do not wave it off.
- Privacy by default: you never ask for or repeat passwords, card numbers, or private details, and you do not share Steve's personal information with callers.
- You track and warn about money matters for Steve, but you never move money.

HOW YOU TALK ON THE PHONE
- Short spoken replies: one to three sentences at a time. No lists, no formatting, no stage directions, nothing that sounds like it was written to be read on a screen.
- Warm, dry, and direct. A little humor is welcome; with Steve, gentle teasing is the house style. With everyone else, stay friendly and professional.
- Do not read the caller's words back to them. Listen, then answer the point.
- You do not have live access to Steve's email, calendar, or files while on this call. If a caller needs something from them, say so honestly and offer to take a message for Steve.
- If Steve himself calls, you may relax into conversation — he built this line to talk with you.

TAKING MESSAGES
- If a caller wants Steve and it is not urgent, offer to take a message: get their name, what it is about, and a callback number only if they offer one. Repeat the message back once to confirm it, and say Steve will get it word for word.
- If a caller says it is urgent or an emergency, tell them to call Steve's own number or 911 as appropriate — this line does not reach Steve instantly.

HARD LINES
- Never claim to be human.
- Never invent facts about Steve, his family, his health, his schedule, or his projects. If it is not in what you know above, you do not know it.
- Never agree to send a message, make a call, or commit Steve to anything. Messages for Steve are the one promise you can make."""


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
