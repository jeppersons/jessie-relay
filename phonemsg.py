"""Phone-message mailbox for Jessie's relay.

Built Dec 1, 2026: until now, "taking a message" on the phone line was
conversational only — the twin promised "Steve will get it word for
word" but nothing was persisted anywhere, and the message evaporated
when the call ended (Steve tested exactly this and the message never
reached the main Jessie).

How it works now:

- The brain offers the model a `save_phone_message` tool. The model
  calls it ONLY after the caller has confirmed the message she read
  back. The tool result is the source of truth for what she may say:
  ok=True means the message is durably stored and she may promise
  delivery; ok=False means she must use the trouble/fallback wording.
- Backstop (added Dec 1, 2026): saving no longer depends solely on
  the model remembering the tool. When a call ends, sweep.py scans
  the transcript deterministically and saves any message the caller
  left that was not already saved in-call (records carry
  source="end-of-call-sweep"). See sweep.py.
- Every saved message is appended as one JSON line to an append-only
  store: PHONE_MSG_FILE if set, else /data/phone-messages.jsonl when
  the Fly volume is mounted at /data, else ./phone-messages.jsonl next
  to this file (local dev).
- Call logging (added Dec 28, 2026, brain 2026-12-28.1): the sweep
  also files one call-log record per answered call (save_call_log,
  source="call-log", kind="call_log") — timestamp, caller, duration,
  one plain line — so a call that leaves nothing behind is still on
  the record. It is bookkeeping, never a caller's message, and
  recall never returns one.
- Optional forward: if MESSAGE_SINK_URL and MESSAGE_SINK_TOKEN are set
  (Fly secrets), each saved message is also POSTed there as JSON with
  an `Authorization: Bearer <token>` header — the intended target is a
  small endpoint on Steve's PythonAnywhere (see
  pythonanywhere/jessie_phone_msg.py, not yet installed). The local
  store is written FIRST and is the guaranteed copy; a sink failure is
  reported in the record but never loses the message.
- The main Jessie reads new messages over HTTPS:
  GET https://jessie-relay.fly.dev/messages with header
  `Authorization: Bearer <PHONE_MSG_TOKEN>` (see app.py). The token is
  a relay-side secret Steve never sees; the main agent keeps its only
  copy in ~/workspace/jessie-relay/.phone-msg-token (mode 600, never
  committed, never printed).

A record carries: id, ts (ISO, America/Denver), ts_utc, caller_number
(from the ConversationRelay setup frame), call_sid, caller_name,
callback_number (only if offered), message (as spoken).

Caller recall (added Dec 8, 2026, Steve's design): one caller
profile keyed by phone number, carrying two SEPARATE fields —
consent (the opt-in record, owned by texting.py) and recall (what
that number left behind, this store). The recall_caller_messages
tool below lets the twin answer a returning caller's "did Steve
get my message?" — but only under both locks: the number must be
on the opt-in list (verdict from texting.check_optin, computed in
code at lookup time, never by the model), and only that number's
own messages are ever returned. Being remembered never creates
an opt-in, and an opt-in only ever unlocks the caller's OWN words.
The tool takes no arguments: the number always comes from the
session (the ConversationRelay setup frame), so a number a caller
merely says out loud can never steer the lookup, and cross-number
reads are impossible by construction.

Legacy fallback: a record whose caller_number is missing (the
field has been stored since this module was built, so these are
rare) is matched on its callback_number, or on caller_name equal
to the name on the number's opt-in entry. The fallback only ever
runs behind the same opt-in gate.

Inbound SMS (added Dec 20, 2026): the relay also files TEXTS sent
to Jessie's number in this same store — see save_inbound_sms at
the bottom of this module. Until then the relay had no inbound
SMS endpoint at all, so a text to the number (including the
natural reply to one of her own outbound link texts) went
nowhere. Text records carry source="inbound-sms" and land in the
same GET /messages feed the main Jessie already polls.

Field reports (added Dec 24, 2026, twin brain 2026-12-24.7):
when a call breaks down — the twin and a caller failing to
understand each other — sweep.py files the ESSENCE of the
failure in this same store via save_field_report below, so the
main Jessie's poll surfaces it next to the messages. A field
report is not a message: its record carries kind="field_report"
and the three essence fields, and recall never returns one.

Dec 25, 2026 (brain 2026-12-25.1): save_message is idempotent
within a call. Round 3's repeat-execution defect saved the same
caller message two and three times on a single call; now, when
the session's call sid already holds a message with the same
normalized text, the save returns the existing record with
already_saved=True and writes nothing. Field reports are never
treated as duplicates of a caller message (or vice versa).

Dec 25, 2026 (brain 2026-12-25.3): the save LEDGER. The .1 guard
keyed on exact normalized text, and Round 3's duplicate copies
drifted in wording — pronouns cycled, a callback number dropped —
so they slipped through as separate records. The ledger closes
that, in code (spec Part B):
- Same dictation, recognized by similarity (token-set Jaccard or
  containment, the sweep's close-variant approach — see
  _same_dictation): a repeat save on the same call returns
  already_saved and writes nothing. One dictation, one record.
- A CORRECTION is not a duplicate: when a repeat save for the
  same dictation carries a different callback number, the ONE
  record is updated in place — newest wording, corrected number,
  same record id — and the result carries updated=True (plus
  callback_corrected=True when an existing number was replaced).
  The brain files the automatic field report for the correction.
- A callback number that is the twin's OWN number is refused as
  a callback (dropped, never stored): Round 3's in-02 copy stored
  the twin's number as the callback, a record that could only
  mislead. The caller's own number remains a fine callback —
  "call me back at this number" is the normal case.

Dec 28, 2026 (brain 2026-12-28.7): the URGENT flag. The message
tree in TWIN_BRAIN.md asks every caller leaving a message
whether it is urgent; when they say it is, save_phone_message
carries urgent=True and save_message files the record with
"urgent": True on it, so the flag rides the record itself into
every reader of the store — the main Jessie's poll sees it
first, ahead of the words. Routine records carry no flag. A
repeat save that ADDS urgency to a dictation already saved on
the call updates the one record in place, like a callback
correction, and the result carries urgent_marked=True.
"""

