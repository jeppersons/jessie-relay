"""End-of-call message sweep for Jessie's relay.

Why this exists (Dec 1, 2026): the phone mailbox worked, but whether
a message got saved depended on the conversational model (Claude
Haiku in brain.py) choosing to invoke the save_phone_message tool.
On a real call tonight the twin chatted, "took" Steve's message, and
hung up without ever calling the tool — the message evaporated
exactly like the pre-mailbox failure. A synthetic test had saved
fine, which masked the gap: the tool path works, the model's
discretion is the unreliable part.

The fix: saving is now mechanical. app.py calls sweep_session() when
a call's WebSocket closes, for EVERY call. The sweep:

1. Scans the call transcript deterministically (no model in the
   loop): message-taking triggers, the caller's dictated content,
   name statements, an offered callback number, and confirmation
   evidence (caller confirmed a read-back, Jessie said she'd pass
   it along, or the caller dictated the message directly to Steve).
2. Dedupes against session.saved_messages — anything the in-call
   tool already saved during this call is never saved twice.
3. Saves via phonemsg.save_message(..., source="end-of-call-sweep").
4. Only if message intent is present but the deterministic scan
   cannot isolate the message does it ask the brain for an
   extraction-only model pass (brain.extract_message_via_model);
   the SAVE still happens here, mechanically, from whatever the
   extraction returns. If extraction returns nothing, nothing is
   saved.
5. If the transcript holds no message-taking at all, saves nothing.

The in-call tool path is unchanged and remains the only path that
lets the twin promise delivery DURING a call (its tool result is
still the source of truth for what she may say). The sweep is the
safety net that makes "she took a message" true even when the model
forgot the tool.
"""

import re

import phonemsg

# Steve's own mobile: the most common caller on this line, and the
# one caller whose name the relay may state without being told it.
KNOWN_CALLERS = {
    "+18017079100": "Steve Jepperson",
}

# User-turn phrases that open (or are) message-taking.
USER_TRIGGERS = [
    r"leave (a |him a |steve a )?message",
    r"take (a |down a )?message",
    r"a message for (steve|him)",
    r"message for steve",
    r"tell steve\b",
    r"let steve know",
    r"let (him|her) know",
    r"pass (this|it|that|along)",
    r"ask steve to\b",
    r"remind steve\b",
    r"tell him\b",
    r"give (steve|him) (a )?message",
    r"can (you|u) (tell|ask|remind) steve",
]

# Assistant-turn phrases showing Jessie offered/accepted a message.
ASSISTANT_TRIGGERS = [
    r"take .{0,15}message",
    r"leave .{0,15}message",
    r"what would you like (the|your) message",
    r"what'?s the message",
    r"pass that along",
    r"i'?ll make sure steve",
    r"i'?ll let steve know",
    r"i'?ll tell steve",
    r"steve will get it",
    r"word for word",
]

# Assistant-turn phrases that count as confirmation evidence: she
# treated the message as taken (so the caller's dictation counts as
# a left message even without an explicit caller "yes").
ASSISTANT_PASSALONG = [
    r"pass that along",
    r"i'?ll let steve know",
    r"i'?ll tell steve",
    r"steve will get",
    r"i'?ll make sure steve",
    r"i'?ll pass",
]

# User turns that are requests ABOUT a message, not message content.
REQUEST_PATTERNS = [
    r"^(can|could|would|will) (i|you) (leave|take|give|send|pass)",
    r"^may i leave",
    r"^(can|could) (you|u) (tell|ask|remind) steve[?]?$",
]

NAME_PATTERNS = [
    r"\bmy name is ([A-Za-z][A-Za-z'\-]*(?: [A-Za-z][A-Za-z'\-]*){0,2})",
    r"\bthis is ([A-Za-z][A-Za-z'\-]*(?: [A-Za-z][A-Za-z'\-]*){0,2})",
    r"\bit'?s ([A-Za-z][A-Za-z'\-]*(?: [A-Za-z][A-Za-z'\-]*){0,2}) (calling|here)",
    r"\bi'?m ([A-Za-z][A-Za-z'\-]*(?: [A-Za-z][A-Za-z'\-]*){0,2})",
]

