"""Per-call diagnostic log + automatic field reports.

Added Dec 25, 2026 (twin brain 2026-12-25.3), at Steve's direction:
the next test round is not scripted — it is random real calls (the
Tim Chambless and Iva Williams beta deployment and whoever they
bring). Diagnosis after the fact depends on the capture being in
the code BEFORE the calls happen, so every call now writes its own
record as it goes:

- call-log.jsonl, beside the phone-message store: one JSON line per
  event, keyed by call sid — the session's opt-in verdict and how it
  was established ("verdict"), each turn as heard and as spoken
  ("turn"), every action attempted with its outcome and the rule
  that decided it ("action": executed / blocked_gate /
  blocked_ledger / error / no_passages), every web address she
  speaks with the LINKS key it came from ("url_spoken"), and every
  issue she hits ("issue": a question the record does not cover, a
  feed that cannot be reached, a tool that is down).

- Automatic field reports: the moments the Round 3 scorecard named
  are filed by code at the moment they happen, into the phone-
  message store itself (kind="field_report", source=
  "auto-field-report", the same shape phonemsg.save_field_report
  writes), so the main Jessie's GET /messages poll surfaces them
  next to the messages — a duplicate send or save the ledger
  blocked, a link key that is not in the LINKS table, a callback
  number corrected mid-call, an address spoken that is not in the
  table, a closing line about to contradict the ledger, and the
  issue-fallback report that links an unmet need to the message
  she took for it. (A garble she could not resolve remains the
  end-of-call sweep's field-report job — sweep.py's breakdown
  arbitration — now joined by this module's in-call issue events.)

Nothing here ever raises: a logging failure must not break a call,
so every public function swallows its own errors after a best
effort. Nothing here is emailed; the log and the reports wait in
the store for the main Jessie to pull, exactly like messages.

Paths follow the message store's own rule (PHONE_MSG_FILE env,
else /data when the Fly volume is mounted, else beside this file),
so the sandbox env vars that keep tests off the production store
keep this module off it too.
"""

import json
import os
import re
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

DENVER = ZoneInfo("America/Denver")


def _msg_store_path():
    env = os.environ.get("PHONE_MSG_FILE")
    if env:
        return env
    if os.path.isdir("/data"):
        return "/data/phone-messages.jsonl"
    return os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "phone-messages.jsonl"
    )


def log_path():
    """call-log.jsonl beside the phone-message store."""
    return os.path.join(
        os.path.dirname(_msg_store_path()) or ".", "call-log.jsonl"
    )


def _append(path, record):
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
        return True
    except Exception:  # noqa: BLE001 - logging must never break a call
        return False


def _stamp(record):
    now_utc = datetime.now(timezone.utc)
    record["ts"] = now_utc.astimezone(DENVER).isoformat()
    record["ts_utc"] = now_utc.isoformat()
    return record


def log_event(session, event, **fields):
    """Append one diagnostic line for this call. Never raises."""
    try:
        record = _stamp(
            {
                "kind": "call_log",
                "event": event,
                "call_sid": getattr(session, "call_sid", None),
                "caller_number": getattr(session, "from_number", None),
            }
        )
        record.update(fields)
        _append(log_path(), record)
        return record
    except Exception:  # noqa: BLE001
        return None


def log_verdict(session):
    """The session's opt-in verdict, and how it was established:
    computed in code by texting.check_optin at call setup
    (Session.setup), never by the model."""
    verdict = getattr(session, "caller_optin", None)
    if not verdict:
        return None
    return log_event(
        session,
        "verdict",
        verdict=dict(verdict),
        source="session-setup (texting.check_optin)",
    )


def log_turn(session, role, text):
    """One conversational turn: the caller's words as heard
    (role="caller") or Jessie's reply as spoken (role="jessie")."""
    return log_event(session, "turn", role=role, text=text or "")


def log_action(session, action, outcome, rule, **detail):
    """One action attempted on the call — a send, a save, a
    lookup — with its outcome and the rule that decided it."""
    return log_event(
        session, "action", action=action, outcome=outcome, rule=rule, **detail
    )


def log_issue(session, issue):
    """An issue hit mid-call (spec Part C-2): the plain fact of
    where she ran out of road, at the moment it happened."""
    return log_event(session, "issue", issue=issue)