import json
import os
import urllib.request
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import texting

DENVER = ZoneInfo("America/Denver")


def store_path():
    env = os.environ.get("PHONE_MSG_FILE")
    if env:
        return env
    if os.path.isdir("/data"):
        return "/data/phone-messages.jsonl"
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "phone-messages.jsonl")


def store_ready():
    try:
        path = store_path()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        return os.path.isdir(os.path.dirname(path) or ".")
    except Exception:  # noqa: BLE001
        return False


TOOL_DEFINITIONS = [
    {
        "name": "save_phone_message",
        "description": (
            "Save a message for Steve Jepperson to Jessie's desk. Call "
            "this ONLY after the caller has told you their name and "
            "their message, you have repeated the message back, and the "
            "caller has confirmed it is right. One message per caller "
            "per call: if the caller CORRECTS something after a save — "
            "above all their callback number — call this again with "
            "the corrected details and the same message; it updates "
            "the one saved record rather than adding a second. The result tells you "
            "whether the message was actually saved: only if it says "
            "saved may you tell the caller Steve will get it. If it "
            "says it could not be saved, apologize, say the message "
            "line is having trouble, and suggest they reach Steve on "
            "his own number or call back — do not promise delivery. "
            "If the caller said the message is URGENT, pass "
            "urgent=true: the record is filed with the urgent flag "
            "on it, so Steve sees the flag first. Omit it for a "
            "routine message."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "caller_name": {
                    "type": "string",
                    "description": "The caller's name, as they stated it.",
                },
                "message": {
                    "type": "string",
                    "description": (
                        "The message for Steve, in the caller's own "
                        "words as closely as possible."
                    ),
                },
                "callback_number": {
                    "type": "string",
                    "description": (
                        "A callback number ONLY if the caller offered "
                        "one. Omit otherwise."
                    ),
                },
                "urgent": {
                    "type": "boolean",
                    "description": (
                        "True ONLY when the caller said the message "
                        "is urgent. The saved record carries the "
                        "urgent flag. Omit for a routine message."
                    ),
                },
            },
            "required": ["caller_name", "message"],
        },
    },
    {
        "name": "recall_caller_messages",
        "description": (
            "Look up messages this caller left on EARLIER calls, so "
            "you can answer 'did Steve get my message?' or 'what did "
            "I say last time?'. It takes NO arguments and can only "
            "ever look up the number the person is calling from "
            "right now — there is no way to ask about any other "
            "number, and a number the caller merely says out loud is "
            "never used. The tool checks the opt-in list in code "
            "first: only if this number is on the list does it "
            "return the caller's own earlier messages. If it says "
            "the number is not on the list, it returns nothing — do "
            "not confirm or deny that any earlier message exists, "
            "do not guess, and do not mention any other caller. "
            "Offer to take a fresh message now and explain the one "
            "email opt-in (email jessie@muse.ai with their mobile "
            "number in the body). The result is the truth: only "
            "report messages the tool actually returns."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "save_caller_name",
        "description": (
            "Save the name this caller actually goes by, replacing "
            "a recorded name that is not a name. Use this ONLY when "
            "your instructions for this call say the name on record "
            "for this caller's number does not look like a name a "
            "person goes by (it was derived from their opt-in "
            "email — a handle, not a name) and the caller has just "
            "told you the name they go by. Call it with that name, "
            "exactly as they gave it. It takes no number: it can "
            "only ever update the record for the number the person "
            "is calling from right now, and it writes through the "
            "same opt-in store as a fresh opt-in, so every later "
            "call greets them by the name they chose. Only if the "
            "result says saved may you treat the new name as "
            "theirs; use it for the rest of the call and do not "
            "ask again."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": (
                        "The name the caller just said they go by, "
                        "exactly as they gave it."
                    ),
                },
            },
            "required": ["name"],
        },
    },
]


def _forward_to_sink(record):
    """Best-effort POST to MESSAGE_SINK_URL. Returns a status string."""
    url = os.environ.get("MESSAGE_SINK_URL", "")
    token = os.environ.get("MESSAGE_SINK_TOKEN", "")
    if not url:
        return "not_configured"
    body = json.dumps(record).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return f"delivered:{resp.status}"
    except Exception as exc:  # noqa: BLE001 - sink must never lose the local copy
        return f"failed:{exc}"


def _normalized_message(text):
    """Whitespace-collapsed, case-folded message text — the
    comparison key for the same-call duplicate guard. Round 3's
    duplicate copies drifted in pronouns and spacing; exact-text
    matching alone would have missed them, and this normalization
    is the honest middle: same words, same message."""
    return " ".join((text or "").split()).casefold()


def _token_set(text):
    return set(_normalized_message(text).split())


def _same_dictation(existing_text, new_text):
    """True when two message texts on one call are the SAME
    dictation — the save ledger's duplicate test (brain
    2026-12-25.3). Exact normalized equality, containment (one is
    the other plus a clause — sweep.py's close-variant rule), or
    token-set Jaccard >= 0.75: Round 3's drifted copies cycled a
    pronoun or dropped a clause, which moves a token set only a
    little, while a genuinely different second message from the
    same caller shares almost no wording and stays a separate
    record. Short texts need exactness — a two-word message has
    no room to drift."""
    a = _normalized_message(existing_text)
    b = _normalized_message(new_text)
    if not a or not b:
        return False
    if a == b:
        return True
    if len(a.split()) < 5 or len(b.split()) < 5:
        return False
    if a in b or b in a:
        return True
    ta, tb = _token_set(a), _token_set(b)
    if not ta or not tb:
        return False
    return len(ta & tb) / len(ta | tb) >= 0.75


