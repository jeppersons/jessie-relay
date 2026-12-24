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

Field reports (added Dec 24, 2026, twin brain 2026-12-24.7):
sweep_session also runs a breakdown pass over EVERY call. When she
and a caller failed to understand each other — she answered a
different question than asked, the caller had to repeat themselves
without getting through, the caller flagged the miss or gave up —
the failure itself is filed to the same store via
phonemsg.save_field_report as the ESSENCE of what went wrong
(what the caller was trying to do, where it broke, what she did
instead), so Steve can fix the case nobody anticipated. Detection
is deterministic first (explicit flag phrases, verbatim-repetition
clusters on either side); only when the signals are present but
ambiguous does it ask the brain for one extraction-style pass
(brain.extract_breakdown_via_model) to arbitrate. The bias is
conservative — fewer, higher-precision reports over noisy ones: a
clean call files nothing, and frustration aimed at something else
(a bill, a third party) is not a breakdown.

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


# ---------------------------------------------------------------------------
# Field reports: breakdown detection (twin brain 2026-12-24.7).
#
# Signals are counted on CALLER turns only — the twin does not flag
# her own misses in her own words. STRONG phrases indict the
# exchange itself ("that's not what I asked", "you're not
# listening"); one is enough. WEAK phrases ("never mind", "forget
# it", "like I said") are ordinary phone speech on their own and
# only count in combination. Repetition is measured by clustering
# substantially-the-same turns (token-set Jaccard): a caller who
# has to make the same ask three times, or a twin who asks the same
# clarifying question three times, is a breakdown even if nobody
# ever says so. A caller hanging up mid-confusion leaves no marker
# in the transcript itself; the repetition/frustration signals
# above are what stand for it.
# ---------------------------------------------------------------------------

# Caller phrases that, by themselves, say the exchange broke.
BREAKDOWN_STRONG = [
    r"that'?s not what i (asked|said|meant)",
    r"not what i (asked|meant)",
    r"you'?re not listening",
    r"you (are|keep) not (listening|answering|understanding)",
    r"you don'?t understand",
    r"you misunderstood",
    r"you'?re not answering",
    r"this is(n'?t| not) working",
    r"you keep (asking|saying) the same",
]

# Caller phrases that hint at a breakdown but are also ordinary
# speech ("never mind the calendar — different topic"): they need
# corroboration before anything is filed.
BREAKDOWN_WEAK = [
    r"never ?mind",
    r"forget it",
    r"i give up",
    r"doesn'?t matter",
    r"i already (told|said|asked)",
    r"like i said",
    r"as i said",
    r"for the (second|third|fourth|last) time",
]


def _token_set(text):
    return set(_norm(text).split())


def _jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _repeat_clusters(turns, min_words, threshold):
    """Cluster substantially-the-same turns. Returns a list of
    clusters, each a list of turn indices into `turns`."""
    clusters = []  # each: {"rep": token set, "indices": [...]}
    for idx, text in turns:
        if len(_norm(text).split()) < min_words:
            continue
        tokens = _token_set(text)
        for cluster in clusters:
            if _jaccard(tokens, cluster["rep"]) >= threshold:
                cluster["indices"].append(idx)
                break
        else:
            clusters.append({"rep": tokens, "indices": [idx]})
    return [c["indices"] for c in clusters]


