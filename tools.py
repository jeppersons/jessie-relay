"""Read-only Google tools for Jessie's phone brain.

First pass (Nov 30, 2026): exactly two tools, both READ-ONLY.

- list_upcoming_events: Steve's primary Google Calendar, next 7 days.
- search_gmail: search Steve's Gmail, return subject / sender / date /
  a short snippet. Never full bodies, never send.

There is deliberately NO send, create, edit, or delete capability here.
Steve's standing rule: nothing gets sent, spent, booked, or promised
without his approval — and a phone caller must never be able to trigger
a send. These tools only read.

Credentials: the relay runs on Fly, outside Muse's connectors, so it
uses its OWN Google OAuth credentials, supplied as environment variables
(Fly secrets):

- GOOGLE_CLIENT_ID
- GOOGLE_CLIENT_SECRET
- GOOGLE_REFRESH_TOKEN   (minted once by google_auth.py, see README)

Until all three are present, tools_enabled() is False and every tool
call returns a graceful "not connected yet" result instead of raising —
the brain stays up and the tools stay dark.
"""

import base64
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

DENVER = ZoneInfo("America/Denver")

TOKEN_URL = "https://oauth2.googleapis.com/token"
CALENDAR_API = "https://www.googleapis.com/calendar/v3"
GMAIL_API = "https://www.googleapis.com/gmail/v1"

REQUIRED_ENV = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN")


def tools_enabled():
    """True only when the relay's own Google OAuth credentials are set."""
    return all(os.environ.get(name) for name in REQUIRED_ENV)


def tools_status():
    """Health-endpoint wording: 'enabled' or 'dark-pending-auth'."""
    return "enabled" if tools_enabled() else "dark-pending-auth"


# ---------------------------------------------------------------------------
# Anthropic tool definitions (native Messages API `tools` parameter)
# ---------------------------------------------------------------------------

TOOL_DEFINITIONS = [
    {
        "name": "list_upcoming_events",
        "description": (
            "List upcoming events on Steve Jepperson's primary Google "
            "Calendar for the next 7 days. Read-only. Use when a caller "
            "asks what is on Steve's calendar, what is coming up, or "
            "whether Steve is free or busy at some point this week."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "description": "How many days ahead to look, 1 to 7. Default 7.",
                }
            },
            "required": [],
        },
    },
    {
        "name": "search_gmail",
        "description": (
            "Search Steve Jepperson's Gmail and return matching messages "
            "with subject, sender, date, and a short snippet. Read-only: "
            "this can never send, reply to, or modify mail. Use when a "
            "caller asks about recent email, or whether someone wrote "
            "about a topic."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "Gmail search query, e.g. 'from:iva' or "
                        "'subject:invoice newer_than:7d'. Use "
                        "'newer_than:7d' for a general recent-mail check."
                    ),
                },
                "max_results": {
                    "type": "integer",
                    "description": "How many messages to return, 1 to 5. Default 5.",
                },
            },
            "required": ["query"],
        },
    },
]


def execute_tool(name, tool_input):
    """Run one tool call and return a JSON string for the tool_result.

    Never raises: every failure mode (tools dark, Google error, bad
    input) comes back as a plain result the model can speak around.
    """
    tool_input = tool_input or {}
    if not tools_enabled():
        return json.dumps(
            {
                "ok": False,
                "error": "google_not_connected",
                "note": (
                    "Jessie's calendar and email tools are not connected "
                    "yet. Say so honestly and offer to take a message "
                    "for Steve."
                ),
            }
        )
    try:
        if name == "list_upcoming_events":
            days = int(tool_input.get("days") or 7)
            days = max(1, min(days, 7))
            return json.dumps({"ok": True, "events": list_upcoming_events(days)})
        if name == "search_gmail":
            query = str(tool_input.get("query") or "").strip()
            if not query:
                return json.dumps({"ok": False, "error": "empty_query"})
            max_results = int(tool_input.get("max_results") or 5)
            max_results = max(1, min(max_results, 5))
            return json.dumps(
                {"ok": True, "messages": search_gmail(query, max_results)}
            )
        return json.dumps({"ok": False, "error": f"unknown_tool:{name}"})
    except Exception as exc:  # noqa: BLE001 - tools must never crash a call
        return json.dumps({"ok": False, "error": f"tool_failed:{exc}"})