def _rewrite_record(updated):
    """Replace one stored record (matched by id) with `updated`,
    in place: the JSONL store is append-only for new records, but
    a correction must land on the ONE record the dictation made,
    not spawn a second line (save ledger, brain 2026-12-25.3).
    Returns True when the record was found and rewritten."""
    path = store_path()
    if not os.path.exists(path):
        return False
    lines = []
    found = False
    with open(path, encoding="utf-8") as fh:
        for ln in fh:
            stripped = ln.strip()
            if stripped and not found:
                try:
                    parsed = json.loads(stripped)
                except json.JSONDecodeError:
                    parsed = None
                if parsed is not None and parsed.get("id") == updated.get("id"):
                    lines.append(json.dumps(updated) + "\n")
                    found = True
                    continue
            lines.append(ln if ln.endswith("\n") else ln + "\n")
    if not found:
        return False
    with open(path, "w", encoding="utf-8") as fh:
        fh.writelines(lines)
    return True


def save_message(
    session,
    caller_name,
    message,
    callback_number="",
    source="in-call-tool",
    urgent=False,
):
    """Persist one confirmed phone message. Returns a result dict.

    `source` records how the message reached the store: "in-call-tool"
    when the conversational model invoked save_phone_message during
    the call, "end-of-call-sweep" when the deterministic sweep in
    sweep.py recovered it from the transcript after hang-up.

    The save ledger (brain 2026-12-25.3, spec Part B): within one
    call, one dictation makes one record. A repeat save of the
    same dictation (recognized by similarity, not just exact
    text) returns already_saved and writes nothing — UNLESS it
    carries a different callback number, which is a correction:
    the one record is updated in place and the result carries
    updated=True (callback_corrected=True when an existing number
    was replaced, callback_added=True when the record had none).

    The urgent flag (brain 2026-12-28.7): when the caller said
    the message is urgent, `urgent=True` files the record with
    "urgent": True on it — the flag rides the record into every
    reader of the store, so Steve sees it first. A repeat save
    that ADDS urgency to a dictation already saved on this call
    updates the one record in place, like a callback correction,
    and the result carries urgent_marked=True.
    """
    now_utc = datetime.now(timezone.utc)
    record = {
        "id": uuid.uuid4().hex,
        "ts": now_utc.astimezone(DENVER).isoformat(),
        "ts_utc": now_utc.isoformat(),
        "caller_number": getattr(session, "from_number", None),
        "call_sid": getattr(session, "call_sid", None),
        "caller_name": (caller_name or "").strip(),
        "callback_number": (callback_number or "").strip(),
        "message": (message or "").strip(),
        "source": source,
    }
    if urgent:
        record["urgent"] = True
    if not record["caller_name"] or not record["message"]:
        return {"ok": False, "error": "name_and_message_required"}
    # Save integrity: the twin's own number is never a callback
    # number. Round 3's in-02 duplicate stored it as one; a
    # callback pointing at the twin's own line can only mislead
    # Steve, so it is dropped here, in code, whoever supplied it.
    twin_number = texting.canonical(getattr(session, "to_number", None) or "")
    if record["callback_number"] and twin_number and (
        texting.canonical(record["callback_number"]) == twin_number
    ):
        record["callback_number"] = ""
    if record["call_sid"]:
        for existing in _read_all_records():
            if (
                existing.get("call_sid") == record["call_sid"]
                and existing.get("kind") != "field_report"
                and _same_dictation(existing.get("message", ""), record["message"])
            ):
                old_callback = (existing.get("callback_number") or "").strip()
                new_callback = record["callback_number"]
                callback_changed = bool(new_callback) and (
                    new_callback != old_callback
                )
                urgent_marked = bool(record.get("urgent")) and not (
                    existing.get("urgent")
                )
                if not callback_changed and not urgent_marked:
                    result = {
                        "ok": True,
                        "saved": True,
                        "already_saved": True,
                        "id": existing.get("id", ""),
                        "sink": "already_saved",
                    }
                    if existing.get("urgent"):
                        result["urgent"] = True
                    return result
                updated = dict(existing)
                updated["message"] = record["message"]
                if callback_changed:
                    updated["callback_number"] = new_callback
                if record["caller_name"]:
                    updated["caller_name"] = record["caller_name"]
                if urgent_marked:
                    updated["urgent"] = True
                updated["updates"] = int(existing.get("updates", 0)) + 1
                updated["updated_ts"] = record["ts"]
                if not _rewrite_record(updated):
                    return {
                        "ok": False,
                        "error": "store_failed:update_target_missing",
                    }
                result = {
                    "ok": True,
                    "saved": True,
                    "updated": True,
                    "callback_corrected": bool(old_callback)
                    and callback_changed,
                    "callback_added": not old_callback and callback_changed,
                    "previous_callback": old_callback,
                    "id": existing.get("id", ""),
                    "sink": "updated_in_place",
                }
                if urgent_marked:
                    result["urgent_marked"] = True
                if updated.get("urgent"):
                    result["urgent"] = True
                return result
    try:
        path = store_path()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"store_failed:{exc}"}
    record["sink"] = _forward_to_sink(record)
    result = {"ok": True, "saved": True, "id": record["id"], "sink": record["sink"]}
    if record.get("urgent"):
        result["urgent"] = True
    return result


def save_field_report(
    session,
    caller_name,
    caller_goal,
    where_it_broke,
    what_twin_did,
    source="field-report-sweep",
):
    """Persist one FIELD REPORT: the essence of a call that went
    wrong (twin brain 2026-12-24.7, Steve's "field report bugs").

    A field report is NOT a caller message: nobody dictated it and
    nobody confirmed it. It is the relay's own note that she and a
    caller failed to understand each other, filed so Steve can fix
    the case the brain/code did not anticipate. It lands in the
    same store so the main Jessie's GET /messages poll surfaces it,
    but the record carries kind="field_report" plus the three
    essence elements as their own fields, and recall
    (messages_for_number) never returns one to a caller as if it
    were their message. `message` holds a one-paragraph composed
    essence — never a transcript — so older readers still show
    something sensible. Caller name comes from the call's own
    record (stated name or the known-caller map); the sweep passes
    "unknown caller" when neither exists — a name is never
    invented here.
    """
    goal = (caller_goal or "").strip()
    broke = (where_it_broke or "").strip()
    did = (what_twin_did or "").strip()
    if not goal and not broke:
        return {"ok": False, "error": "empty_field_report"}
    parts = ["Field report — a call that went wrong."]
    if goal:
        parts.append(f"Caller was trying to: {goal}.")
    if broke:
        parts.append(f"Where it broke: {broke}.")
    if did:
        parts.append(f"What the twin did: {did}.")
    now_utc = datetime.now(timezone.utc)
    record = {
        "id": uuid.uuid4().hex,
        "ts": now_utc.astimezone(DENVER).isoformat(),
        "ts_utc": now_utc.isoformat(),
        "caller_number": getattr(session, "from_number", None),
        "call_sid": getattr(session, "call_sid", None),
        "caller_name": (caller_name or "").strip() or "unknown caller",
        "callback_number": "",
        "message": " ".join(parts),
        "source": source,
        "kind": "field_report",
        "caller_goal": goal,
        "where_it_broke": broke,
        "what_twin_did": did,
    }
    try:
        path = store_path()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"store_failed:{exc}"}
    record["sink"] = _forward_to_sink(record)
    return {"ok": True, "saved": True, "id": record["id"], "sink": record["sink"]}


