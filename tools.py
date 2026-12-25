"""Read-only tools for Jessie's phone brain.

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

Until all three are present, tools_enabled() is False and every Google
tool call returns a graceful "not connected yet" result instead of
raising — the brain stays up and the Google tools stay dark.

Third tool (Dec 8, 2026): search_project_site — read-only answers
from the Mount Olympus Project's OWN public web pages and the
Legislative Briefing Dashboard. It needs no credentials (the pages
are public), so it is deliberately NOT gated on the Google env: it
works while the Google tools are dark. See the site-knowledge
section below for the page set, the cache, and the grounding rule.

Fourth tool (Dec 25, 2026, brain 2026-12-25.1): lookup_bill_links —
Utah bill links by verified construction. The Dec 25 link audit
(rec 8) asked that bill links be buildable at call time but only
ever passed along VERIFIED: the Legislature's URLs are
deterministic (le.utah.gov/~{year}/bills/static/{PREFIX}{NNNN}.html
for the status page, /Session/{year}/bills/introduced/
{PREFIX}{NNNN}.pdf for the introduced text), so the tool builds
both from the caller's resolved designator and live-checks each
before returning it. A link that does not verify is never
returned — the brain says so and takes a message instead of
improvising an address, the exact failure the Round 3 gate test
caught on the spoken surface. Like the site tool, it reads public
pages and is NOT gated on the Google env. See the bill-lookup
section at the end of this module.

Fifth tool (Dec 25, 2026, brain 2026-12-25.2):
lookup_committee_meetings — the standing-committee schedule from
the Legislative Briefing Dashboard's morning feed (its data.json
`hearings` list, the same meetings the daily docket check reads).
Same honesty family as the bill lookup: the tool returns ONLY
what the feed contains — committee, date, time, room, and a
meeting record's own link when the feed carries one — and never
constructs a meeting or streaming address. While the feed lists
nothing it returns a plain no-meetings result and the brain says
the schedule is not posted yet. (Brain .2 also gave the bill
lookup a send pipe — text_bill_links, in texting.py — after
Steve's Dec 25 test call showed the lookup's verified addresses
had no way to reach a caller by text.)
"""

import base64
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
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
    {
        "name": "search_project_site",
        "description": (
            "Search the Mount Olympus Project's own public web pages "
            "— the front door, Jessie in the Bottle, the Legislators "
            "Briefing Book, and The Debates at mtolympusproject.org — "
            "plus the Legislative Briefing Dashboard, and return "
            "excerpts from the live pages. Read-only, and needs no "
            "credentials, so it works even when the calendar/email "
            "tools are dark. Use when a caller asks what the Mount "
            "Olympus Project is, what is on those pages or in the "
            "briefing book, what the notebooks cover, or about the "
            "Utah legislative docket: session dates, deadlines, open "
            "comment windows, upcoming events. Answer ONLY from the "
            "returned excerpts — never from your own memory of the "
            "project or the docket. If the excerpts do not cover the "
            "question, say so honestly and offer to take a message "
            "for Steve."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "The caller's question or topic in their own "
                        "words, e.g. 'when does the session convene' "
                        "or 'what is the front door page about'."
                    ),
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "lookup_bill_links",
        "description": (
            "Get the Utah Legislature links for ONE specific bill: "
            "its status page and its introduced text. The links are "
            "built from the bill number and CHECKED LIVE before "
            "they come back — only links that answer are returned. "
            "Use when a caller asks for the link to a bill's page "
            "or text. Give the bill exactly as resolved — letters "
            "then number, e.g. 'HB 54', 'SB 64', 'SCR 3' — and the "
            "session year (default 2027). Pass along ONLY the exact "
            "addresses this tool returns, read aloud exactly as "
            "returned. To TEXT a bill's links to a caller on the "
            "opt-in list, use text_bill_links instead — it rebuilds "
            "and re-verifies the addresses in code and sends them "
            "itself; never copy an address out of this result into "
            "a text. NEVER recite a le.utah.gov address from "
            "memory. If the tool finds no live page, say so plainly "
            "and offer to take a message for Steve."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "bill": {
                    "type": "string",
                    "description": (
                        "The bill designator: prefix then number, "
                        "e.g. 'HB 54', 'S.B. 64', 'SCR 3'. Prefixes: "
                        "HB, SB, HCR, SCR, HJR, SJR, HR, SR."
                    ),
                },
                "year": {
                    "type": "integer",
                    "description": (
                        "The session year the bill belongs to. "
                        "Default 2027."
                    ),
                },
            },
            "required": ["bill"],
        },
    },
    {
        "name": "lookup_committee_meetings",
        "description": (
            "Look up Utah legislative committee meetings from the "
            "Legislative Briefing Dashboard's morning feed — the "
            "schedule the project publishes each day. Returns ONLY "
            "what the feed lists: the committee, the date and time, "
            "the room, what is on the agenda when one is posted, "
            "and the meeting's own link when the feed's record "
            "carries one. Use when a caller asks when a committee "
            "meets, what meetings are coming up, or for a meeting's "
            "link. Pass the committee name when the caller names "
            "one; leave it empty for the upcoming schedule. NEVER "
            "state a meeting time, place, agenda item, or link "
            "this tool did not return — if it lists no meetings, "
            "say the schedule is not posted yet and offer to take "
            "a message for Steve. To TEXT a meeting's link to a "
            "caller on the opt-in list, use text_meeting_link — it "
            "re-reads the feed in code and sends the record's own "
            "link itself."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "committee": {
                    "type": "string",
                    "description": (
                        "The committee the caller named, e.g. "
                        "'House Education' or 'Senate Judiciary'. "
                        "Empty for the upcoming schedule as a whole."
                    ),
                },
            },
            "required": [],
        },
    },
]