# ---------------------------------------------------------------------------
# Google plumbing (stdlib only)
# ---------------------------------------------------------------------------

def _access_token():
    body = urllib.parse.urlencode(
        {
            "client_id": os.environ["GOOGLE_CLIENT_ID"],
            "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
            "refresh_token": os.environ["GOOGLE_REFRESH_TOKEN"],
            "grant_type": "refresh_token",
        }
    ).encode()
    req = urllib.request.Request(TOKEN_URL, data=body, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode())["access_token"]


def _get_json(url, token):
    req = urllib.request.Request(
        url, headers={"Authorization": "Bearer " + token}, method="GET"
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode())


def list_upcoming_events(days=7):
    """Upcoming events on the primary calendar, soonest first.

    Each event is converted HERE, in code, into one plain-English
    sentence in Denver time — "Monday, December 7, 2026 at 1:45 PM
    to 3:15 PM — Movie Club (Broadway Centre Cinemas)". The brain
    reads these finished sentences; it never sees a raw timestamp,
    so it never has to work out a weekday or a date itself. (The
    Dec 5, 2026 failure this fixes: the tool returned the right
    events, but as raw ISO strings, and the model did the date
    math in its head and paired real events with wrong days.)
    """
    token = _access_token()
    now = datetime.now(timezone.utc)
    params = urllib.parse.urlencode(
        {
            "timeMin": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "timeMax": (now + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": "25",
        }
    )
    data = _get_json(f"{CALENDAR_API}/calendars/primary/events?{params}", token)
    return [_format_event(item) for item in data.get("items", [])]


def _format_day(dt):
    """'Monday, December 7, 2026' — weekday computed by code."""
    return f"{dt:%A, %B} {dt.day}, {dt.year}"


def _format_time(dt):
    """'1:45 PM' (no leading zero on the hour)."""
    return dt.strftime("%I:%M %p").lstrip("0")


def _format_event(item):
    """One Google Calendar item -> one plain-English Denver-time
    sentence the brain can read verbatim."""
    title = item.get("summary", "(no title)")
    location = (item.get("location") or "").strip()
    suffix = f" — {title}" + (f" ({location})" if location else "")
    start = item.get("start", {}) or {}
    if start.get("dateTime"):
        begin = datetime.fromisoformat(start["dateTime"]).astimezone(DENVER)
        sentence = f"{_format_day(begin)} at {_format_time(begin)}"
        end_raw = (item.get("end") or {}).get("dateTime")
        if end_raw:
            end = datetime.fromisoformat(end_raw).astimezone(DENVER)
            if end.date() == begin.date():
                sentence += f" to {_format_time(end)}"
            else:
                sentence += f" to {_format_day(end)} at {_format_time(end)}"
        return sentence + suffix
    if start.get("date"):
        day = datetime.strptime(start["date"], "%Y-%m-%d")
        return f"{_format_day(day)} (all day)" + suffix
    return suffix.lstrip(" —")


def search_gmail(query, max_results=5):
    """Search Gmail; return subject/sender/date/snippet per message."""
    token = _access_token()
    params = urllib.parse.urlencode({"q": query, "maxResults": str(max_results)})
    listing = _get_json(f"{GMAIL_API}/users/me/messages?{params}", token)
    out = []
    for ref in listing.get("messages", []):
        meta_params = urllib.parse.urlencode(
            {"format": "metadata", "metadataHeaders": ["Subject", "From", "Date"]}
        )
        msg = _get_json(
            f"{GMAIL_API}/users/me/messages/{ref['id']}?{meta_params}", token
        )
        headers = {
            h.get("name", ""): h.get("value", "")
            for h in msg.get("payload", {}).get("headers", [])
        }
        out.append(
            {
                "subject": headers.get("Subject", "(no subject)"),
                "from": headers.get("From", ""),
                "date": headers.get("Date", ""),
                "snippet": (msg.get("snippet") or "")[:200],
            }
        )
    return out


# Kept for possible future use; nothing in the read-only pass decodes bodies.
def _b64_decode(data):
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