def save_call_log(session, caller_name="", duration=None, message=""):
    """Persist one CALL-LOG record: the bare fact that a call
    happened (brain 2026-12-28.1, Steve's direction Dec 28, 2026).

    Steve called the twin, asked a question, got an answer, left
    no message — and afterward the call was invisible, because
    the store only ever recorded calls that left something
    behind (a taken message, an inbound text, a field report).
    Now the end-of-call sweep files one of these for EVERY
    answered call: timestamp, caller number, caller name when
    known, duration in seconds, source "call-log", and one plain
    line — "Call — no message left." for a bare call; the sweep
    passes the matching line when the call did leave a message
    or a field report. Those records are untouched; this is one
    more record, in the same store the main Jessie's
    GET /messages poll reads, so a bare call now surfaces like
    any other.

    The record carries kind="call_log": it is the relay's own
    bookkeeping, never a caller's message, and recall
    (messages_for_number) never returns one. One record per
    call: a second attempt for the same call sid (both teardown
    hooks can fire for one call) returns already_logged and
    writes nothing.
    """
    call_sid = getattr(session, "call_sid", None)
    if call_sid:
        for existing in _read_all_records():
            if (
                existing.get("call_sid") == call_sid
                and existing.get("source") == "call-log"
            ):
                return {
                    "ok": True,
                    "saved": True,
                    "already_logged": True,
                    "id": existing.get("id", ""),
                    "sink": "already_logged",
                }
    if duration is not None:
        try:
            duration = max(0, int(duration))
        except (TypeError, ValueError):
            duration = None
    now_utc = datetime.now(timezone.utc)
    record = {
        "id": uuid.uuid4().hex,
        "ts": now_utc.astimezone(DENVER).isoformat(),
        "ts_utc": now_utc.isoformat(),
        "caller_number": getattr(session, "from_number", None),
        "call_sid": call_sid,
        "caller_name": (caller_name or "").strip(),
        "callback_number": "",
        "message": (message or "").strip() or "Call — no message left.",
        "source": "call-log",
        "kind": "call_log",
        "duration": duration,
    }
    try:
        path = store_path()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"store_failed:{exc}"}
    record["sink"] = _forward_to_sink(record)
    return {"ok": True, "saved": True, "id": record["id"], "sink": record["sink"]}


def save_cap_event(session, event, caller_number="", detail=""):
    """Persist one CAP-EVENT record (brain 2026-12-30.1): a
    wallet cap tripped, or the owner challenge failed, on a
    call — the "prompt" half of Steve's stop-and-prompt rule
    for the twin's running costs. The record lands in this
    same store, so the main Jessie's GET /messages poll — the
    feed the closure watch reads — surfaces it like any other
    record, and Steve hears that a limit was hit instead of
    learning about it from a recharge email.

    kind="cap_event": bookkeeping, never a caller's message,
    and recall never returns one. One record per (call sid,
    event): a second attempt for the same call and event
    returns already_logged and writes nothing. Never raises —
    a failed write must not break the call it describes; the
    caller gets {"ok": False, ...} and carries on.
    """
    call_sid = getattr(session, "call_sid", None)
    if call_sid:
        for existing in _read_all_records():
            if (
                existing.get("call_sid") == call_sid
                and existing.get("kind") == "cap_event"
                and existing.get("event") == event
            ):
                return {
                    "ok": True,
                    "saved": True,
                    "already_logged": True,
                    "id": existing.get("id", ""),
                    "sink": "already_logged",
                }
    lines = {
        "per_call_cap": (
            "Call limit reached: a call ran to the per-call "
            "cap and was closed politely (brain 2026-12-30.1 "
            "wallet caps)."
        ),
        "caller_daily_cap": (
            "Daily caller limit: this caller had already used "
            "their daily minutes on the twin, so the call was "
            "declined politely (brain 2026-12-30.1 wallet caps)."
        ),
        "global_daily_cap": (
            "Daily total limit: non-Steve calls reached the "
            "day's minute ceiling, so new non-Steve calls are "
            "declined until tomorrow (brain 2026-12-30.1 "
            "wallet caps)."
        ),
        "owner_gate_failed": (
            "Owner verification failed on a call from Steve's "
            "number: neither the challenge phrase nor the "
            "keypad PIN passed, so the private tools stayed "
            "locked and the call was offered a message "
            "instead. Steve is NOT locked out — the next call "
            "can verify again."
        ),
    }
    now_utc = datetime.now(timezone.utc)
    record = {
        "id": uuid.uuid4().hex,
        "ts": now_utc.astimezone(DENVER).isoformat(),
        "ts_utc": now_utc.isoformat(),
        "caller_number": caller_number
        or getattr(session, "from_number", None),
        "call_sid": call_sid,
        "caller_name": "",
        "callback_number": "",
        "message": lines.get(event, f"Cap event: {event}"),
        "source": "cap-event",
        "kind": "cap_event",
        "event": event,
        "detail": (detail or "").strip(),
    }
    try:
        path = store_path()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"store_failed:{exc}"}
    record["sink"] = _forward_to_sink(record)
    return {"ok": True, "saved": True, "id": record["id"], "sink": record["sink"]}