# ---------------------------------------------------------------------------
# Spoken-address policing (Round 3 finding 5 / spec item 9): she may
# speak only addresses that are in her material. The checkable core
# of that rule is the project's own domains — an address on
# mtolympusproject.org (any subdomain, e.g. the dashboard's
# karellen.) is sanctioned only when it is the canonical "url" of a
# LINKS table entry, plus the one spoken-only page her instructions
# carry that has no table entry (the AI Constitution notebook page).
# NotebookLM addresses are text-only by instruction, so a spoken one
# is flagged too. Other domains (le.utah.gov bill pages read aloud
# from a live lookup) are the lookup tools' verified output, not
# hers to invent, and are not policed here.
# ---------------------------------------------------------------------------

_SPOKEN_EXTRA_URLS = {
    "mtolympusproject.org/ai-constitution/",
}

_URL_RE = re.compile(
    r"(?:https?://)?(?:[a-z0-9-]+\.)*mtolympusproject\.org[^\s\"'<>\)\]\u2014\u2013]*"
    r"|(?:https?://)?notebook\.google\.com[^\s\"'<>\)\]\u2014\u2013]*",
    re.IGNORECASE,
)


def _normalize_spoken(raw):
    """A spoken address in canonical comparison form: no scheme,
    no query, no trailing punctuation, a trailing slash on any
    path (bare domain -> domain + '/')."""
    u = (raw or "").strip().rstrip(".,;:!?")
    u = re.sub(r"^https?://", "", u, flags=re.IGNORECASE)
    u = u.split("?")[0].split("#")[0]
    if "/" not in u:
        u += "/"
    elif not u.endswith("/"):
        # A file path (.pdf, .mp4) keeps its exact form; a page
        # path gains the table's trailing slash.
        last = u.rsplit("/", 1)[-1]
        if "." not in last:
            u += "/"
    return u.lower()


def _sanctioned_spoken():
    """normalized address -> LINKS key (or "spoken-only"). Built
    from texting.LINKS on each call of the scan — the table is
    small and this keeps one source of truth."""
    import texting

    table = {}
    for key, entry in texting.LINKS.items():
        normalized = _normalize_spoken(entry.get("url", ""))
        if normalized.startswith("notebook.google.com"):
            # The NotebookLM addresses are in the table for
            # TEXTING only — her instructions are explicit that
            # they are never spoken aloud (nobody can write one
            # down from a phone call), so they are NOT sanctioned
            # spoken addresses and a spoken one is flagged.
            continue
        table[normalized] = key
    for extra in _SPOKEN_EXTRA_URLS:
        table.setdefault(extra, "spoken-only")
    return table


def scan_spoken_urls(text):
    """Every project-domain address in a spoken reply, as
    (address_as_spoken, LINKS key or None). None means the address
    is NOT in the table — the Round 3 improvised-address defect,
    caught at the moment of speech."""
    if not text:
        return []
    table = _sanctioned_spoken()
    out = []
    for match in _URL_RE.finditer(text):
        raw = match.group(0).rstrip(".,;:!?")
        out.append((raw, table.get(_normalize_spoken(raw))))
    return out


# ---------------------------------------------------------------------------
# Automatic field reports (spec item 9): filed by code, at the
# moment, into the phone-message store in phonemsg.save_field_
# report's record shape so existing readers (the GET /messages
# poll, recall's field-report exclusion) treat them exactly like
# the sweep's reports.
# ---------------------------------------------------------------------------


def file_field_report(session, caller_goal, where_it_broke, what_twin_did,
                      caller_name=""):
    """Write one automatic field report. Returns the record, or
    None on any failure. Never raises."""
    try:
        goal = (caller_goal or "").strip()
        broke = (where_it_broke or "").strip()
        did = (what_twin_did or "").strip()
        if not goal and not broke:
            return None
        parts = ["Field report — filed automatically by the call logger."]
        if goal:
            parts.append(f"Caller was trying to: {goal}.")
        if broke:
            parts.append(f"Where it broke: {broke}.")
        if did:
            parts.append(f"What the twin did: {did}.")
        record = _stamp(
            {
                "id": uuid.uuid4().hex,
                "caller_number": getattr(session, "from_number", None),
                "call_sid": getattr(session, "call_sid", None),
                "caller_name": (caller_name or "").strip() or "unknown caller",
                "callback_number": "",
                "message": " ".join(parts),
                "source": "auto-field-report",
                "kind": "field_report",
                "caller_goal": goal,
                "where_it_broke": broke,
                "what_twin_did": did,
            }
        )
        return record if _append(_msg_store_path(), record) else None
    except Exception:  # noqa: BLE001
        return None