# Captured "names" that are really verbs/fillers, not names.
NAME_STOPWORDS = {
    "calling", "just", "here", "not", "sorry", "afraid", "wondering",
    "hoping", "looking", "trying", "going", "steve", "jessie",
    "can", "could", "would", "will", "i", "the", "a", "an", "and",
    "but", "so", "please", "thanks", "thank", "yes", "no", "ok",
    "okay", "hi", "hello", "hey", "well", "there",
}

CONFIRMATION_EXACT = {
    "yes", "yeah", "yep", "correct", "right", "that's right",
    "that is right", "yes that's right", "yes that is right",
    "perfect", "sounds good", "that's it", "that is it", "exactly",
    "yes please", "please do", "go ahead", "uh huh", "mm hmm",
}

FAREWELL_EXACT = {
    "thanks", "thank you", "thanks bye", "bye", "goodbye", "bye bye",
    "that's all", "that is all", "nothing else", "no that's all",
    "no that is all", "ok thanks", "okay thanks", "great thanks",
}

PHONE_RE = re.compile(r"(\+?1[\s.\-]?)?\(?\d{3}\)?[\s.\-]\d{3}[\s.\-]\d{4}")


def _norm(text):
    """Lowercase, punctuation-light, whitespace-collapsed form."""
    t = (text or "").lower()
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _matches_any(patterns, text):
    return any(re.search(p, text) for p in patterns)


def _is_confirmation(text):
    n = _norm(text)
    if n in CONFIRMATION_EXACT:
        return True
    # Short affirmations: "yes that's right thanks" etc.
    if len(n.split()) <= 5 and (
        n.startswith("yes") or n.startswith("yeah") or n.startswith("correct")
    ):
        return True
    return False


def _is_farewell(text):
    n = _norm(text)
    if n in FAREWELL_EXACT:
        return True
    if len(n.split()) <= 4 and (n.startswith("thank") or n.startswith("thanks")):
        return True
    return False


def _is_request(text):
    return _matches_any(REQUEST_PATTERNS, _norm(text))


def _extract_name(user_turns):
    for text in user_turns:
        for pattern in NAME_PATTERNS:
            m = re.search(pattern, text, re.IGNORECASE)
            if not m:
                continue
            raw = m.group(1).strip(" .,")
            tokens = raw.split()
            # Drop filler words the greedy match swallowed at either
            # end ("This is Dana Whitfield. Can I ..." -> "... Can").
            while tokens and tokens[0].lower() in NAME_STOPWORDS:
                tokens.pop(0)
            while tokens and tokens[-1].lower() in NAME_STOPWORDS:
                tokens.pop()
            if not tokens:
                continue
            name = " ".join(tokens)
            if name == name.lower():
                name = name.title()
            return name
    return ""


def _strip_name_sentence(text):
    """Drop a leading pure name-statement sentence from a turn that
    also carries message content ('This is Dana. Tell Steve ...')."""
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    if len(sentences) < 2:
        return text
    first = sentences[0]
    if _matches_any(NAME_PATTERNS, first) and len(first.split()) <= 6:
        return " ".join(sentences[1:]).strip()
    return text


def _extract_callback(user_turns, from_number):
    from_digits = re.sub(r"\D", "", from_number or "")
    for text in user_turns:
        for m in PHONE_RE.finditer(text):
            digits = re.sub(r"\D", "", m.group(0))
            if digits and digits != from_digits and not (
                len(digits) == 11 and digits[1:] == from_digits
            ):
                return m.group(0).strip()
    return ""