def execute_tool(name, tool_input):
    """Run one tool call and return a JSON string for the tool_result.

    Never raises: every failure mode (tools dark, Google error, bad
    input) comes back as a plain result the model can speak around.
    """
    tool_input = tool_input or {}
    # The site-knowledge tool reads PUBLIC pages and needs no Google
    # credentials, so it is handled BEFORE the Google gate: it must
    # keep working while the calendar/email tools are dark.
    if name == "search_project_site":
        try:
            query = str(tool_input.get("query") or "").strip()
            if not query:
                return json.dumps({"ok": False, "error": "empty_query"})
            return json.dumps(search_project_site(query))
        except Exception as exc:  # noqa: BLE001 - tools must never crash a call
            return json.dumps({"ok": False, "error": f"tool_failed:{exc}"})
    # The bill lookup also reads only PUBLIC pages (live checks at
    # le.utah.gov), so it too runs BEFORE the Google gate.
    if name == "lookup_bill_links":
        try:
            bill = str(tool_input.get("bill") or "").strip()
            if not bill:
                return json.dumps({"ok": False, "error": "empty_bill"})
            return json.dumps(
                lookup_bill_links(bill, tool_input.get("year") or 2027)
            )
        except Exception as exc:  # noqa: BLE001 - tools must never crash a call
            return json.dumps({"ok": False, "error": f"tool_failed:{exc}"})
    # The committee-meeting lookup reads only the project's OWN
    # published feed, so it too runs BEFORE the Google gate.
    if name == "lookup_committee_meetings":
        try:
            committee = str(tool_input.get("committee") or "").strip()
            return json.dumps(lookup_committee_meetings(committee))
        except Exception as exc:  # noqa: BLE001 - tools must never crash a call
            return json.dumps({"ok": False, "error": f"tool_failed:{exc}"})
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


# ---------------------------------------------------------------------------
# Site knowledge (Dec 8, 2026): answers from the project's own pages
#
# The twin is the Mount Olympus Project's public phone line, so she
# should be able to say what the project is, what the briefing book
# holds, and where the legislative docket stands — from the LIVE
# pages, never from the model's memory (Steve's clean-generation
# rule: figures come from documents, not from the model's head).
#
# Design:
# - A small, fixed page set (below). Nothing outside it is fetched.
# - Pages are fetched at most once per cache TTL (default 6 hours,
#   SITE_CACHE_TTL_SECONDS) per process, with an identifying
#   User-Agent — polite by construction; a phone line cannot hammer
#   the site through this tool.
# - The tool returns scored EXCERPTS (title + URL + the paragraphs
#   that match the question), and the tool description instructs
#   the brain to answer only from them. A page that fails to load
#   falls back to its stale cached copy; if every page fails and
#   nothing is cached, the result is an honest error the twin can
#   speak around.
# ---------------------------------------------------------------------------