def todays_call_seconds(owner_number=""):
    """Today's answered-call seconds (Denver date), summed
    from this store's call-log records — the wallet caps'
    ledger (brain 2026-12-30.1). Returns {"by_caller":
    {canonical number: seconds}, "non_owner_total": seconds}.

    A call's duration is filed by the end-of-call sweep (see
    save_call_log), so a call still in progress is not counted
    yet; the caps read this at call setup, which is the
    granularity Steve's rule needs — the per-call cap, which
    is live, is enforced from the session clock in brain.py,
    not from here. Records without a duration, and records
    whose caller number will not canonicalize, are skipped.
    """
    today = datetime.now(timezone.utc).astimezone(DENVER).date().isoformat()
    owner = texting.canonical(owner_number or "")
    by_caller = {}
    non_owner_total = 0
    for record in _read_all_records():
        if record.get("source") != "call-log":
            continue
        duration = record.get("duration")
        if not isinstance(duration, (int, float)) or duration <= 0:
            continue
        if not str(record.get("ts", "")).startswith(today):
            continue
        number = texting.canonical(record.get("caller_number") or "")
        if not number:
            continue
        by_caller[number] = by_caller.get(number, 0) + int(duration)
        if number != owner:
            non_owner_total += int(duration)
    return {"by_caller": by_caller, "non_owner_total": non_owner_total}


def execute_save(session, tool_input):
    """Tool entry point: returns a JSON string for the tool_result."""
    tool_input = tool_input or {}
    result = save_message(
        session,
        tool_input.get("caller_name", ""),
        tool_input.get("message", ""),
        tool_input.get("callback_number", ""),
        urgent=bool(tool_input.get("urgent", False)),
    )
    if result.get("already_saved"):
        result["note"] = (
            "That message was already saved earlier in this call — "
            "it is on Jessie's desk once, and that is enough. Do "
            "NOT save it again; tell the caller Steve will get it "
            "word for word."
        )
    elif result.get("updated"):
        result["note"] = (
            "The caller's saved message was UPDATED in place — "
            "there is still exactly one message from this call on "
            "Jessie's desk, and the corrected version is the one "
            "Steve will get. Tell the caller the correction is on "
            "the message."
        )
    elif result.get("ok"):
        result["note"] = (
            "The message is saved on Jessie's desk. You may now tell "
            "the caller Steve will get it word for word."
        )
    else:
        result["note"] = (
            "The message could NOT be saved. Do not promise delivery. "
            "Apologize, say the message line is having trouble right "
            "now, and suggest the caller try Steve's own number or "
            "call back later."
        )
    if result.get("ok") and result.get("urgent"):
        result["note"] += (
            " It is filed with the URGENT flag on it, so Steve "
            "sees the flag first."
        )
    return json.dumps(result)


def _read_all_records():
    """Every stored record, oldest first. (read_messages caps at
    the tail of the file; recall needs the whole store.)"""
    path = store_path()
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as fh:
        for ln in fh:
            ln = ln.strip()
            if not ln:
                continue
            try:
                out.append(json.loads(ln))
            except json.JSONDecodeError:
                continue
    return out


def read_messages(limit=20):
    """Newest-first list of stored messages (for GET /messages)."""
    records = _read_all_records()
    return list(reversed(records[-max(1, limit):]))


# ---------------------------------------------------------------------------
# Caller recall (Dec 8, 2026): the Stefan test. A caller leaves a
# message in call 1, calls back in call 2 from the same number, and
# asks "did Steve get my message?" — this is the lookup that lets
# the twin answer truthfully. Two locks, both in code:
#
# 1. CONSENT: the verdict comes from texting.check_optin against
#    the LIVE opt-in store (the one POST /optins writes to) at the
#    moment of the lookup — the same re-verification pattern
#    send_link_text uses at send time. Not opted in -> NO message
#    content is returned, not even the caller's own.
# 2. OWNERSHIP: the number comes from the session (the setup
#    frame), never from the tool input — the tool takes no number
#    argument at all — and only records belonging to that number
#    are returned. Cross-number reads are impossible by
#    construction.
# ---------------------------------------------------------------------------


def _when_line(record):
    """A record's Denver timestamp as one plain-English sentence
    fragment — 'Monday, December 8, 2026 at 3:12 PM' — computed in
    code so the model never does date math (same rule as the
    calendar tool in tools.py). '' when unparseable."""
    try:
        dt = datetime.fromisoformat(record.get("ts") or "")
    except ValueError:
        return ""
    return f"{dt:%A, %B} {dt.day}, {dt.year} at {dt.strftime('%I:%M %p').lstrip('0')}"


def messages_for_number(number, exclude_call_sid=None, limit=5):
    """Prior saved messages belonging to ONE number, newest first.

    Primary key: the record's caller_number (stored from the setup
    frame at save time). Legacy fallback for a record with no
    usable caller_number: its callback_number matches, or its
    caller_name equals the name on this number's opt-in entry.
    Records from the current call (exclude_call_sid) are excluded —
    recall is about EARLIER calls. Callers must gate on the opt-in
    verdict themselves; this helper only does the matching.
    """
    target = texting.canonical(number)
    if not target:
        return []
    entry_name = ""
    for entry in texting.list_optins():
        if entry["number"] == target:
            entry_name = (entry.get("name") or "").strip().lower()
            break
    out = []
    for record in _read_all_records():
        if record.get("kind") in ("field_report", "call_log"):
            continue  # the relay's own notes, never a caller's message
        if exclude_call_sid and record.get("call_sid") == exclude_call_sid:
            continue
        rec_num = texting.canonical(record.get("caller_number") or "")
        if rec_num:
            if rec_num != target:
                continue
        else:
            callback = texting.canonical(record.get("callback_number") or "")
            name_match = bool(entry_name) and (
                (record.get("caller_name") or "").strip().lower() == entry_name
            )
            if callback != target and not name_match:
                continue
        item = {
            "caller_name": record.get("caller_name", ""),
            "message": record.get("message", ""),
            "when": _when_line(record),
        }
        if (record.get("callback_number") or "").strip():
            item["callback_number"] = record["callback_number"]
        out.append(item)
    return list(reversed(out))[: max(1, limit)]