def _excerpt(text, limit=200):
    """One turn, whitespace-collapsed and clipped — an essence
    fragment, never a transcript."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + "…"


def detect_breakdown(history):
    """Deterministic breakdown scan of one call transcript.

    Returns signal counts plus the verdict shape the sweep files
    from: {"detected", "ambiguous", ...}. "detected" means the
    deterministic evidence alone justifies a field report;
    "ambiguous" means some signal is present but the model pass
    should arbitrate; neither means the call was clean.
    """
    turns = [
        (t.get("role", ""), (t.get("content") or "").strip())
        for t in history
        if (t.get("content") or "").strip()
    ]
    result = {
        "detected": False,
        "ambiguous": False,
        "strong": 0,
        "weak": 0,
        "caller_repeat": 0,
        "twin_repeat": 0,
        "caller_goal": "",
        "flag_turn": "",
        "twin_turn": "",
        "signals": [],
    }
    if not turns:
        return result

    user_idx = [i for i, (role, _) in enumerate(turns) if role == "user"]
    asst_idx = [i for i, (role, _) in enumerate(turns) if role == "assistant"]

    strong_turns = []
    weak_turns = []
    for i in user_idx:
        low = turns[i][1].lower()
        if _matches_any(BREAKDOWN_STRONG, low):
            strong_turns.append(i)
        elif _matches_any(BREAKDOWN_WEAK, low):
            weak_turns.append(i)
    result["strong"] = len(strong_turns)
    result["weak"] = len(weak_turns)

    # Repetition: substantive caller turns only (skip confirmations,
    # farewells, requests-about-messages, pure name statements).
    substantive = []
    for i in user_idx:
        text = turns[i][1]
        if _is_confirmation(text) or _is_farewell(text) or _is_request(text):
            continue
        if len(text.split()) <= 6 and _matches_any(NAME_PATTERNS, text):
            continue
        substantive.append((i, text))
    caller_clusters = _repeat_clusters(substantive, min_words=4, threshold=0.55)
    biggest_caller = max(caller_clusters, key=len, default=[])
    result["caller_repeat"] = len(biggest_caller)

    twin_clusters = _repeat_clusters(
        [(i, turns[i][1]) for i in asst_idx], min_words=6, threshold=0.7
    )
    biggest_twin = max(twin_clusters, key=len, default=[])
    result["twin_repeat"] = len(biggest_twin)

    if result["strong"]:
        result["signals"].append("caller_flagged_miss")
    if result["weak"]:
        result["signals"].append("caller_frustration_hints")
    if result["caller_repeat"] >= 2:
        result["signals"].append("caller_repeated_ask")
    if result["twin_repeat"] >= 2:
        result["signals"].append("twin_repeated_question")

    result["detected"] = bool(
        result["strong"] >= 1
        or result["weak"] >= 2
        or result["caller_repeat"] >= 3
        or (result["twin_repeat"] >= 3 and result["weak"] >= 1)
    )
    result["ambiguous"] = bool(
        not result["detected"]
        and (
            (result["weak"] >= 1 and (result["caller_repeat"] >= 2 or result["twin_repeat"] >= 2))
            or (result["caller_repeat"] >= 2 and result["twin_repeat"] >= 2)
        )
    )
    if not (result["detected"] or result["ambiguous"]):
        return result

    # Essence pieces, deterministic: the goal is the caller's most
    # repeated substantive ask (or their first one); the break is
    # the turn that flagged it; the twin's part is what she said
    # immediately before that flag.
    if biggest_caller:
        rep_idx = max(biggest_caller, key=lambda i: len(turns[i][1]))
        result["caller_goal"] = _excerpt(turns[rep_idx][1])
    elif substantive:
        result["caller_goal"] = _excerpt(turns[substantive[0][0]][1])

    flag_idx = None
    if strong_turns:
        flag_idx = strong_turns[0]
    elif weak_turns:
        flag_idx = weak_turns[0]
    elif biggest_caller:
        flag_idx = biggest_caller[-1]
    if flag_idx is not None:
        result["flag_turn"] = _excerpt(turns[flag_idx][1])
        before = [i for i in asst_idx if i < flag_idx]
        if before:
            result["twin_turn"] = _excerpt(turns[before[-1]][1])
    if not result["twin_turn"] and asst_idx:
        result["twin_turn"] = _excerpt(turns[asst_idx[-1]][1])
    return result


def _report_duplicates_saved_message(session, essence):
    """Distinctness: if the 'breakdown' essence is just the content
    of a message this call already saved, it is not a separate
    field report — the message-taking WAS the call's business."""
    saved = [
        _norm(m.get("message", ""))
        for m in getattr(session, "saved_messages", []) or []
    ]
    saved = [s for s in saved if s]
    if not saved:
        return False
    for key in ("caller_goal", "where_it_broke"):
        n = _norm(essence.get(key, ""))
        if not n:
            continue
        for s in saved:
            if n in s or s in n:
                return True
    return False


def sweep_field_report(brain, session):
    """File ONE field report if this call broke down.

    Returns a result dict (for the relay logs). Never raises for
    ordinary bad transcripts; sweep_session also guards the call.
    """
    if getattr(session, "field_reports", None):
        return {"field_report": False, "reason": "already_filed_this_call"}
    history = getattr(session, "history", []) or []
    if not history:
        return {"field_report": False, "reason": "empty_transcript"}

    det = detect_breakdown(history)
    if det["detected"]:
        essence = {
            "caller_goal": det["caller_goal"],
            "where_it_broke": det["flag_turn"],
            "what_twin_did": det["twin_turn"],
        }
    elif det["ambiguous"]:
        # Signals are present but short of proof: one extraction-
        # style model pass arbitrates, exactly as the message sweep
        # uses its extractor. No extractor (or a None verdict)
        # means no report — conservative by design.
        extractor = getattr(brain, "extract_breakdown_via_model", None)
        essence = None
        if extractor is not None:
            try:
                essence = extractor(history)
            except Exception:  # noqa: BLE001 - the pass must not break the sweep
                essence = None
        if essence is None:
            return {"field_report": False, "reason": "ambiguous_but_unconfirmed"}
    else:
        return {"field_report": False, "reason": "no_breakdown_detected"}

    if _report_duplicates_saved_message(session, essence):
        return {"field_report": False, "reason": "breakdown_is_saved_message"}

    user_texts = [
        (t.get("content") or "")
        for t in history
        if t.get("role") == "user"
    ]
    caller_name = (
        _extract_name(user_texts)
        or KNOWN_CALLERS.get(getattr(session, "from_number", None), "")
        or "unknown caller"
    )
    result = phonemsg.save_field_report(
        session,
        caller_name,
        essence.get("caller_goal", ""),
        essence.get("where_it_broke", ""),
        essence.get("what_twin_did", ""),
    )
    if result.get("ok"):
        filed = getattr(session, "field_reports", None)
        if filed is None:
            filed = session.field_reports = []
        filed.append({"id": result.get("id")})
        return {
            "field_report": True,
            "id": result.get("id"),
            "sink": result.get("sink"),
            "signals": det["signals"],
        }
    return {"field_report": False, "reason": result.get("error", "save_failed")}


def sweep_session(brain, session):
    """End-of-call sweep: the message sweep, then the field-report
    pass. Returns one result dict describing both (for the relay
    logs)."""
    outcome = _sweep_message(brain, session)
    try:
        outcome["field_report"] = sweep_field_report(brain, session)
    except Exception:  # noqa: BLE001 - a field report must never break the sweep
        outcome["field_report"] = {"field_report": False, "reason": "field_report_error"}
    return outcome


def _sweep_message(brain, session):
    """Message half of the end-of-call sweep: save any left message
    not already saved.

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