SITE_PAGES = [
    ("front_door", "the front door", "https://mtolympusproject.org/front-door/"),
    ("bottle", "Jessie in the Bottle", "https://mtolympusproject.org/jessie-in-the-bottle/"),
    ("briefing", "the Legislators Briefing Book", "https://mtolympusproject.org/legislative-briefing/"),
    ("debates", "The Debates", "https://mtolympusproject.org/the-debates/"),
    ("dashboard", "the Legislative Briefing Dashboard", "https://karellen.mtolympusproject.org/"),
]

_SITE_USER_AGENT = (
    "jessie-relay site-knowledge (Steve Jepperson's assistant line; "
    "reads the Mount Olympus Project's own public pages)"
)
_SITE_MAX_TEXT_CHARS = 15000
_SITE_EXCERPTS_PER_PAGE = 3
_SITE_EXCERPT_CHARS = 400

# key -> {"fetched_at": datetime, "title": str, "paragraphs": [str]}
_site_cache = {}

_STOPWORDS = {
    "the", "and", "for", "what", "when", "where", "which", "who",
    "how", "does", "did", "are", "was", "were", "about", "with",
    "from", "that", "this", "have", "has", "can", "you", "your",
}


def _site_ttl_seconds():
    try:
        return max(60, int(os.environ.get("SITE_CACHE_TTL_SECONDS", "21600")))
    except ValueError:
        return 21600