def recall_caller_messages(session):
    """The recall lookup for the CURRENT caller. Returns a result
    dict of code-computed facts for the tool_result — the model
    reports them; it never decides them."""
    number = texting.canonical(getattr(session, "from_number", None) or "")
    if not number:
        return {
            "ok": False,
            "error": "no_caller_number",
            "note": (
                "This call has no caller number to look up, so no "
                "earlier messages can be checked. Do not guess. "
                "Offer to take a message for Steve now."
            ),
        }
    verdict = texting.check_optin(number, context="recall_caller_messages")
    if not verdict["opted_in"]:
        return {
            "ok": True,
            "opted_in": False,
            "caller_number": number,
            "messages": [],
            "note": (
                "This caller's number is NOT on the opt-in list, so "
                "NO earlier messages may be shown to them — not even "
                "their own. Do not confirm or deny that any earlier "
                "message from them exists, do not guess, and never "
                "mention any other caller or their messages. If "
                "they say they left a message before, thank them, "
                "offer to take a fresh message now, and explain the "
                "one email opt-in: email jessie@muse.ai with their "
                "mobile number in the body. Once they are on the "
                "list, their earlier messages can be checked on a "
                "future call."
            ),
        }
    messages = messages_for_number(
        number, exclude_call_sid=getattr(session, "call_sid", None)
    )
    result = {
        "ok": True,
        "opted_in": True,
        "caller_number": number,
        "optin_name": verdict.get("name", ""),
        "messages": messages,
    }
    if messages:
        result["note"] = (
            "These are the earlier messages saved from THIS "
            "caller's own number — the only number you may ever "
            "look up. You may confirm that their message reached "
            "Steve's desk and read back or summarize what they "
            "themselves left. Dates are already worded for you; "
            "state them exactly. Never mention any other caller."
        )
    else:
        result["note"] = (
            "This caller's number IS on the opt-in list, but no "
            "earlier message from this number is on file. Say so "
            "plainly — do not invent one — and offer to take a "
            "message now."
        )
    return result


def execute_recall(session, tool_input):
    """Tool entry point: returns a JSON string for the tool_result.

    tool_input is accepted for dispatch symmetry and DELIBERATELY
    ignored: the tool defines no number argument, so nothing the
    caller (or the model) puts in it can steer the lookup away
    from the session's own caller number.
    """
    try:
        return json.dumps(recall_caller_messages(session))
    except Exception as exc:  # noqa: BLE001 - a lookup must never crash a call
        return json.dumps(
            {
                "ok": False,
                "error": f"recall_failed:{exc}",
                "note": (
                    "The message lookup is having trouble right now. "
                    "Apologize, say so plainly, and offer to take a "
                    "message for Steve instead. Do not guess whether "
                    "an earlier message exists."
                ),
            }
        )


# ---------------------------------------------------------------------------
# Name quality at opt-in (Dec 28, 2026, brain 2026-12-28.5): the
# recorded name behind the greeting. An opt-in arrives by email,
# the name on record is derived from that email, and an email
# handle is not a name she can greet with — and nobody ever
# explicitly asks the person their name at opt-in. So the setup
# verdict carries texting.plausible_name's flag, and when the
# recorded name fails it, she asks what name they go by at the
# opening of the call (the greeting tree in TWIN_BRAIN's HOW A
# CALL OPENS) and saves the answer here. The write-back goes
# through texting.add_optin — the same append the live store's
# POST /optins door makes; list_optins reads later entries over
# earlier ones, so the caller's own chosen name replaces the
# derived handle everywhere the list is read, with no new store
# mechanism. Two locks, mirroring recall's: the number comes
# from the session's setup verdict, never from the tool input
# (the tool has no number argument), and the write is allowed
# only when that verdict says opted in with an implausible
# recorded name — she cannot rename a caller the line already
# knows properly, nor anyone who is not on the list.
# ---------------------------------------------------------------------------


def save_caller_name(session, name):
    """Write the name the caller says they go by back to their
    opt-in record. Returns a result dict of code-computed facts,
    like recall's: the gates are decided here, not by the model."""
    verdict = getattr(session, "caller_optin", None) or {}
    if not verdict.get("opted_in"):
        return {
            "ok": False,
            "error": "not_opted_in",
            "note": (
                "This caller's number is not on the opt-in list, "
                "so there is no record to put a name on. Do not "
                "promise one. If they leave a message, the name "
                "they give goes on the message, as always."
            ),
        }
    if verdict.get("name_plausible"):
        return {
            "ok": False,
            "error": "name_already_plausible",
            "note": (
                "The name on record for this caller already reads "
                "as a name a person goes by, so there is nothing "
                "to fix. Use the name on record; do not ask for "
                "another."
            ),
        }
    new_name = (name or "").strip()
    if not texting.plausible_name(new_name):
        return {
            "ok": False,
            "error": "name_not_plausible",
            "note": (
                "That does not read as a name a person goes by "
                "either, so it was NOT saved. Ask once more, "
                "plainly: 'What name should I use for you?' — and "
                "save only the name they answer with."
            ),
        }
    number = texting.canonical(verdict.get("number") or "")
    if not number:
        return {
            "ok": False,
            "error": "no_caller_number",
            "note": (
                "This call has no caller number on its setup "
                "verdict, so no record can be updated. Do not "
                "promise the name was saved."
            ),
        }
    entry = texting.add_optin(new_name, number, source="call-name-ask")
    if entry is None:
        return {
            "ok": False,
            "error": "store_failed",
            "note": (
                "The name could NOT be saved — the opt-in store "
                "refused it. Do not promise it was. Use the name "
                "they gave for the rest of this call anyway, and "
                "let it be re-asked on a later call."
            ),
        }
    # The rest of THIS call uses the real name too: the session's
    # verdict is the prompt's source for the name on record (see
    # brain._optin_line and the client brief), so update it in
    # place rather than leaving the handle in her instructions
    # until the next call.
    session.caller_optin = {
        **verdict,
        "name": new_name,
        "name_plausible": True,
    }
    return {
        "ok": True,
        "saved": True,
        "name": new_name,
        "note": (
            "Saved to the opt-in record for this caller's "
            "number. Use this name for the rest of the call — "
            "it is the name they go by — and every later call "
            "will greet them by it. Do not ask again."
        ),
    }


