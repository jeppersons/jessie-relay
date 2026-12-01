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
"""

import json
import os
import urllib.request
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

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
            "caller has confirmed it is right. The result tells you "
            "whether the message was actually saved: only if it says "
            "saved may you tell the caller Steve will get it. If it "
            "says it could not be saved, apologize, say the message "
            "line is having trouble, and suggest they reach Steve on "
            "his own number or call back — do not promise delivery."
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
            },
            "required": ["caller_name", "message"],
        },
    }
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


def save_message(session, caller_name, message, callback_number="", source="in-call-tool"):
    """Persist one confirmed phone message. Returns a result dict.

    `source` records how the message reached the store: "in-call-tool"
    when the conversational model invoked save_phone_message during
    the call, "end-of-call-sweep" when the deterministic sweep in
    sweep.py recovered it from the transcript after hang-up.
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
    if not record["caller_name"] or not record["message"]:
        return {"ok": False, "error": "name_and_message_required"}
    try:
        path = store_path()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"store_failed:{exc}"}
    record["sink"] = _forward_to_sink(record)
    return {"ok": True, "saved": True, "id": record["id"], "sink": record["sink"]}


def execute_save(session, tool_input):
    """Tool entry point: returns a JSON string for the tool_result."""
    tool_input = tool_input or {}
    result = save_message(
        session,
        tool_input.get("caller_name", ""),
        tool_input.get("message", ""),
        tool_input.get("callback_number", ""),
    )
    if result.get("ok"):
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
    return json.dumps(result)


def read_messages(limit=20):
    """Newest-first list of stored messages (for GET /messages)."""
    path = store_path()
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        lines = [ln for ln in fh.read().splitlines() if ln.strip()]
    out = []
    for ln in lines[-max(1, limit):]:
        try:
            out.append(json.loads(ln))
        except json.JSONDecodeError:
            continue
    return list(reversed(out))