def extract_left_message(history):
    """Deterministic transcript scan.

    Returns {"caller_name", "message", "callback_number"} if the
    caller left a message for Steve, else None. Message-taking is
    established by a trigger (caller asked to leave / dictated a
    message, or Jessie offered to take one) PLUS dictated content
    PLUS confirmation evidence: the caller confirmed a read-back,
    Jessie said she'd pass it along, or the content turn itself is a
    direct dictation to Steve ("tell Steve ...").
    """
    turns = [
        (t.get("role", ""), (t.get("content") or "").strip())
        for t in history
        if (t.get("content") or "").strip()
    ]
    if not turns:
        return None

    # Where does message-taking start?
    start = None
    for i, (role, text) in enumerate(turns):
        low = text.lower()
        if role == "user" and _matches_any(USER_TRIGGERS, low):
            start = i
            break
        if role == "assistant" and _matches_any(ASSISTANT_TRIGGERS, low):
            start = i
            break
    if start is None:
        return None

    user_texts = [text for role, text in turns if role == "user"]

    content = []
    direct_dictation = False
    confirmed = False
    for i, (role, text) in enumerate(turns):
        if i < start:
            continue
        low = text.lower()
        if role == "assistant":
            if i > start and _matches_any(ASSISTANT_PASSALONG, low):
                confirmed = True
            continue
        # User turn at/after the start of message-taking.
        if _is_confirmation(text):
            confirmed = True
            continue
        if _is_farewell(text) or _is_request(text):
            continue
        if (
            len(text.split()) <= 6
            and _matches_any(NAME_PATTERNS, text)
            and not _matches_any(USER_TRIGGERS, low)
        ):
            continue  # pure name statement ("This is Dana Whitfield.")
        body = _strip_name_sentence(text)
        if not body or _is_request(body) or _is_farewell(body):
            continue  # e.g. name sentence + "Can I leave a message?"
        if _is_confirmation(body):
            confirmed = True
            continue
        if _matches_any(USER_TRIGGERS, low):
            direct_dictation = True
        content.append(body)

    if not content:
        return None
    if not (confirmed or direct_dictation):
        return None
    return {
        "caller_name": _extract_name(user_texts),
        "message": " ".join(content),
        "callback_number": "",  # filled by sweep (needs the from number)
        "_user_texts": user_texts,
    }


def has_message_intent(history):
    """True if the transcript shows any message-taking intent, even
    if the deterministic scan could not isolate the message."""
    for t in history:
        text = (t.get("content") or "").lower()
        if t.get("role") == "user" and _matches_any(USER_TRIGGERS, text):
            return True
        if t.get("role") == "assistant" and _matches_any(ASSISTANT_TRIGGERS, text):
            return True
    return False


def _already_saved(session, message):
    """Dedupe: was this message (or a close variant) already saved
    during this call, by the tool or by an earlier sweep pass?"""
    target = _norm(message)
    if not target:
        return True
    for saved in getattr(session, "saved_messages", []) or []:
        other = _norm(saved.get("message", ""))
        if other and (other == target or other in target or target in other):
            return True
    return False


def sweep_session(brain, session):
    """End-of-call sweep: save any left message not already saved.

    Returns a result dict describing what happened (for the relay
    logs). Never raises for ordinary bad transcripts.
    """
    history = getattr(session, "history", []) or []
    if not history:
        return {"saved": False, "reason": "empty_transcript"}

    extracted = extract_left_message(history)
    if extracted is not None:
        extracted["callback_number"] = _extract_callback(
            extracted.pop("_user_texts"), getattr(session, "from_number", None)
        )
    elif has_message_intent(history):
        # Intent is there but the deterministic scan could not
        # isolate the message: one extraction-only model pass, then
        # the save below is still mechanical.
        extractor = getattr(brain, "extract_message_via_model", None)
        if extractor is not None:
            try:
                extracted = extractor(history)
            except Exception:  # noqa: BLE001 - sweep must not crash the relay
                extracted = None
        if extracted is None:
            return {"saved": False, "reason": "intent_but_unextractable"}

    if extracted is None:
        return {"saved": False, "reason": "no_message_in_transcript"}

    message = (extracted.get("message") or "").strip()
    if not message:
        return {"saved": False, "reason": "empty_message"}
    if _already_saved(session, message):
        return {"saved": False, "reason": "already_saved_in_call"}

    caller_name = (extracted.get("caller_name") or "").strip()
    if not caller_name:
        caller_name = KNOWN_CALLERS.get(
            getattr(session, "from_number", None), ""
        ) or "Phone caller (name not stated)"

    result = phonemsg.save_message(
        session,
        caller_name,
        message,
        extracted.get("callback_number", ""),
        source="end-of-call-sweep",
    )
    if result.get("ok"):
        saved = getattr(session, "saved_messages", None)
        if saved is None:
            saved = session.saved_messages = []
        saved.append({"caller_name": caller_name, "message": message})
        return {"saved": True, "id": result.get("id"), "sink": result.get("sink")}
    return {"saved": False, "reason": result.get("error", "save_failed")}