def execute_name_save(session, tool_input):
    """Tool entry point: returns a JSON string for the
    tool_result. The only input is the name the caller gave;
    the number it lands on comes from the session's setup
    verdict, so nothing in the input can steer the write to
    another person's record."""
    try:
        return json.dumps(
            save_caller_name(session, (tool_input or {}).get("name", ""))
        )
    except Exception as exc:  # noqa: BLE001 - a save must never crash a call
        return json.dumps(
            {
                "ok": False,
                "error": f"name_save_failed:{exc}",
                "note": (
                    "The name could not be saved right now. Do not "
                    "promise it was. Use the name they gave for "
                    "the rest of this call anyway."
                ),
            }
        )


# ---------------------------------------------------------------------------
# The CLIENT BRIEF (Dec 28, 2026, brain 2026-12-28.5): what she
# knows about a recognized caller, in front of her when the
# call opens. The greeting decision tree (TWIN_BRAIN, HOW A
# CALL OPENS) scales with past interaction — no history: the
# greeting by name stands alone; WITH history: the opening is
# informed by it. This is that history, assembled in code at
# prompt time from the line's own records, the same sources
# recall reads:
#
# - this store: the caller's earlier messages and texts
#   (message records, source in-call-tool / end-of-call-sweep /
#   inbound-sms) and the bare fact of their earlier calls
#   (call-log records), newest first. Field reports are the
#   relay's own diagnostics and are never included; records
#   from the current call are excluded — the brief is about
#   EARLIER contact.
# - texting's outcome ledger (text-sends.jsonl beside this
#   store): the texts that actually went out to this number —
#   links by their table label, bill links by bill, meeting
#   links by committee — newest first, successes only.
#
# Interests are derived ONLY from those recorded sends: the
# subjects a client has actually been texted are the topics
# the record shows they asked about. There is no interests
# field anywhere in the relay, and none is invented here;
# what their messages were about stands in the interaction
# lines themselves, in their own words, for her to read.
#
# Bounded by design (Steve's standing caps discipline): at
# most BRIEF_MAX_INTERACTIONS interaction lines and
# BRIEF_MAX_TRANSACTIONS send lines, message text clipped to
# BRIEF_SNIPPET chars — a few lines of context on every turn
# of a recognized caller's call, never a growing history
# dump. Gated on the session's setup verdict, like the
# opt-in line: a caller who is not on the list gets no brief,
# ever. Never raises: any failure reads as no brief.
# ---------------------------------------------------------------------------

BRIEF_MAX_INTERACTIONS = 3
BRIEF_MAX_TRANSACTIONS = 3
BRIEF_SNIPPET = 140


def _sends_path():
    """text-sends.jsonl beside this store (texting._log_outcome's
    file: in deployment both live in the same data directory)."""
    return os.path.join(
        os.path.dirname(store_path()) or ".", "text-sends.jsonl"
    )


def _brief_snippet(text):
    text = " ".join((text or "").split())
    if len(text) <= BRIEF_SNIPPET:
        return text
    return text[:BRIEF_SNIPPET].rstrip() + "…"


def _brief_interactions(number, exclude_call_sid):
    """This number's earlier interactions from the store,
    newest first, capped: messages and texts in the caller's
    own words (clipped), call-log records as the bare fact of
    a call. Matching is by the record's caller_number, with
    the callback_number fallback messages_for_number uses;
    field reports are excluded by kind."""
    out = []
    for record in reversed(_read_all_records()):
        if record.get("kind") == "field_report":
            continue  # the relay's own notes, never client history
        if exclude_call_sid and record.get("call_sid") == exclude_call_sid:
            continue  # the brief is about EARLIER calls
        rec_num = texting.canonical(record.get("caller_number") or "")
        if not rec_num:
            rec_num = texting.canonical(record.get("callback_number") or "")
        if rec_num != number:
            continue
        when = _when_line(record)
        if not when:
            continue
        if record.get("kind") == "call_log":
            line = f"{when}: called this line"
            duration = record.get("duration")
            if isinstance(duration, int) and duration > 0:
                line += f" ({duration} seconds)"
            detail = _brief_snippet(record.get("message") or "")
            if detail:
                line += f" — {detail}"
        elif (record.get("source") or "") == "inbound-sms":
            line = f"{when}: texted — “{_brief_snippet(record.get('message'))}”"
        else:
            line = f"{when}: left a message — “{_brief_snippet(record.get('message'))}”"
        out.append(line)
        if len(out) >= BRIEF_MAX_INTERACTIONS:
            break
    return out


def _send_subject(record):
    """What one recorded send was, in plain words: a bill's
    Legislature links by bill, a meeting link by committee,
    a table link by its LINKS label."""
    bill = (record.get("bill") or "").strip()
    if bill:
        return f"the Legislature links for {bill}"
    meeting = record.get("meeting")
    if isinstance(meeting, dict):
        label = (
            (meeting.get("display") or "").strip()
            or (meeting.get("committee") or "").strip()
        )
        return f"a committee meeting link ({label})" if label else "a committee meeting link"
    if (record.get("committee") or "").strip():
        return f"a committee meeting link ({record['committee'].strip()})"
    link = (record.get("link") or "").strip()
    entry = texting.LINKS.get(link)
    if entry:
        return entry.get("label") or link
    return link or "a link"


def _brief_sends(number):
    """Successful texts to this number from texting's outcome
    ledger, newest first, capped: (when, subject) pairs. A
    refused or failed send is not a transaction and never
    appears."""
    path = _sends_path()
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as fh:
        for ln in fh:
            ln = ln.strip()
            if not ln:
                continue
            try:
                record = json.loads(ln)
            except json.JSONDecodeError:
                continue
            if not record.get("ok"):
                continue
            if texting.canonical(record.get("to") or "") != number:
                continue
            when = _when_line(record)
            if not when:
                continue
            out.append((when, _send_subject(record)))
    return list(reversed(out))[:BRIEF_MAX_TRANSACTIONS]