def _fetch_html(url):
    """One polite GET of a public page. Separated so tests can stub
    it (same pattern as _get_json)."""
    req = urllib.request.Request(
        url, headers={"User-Agent": _SITE_USER_AGENT}, method="GET"
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode("utf-8", "replace")


class _TextExtractor(HTMLParser):
    """HTML -> (title, paragraphs). Drops script/style/noscript and
    splits paragraphs at block-level tags, so excerpts are readable
    spoken-source text rather than a tag salad."""

    _SKIP = {"script", "style", "noscript", "svg"}
    _BLOCK = {
        "p", "div", "li", "ul", "ol", "tr", "section", "article",
        "header", "footer", "main", "h1", "h2", "h3", "h4", "h5",
        "h6", "br", "table", "blockquote", "figure",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self.title_parts = []
        self._current = []
        self.paragraphs = []

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip_depth += 1
        elif tag == "title":
            self._in_title = True
        elif tag in self._BLOCK:
            self._flush()

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1
        elif tag == "title":
            self._in_title = False
        elif tag in self._BLOCK:
            self._flush()

    def _flush(self):
        text = " ".join(" ".join(self._current).split())
        self._current = []
        if len(text) >= 3:
            self.paragraphs.append(text)

    def handle_data(self, data):
        if self._skip_depth:
            return
        if self._in_title:
            self.title_parts.append(data)
        elif data.strip():
            self._current.append(data.strip())

    def finish(self):
        self._flush()
        title = " ".join(" ".join(self.title_parts).split())
        # De-duplicate consecutive repeats (nav menus echo themselves
        # in WordPress themes) and cap the stored text.
        out, total = [], 0
        for para in self.paragraphs:
            if out and out[-1] == para:
                continue
            out.append(para)
            total += len(para)
            if total >= _SITE_MAX_TEXT_CHARS:
                break
        return title, out


def _html_to_paragraphs(html):
    parser = _TextExtractor()
    parser.feed(html)
    return parser.finish()


def _site_page(key, label, url):
    """The cached page, refetched only when stale. Returns None when
    the page has never loaded and cannot be fetched now."""
    cached = _site_cache.get(key)
    now = datetime.now(timezone.utc)
    if cached and (now - cached["fetched_at"]).total_seconds() < _site_ttl_seconds():
        return cached
    try:
        title, paragraphs = _html_to_paragraphs(_fetch_html(url))
        if not paragraphs:
            raise ValueError("no readable text")
        entry = {"fetched_at": now, "title": title, "paragraphs": paragraphs}
        _site_cache[key] = entry
        return entry
    except Exception:  # noqa: BLE001 - a dead page must not kill the tool
        return cached  # stale beats nothing; None if never loaded


def _query_terms(query):
    words = re.findall(r"[a-z0-9][a-z0-9'\-]*", (query or "").lower())
    return [w for w in words if len(w) >= 3 and w not in _STOPWORDS]


def search_project_site(query):
    """Search the project pages + dashboard for excerpts answering
    the query. Returns a result dict (never raises for fetch
    problems): {ok, query, sources: [{page, url, title, excerpts}],
    note} — plus dashboard_stamp when the dashboard's refresh line
    is on the page, so the twin can date the docket facts she gives.
    """
    terms = _query_terms(query)
    sources = []
    loaded = 0
    dashboard_stamp = ""
    for key, label, url in SITE_PAGES:
        page = _site_page(key, label, url)
        if page is None:
            continue
        loaded += 1
        if key == "dashboard":
            for para in page["paragraphs"]:
                if "refreshed from" in para.lower():
                    dashboard_stamp = para
                    break
        scored = []
        for para in page["paragraphs"]:
            low = para.lower()
            score = sum(1 for term in set(terms) if term in low)
            if score:
                scored.append((score, para))
        scored.sort(key=lambda item: -item[0])
        excerpts = [
            para[:_SITE_EXCERPT_CHARS] for _, para in scored[:_SITE_EXCERPTS_PER_PAGE]
        ]
        if excerpts:
            sources.append(
                {"page": label, "url": url, "title": page["title"], "excerpts": excerpts}
            )
    if not loaded:
        return {
            "ok": False,
            "error": "site_unreachable",
            "note": (
                "The project website could not be reached just now. "
                "Say so honestly and offer to take a message for Steve."
            ),
        }
    result = {
        "ok": True,
        "query": query,
        "sources": sources,
        "note": (
            "Answer ONLY from these excerpts, in plain spoken words, "
            "and name the page an answer comes from when it helps. "
            "If they do not cover the caller's question, say the "
            "pages don't seem to cover it and offer to take a "
            "message for Steve — never fill the gap from memory."
        ),
    }
    if dashboard_stamp:
        result["dashboard_stamp"] = dashboard_stamp
    if not sources:
        result["note"] = (
            "The project pages were read, but nothing on them matched "
            "the caller's question. Say so honestly — do not answer "
            "from memory — and offer to take a message for Steve."
        )
    return result


# ---------------------------------------------------------------------------
# Utah bill link lookup (Dec 25, 2026, brain 2026-12-25.1).
#
# Audit rec 8: bills by verified lookup, never by memory. The
# Legislature's URLs are deterministic, so the tool constructs the
# status page and the introduced-text PDF from a resolved
# designator ("HB 54", "S.B. 64", "SCR 3"), live-checks each one,
# and returns ONLY the URLs that answer. Committee pages were
# considered and deliberately left out: the standing-committee
# `com=` codes could not be sourced as a complete set and verified
# one by one (only INTEDU was confirmed live), and a partial code
# table is exactly the kind of half-knowledge that invents
# addresses. Bill lookup only — see the Dec 25, 2026 changelog
# entry.
# ---------------------------------------------------------------------------

_BILL_PREFIXES = ("HCR", "SCR", "HJR", "SJR", "HB", "SB", "HR", "SR")


def _parse_bill_designator(text):
    """'HB 54' / 'S.B. 64' / 'SCR 3' -> ('HB', 54) etc, or None.

    Dots and spaces are hearing noise, not signal — the arbiter
    resolves the ask to its proper name before this runs, and the
    designator arrives in any of its spoken spellings."""
    cleaned = re.sub(r"[.\s]+", "", (text or "").upper())
    match = re.fullmatch(r"(HCR|SCR|HJR|SJR|HB|SB|HR|SR)0*(\d{1,4})", cleaned)
    if not match:
        return None
    return match.group(1), int(match.group(2))


def bill_link_urls(prefix, number, year):
    """The two deterministic Legislature URLs for one bill, as
    (kind, url) pairs. Status page: .html (the .htm form 404s —
    pinned by test). Introduced text: the Session bills PDF."""
    stem = f"{prefix}{number:04d}"
    return [
        (
            "status page",
            f"https://le.utah.gov/~{year}/bills/static/{stem}.html",
        ),
        (
            "introduced text (PDF)",
            f"https://le.utah.gov/Session/{year}/bills/introduced/{stem}.pdf",
        ),
    ]


def _url_live(url):
    """True when the URL answers with a 2xx final status. HEAD
    first, with a one-byte GET fallback for servers that refuse
    HEAD (405/501). Any other failure — DNS, timeout, 4xx, 5xx —
    is simply not live, and the caller hears about it as a
    not-found, never as an exception."""
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(
                url, method=method, headers={"User-Agent": _SITE_USER_AGENT}
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                if method == "GET":
                    resp.read(1)
                if 200 <= resp.status < 300:
                    return True
                if resp.status not in (405, 501):
                    return False
        except urllib.error.HTTPError as exc:
            if method == "HEAD" and exc.code in (405, 501):
                continue
            return False
        except Exception:  # noqa: BLE001 - a dead link is a result, not a crash
            return False
    return False


def lookup_bill_links(designator, year=2027, checker=None):
    """Verified bill links for one designator. `checker` is the
    live-check function (tests inject a fake); the default is the
    real HTTP check. Returns ONLY verified URLs — or a not-found
    result the brain turns into a message offer, never an
    improvised address."""
    parsed = _parse_bill_designator(designator)
    if not parsed:
        return {
            "ok": False,
            "error": "unparseable_bill",
            "note": (
                "That bill reference could not be read as a Utah bill "
                "number. Ask the caller to say the bill again — "
                "letters then number, like 'House Bill 54' — and do "
                "not guess at a link."
            ),
        }
    prefix, number = parsed
    try:
        year = int(year)
    except (TypeError, ValueError):
        year = 2027
    check = checker or _url_live
    links = [
        {"kind": kind, "url": url}
        for kind, url in bill_link_urls(prefix, number, year)
        if check(url)
    ]
    label = f"{prefix} {number}"
    if not links:
        return {
            "ok": False,
            "error": "bill_not_found",
            "bill": label,
            "year": year,
            "note": (
                "No live page was found for that bill at the "
                "Legislature's site, so there is no link to pass "
                "along. Say so plainly, do NOT invent or shorten an "
                "address, and offer to take a message for Steve."
            ),
        }
    return {
        "ok": True,
        "bill": label,
        "year": year,
        "links": links,
        "note": (
            "These links were built from the bill number and checked "
            "live just now. Pass along ONLY these exact addresses — "
            "never a le.utah.gov address from memory."
        ),
    }


# ---------------------------------------------------------------------------
# Committee meeting lookup (Dec 25, 2026, brain 2026-12-25.2).
#
# The morning docket job already reads every standing-committee
# meeting notice; its dashboard sync publishes them in the
# dashboard data feed's `hearings` list. This tool reads that
# feed at call time and returns ONLY what the feed contains —
# the same honesty family as the bill lookup: no constructed
# meeting links, no derived streaming URLs, no remembered times.
# A meeting record's own `link`, when the feed carries one, is
# the only meeting address the twin may ever pass along, and it
# travels verbatim (by text, through texting.send_meeting_link's
# code gate).
#
# Feed shape per entry (morning job, Dec 25, 2026): {date
# (YYYY-MM-DD), display, committee, item, room, link,
# agenda_posted}. Notice-only meetings carry agenda_posted
# false and item "No agenda posted yet". The parser tolerates
# missing fields and the older location/url spellings, so a
# feed revision degrades to less detail, never to invention.
#
# FEED URL STATUS (verified Dec 25, 2026): the dashboard app
# reads its data.json server-side and does NOT currently serve
# it — https://karellen.mtolympusproject.org/data.json returns
# 404 today, as do the other candidate paths. MEETINGS_FEED_URL
# below is the canonical address the feed will be served at;
# until it is live, every call here lands on the honest
# feed_unreachable / no-meetings path, which is the correct
# spoken behavior anyway (the schedule is not hers to give
# from anywhere else). Flagged in the .2 build report.
# ---------------------------------------------------------------------------

MEETINGS_FEED_URL = "https://karellen.mtolympusproject.org/data.json"


def _fetch_feed_text(url):
    """One polite GET of the dashboard's data feed. Separated so
    tests can stub it (same pattern as _fetch_html)."""
    req = urllib.request.Request(
        url, headers={"User-Agent": _SITE_USER_AGENT}, method="GET"
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode("utf-8", "replace")


def _normalize_meeting(item):
    """One feed entry -> the record the brain may speak from, or
    None when the entry carries neither a date nor a committee
    (nothing safe to say about it)."""
    if not isinstance(item, dict):
        return None
    record = {
        "date": str(item.get("date") or "").strip(),
        "display": str(item.get("display") or "").strip(),
        "committee": str(
            item.get("committee") or item.get("name") or ""
        ).strip(),
        "item": str(item.get("item") or "").strip(),
        "room": str(
            item.get("room") or item.get("location") or ""
        ).strip(),
        "link": str(item.get("link") or item.get("url") or "").strip(),
        "code": str(item.get("code") or "").strip(),
    }
    if "agenda_posted" in item:
        record["agenda_posted"] = bool(item.get("agenda_posted"))
    if not (record["date"] or record["committee"]):
        return None
    return record


def lookup_committee_meetings(committee="", fetcher=None, feed_url=None):
    """Committee meetings from the dashboard's morning feed.

    `fetcher` is the feed GET (tests inject a fake); the default
    is the real fetch. Returns ONLY what the feed lists, in date
    order, filtered to the named committee when one is given
    (matched against the committee name/code as the feed writes
    them). An empty or unreadable feed is a plain result the
    brain turns into "the schedule isn't posted yet" plus a
    message offer — never an improvised time, place, or link.
    """
    try:
        raw = (fetcher or _fetch_feed_text)(feed_url or MEETINGS_FEED_URL)
        data = json.loads(raw)
    except Exception:  # noqa: BLE001 - an unreachable feed is a result
        return {
            "ok": False,
            "error": "feed_unreachable",
            "note": (
                "The committee meeting schedule could not be "
                "reached just now. Say so plainly — do NOT state "
                "any meeting time, place, or link from memory — "
                "and offer to take a message for Steve."
            ),
        }
    hearings = data.get("hearings") if isinstance(data, dict) else None
    records = [
        record
        for record in (
            _normalize_meeting(item) for item in (hearings or [])
        )
        if record
    ]
    query = (committee or "").strip().lower()
    if query:
        records = [
            record
            for record in records
            if query in (record["committee"] + " " + record["code"]).lower()
            or (
                record["committee"]
                and record["committee"].lower() in query
            )
        ]
    records.sort(key=lambda r: (r["date"] or "9999-99-99", r["committee"]))
    records = records[:10]
    if not records:
        return {
            "ok": False,
            "error": "no_meetings_listed",
            "committee": query,
            "note": (
                "The dashboard feed lists no committee meetings"
                + (" for that committee" if query else "")
                + " right now — the schedule is not posted yet. "
                "Say so plainly, do NOT invent a meeting time, "
                "place, or link, and offer to take a message for "
                "Steve."
            ),
        }
    return {
        "ok": True,
        "meetings": records,
        "note": (
            "These meetings come from the dashboard's morning "
            "feed, exactly as published. Give ONLY what is here — "
            "the committee, the date and time, and the room as "
            "written. When a record's agenda_posted is false, say "
            "plainly that no agenda is posted yet and never "
            "invent agenda items for it; when it is true, the "
            "item field is what the feed says the meeting covers. "
            "A meeting's link may be passed along only when the "
            "record itself carries one, verbatim — never "
            "construct a meeting or streaming address. To TEXT a "
            "meeting's link to a caller on the opt-in list, use "
            "text_meeting_link: it re-reads the feed in code and "
            "sends the record's own link."
        ),
    }