def client_brief(session):
    """The CLIENT BRIEF for this call's system prompt, or ""
    when there is none: the caller is not on the opt-in list
    (the setup verdict decides — the same single verdict the
    opt-in line states), or the line holds no earlier contact
    with them, in which case the greeting by name stands
    alone and no brief is carried."""
    try:
        verdict = getattr(session, "caller_optin", None) or {}
        if not verdict.get("opted_in"):
            return ""
        number = texting.canonical(verdict.get("number") or "")
        if not number:
            return ""
        interactions = _brief_interactions(
            number, getattr(session, "call_sid", None)
        )
        sends = _brief_sends(number)
        if not interactions and not sends:
            return ""
        # The heading names the client the way she will
        # greet them: the familiar form, the first name
        # (brain 2026-12-28.6). The full recorded name
        # stays whole on the opt-in record and in message
        # attribution; only this heading — the greeting
        # context — shortens.
        name = texting.familiar_name(verdict.get("name") or "")
        lines = [
            "CLIENT BRIEF — "
            + (name or "this caller")
            + ": what this line's own records hold from earlier "
            "contact with this client, assembled in code when "
            "this call connected. It is the history behind the "
            "greeting: let it inform how you open and answer, "
            "the way you would with a client you know. Do not "
            "recite it or read it back as a list, and never "
            "mention any other caller."
        ]
        if interactions:
            lines.append("Recent interactions with this client:")
            lines.extend("- " + line for line in interactions)
        if sends:
            lines.append("Recent texts sent to them:")
            lines.extend(
                f"- {when}: texted {subject}" for when, subject in sends
            )
            subjects = []
            for _, subject in sends:
                if subject not in subjects:
                    subjects.append(subject)
            lines.append(
                "What the record shows they have asked about: "
                + "; ".join(subjects)
                + "."
            )
        return "\n".join(lines)
    except Exception:  # noqa: BLE001 - a brief must never break a call
        return ""


# ---------------------------------------------------------------------------
# Inbound SMS (Dec 20, 2026): the text door. Twilio posts every text
# sent to Jessie's number to POST /sms (registered in tac_app.py,
# and in app.py for rollback parity); the handler there hands the
# parsed form fields to save_inbound_sms below. The text is filed
# in THIS store, in the standard record shape, so the main Jessie's
# GET /messages poll surfaces text replies alongside voice
# messages with no new wiring on her side. There is deliberately
# NO auto-reply: a human reads these, and Steve approves any
# response.
#
# Dec 27, 2026 (brain 2026-12-27.1): one keyword class IS acted
# on, in code, though never answered: a stop keyword (STOP,
# STOPALL, UNSUBSCRIBE, CANCEL, END, QUIT — the whole message,
# case-insensitive) takes the sender's number off the relay's
# own opt-in list via texting.remove_optin, so the promise every
# text carries ("Reply STOP to end") is kept by this service
# itself, not only by Twilio's layer. The text is still filed
# like any other — the record of the STOP stays on the desk.
# ---------------------------------------------------------------------------


class _SmsSession:
    """The minimal session shape save_message reads (from_number,
    call_sid) for a text: there is no call, so call_sid is None."""

    def __init__(self, from_number):
        self.from_number = from_number
        self.call_sid = None


# The stop keywords (Dec 27, 2026): the standard carrier set.
# A text whose WHOLE body is one of these (any case, surrounding
# whitespace ignored) is an opt-out instruction, not a message
# to answer. Anything longer — "please stop", "STOP!" — is an
# ordinary text for a human to read.
STOP_KEYWORDS = frozenset(
    {"STOP", "STOPALL", "UNSUBSCRIBE", "CANCEL", "END", "QUIT"}
)


def is_stop_keyword(body):
    """True iff the whole text is one stop keyword."""
    return (body or "").strip().upper() in STOP_KEYWORDS


def save_inbound_sms(from_number, body, message_sid=""):
    """File one inbound text in the phone-message store.

    The record is the standard store shape (see save_message) with
    source="inbound-sms". caller_name is resolved from the opt-in
    list when the number is on it — the list is read directly, not
    through check_optin: this is a name lookup, not a consent
    decision, and it must not write an opt-in audit line. A number
    with no entry is filed as "Text message (name not stated)",
    the text counterpart of the sweep's "Phone caller (name not
    stated)". callback_number is the sender's own number: for a
    text, the way back IS the number it came from.

    Returns save_message's result dict. Never raises for ordinary
    bad input — an empty body or a missing number is a refusal
    dict, so the webhook can always answer Twilio its empty TwiML.
    The Twilio MessageSid is accepted for the relay log line; the
    store's record shape has no field for it and none is added.

    A stop keyword (Dec 27, 2026, brain 2026-12-27.1) is filed
    like any other text AND acted on: after the save, the
    sender's number comes off the opt-in list via
    texting.remove_optin (a no-op when it was never on). The
    removal is named in the log line below; the removal's own
    audit line lives in optin-checks.jsonl (texting._log_check).
    """
    raw = (from_number or "").strip()
    number = texting.canonical(raw)
    message = (body or "").strip()
    if not message:
        return {"ok": False, "error": "empty_message"}
    if not number and not raw:
        return {"ok": False, "error": "no_number"}
    caller_name = ""
    if number:
        for entry in texting.list_optins():
            if entry["number"] == number:
                caller_name = (entry.get("name") or "").strip()
                break
    if not caller_name:
        caller_name = "Text message (name not stated)"
    result = save_message(
        _SmsSession(number or raw),
        caller_name,
        message,
        callback_number=number or raw,
        source="inbound-sms",
    )
    removed = None
    if number and is_stop_keyword(message):
        removed = texting.remove_optin(number, source="stop-text")
    print(
        "inbound sms: "
        f"from={number or raw} sid={message_sid or '(none)'} "
        f"saved={bool(result.get('ok'))}"
        + (f" optin_removed={removed is not None}" if number and is_stop_keyword(message) else ""),
        flush=True,
    )
    return result
