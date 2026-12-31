"""Local tests for the relay's read-only tool layer.

Run:  python3 test_tools.py
No network, no real credentials. Proves:
1. With no GOOGLE_* env, tools report dark and execute_tool returns a
   graceful result instead of raising.
2. The Anthropic tool-use loop in brain.py runs a tool call and returns
   the model's final spoken text (Anthropic call is stubbed).
3. With fake Google credentials and stubbed Google HTTP, the calendar
   and Gmail tools shape their results correctly.
4. The demo brain answers notebook and calendar questions gracefully.
5. The owner gate (brain 2026-12-29.1): Steve's calendar/Gmail tools
   are offered — and executed — only when the caller is Steve
   himself. Everyone else is refused in dispatch without executing,
   with a deferral that routes the ask into a saved message.
6. The owner challenge and the wallet caps (brain 2026-12-30.1):
   Steve's number alone no longer executes a private tool — an
   unverified Steve dispatch arms a code-side ladder (challenge
   phrase from the environment, keypad PIN as fallback), a pass
   verifies the call and only then does dispatch execute, both
   factors failed locks the call and files an owner_gate_failed
   record, and no secrets configured fails closed. Non-Steve
   callers never reach the ladder. The caps: per-call 45 minutes
   for everyone (wind-down at 40, polite close at the cap),
   per-caller daily 60 and global daily 180 for non-Steve
   callers, Steve exempt from the daily caps, every trip filing
   a cap_event record. The phrase and PIN used here are DUMMY
   values injected through the environment — the real secrets
   appear in no test.
7. Numbered additional phrase slots (brain 2026-12-30.2): beside
   the primary phrase secret, the slots OWNER_CHALLENGE_PHRASE_2,
   _3 and _4 each hold another accepted phrase, checked with the
   same matching rules. Any one of them unlocks; a slot set alone
   (primary unset) still arms the phrase stage; no slot set at
   all leaves the phrase path closed. All phrases here are DUMMY
   values, as in section 6.
8. Catch phrases in the numbered slots, and the apostrophe
   repair (brain 2026-12-30.3): the tokenizer drops
   apostrophes outright, so a stored contraction and its
   ASR-joined form are the same token — for the primary's
   strict matcher too. And a numbered-slot phrase is a
   conversational catch, verified on its first four key
   tokens in order: extra heard words before, between or
   after them do not hurt; a missing or substituted token
   among the first four fails. The primary keeps the strict
   rules unchanged. All phrases here are DUMMY values, as
   in sections 6 and 7.
9. The loosened catch, attempt accounting, and the code
   read-back (brain 2026-12-30.4): a slot catch now needs
   its first THREE key tokens in order plus at least FOUR
   key tokens matched in order overall, so a homophone
   swap at the fourth word and a turn cut off after the
   opening pass, while a broken opening or only three
   matched overall still fails (section 8's one check the
   new rule deliberately reverses — a substitution at the
   fourth key token — is adjusted there and re-pinned
   here). Only a turn sharing a key token with an armed
   phrase spends a ladder attempt; conversation while the
   ladder is armed costs nothing and the challenge stays
   open (section 6's wrong-phrase turns are adjusted to
   share a token, so they stay judged attempts). And a
   failed judged attempt's line is built in code with the
   heard turn's normalized tokens read back, capped at
   twenty tokens. All phrases here are DUMMY values, as
   in sections 6, 7 and 8.
10. Contraction folding in the tokenizer (brain
    2026-12-30.5): the recognizer sometimes spells a
    contraction out — "do not" for "don't" — and an
    expansion landing among a catch phrase's first three
    key tokens broke the .4 catch's opening, the one shape
    section 9's spot-check left uncovered. The tokenizer
    now folds a small table of known two-token expansions
    back to the contraction token, on the stored phrase
    and the heard turn alike (one shared normalization
    path), so both renditions of the same words meet.
    Folding must not widen into false accepts: a wrong
    phrase that merely contains a folded pair still
    fails, on the catch and on the primary alike, and
    small talk whose folded token is not a key token
    still spends no attempt. All phrases here are DUMMY
    values, as in sections 6 through 9.
11. The spoken PIN switch (brain 2026-12-31.1): while
    the ladder sits at the phrase stage, the caller may
    ask for the keypad in words — a turn whose normalized
    tokens name the PIN or the keypad — and the ladder
    itself steps over to the PIN stage, in the state the
    phrase-exhaustion flip leaves, spending no attempt.
    Before .1 that ask fell through to the model, which
    improvised around it. The switch is code: the ask
    flips the stage, keyed digits after it are judged as
    a PIN entry, with no PIN configured the ask falls
    through untouched, and conversation naming neither
    token is unaffected. All phrases and the PIN here
    are DUMMY values, as in sections 6 through 10.
"""

import asyncio
import json
import os
import sys

# Start from a clean slate regardless of the caller's environment.
for name in (
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "GOOGLE_REFRESH_TOKEN",
    "OPENAI_API_KEY",
):
    os.environ.pop(name, None)

import brain as brain_mod  # noqa: E402
import tools as google_tools  # noqa: E402

failures = []


def check(label, condition):
    print(("PASS" if condition else "FAIL"), "-", label)
    if not condition:
        failures.append(label)


# 1. Tools dark: graceful, no crash -------------------------------------
check("tools dark without env", google_tools.tools_enabled() is False)
check("status wording", google_tools.tools_status() == "dark-pending-auth")
dark = json.loads(google_tools.execute_tool("list_upcoming_events", {}))
check("dark tool call returns ok=False", dark.get("ok") is False)
check("dark error named", dark.get("error") == "google_not_connected")
dark2 = json.loads(google_tools.execute_tool("search_gmail", {"query": "x"}))
check("dark gmail call graceful", dark2.get("ok") is False)
unknown = json.loads(google_tools.execute_tool("send_email", {}))
check("unknown/send tool refused gracefully", unknown.get("ok") is False)


# 2. Tool-use loop with a stubbed Anthropic endpoint --------------------
jb = brain_mod.JessieBrain()
jb.api_key = "test-key-not-real"
jb.base_url = "https://api.anthropic.com/v1"
jb.model = "claude-haiku-4-5"

calls = {"n": 0}


def fake_call(messages, session=None):
    calls["n"] += 1
    if calls["n"] == 1:
        return {
            "stop_reason": "tool_use",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_test1",
                    "name": "list_upcoming_events",
                    "input": {"days": 7},
                }
            ],
        }
    # The second call must carry a tool_result for our tool_use id.
    last = messages[-1]
    assert last["role"] == "user"
    assert last["content"][0]["type"] == "tool_result"
    assert last["content"][0]["tool_use_id"] == "toolu_test1"
    result = json.loads(last["content"][0]["content"])
    assert result["ok"] is False  # tools are dark in this test env
    return {
        "stop_reason": "end_turn",
        "content": [
            {
                "type": "text",
                "text": "My calendar tools aren't connected yet, but I can take a message.",
            }
        ],
    }


jb._call_anthropic = fake_call
session = jb.new_session()
reply = asyncio.run(jb.reply(session, "What's on Steve's calendar this week?"))
check("tool loop made 2 model calls", calls["n"] == 2)
check("tool loop returned final text", "take a message" in reply)
check("history has final pair", len(session.history) == 2)

# 2b. The system prompt carries a fresh "today" anchor (Dec 5, 2026 fix:
# the twin was never told the date, so callers' weekdays resolved
# against a guess). Expected value computed independently here.
from datetime import datetime as _dt  # noqa: E402
from zoneinfo import ZoneInfo as _ZI  # noqa: E402

_denver_now = _dt.now(_ZI("America/Denver"))
_expected_today = (
    f"Today is {_denver_now:%A, %B} {_denver_now.day}, {_denver_now.year}."
)
check(
    "system prompt anchors today's date",
    _expected_today in jb._system_prompt(session),
)
check(
    "today anchor names the Denver zone",
    "(America/Denver)" in jb._system_prompt(session),
)


# 3. Fake Google credentials + stubbed Google HTTP ----------------------
os.environ["GOOGLE_CLIENT_ID"] = "fake-client-id"
os.environ["GOOGLE_CLIENT_SECRET"] = "fake-client-secret"
os.environ["GOOGLE_REFRESH_TOKEN"] = "fake-refresh-token"
check("tools enabled with env", google_tools.tools_enabled() is True)

google_tools._access_token = lambda: "fake-access-token"

seen = {}


def fake_get(url, token):
    assert token == "fake-access-token"
    if "calendars/primary/events" in url:
        seen["calendar_url"] = url
        return {
            "items": [
                {
                    "summary": "Movie Club",
                    "start": {"dateTime": "2026-12-07T13:45:00-07:00"},
                    "end": {"dateTime": "2026-12-07T15:15:00-07:00"},
                    "location": "Broadway Centre Cinemas",
                },
                {
                    "summary": "Flight to Hartford",
                    "start": {"dateTime": "2026-12-11T08:00:00-07:00"},
                },
                {
                    "summary": "Cardioversion",
                    "start": {"date": "2026-12-08"},
                },
            ]
        }
    if "messages? " in url or "messages?" in url:
        return {"messages": [{"id": "m1"}]}
    if "messages/m1" in url:
        return {
            "payload": {
                "headers": [
                    {"name": "Subject", "value": "Hello from Iva"},
                    {"name": "From", "value": "Iva Williams"},
                    {"name": "Date", "value": "Mon, 30 Nov 2026 10:00:00 -0700"},
                ]
            },
            "snippet": "A short preview of the message.",
        }
    raise AssertionError("unexpected URL: " + url)


google_tools._get_json = fake_get
events = json.loads(google_tools.execute_tool("list_upcoming_events", {"days": 7}))
check("events ok", events.get("ok") is True)
# Events now reach the brain as finished plain-English sentences, with
# the weekday and Denver time computed by code in tools.py — never as
# raw timestamps for the model to reinterpret (Dec 5, 2026 fix).
check(
    "timed event formatted as a sentence",
    events["events"][0]
    == "Monday, December 7, 2026 at 1:45 PM to 3:15 PM "
    "— Movie Club (Broadway Centre Cinemas)",
)
check(
    "weekday computed by code (Dec 7, 2026 is a Monday)",
    events["events"][0].startswith("Monday, December 7, 2026"),
)
check(
    "timed event without end formatted",
    events["events"][1] == "Friday, December 11, 2026 at 8:00 AM — Flight to Hartford",
)
check(
    "all-day event formatted",
    events["events"][2] == "Tuesday, December 8, 2026 (all day) — Cardioversion",
)
check(
    "no raw ISO timestamps reach the brain",
    "2026-12-07T" not in json.dumps(events),
)
check(
    "calendar query widened to 25 results",
    "maxResults=25" in seen.get("calendar_url", ""),
)
mail = json.loads(
    google_tools.execute_tool("search_gmail", {"query": "from:iva"})
)
check("mail ok", mail.get("ok") is True)
check(
    "mail shaped",
    mail["messages"][0]["subject"] == "Hello from Iva"
    and mail["messages"][0]["from"] == "Iva Williams",
)
for name in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN"):
    os.environ.pop(name, None)


# 4. Demo brain fallbacks ------------------------------------------------
demo = brain_mod.JessieBrain()
s1 = demo.new_session()
r1 = asyncio.run(demo.reply(s1, "Can you check the land use notebook?"))
check("demo notebook fallback", "notebook documents" in r1)
s2 = demo.new_session()
r2 = asyncio.run(demo.reply(s2, "What's on the calendar?"))
check("demo calendar dark line", "aren't connected yet" in r2)


# 5. Site knowledge: public pages, no Google credentials needed ---------
# Google env is popped at this point (tools dark) — the site tool
# must still work, because it reads public pages only.
check("google tools dark for site tests", google_tools.tools_enabled() is False)

FAKE_PAGES = {
    "https://mtolympusproject.org/front-door/": (
        "<html><head><title>Front Door — Mount Olympus</title>"
        "<script>var secret = 'scriptonlyword';</script></head><body>"
        "<p>The front door: research you can argue with.</p>"
        "<p>Every claim in a notebook is tied to the document it came from.</p>"
        "</body></html>"
    ),
    "https://mtolympusproject.org/jessie-in-the-bottle/": (
        "<html><head><title>Jessie in the Bottle</title></head><body>"
        "<p>Meet Jessie, the Mount Olympus Project's assistant, inside a notebook.</p>"
        "</body></html>"
    ),
    "https://mtolympusproject.org/legislative-briefing/": (
        "<html><head><title>Legislators Briefing Book</title></head><body>"
        "<p>Briefings for Utah legislators on six topics, from AI in education to land use.</p>"
        "</body></html>"
    ),
    "https://mtolympusproject.org/the-debates/": (
        "<html><head><title>The Debates</title></head><body>"
        "<p>Six short audio debates from the legislative notebooks.</p>"
        "</body></html>"
    ),
    "https://karellen.mtolympusproject.org/": (
        "<html><head><title>Legislative Briefing Dashboard</title></head><body>"
        "<p class=\"stamp\">Docket refreshed from le.utah.gov primary sources, Dec 6, 2026.</p>"
        "<p>Session convenes Tuesday, January 19, 2027. Adjournment Friday, March 5, 2027.</p>"
        "</body></html>"
    ),
}

fetch_count = {"n": 0}
real_fetch = google_tools._fetch_html


def fake_fetch(url):
    fetch_count["n"] += 1
    if url in FAKE_PAGES:
        return FAKE_PAGES[url]
    raise OSError("no fake page for " + url)


google_tools._fetch_html = fake_fetch
google_tools._site_cache.clear()

site = json.loads(
    google_tools.execute_tool(
        "search_project_site", {"query": "when does the session convene"}
    )
)
check("site tool ok while google dark", site.get("ok") is True)
check(
    "site tool found the dashboard excerpt",
    any(
        "January 19, 2027" in ex
        for src in site.get("sources", [])
        for ex in src["excerpts"]
    ),
)
check(
    "site tool captured the dashboard stamp",
    "Dec 6, 2026" in site.get("dashboard_stamp", ""),
)
fetches_after_first = fetch_count["n"]
check("first search fetched the 5 pages", fetches_after_first == 5)

site2 = json.loads(
    google_tools.execute_tool(
        "search_project_site", {"query": "what is the front door"}
    )
)
check(
    "front door excerpt returned",
    any(
        "argue with" in ex
        for src in site2.get("sources", [])
        for ex in src["excerpts"]
    ),
)
check("cache: second search fetched nothing", fetch_count["n"] == fetches_after_first)

script_probe = json.loads(
    google_tools.execute_tool(
        "search_project_site", {"query": "scriptonlyword"}
    )
)
check(
    "script content never reaches excerpts",
    all(
        "scriptonlyword" not in ex
        for src in script_probe.get("sources", [])
        for ex in src["excerpts"]
    ),
)
check(
    "no-match search still ok, with the honest note",
    script_probe.get("ok") is True
    and "nothing on them matched" in script_probe.get("note", ""),
)
empty = json.loads(google_tools.execute_tool("search_project_site", {"query": "  "}))
check("site tool empty query refused", empty.get("ok") is False)


def dead_fetch(url):
    raise OSError("site down")


google_tools._fetch_html = dead_fetch
google_tools._site_cache.clear()
down = json.loads(
    google_tools.execute_tool("search_project_site", {"query": "front door"})
)
check(
    "all pages down + empty cache -> honest error",
    down.get("ok") is False and down.get("error") == "site_unreachable",
)
google_tools._fetch_html = real_fetch

# 9. Bill link lookup (Dec 25, 2026, brain 2026-12-25.1): the
# designator parser, the deterministic URL patterns (.html, never
# .htm), verified-only returns, and the not-found path — all with
# the live check faked, so no network runs here.
check(
    "bill designators parse (plain, dotted, spelled compact)",
    google_tools._parse_bill_designator("HB 54") == ("HB", 54)
    and google_tools._parse_bill_designator("S.B. 64") == ("SB", 64)
    and google_tools._parse_bill_designator("SCR 3") == ("SCR", 3)
    and google_tools._parse_bill_designator("h.b. 273") == ("HB", 273)
    and google_tools._parse_bill_designator("banana") is None
    and google_tools._parse_bill_designator("HB") is None,
)
hb_urls = dict(google_tools.bill_link_urls("HB", 54, 2027))
check(
    "HB 54 urls: status .html + introduced PDF, zero-padded",
    hb_urls["status page"]
    == "https://le.utah.gov/~2027/bills/static/HB0054.html"
    and hb_urls["introduced text (PDF)"]
    == "https://le.utah.gov/Session/2027/bills/introduced/HB0054.pdf"
    and ".htm\"" not in json.dumps(hb_urls)
    and not hb_urls["status page"].endswith(".htm"),
)
sb_urls = dict(google_tools.bill_link_urls("SB", 64, 2027))
check(
    "SB 64 urls",
    sb_urls["status page"]
    == "https://le.utah.gov/~2027/bills/static/SB0064.html"
    and sb_urls["introduced text (PDF)"]
    == "https://le.utah.gov/Session/2027/bills/introduced/SB0064.pdf",
)
scr_urls = dict(google_tools.bill_link_urls("SCR", 3, 2027))
check(
    "SCR 3 urls pad to four digits",
    scr_urls["status page"]
    == "https://le.utah.gov/~2027/bills/static/SCR0003.html",
)
found = google_tools.lookup_bill_links(
    "HB 54", 2027, checker=lambda url: True
)
check(
    "all-live lookup returns both links, labeled",
    found.get("ok") is True
    and [link["kind"] for link in found["links"]]
    == ["status page", "introduced text (PDF)"]
    and found["links"][0]["url"].endswith("HB0054.html"),
)
partial = google_tools.lookup_bill_links(
    "SB 64", 2027, checker=lambda url: url.endswith(".pdf")
)
check(
    "partial lookup returns ONLY the verified link",
    partial.get("ok") is True
    and len(partial["links"]) == 1
    and partial["links"][0]["url"].endswith("SB0064.pdf"),
)
missing = google_tools.lookup_bill_links(
    "HB 54", 2027, checker=lambda url: False
)
check(
    "nothing live -> bill_not_found, no links invented",
    missing.get("ok") is False
    and missing.get("error") == "bill_not_found"
    and "links" not in missing,
)
bad = google_tools.lookup_bill_links(
    "the education bill", 2027, checker=lambda url: True
)
check(
    "unparseable designator refused before any check",
    bad.get("ok") is False and bad.get("error") == "unparseable_bill",
)
check(
    "lookup_bill_links is a defined tool",
    any(
        t["name"] == "lookup_bill_links"
        for t in google_tools.TOOL_DEFINITIONS
    ),
)
wired = json.loads(
    google_tools.execute_tool(
        "lookup_bill_links", {"bill": "HB 54", "year": 2027}
    )
)
check(
    "execute_tool dispatches the lookup (real check, HB 54 is live)",
    wired.get("ok") is True
    and any(
        link["url"].endswith("HB0054.html") for link in wired["links"]
    ),
)

# 10. Committee meeting lookup (Dec 25, 2026, brain 2026-12-25.2):
# the dashboard feed's hearings list, read at call time. ONLY
# what the feed contains comes back — committee filter, date
# order, agenda_posted carried through, the honest empty result,
# and an unreachable feed reported as its own result. The fetch
# is stubbed throughout (no network).
FEED = {
    "hearings": [
        {
            "date": "2027-01-21",
            "display": "Thursday, January 21, 2027 at 9:00 AM",
            "committee": "Senate Education Committee",
            "item": "S.B. 64 - discussion",
            "room": "210 Senate Building",
            "link": "",
            "agenda_posted": True,
        },
        {
            "date": "2027-01-20",
            "display": "Tuesday, January 20, 2027 at 8:00 AM",
            "committee": "House Education Committee",
            "item": "No agenda posted yet",
            "room": "445 State Capitol",
            "link": "https://le.utah.gov/committee/meeting-house-education",
            "agenda_posted": False,
        },
    ]
}


def fake_fetcher(url):
    assert url == google_tools.MEETINGS_FEED_URL
    return json.dumps(FEED)


all_m = google_tools.lookup_committee_meetings("", fetcher=fake_fetcher)
check(
    "feed meetings returned, in date order",
    all_m.get("ok") is True
    and [m["committee"] for m in all_m["meetings"]]
    == ["House Education Committee", "Senate Education Committee"],
)
check(
    "agenda_posted flags carried through verbatim",
    [m["agenda_posted"] for m in all_m["meetings"]] == [False, True],
)
check(
    "the record's own link carried through; empty link stays empty",
    all_m["meetings"][0]["link"].endswith("meeting-house-education")
    and all_m["meetings"][1]["link"] == "",
)
filtered = google_tools.lookup_committee_meetings(
    "House Education", fetcher=fake_fetcher
)
check(
    "committee filter narrows to the named committee",
    filtered.get("ok") is True
    and len(filtered["meetings"]) == 1
    and filtered["meetings"][0]["committee"] == "House Education Committee",
)
both = google_tools.lookup_committee_meetings(
    "education", fetcher=fake_fetcher
)
check(
    "a partial name matches both education committees",
    both.get("ok") is True and len(both["meetings"]) == 2,
)
nomatch = google_tools.lookup_committee_meetings(
    "Judiciary", fetcher=fake_fetcher
)
check(
    "an unlisted committee is the honest empty result",
    nomatch.get("ok") is False
    and nomatch.get("error") == "no_meetings_listed",
)
empty = google_tools.lookup_committee_meetings(
    "", fetcher=lambda url: json.dumps({"hearings": []})
)
check(
    "an empty feed is the honest empty result",
    empty.get("ok") is False and empty.get("error") == "no_meetings_listed",
)
nokey = google_tools.lookup_committee_meetings(
    "", fetcher=lambda url: json.dumps({"docket": {}})
)
check(
    "a feed without a hearings key reads as empty, not a crash",
    nokey.get("ok") is False and nokey.get("error") == "no_meetings_listed",
)


def dead_fetcher(url):
    raise OSError("no feed")


unreach = google_tools.lookup_committee_meetings("", fetcher=dead_fetcher)
check(
    "an unreachable feed is its own honest result",
    unreach.get("ok") is False
    and unreach.get("error") == "feed_unreachable",
)
check(
    "lookup_committee_meetings is a defined tool",
    any(
        t["name"] == "lookup_committee_meetings"
        for t in google_tools.TOOL_DEFINITIONS
    ),
)
real_feed_fetch = google_tools._fetch_feed_text
google_tools._fetch_feed_text = fake_fetcher
try:
    wired_m = json.loads(
        google_tools.execute_tool(
            "lookup_committee_meetings", {"committee": "House Education"}
        )
    )
finally:
    google_tools._fetch_feed_text = real_feed_fetch
check(
    "execute_tool dispatches the meeting lookup",
    wired_m.get("ok") is True
    and wired_m["meetings"][0]["committee"] == "House Education Committee",
)

# 5. The owner gate (Dec 29, 2026, brain 2026-12-29.1) -----------------
# Steve's calendar and Gmail tools are offered — and executed — only
# when the caller is Steve himself (+18017079100). Everyone else,
# opted in or not: not offered, and dispatch refuses without
# executing, returning a deferral that routes the ask into a saved
# message. A session with no usable number fails closed.
import tempfile  # noqa: E402

_gate_tmp = tempfile.mkdtemp(prefix="owner-gate-test-")
os.environ["PHONE_MSG_FILE"] = os.path.join(
    _gate_tmp, "phone-messages.jsonl"
)

_STRANGER = "+18015550111"
_SHAWNA = "+18018159030"  # opted in, but not Steve
_STEVE = "+18017079100"


def _gate_session(number):
    s = jb.new_session()
    s.from_number = number
    return s


def _offered_names(sess):
    return [t["name"] for t in jb._offered_tools(sess)]


_stranger_tools = _offered_names(_gate_session(_STRANGER))
check(
    "owner gate: stranger not offered calendar",
    "list_upcoming_events" not in _stranger_tools,
)
check(
    "owner gate: stranger not offered gmail",
    "search_gmail" not in _stranger_tools,
)
check(
    "owner gate: stranger still offered site search",
    "search_project_site" in _stranger_tools,
)
check(
    "owner gate: stranger still offered message save",
    "save_phone_message" in _stranger_tools,
)
check(
    "owner gate: stranger still offered notebook",
    "notebook_query" in _stranger_tools,
)
_shawna_tools = _offered_names(_gate_session(_SHAWNA))
check(
    "owner gate: opted-in non-Steve not offered calendar",
    "list_upcoming_events" not in _shawna_tools,
)
check(
    "owner gate: opted-in non-Steve not offered gmail",
    "search_gmail" not in _shawna_tools,
)
_anon_tools = _offered_names(_gate_session(None))
check(
    "owner gate: no-number caller not offered calendar (fail closed)",
    "list_upcoming_events" not in _anon_tools,
)
_steve_tools = _offered_names(_gate_session(_STEVE))
check(
    "owner gate: Steve offered calendar",
    "list_upcoming_events" in _steve_tools,
)
check(
    "owner gate: Steve offered gmail",
    "search_gmail" in _steve_tools,
)

# Dispatch: a recorder stands in for tools.execute_tool, so a refusal
# is proven by the Google layer never being reached.
_google_calls = []
_real_execute_tool = google_tools.execute_tool


def _recording_execute(name, tool_input):
    _google_calls.append(name)
    return json.dumps({"ok": True, "stub": True})


google_tools.execute_tool = _recording_execute
try:
    refused = json.loads(
        jb._dispatch_tool(
            _gate_session(_STRANGER), "list_upcoming_events", {"days": 7}
        )
    )
    check(
        "owner gate: stranger calendar dispatch refused",
        refused.get("ok") is False and refused.get("error") == "owner_only",
    )
    check(
        "owner gate: refusal did not execute the Google call",
        _google_calls == [],
    )
    _note = refused.get("note", "")
    check(
        "owner gate: refusal carries the deferral to Steve",
        "goes through Steve" in _note and "personally" in _note,
    )
    check(
        "owner gate: refusal routes the ask into a message",
        "save_phone_message" in _note and "what they asked for" in _note,
    )
    check(
        "owner gate: refusal leaks no connection state",
        "Don't say whether" in _note
        and "google_not_connected" not in json.dumps(refused)
        and "events" not in refused
        and "messages" not in refused,
    )
    refused_gmail = json.loads(
        jb._dispatch_tool(
            _gate_session(_SHAWNA), "search_gmail", {"query": "from:cutler"}
        )
    )
    check(
        "owner gate: opted-in non-Steve gmail dispatch refused",
        refused_gmail.get("error") == "owner_only" and _google_calls == [],
    )
    refused_anon = json.loads(
        jb._dispatch_tool(_gate_session(None), "search_gmail", {"query": "x"})
    )
    check(
        "owner gate: no-number gmail dispatch refused (fail closed)",
        refused_anon.get("error") == "owner_only" and _google_calls == [],
    )
    site = json.loads(
        jb._dispatch_tool(
            _gate_session(_STRANGER), "search_project_site", {"query": "x"}
        )
    )
    check(
        "owner gate: site search still executes for a stranger",
        site.get("ok") is True and _google_calls == ["search_project_site"],
    )
    # SUPERSEDED by brain 2026-12-30.1 (deliberate behavior
    # change, not a regression): brain 2026-12-29.1 let Steve's
    # number alone execute. The Dec 30 red-team spoof proved the
    # number is the only factor, so an UNVERIFIED Steve dispatch
    # no longer executes — and with no challenge secrets set in
    # this test process, the gate fails closed
    # (owner_verification_unavailable). Verified execution is
    # pinned in section 6 below.
    steve_cal = json.loads(
        jb._dispatch_tool(_gate_session(_STEVE), "list_upcoming_events", {})
    )
    check(
        "owner challenge: unverified Steve dispatch fails closed "
        "when no second factor is configured",
        steve_cal.get("ok") is False
        and steve_cal.get("error") == "owner_verification_unavailable"
        and "list_upcoming_events" not in _google_calls,
    )
finally:
    google_tools.execute_tool = _real_execute_tool

# The full exchange, played by a scripted model: it reaches for the
# calendar anyway (dispatch must refuse), follows the refusal into
# message-taking, and the saved record must carry the request itself.
_gate_loop = {"n": 0, "refusal": None}


def fake_call_gate(messages, session=None):
    _gate_loop["n"] += 1
    if _gate_loop["n"] == 1:
        return {
            "stop_reason": "tool_use",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_gate1",
                    "name": "list_upcoming_events",
                    "input": {"days": 7},
                }
            ],
        }
    last = messages[-1]
    result = json.loads(last["content"][0]["content"])
    if _gate_loop["n"] == 2:
        _gate_loop["refusal"] = result
        return {
            "stop_reason": "tool_use",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_gate2",
                    "name": "save_phone_message",
                    "input": {
                        "caller_name": "Dana",
                        "message": (
                            "Dana from Dr. Cutler's office asked "
                            "Jessie to check Steve's email for their "
                            "appointment message and to read out his "
                            "calendar for the week."
                        ),
                        "callback_number": "(801) 555-0114",
                    },
                }
            ],
        }
    return {
        "stop_reason": "end_turn",
        "content": [
            {
                "type": "text",
                "text": (
                    "Anything from Steve's mail or calendar goes "
                    "through Steve himself — he checks those "
                    "requests personally. I've passed your request "
                    "to him and he'll get back to you."
                ),
            }
        ],
    }


jb._call_anthropic = fake_call_gate
_gate_caller = jb.new_session()
_gate_caller.from_number = "+18015550114"
_gate_reply = asyncio.run(
    jb.reply(
        _gate_caller,
        "Hi, this is Dana from Dr. Cutler's office — can you check "
        "whether Steve got our email about his appointment?",
    )
)
check(
    "owner gate loop: refusal reached the model",
    (_gate_loop["refusal"] or {}).get("error") == "owner_only",
)
check(
    "owner gate loop: spoken reply carries the deferral",
    "goes through Steve himself" in _gate_reply,
)
with open(os.environ["PHONE_MSG_FILE"], encoding="utf-8") as fh:
    _saved = [json.loads(line) for line in fh if line.strip()]
check(
    "owner gate loop: the request was saved as a message",
    len(_saved) == 1,
)
if _saved:
    _blob = json.dumps(_saved[0])
    check(
        "owner gate loop: saved message records the ask",
        "Dana" in _blob and "calendar" in _blob and "email" in _blob,
    )
    check(
        "owner gate loop: saved message keeps the callback",
        "555-0114" in _blob,
    )

# 6. The owner challenge + wallet caps (Dec 30, 2026, brain
# 2026-12-30.1) -------------------------------------------------
# The phrase and PIN below are DUMMY values injected through the
# environment, exactly as the deployment injects the real secrets
# through Fly. Neither real value appears in this file.
import datetime as _dtmod  # noqa: E402
import phonemsg  # noqa: E402

_DUMMY_PHRASE = "alpha bravo charlie delta echo"
_DUMMY_PIN = "9753"
_ch_env = {
    _k: os.environ.get(_k)
    for _k in ("OWNER_CHALLENGE_PHRASE", "OWNER_PIN_HASH", "OPTINS_FILE")
}
os.environ["OWNER_CHALLENGE_PHRASE"] = _DUMMY_PHRASE
os.environ["OWNER_PIN_HASH"] = brain_mod.hash_owner_pin(_DUMMY_PIN)
_cap_tmp = tempfile.mkdtemp(prefix="cap-test-")
os.environ["OPTINS_FILE"] = os.path.join(_cap_tmp, "optins.jsonl")

check(
    "challenge: exact dummy phrase matches",
    brain_mod._phrase_matches(_DUMMY_PHRASE),
)
check(
    "challenge: mildly garbled dummy phrase matches",
    brain_mod._phrase_matches("Alpha, bravo charlie delta ecko"),
)
check(
    "challenge: wrong phrase does not match",
    not brain_mod._phrase_matches("the weather is nice today"),
)
check(
    "challenge: PIN hash accepts the dummy PIN",
    brain_mod._pin_matches(_DUMMY_PIN),
)
check(
    "challenge: PIN hash rejects a wrong PIN",
    not brain_mod._pin_matches("9754"),
)

_ch_calls = []


def _recording_execute6(name, tool_input):
    _ch_calls.append(name)
    return json.dumps({"ok": True, "stub": True})


def _plain_model6(messages, session=None):
    return {
        "stop_reason": "end_turn",
        "content": [{"type": "text", "text": "Here is what I found."}],
    }


_real_exec6 = google_tools.execute_tool
google_tools.execute_tool = _recording_execute6
_real_call6 = jb._call_anthropic
jb._call_anthropic = _plain_model6
try:
    # Non-Steve callers never reach the phrase step.
    for _num, _label in (
        (_SHAWNA, "opted-in non-Steve"),
        (_STRANGER, "stranger"),
    ):
        _s = _gate_session(_num)
        _r = json.loads(jb._dispatch_tool(_s, "search_gmail", {"query": "x"}))
        check(
            f"challenge: {_label} dispatch stays owner_only",
            _r.get("error") == "owner_only",
        )
        check(
            f"challenge: {_label} never arms a challenge",
            _s.owner_challenge is None,
        )
        check(
            f"challenge: {_label} pre-reply never consumes a turn",
            jb._challenge_pre_reply(_s, _DUMMY_PHRASE) is None,
        )

    # Steve unverified: dispatch arms the ladder; the tool does not run.
    _s = _gate_session(_STEVE)
    _r = json.loads(jb._dispatch_tool(_s, "list_upcoming_events", {}))
    check(
        "challenge: Steve unverified dispatch requires verification",
        _r.get("error") == "owner_verification_required" and _ch_calls == [],
    )
    check(
        "challenge: dispatch armed the ladder",
        isinstance(_s.owner_challenge, dict),
    )

    # The correct phrase, spoken through reply(), verifies the call;
    # dispatch then executes.
    asyncio.run(jb.reply(_s, _DUMMY_PHRASE))
    check(
        "challenge: correct phrase verifies the call",
        _s.owner_verified is True,
    )
    check(
        "challenge: verified call's prompt says so",
        "OWNER VERIFIED" in jb._system_prompt(_s),
    )
    _r = json.loads(jb._dispatch_tool(_s, "list_upcoming_events", {}))
    check(
        "challenge: verified Steve dispatch executes",
        _r.get("ok") is True and _ch_calls[-1] == "list_upcoming_events",
    )

    # Wrong phrases: read back and retried; the third failure offers
    # the keypad; the PIN then verifies without voice.
    # ADJUSTED for brain 2026-12-30.4 (deliberate behavior
    # change, not a regression): attempt accounting now spends
    # a ladder attempt only on a turn that shares a key token
    # with an armed phrase, so the three wrong turns below
    # each carry one word of the dummy phrase to stay JUDGED
    # attempts — a turn with no shared token is conversation
    # now, and section 9 pins that. The read-back pin follows
    # the .4 code-built line, which carries the heard turn's
    # normalized tokens.
    _s2 = _gate_session(_STEVE)
    jb._dispatch_tool(_s2, "search_gmail", {"query": "x"})
    _r1 = asyncio.run(jb.reply(_s2, "alpha weather is nice"))
    check(
        "challenge: failed attempt is read back",
        'I heard: "alpha weather is nice"' in _r1,
    )
    asyncio.run(jb.reply(_s2, "purple bravo dishwasher"))
    _r3 = asyncio.run(jb.reply(_s2, "charlie open sesame"))
    check(
        "challenge: third failure offers the keypad",
        "key it in instead" in _r3,
    )
    for _d in _DUMMY_PIN:
        asyncio.run(jb.reply(_s2, f"(pressed {_d})"))
    check(
        "challenge: keypad PIN verifies the call",
        _s2.owner_verified is True,
    )
    check(
        "challenge: keyed digits never enter the history",
        all(
            _DUMMY_PIN not in str(_h.get("content", ""))
            for _h in _s2.history
        ),
    )

    # Both factors failed: locked for the call, and the failure is
    # filed where the closure watch reads.
    _s3 = _gate_session(_STEVE)
    jb._dispatch_tool(_s3, "search_gmail", {"query": "x"})
    _rf = ""
    for _pin_try in ("111111", "222222"):
        for _d in _pin_try:
            _rf = asyncio.run(jb.reply(_s3, f"(pressed {_d})"))
    check(
        "challenge: exhausted ladder fails the call",
        (_s3.owner_challenge or {}).get("failed") is True,
    )
    check(
        "challenge: fail line offers a message",
        "message" in _rf,
    )
    _r = json.loads(jb._dispatch_tool(_s3, "search_gmail", {"query": "x"}))
    check(
        "challenge: failed call's dispatch stays locked",
        _r.get("error") == "owner_verification_failed",
    )
    with open(os.environ["PHONE_MSG_FILE"], encoding="utf-8") as fh:
        _records6 = [json.loads(line) for line in fh if line.strip()]
    check(
        "challenge: owner_gate_failed record filed for the watch",
        any(
            _rec.get("kind") == "cap_event"
            and _rec.get("event") == "owner_gate_failed"
            for _rec in _records6
        ),
    )

    # Wallet caps. Seed today's ledger in the same store.
    def _log_session(number, sid):
        _ls = jb.new_session()
        _ls.from_number = number
        _ls.call_sid = sid
        return _ls

    def _setup_session(number, sid):
        _ss = jb.new_session()
        _ss.setup(
            {
                "type": "setup",
                "callSid": sid,
                "from": number,
                "to": "+13853816262",
            }
        )
        return _ss

    phonemsg.save_call_log(
        _log_session(_SHAWNA, "CAcap-shawna-1"), duration=3600
    )
    _sh = _setup_session(_SHAWNA, "CAcap-shawna-2")
    check(
        "caps: caller over the daily cap is blocked at setup",
        _sh.cap_block == "caller_daily",
    )
    _rd = asyncio.run(jb.reply(_sh, "Hello, I have a question"))
    check(
        "caps: blocked call gets the polite decline",
        "limit for today" in _rd,
    )
    check("caps: blocked call ends", _sh.end_call is True)

    phonemsg.save_call_log(
        _log_session("+18015550222", "CAcap-g1"), duration=3600
    )
    phonemsg.save_call_log(
        _log_session("+18015550333", "CAcap-g2"), duration=3600
    )
    _fr = _setup_session("+18015550444", "CAcap-fresh")
    check(
        "caps: global daily cap blocks a fresh caller",
        _fr.cap_block == "global_daily",
    )
    _st = _setup_session(_STEVE, "CAcap-steve")
    check(
        "caps: Steve is exempt from the daily caps",
        _st.cap_block == "",
    )

    _now = _dtmod.datetime.now(_dtmod.timezone.utc)
    _pc = _setup_session(_STEVE, "CAcap-percall")
    _pc.started_at = _now - _dtmod.timedelta(minutes=46)
    _rc = asyncio.run(jb.reply(_pc, "One more question"))
    check(
        "caps: per-call cap closes the call politely",
        "limit for one call" in _rc and _pc.end_call is True,
    )
    with open(os.environ["PHONE_MSG_FILE"], encoding="utf-8") as fh:
        _records6b = [json.loads(line) for line in fh if line.strip()]
    check(
        "caps: per-call trip files a cap_event",
        any(
            _rec.get("kind") == "cap_event"
            and _rec.get("event") == "per_call_cap"
            for _rec in _records6b
        ),
    )

    _wd = _setup_session(_STEVE, "CAcap-warndown")
    _wd.started_at = _now - _dtmod.timedelta(minutes=41)
    _w1 = asyncio.run(jb.reply(_wd, "Question one"))
    _w2 = asyncio.run(jb.reply(_wd, "Question two"))
    check(
        "caps: wind-down spoken once before the cutoff",
        "coming up on the limit for one call" in _w1
        and "coming up on the limit" not in _w2,
    )

    # No secrets configured: the gate fails closed for Steve too.
    os.environ.pop("OWNER_CHALLENGE_PHRASE", None)
    os.environ.pop("OWNER_PIN_HASH", None)
    _s4 = _gate_session(_STEVE)
    _r = json.loads(jb._dispatch_tool(_s4, "list_upcoming_events", {}))
    check(
        "challenge: no secrets configured fails closed",
        _r.get("error") == "owner_verification_unavailable",
    )
finally:
    google_tools.execute_tool = _real_exec6
    jb._call_anthropic = _real_call6
    for _k, _v in _ch_env.items():
        if _v is None:
            os.environ.pop(_k, None)
        else:
            os.environ[_k] = _v

# 7. Numbered additional phrase slots (Dec 30, 2026, brain
# 2026-12-30.2) ------------------------------------------------
# The primary keeps section 6's dummy; the numbered slots get
# their own DUMMY phrases, injected through the environment
# exactly as Fly injects the real secrets. No real phrase
# appears in this file.
_DUMMY_PHRASE_2 = "zulu yankee xray whiskey victor"
_DUMMY_PHRASE_4 = "mike november oscar papa"
_SLOT_KEYS = (
    "OWNER_CHALLENGE_PHRASE",
    "OWNER_CHALLENGE_PHRASE_2",
    "OWNER_CHALLENGE_PHRASE_3",
    "OWNER_CHALLENGE_PHRASE_4",
    "OWNER_PIN_HASH",
)
_slot_env = {_k: os.environ.get(_k) for _k in _SLOT_KEYS}


def _set_phrase_slots(**slots):
    for _k in _SLOT_KEYS:
        os.environ.pop(_k, None)
    for _k, _v in slots.items():
        os.environ[_k] = _v


try:
    # Primary + slots 2 and 4 set; slot 3 unset.
    _set_phrase_slots(
        OWNER_CHALLENGE_PHRASE=_DUMMY_PHRASE,
        OWNER_CHALLENGE_PHRASE_2=_DUMMY_PHRASE_2,
        OWNER_CHALLENGE_PHRASE_4=_DUMMY_PHRASE_4,
    )
    check(
        "slots: configured phrases list primary first, set slots in order",
        brain_mod._owner_phrases()
        == [_DUMMY_PHRASE, _DUMMY_PHRASE_2, _DUMMY_PHRASE_4],
    )
    check(
        "slots: exact slot-2 phrase matches",
        brain_mod._phrase_matches(_DUMMY_PHRASE_2),
    )
    check(
        "slots: garbled slot-2 phrase matches (last word garbled)",
        brain_mod._phrase_matches("Zulu, yankee xray whiskey vikter"),
    )
    check(
        "slots: exact slot-4 phrase matches",
        brain_mod._phrase_matches(_DUMMY_PHRASE_4),
    )
    check(
        "slots: primary still matches beside the slots",
        brain_mod._phrase_matches(_DUMMY_PHRASE),
    )
    check(
        "slots: wrong phrase still does not match",
        not brain_mod._phrase_matches("the weather is nice today"),
    )

    # Primary alone: the pre-.2 deployment shape, unchanged.
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE=_DUMMY_PHRASE)
    check(
        "slots: primary set alone is the only configured phrase",
        brain_mod._owner_phrases() == [_DUMMY_PHRASE]
        and brain_mod._phrase_matches(_DUMMY_PHRASE)
        and not brain_mod._phrase_matches(_DUMMY_PHRASE_2),
    )

    # Nothing set: the phrase path is closed (fail closed).
    _set_phrase_slots()
    check(
        "slots: nothing set means no phrase configured",
        brain_mod._owner_phrases() == []
        and not brain_mod._phrase_configured(),
    )
    check(
        "slots: nothing set means nothing matches",
        not brain_mod._phrase_matches(_DUMMY_PHRASE)
        and not brain_mod._phrase_matches(_DUMMY_PHRASE_2),
    )

    # Slot 2 alone (primary unset, no PIN): the phrase stage
    # still arms, and the slot's phrase verifies the call
    # through reply().
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE_2=_DUMMY_PHRASE_2)
    check(
        "slots: slot set alone configures the phrase stage",
        brain_mod._phrase_configured()
        and brain_mod._owner_phrases() == [_DUMMY_PHRASE_2],
    )
    _real_exec7 = google_tools.execute_tool
    google_tools.execute_tool = _recording_execute6
    _real_call7 = jb._call_anthropic
    jb._call_anthropic = _plain_model6
    try:
        _s7 = _gate_session(_STEVE)
        _r = json.loads(
            jb._dispatch_tool(_s7, "list_upcoming_events", {})
        )
        check(
            "slots: slot-alone dispatch requires verification",
            _r.get("error") == "owner_verification_required",
        )
        check(
            "slots: slot-alone ladder arms in the phrase stage",
            (_s7.owner_challenge or {}).get("stage") == "phrase",
        )
        asyncio.run(jb.reply(_s7, _DUMMY_PHRASE_2))
        check(
            "slots: slot-alone phrase verifies the call",
            _s7.owner_verified is True,
        )
    finally:
        google_tools.execute_tool = _real_exec7
        jb._call_anthropic = _real_call7
finally:
    for _k, _v in _slot_env.items():
        if _v is None:
            os.environ.pop(_k, None)
        else:
            os.environ[_k] = _v

# 8. Catch phrases + the apostrophe repair (Dec 30, 2026, brain
# 2026-12-30.3) ------------------------------------------------
# The Dec 30 diagnostic battery on brain .2 found the matcher
# failing natural speech two ways: the tokenizer split
# contractions on the apostrophe (don/t) while ASR returns the
# joined form (dont) — the opposite of the tokenizer's own
# docstring — and the strict scan's one-missing-word tolerance
# only ever applied at a phrase's end. Steve's design for the
# fix: the apostrophe is repaired for every phrase, and the
# numbered slots become conversational catch phrases, verified
# on their opening words; the primary and the PIN stay the
# strict factors. All phrases below are DUMMY values injected
# through the environment, as in sections 6 and 7.
_DUMMY_CATCH = "alpha bravo charlie delta echo foxtrot"
_DUMMY_CONTRACTION = "don't stop believin' now hold on"
_DUMMY_SHORT_SLOT = "mike november oscar"
_DUMMY_LONG = "alpha bravo charlie delta echo foxtrot golf"
_catch_env = {_k: os.environ.get(_k) for _k in _SLOT_KEYS}
try:
    # (a) The apostrophe repair, under the primary's strict
    # rules: a stored contraction and its ASR-joined form are
    # the same tokens now.
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE=_DUMMY_CONTRACTION)
    check(
        "catch: tokenizer joins a contraction into one token",
        brain_mod._phrase_tokens("don't stop") == ["dont", "stop"],
    )
    check(
        "catch: primary matches the ASR-joined form of a stored contraction",
        brain_mod._phrase_matches("dont stop believin now hold on"),
    )
    check(
        "catch: primary matches the stored contraction verbatim, punctuation and all",
        brain_mod._phrase_matches("Don't stop believin' now, hold on!"),
    )
    check(
        "catch: primary still forgives a dropped last word beside contractions",
        brain_mod._phrase_matches("dont stop believin now hold"),
    )

    # (b) The catch rule: a slot phrase opens on its first
    # four key tokens, in order, wherever they sit in the turn.
    # SUPERSEDED in part by brain 2026-12-30.4 (deliberate
    # rule change): the catch now needs its first THREE key
    # tokens in order plus at least FOUR matched overall, so
    # a substitution at the FOURTH key token passes — the one
    # check below that pinned the .3 outcome for that shape
    # is adjusted to substitute inside the first three, and
    # section 9 pins the new rule in full. Every other check
    # in this section lands the same under both rules.
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE_2=_DUMMY_CATCH)
    check(
        "catch: exact slot phrase matches",
        brain_mod._phrase_matches(_DUMMY_CATCH),
    )
    check(
        "catch: slot matches with the tail dropped entirely",
        brain_mod._phrase_matches("alpha bravo charlie delta"),
    )
    check(
        "catch: slot matches with a later word dropped",
        brain_mod._phrase_matches("alpha bravo charlie delta foxtrot"),
    )
    check(
        "catch: slot matches behind extra leading words",
        brain_mod._phrase_matches(
            "well you know alpha bravo charlie delta echo foxtrot"
        ),
    )
    check(
        "catch: slot matches with a completely different tail",
        brain_mod._phrase_matches("alpha bravo charlie delta zanzibar moonlight"),
    )
    check(
        "catch: slot matches with an extra word between opening words",
        brain_mod._phrase_matches("alpha um bravo charlie delta"),
    )
    check(
        "catch: slot fails when one of the first three is substituted",
        not brain_mod._phrase_matches("alpha zulu charlie delta echo foxtrot"),
    )
    check(
        "catch: slot fails when one of the first four is missing",
        not brain_mod._phrase_matches("alpha bravo delta echo foxtrot"),
    )
    check(
        "catch: slot fails when the opening words are out of order",
        not brain_mod._phrase_matches("bravo alpha charlie delta echo foxtrot"),
    )
    check(
        "catch: slot fails on only three key tokens matched overall",
        not brain_mod._phrase_matches("alpha bravo charlie"),
    )

    # A slot phrase with only three key tokens is verified on
    # all three.
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE_3=_DUMMY_SHORT_SLOT)
    check(
        "catch: three-key-token slot matches on all three",
        brain_mod._phrase_matches("mike november oscar"),
    )
    check(
        "catch: three-key-token slot matches inside conversation",
        brain_mod._phrase_matches("well mike november oscar today"),
    )
    check(
        "catch: three-key-token slot fails when one is missing",
        not brain_mod._phrase_matches("mike november"),
    )
    check(
        "catch: three-key-token slot fails out of order",
        not brain_mod._phrase_matches("mike oscar november"),
    )

    # The two fixes together: a contraction-bearing catch
    # phrase heard in its joined ASR form.
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE_2=_DUMMY_CONTRACTION)
    check(
        "catch: contraction slot matches its joined form, tail free",
        brain_mod._phrase_matches("dont stop believin now whatever comes next"),
    )
    check(
        "catch: contraction slot fails on three of its first four",
        not brain_mod._phrase_matches("dont stop believin"),
    )

    # (c) Regression: the primary is NOT a catch. Its strict
    # rules are exactly what sections 6 and 7 pinned.
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE=_DUMMY_PHRASE)
    check(
        "catch: primary still fails a mid-phrase dropped word",
        not brain_mod._phrase_matches("alpha bravo charlie echo"),
    )
    check(
        "catch: primary still forgives a garbled last word",
        brain_mod._phrase_matches("Alpha, bravo charlie delta ecko"),
    )
    check(
        "catch: primary still refuses a paragraph containing the phrase",
        not brain_mod._phrase_matches(
            "i was just thinking about alpha bravo charlie delta echo "
            "the other day at the lake house"
        ),
    )
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE=_DUMMY_LONG)
    check(
        "catch: primary does not open on its first four words alone",
        not brain_mod._phrase_matches("alpha bravo charlie delta"),
    )
    check(
        "catch: the long primary still opens spoken in full",
        brain_mod._phrase_matches(_DUMMY_LONG),
    )
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE_2=_DUMMY_LONG)
    check(
        "catch: the same long phrase in a slot opens on its first four",
        brain_mod._phrase_matches("alpha bravo charlie delta"),
    )

    # End to end: a slot-alone deployment arms the ladder, and
    # the catch spoken conversationally through reply()
    # verifies the call.
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE_2=_DUMMY_CATCH)
    _real_exec8 = google_tools.execute_tool
    google_tools.execute_tool = _recording_execute6
    _real_call8 = jb._call_anthropic
    jb._call_anthropic = _plain_model6
    try:
        _s8 = _gate_session(_STEVE)
        _r = json.loads(
            jb._dispatch_tool(_s8, "list_upcoming_events", {})
        )
        check(
            "catch: slot-alone dispatch requires verification",
            _r.get("error") == "owner_verification_required",
        )
        asyncio.run(
            jb.reply(
                _s8,
                "well alpha bravo charlie delta and the rest is conversation",
            )
        )
        check(
            "catch: conversational catch verifies the call end to end",
            _s8.owner_verified is True,
        )
    finally:
        google_tools.execute_tool = _real_exec8
        jb._call_anthropic = _real_call8
finally:
    for _k, _v in _catch_env.items():
        if _v is None:
            os.environ.pop(_k, None)
        else:
            os.environ[_k] = _v

# 9. The loosened catch, attempt accounting, and the code
# read-back (Dec 30, 2026, brain 2026-12-30.4) ----------------
# Steve's direction after the .3 proof calls: loosen the
# catch further so the secondary phrase works the way he
# actually says it, stop spending ladder attempts on turns
# that are not attempts, and put the read-back in the code's
# own line so a caller hears what the line heard. All
# phrases below are DUMMY values injected through the
# environment, as in sections 6, 7 and 8.
_DUMMY_CATCH9 = "able baker charlie know echo foxtrot golf hotel"
_acct_env = {_k: os.environ.get(_k) for _k in _SLOT_KEYS}
try:
    # (a) The loosened catch: first three key tokens in
    # order, plus at least four key tokens matched overall.
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE_2=_DUMMY_CATCH9)
    check(
        "acct: catch passes a clean rendition",
        brain_mod._phrase_matches(_DUMMY_CATCH9),
    )
    check(
        "acct: catch passes a homophone swap at the fourth word (know -> no)",
        brain_mod._phrase_matches(
            "able baker charlie no echo foxtrot golf hotel"
        ),
    )
    check(
        "acct: catch passes a turn cut off right after the opening",
        brain_mod._phrase_matches("able baker charlie know"),
    )
    check(
        "acct: catch passes with extra words interleaved",
        brain_mod._phrase_matches(
            "well able um baker charlie know uh echo foxtrot "
            "golf hotel there"
        ),
    )
    check(
        "acct: catch fails when one of the first three is substituted",
        not brain_mod._phrase_matches(
            "able baker zulu know echo foxtrot golf hotel"
        ),
    )
    check(
        "acct: catch fails when one of the first three is missing",
        not brain_mod._phrase_matches(
            "able baker know echo foxtrot golf hotel"
        ),
    )
    check(
        "acct: catch fails on only three key tokens matched overall",
        not brain_mod._phrase_matches("able baker charlie zanzibar moonlight"),
    )
    check(
        "acct: catch fails on a completely different opening",
        not brain_mod._phrase_matches("zulu yankee xray whiskey victor"),
    )

    # (b) The primary is unchanged: section 8's strict
    # regressions land identically under .4.
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE=_DUMMY_LONG)
    check(
        "acct: primary still fails a mid-phrase dropped word",
        not brain_mod._phrase_matches("alpha bravo charlie delta foxtrot golf"),
    )
    check(
        "acct: primary does not open on its opening words alone",
        not brain_mod._phrase_matches("alpha bravo charlie delta"),
    )
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE_2=_DUMMY_LONG)
    check(
        "acct: the same long phrase in a slot opens under the catch",
        brain_mod._phrase_matches("alpha bravo charlie delta"),
    )

    # (c) What counts as an attempt at all: a shared key
    # token with any armed phrase.
    _set_phrase_slots(
        OWNER_CHALLENGE_PHRASE=_DUMMY_PHRASE,
        OWNER_CHALLENGE_PHRASE_2=_DUMMY_CATCH9,
    )
    check(
        "acct: a turn sharing no key token is not an attempt",
        not brain_mod._phrase_attempt_made("the weather is nice today"),
    )
    check(
        "acct: an empty turn is not an attempt",
        not brain_mod._phrase_attempt_made(""),
    )
    check(
        "acct: one-letter words alone are not an attempt",
        not brain_mod._phrase_attempt_made("a i"),
    )
    check(
        "acct: a turn sharing a primary key token is an attempt",
        brain_mod._phrase_attempt_made("say alpha again"),
    )
    check(
        "acct: a turn sharing a slot-only key token is an attempt",
        brain_mod._phrase_attempt_made("you know nothing"),
    )

    # (d) The ladder, end to end: conversation costs
    # nothing, judged failures step it, and the read-back
    # rides the code's own lines.
    _set_phrase_slots(
        OWNER_CHALLENGE_PHRASE=_DUMMY_PHRASE,
        OWNER_PIN_HASH=brain_mod.hash_owner_pin(_DUMMY_PIN),
    )
    _real_exec9 = google_tools.execute_tool
    google_tools.execute_tool = _recording_execute6
    _real_call9 = jb._call_anthropic
    jb._call_anthropic = _plain_model6
    try:
        _s9 = _gate_session(_STEVE)
        jb._dispatch_tool(_s9, "list_upcoming_events", {})
        check(
            "acct: dispatch armed the ladder at zero attempts",
            isinstance(_s9.owner_challenge, dict)
            and _s9.owner_challenge.get("attempts") == 0,
        )
        _rc9 = asyncio.run(jb.reply(_s9, "the weather is nice today"))
        check(
            "acct: conversation gets the model, not a failure line",
            "Here is what I found." in _rc9 and "didn't match" not in _rc9,
        )
        check(
            "acct: conversation leaves the attempt count untouched",
            _s9.owner_challenge.get("attempts") == 0,
        )
        check(
            "acct: an empty turn is not consumed by the ladder",
            jb._challenge_pre_reply(_s9, "") is None
            and _s9.owner_challenge.get("attempts") == 0,
        )
        _o9 = jb._challenge_pre_reply(_s9, "the alpha report please")
        check(
            "acct: a shared-token failure is judged, with read-back",
            isinstance(_o9, dict)
            and 'I heard: "the alpha report please"' in _o9.get("reply", ""),
        )
        check(
            "acct: the judged failure steps the ladder to one",
            _s9.owner_challenge.get("attempts") == 1,
        )
        asyncio.run(jb.reply(_s9, "go ahead please"))
        check(
            "acct: conversation mid-ladder still costs nothing",
            _s9.owner_challenge.get("attempts") == 1,
        )
        _o9 = jb._challenge_pre_reply(_s9, "bravo zulu whiskey")
        check(
            "acct: second judged failure steps the ladder, read back",
            _s9.owner_challenge.get("attempts") == 2
            and 'I heard: "bravo zulu whiskey"' in _o9.get("reply", ""),
        )
        # The accepted edge, pinned deliberately: a
        # conversational turn that shares a key token DOES
        # count as an attempt — and its read-back is what
        # makes that visible to the caller.
        _o9 = jb._challenge_pre_reply(_s9, "delta is my favorite airline")
        check(
            "acct: a shared-token conversation turn counts (accepted edge)",
            _s9.owner_challenge.get("stage") == "pin",
        )
        check(
            "acct: third failure offers the keypad, read-back riding along",
            "key it in instead" in _o9.get("reply", "")
            and 'I heard: "delta is my favorite airline"'
            in _o9.get("reply", ""),
        )
        for _d in _DUMMY_PIN:
            asyncio.run(jb.reply(_s9, f"(pressed {_d})"))
        check(
            "acct: the keypad PIN still verifies after the falls-to-PIN ladder",
            _s9.owner_verified is True,
        )

        # Success carries no failure line at all.
        _s9b = _gate_session(_STEVE)
        jb._dispatch_tool(_s9b, "list_upcoming_events", {})
        _o9 = jb._challenge_pre_reply(_s9b, _DUMMY_PHRASE)
        check(
            "acct: a matching phrase proceeds with no read-back line",
            isinstance(_o9, dict)
            and "proceed_text" in _o9
            and "reply" not in _o9
            and _s9b.owner_verified is True,
        )

        # The read-back is the NORMALIZED tokens: case and
        # punctuation the recognizer added are stripped.
        _s9c = _gate_session(_STEVE)
        jb._dispatch_tool(_s9c, "list_upcoming_events", {})
        _o9 = jb._challenge_pre_reply(_s9c, "The ALPHA report, please!")
        check(
            "acct: read-back carries the normalized tokens",
            'I heard: "the alpha report please"' in _o9.get("reply", ""),
        )

        # The read-back is capped at twenty tokens, however
        # long the judged turn's token stream runs.
        _s9d = _gate_session(_STEVE)
        jb._dispatch_tool(_s9d, "list_upcoming_events", {})
        _o9 = jb._challenge_pre_reply(
            _s9d,
            "alpha a-b c-d e-f g-h i-j k-l m-n o-p q-r s-t u-v",
        )
        _rb9 = _o9.get("reply", "").split('I heard: "', 1)[-1].split('".', 1)[0]
        check(
            "acct: read-back is capped at twenty tokens",
            len(_rb9.split()) == 20
            and "u" not in _rb9.split()
            and "v" not in _rb9.split(),
        )
    finally:
        google_tools.execute_tool = _real_exec9
        jb._call_anthropic = _real_call9

    # (e) With no PIN configured, the final judged failure
    # still reads back, ahead of the locked line.
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE=_DUMMY_PHRASE)
    _real_exec9b = google_tools.execute_tool
    google_tools.execute_tool = _recording_execute6
    _real_call9b = jb._call_anthropic
    jb._call_anthropic = _plain_model6
    try:
        _s9e = _gate_session(_STEVE)
        jb._dispatch_tool(_s9e, "list_upcoming_events", {})
        jb._challenge_pre_reply(_s9e, "alpha one")
        jb._challenge_pre_reply(_s9e, "bravo two")
        _o9 = jb._challenge_pre_reply(_s9e, "charlie three")
        check(
            "acct: exhausted phrase stage fails closed, read-back first",
            (_s9e.owner_challenge or {}).get("failed") is True
            and 'I heard: "charlie three"' in _o9.get("reply", "")
            and "The verification didn't pass" in _o9.get("reply", ""),
        )
    finally:
        google_tools.execute_tool = _real_exec9b
        jb._call_anthropic = _real_call9b
finally:
    for _k, _v in _acct_env.items():
        if _v is None:
            os.environ.pop(_k, None)
        else:
            os.environ[_k] = _v

# 10. Contraction folding (Dec 30, 2026, brain
# 2026-12-30.5) ------------------------------------------------
# The .4 spot-check named the one shape the loosened catch
# still missed: a contraction the recognizer spells out as
# two words — "do not" for the stored "don't" — landing
# among a slot phrase's first THREE key tokens, where the
# opening may not be loosened. Steve's fix: fold the
# expansion in the tokenizer, the one normalization path
# the stored phrase and the heard turn both pass through,
# so the two renditions of the same words meet before any
# matcher sees them. All phrases below are DUMMY values
# injected through the environment, as in sections 6–9.
_DUMMY_FOLD_SLOT = "don't look back now the road is ours"
_DUMMY_FOLD_SLOT_THIRD = "look back don't turn around now"
_DUMMY_FOLD_SLOT_LATE = "alpha bravo charlie delta don't stop now"
_DUMMY_FOLD_STORED_EXPANDED = "do not look back now the road is ours"
_fold_env = {_k: os.environ.get(_k) for _k in _SLOT_KEYS}
try:
    # (f) The fold table itself: every listed pair folds,
    # and the table is exactly the commissioned size.
    check(
        "fold: the fold table holds exactly the commissioned pairs",
        len(brain_mod._PHRASE_CONTRACTION_FOLDS) == 19,
    )
    for _pair, _folded in sorted(
        brain_mod._PHRASE_CONTRACTION_FOLDS.items()
    ):
        check(
            f"fold: '{_pair[0]} {_pair[1]}' folds to '{_folded}'",
            brain_mod._phrase_tokens(f"{_pair[0]} {_pair[1]}")
            == [_folded],
        )
    check(
        "fold: an unlisted pair is left exactly as heard",
        brain_mod._phrase_tokens("do nothing") == ["do", "nothing"],
    )
    check(
        "fold: repeated expansions each fold",
        brain_mod._phrase_tokens("do not do not") == ["dont", "dont"],
    )
    check(
        "fold: a consumed token cannot start another pair",
        brain_mod._phrase_tokens("it is not over")
        == ["its", "not", "over"],
    )
    check(
        "fold: case and punctuation fold the same",
        brain_mod._phrase_tokens("Do NOT!") == ["dont"],
    )

    # (a) The shape .4 missed: a slot phrase whose
    # contraction is among its first three key tokens,
    # heard spelled out at the same position.
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE_2=_DUMMY_FOLD_SLOT)
    check(
        "fold: slot matches its stored contraction verbatim",
        brain_mod._phrase_matches(_DUMMY_FOLD_SLOT),
    )
    check(
        "fold: slot matches the expansion at the first key token",
        brain_mod._phrase_matches(
            "do not look back now the road is ours"
        ),
    )
    check(
        "fold: slot still matches the ASR-joined form",
        brain_mod._phrase_matches("dont look back now the road is ours"),
    )
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE_2=_DUMMY_FOLD_SLOT_THIRD)
    check(
        "fold: slot matches the expansion at the third key token",
        brain_mod._phrase_matches("look back do not turn around now"),
    )

    # (b) The reverse direction: the stored phrase is the
    # expanded form, the caller contracts it.
    _set_phrase_slots(
        OWNER_CHALLENGE_PHRASE_2=_DUMMY_FOLD_STORED_EXPANDED
    )
    check(
        "fold: stored-expanded slot matches the heard contraction",
        brain_mod._phrase_matches("don't look back now the road is ours"),
    )
    check(
        "fold: stored-expanded slot matches the ASR-joined form",
        brain_mod._phrase_matches("dont look back now the road is ours"),
    )

    # (c) An expansion later in the phrase folds too.
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE_2=_DUMMY_FOLD_SLOT_LATE)
    check(
        "fold: slot matches an expansion past the opening",
        brain_mod._phrase_matches(
            "alpha bravo charlie delta do not stop now"
        ),
    )

    # The primary shares the tokenizer, so the strict
    # factor gains the same meeting-in-the-middle — and
    # nothing looser.
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE=_DUMMY_CONTRACTION)
    check(
        "fold: primary matches its expanded rendition exactly",
        brain_mod._phrase_matches("do not stop believin now hold on"),
    )

    # (d) Folding is not a wider door: a wrong phrase that
    # merely contains a folded pair still fails, on the
    # catch and on the primary alike.
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE_2=_DUMMY_FOLD_SLOT)
    check(
        "fold: a bare folded pair does not open the catch",
        not brain_mod._phrase_matches("do not go"),
    )
    check(
        "fold: small talk carrying a folded pair does not open the catch",
        not brain_mod._phrase_matches(
            "do not worry about the weather today"
        ),
    )
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE=_DUMMY_CONTRACTION)
    check(
        "fold: a wrong sentence carrying a folded pair fails the primary",
        not brain_mod._phrase_matches(
            "do not go gentle into that good night"
        ),
    )

    # (e) Attempt accounting under the fold: small talk
    # whose folded token is not a key token of any armed
    # phrase still spends nothing.
    _set_phrase_slots(
        OWNER_CHALLENGE_PHRASE=_DUMMY_PHRASE,
        OWNER_CHALLENGE_PHRASE_2=_DUMMY_FOLD_SLOT,
    )
    check(
        "fold: folded small talk (we have) is not an attempt",
        not brain_mod._phrase_attempt_made(
            "we have rain coming this weekend"
        ),
    )
    check(
        "fold: folded small talk (it is) is not an attempt",
        not brain_mod._phrase_attempt_made("it is a nice day out"),
    )
    check(
        "fold: plain small talk is still not an attempt",
        not brain_mod._phrase_attempt_made("purple monkey dishwasher"),
    )

    # (e) End to end: that small talk reaches the model
    # with the ladder armed and leaves the count untouched.
    _set_phrase_slots(
        OWNER_CHALLENGE_PHRASE=_DUMMY_PHRASE,
        OWNER_PIN_HASH=brain_mod.hash_owner_pin(_DUMMY_PIN),
    )
    _real_exec10 = google_tools.execute_tool
    google_tools.execute_tool = _recording_execute6
    _real_call10 = jb._call_anthropic
    jb._call_anthropic = _plain_model6
    try:
        _s10 = _gate_session(_STEVE)
        jb._dispatch_tool(_s10, "list_upcoming_events", {})
        _rc10 = asyncio.run(
            jb.reply(_s10, "we have rain coming this weekend")
        )
        check(
            "fold: folded small talk gets the model, not a failure line",
            "Here is what I found." in _rc10
            and "didn't match" not in _rc10,
        )
        check(
            "fold: folded small talk leaves the attempt count untouched",
            _s10.owner_challenge.get("attempts") == 0,
        )
    finally:
        google_tools.execute_tool = _real_exec10
        jb._call_anthropic = _real_call10

    # (a) End to end: a slot-alone deployment arms the
    # ladder, and the expansion spoken through reply()
    # verifies the call — the live shape .4 could not open.
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE_2=_DUMMY_FOLD_SLOT)
    _real_exec10b = google_tools.execute_tool
    google_tools.execute_tool = _recording_execute6
    _real_call10b = jb._call_anthropic
    jb._call_anthropic = _plain_model6
    try:
        _s10b = _gate_session(_STEVE)
        _r = json.loads(
            jb._dispatch_tool(_s10b, "list_upcoming_events", {})
        )
        check(
            "fold: slot-alone dispatch requires verification",
            _r.get("error") == "owner_verification_required",
        )
        asyncio.run(
            jb.reply(
                _s10b, "do not look back now the road is ours"
            )
        )
        check(
            "fold: the expansion verifies the call end to end",
            _s10b.owner_verified is True,
        )
    finally:
        google_tools.execute_tool = _real_exec10b
        jb._call_anthropic = _real_call10b
finally:
    for _k, _v in _fold_env.items():
        if _v is None:
            os.environ.pop(_k, None)
        else:
            os.environ[_k] = _v

# 11. The spoken PIN switch (Dec 31, 2026, brain
# 2026-12-31.1) ------------------------------------------
# Steve's design, from the Dec 31 live calls: the ladder
# offered the keypad only after the phrase attempts ran
# out, or the moment a digit was keyed — but a caller who
# ASKED for the PIN in words ("can I give you the PIN
# number instead?") got neither: the turn fell through
# to the model, which improvised "try again or I can
# take a message", and no code path led from the ask to
# the keypad. The switch is that path, in code: at the
# phrase stage, a turn naming the PIN or the keypad
# flips the ladder to the PIN stage in the flip's own
# state, spending no attempt. All values below are the
# DUMMY phrase and PIN of sections 6–10, injected
# through the environment; no real value appears here.
_SWITCH_ASK = "Can I give you the PIN number instead?"
_switch_env = {_k: os.environ.get(_k) for _k in _SLOT_KEYS}
_real_exec11 = google_tools.execute_tool
google_tools.execute_tool = _recording_execute6
_real_call11 = jb._call_anthropic
jb._call_anthropic = _plain_model6
try:
    _set_phrase_slots(
        OWNER_CHALLENGE_PHRASE=_DUMMY_PHRASE,
        OWNER_PIN_HASH=brain_mod.hash_owner_pin(_DUMMY_PIN),
    )

    # The detector itself: token-based, on the shared
    # normalization.
    check(
        "pin switch: the ask names the PIN",
        brain_mod._spoken_pin_request(_SWITCH_ASK),
    )
    check(
        "pin switch: Steve's other live shape names the PIN",
        brain_mod._spoken_pin_request("I want to use the pin number"),
    )
    check(
        "pin switch: naming the keypad is the ask too",
        brain_mod._spoken_pin_request("let me use the keypad instead"),
    )
    check(
        "pin switch: case and punctuation do not hide the ask",
        brain_mod._spoken_pin_request("The PIN, please!"),
    )
    check(
        "pin switch: plain conversation is not the ask",
        not brain_mod._spoken_pin_request("the weather is nice today"),
    )
    check(
        "pin switch: words merely containing the letters are not the ask",
        not brain_mod._spoken_pin_request(
            "my pinto is spinning tales again"
        ),
    )

    # (a) The switch, end to end: armed at the phrase
    # stage, the ask flips the ladder and speaks the
    # keypad invitation, spending nothing.
    _s11 = _gate_session(_STEVE)
    jb._dispatch_tool(_s11, "list_upcoming_events", {})
    _rsw = asyncio.run(jb.reply(_s11, _SWITCH_ASK))
    check(
        "pin switch: the ask is answered with the keypad invitation",
        "key it in instead" in _rsw and "four to six digits" in _rsw,
    )
    check(
        "pin switch: the ladder is in the PIN stage",
        _s11.owner_challenge.get("stage") == "pin",
    )
    check(
        "pin switch: the keypad stands offered",
        _s11.owner_challenge.get("pin_offered") is True,
    )
    check(
        "pin switch: no digits are buffered yet",
        _s11.owner_challenge.get("pin_digits") == "",
    )
    check(
        "pin switch: the switch spent no attempt",
        _s11.owner_challenge.get("attempts") == 0,
    )
    check(
        "pin switch: the call is not verified yet",
        _s11.owner_verified is False,
    )

    # The switch also resets a ladder part-spent: one
    # judged phrase failure, then the ask — the PIN
    # stage starts with its own full budget, as the
    # phrase-exhaustion flip leaves it.
    _s11b = _gate_session(_STEVE)
    jb._dispatch_tool(_s11b, "list_upcoming_events", {})
    asyncio.run(jb.reply(_s11b, "alpha weather is nice"))
    check(
        "pin switch: a judged failure still spends its attempt first",
        _s11b.owner_challenge.get("attempts") == 1,
    )
    asyncio.run(jb.reply(_s11b, _SWITCH_ASK))
    check(
        "pin switch: the switch resets the attempt counter",
        _s11b.owner_challenge.get("attempts") == 0
        and _s11b.owner_challenge.get("stage") == "pin",
    )

    # (b) After the switch, the keyed dummy PIN verifies
    # the call through the ordinary PIN check.
    for _d in _DUMMY_PIN:
        asyncio.run(jb.reply(_s11, f"(pressed {_d})"))
    check(
        "pin switch: the keyed PIN verifies after the switch",
        _s11.owner_verified is True,
    )

    # (c) After the switch, wrong keyed entries take the
    # PIN verdict path and exhaust the PIN budget.
    _s11c = _gate_session(_STEVE)
    jb._dispatch_tool(_s11c, "list_upcoming_events", {})
    asyncio.run(jb.reply(_s11c, _SWITCH_ASK))
    for _pin_try in ("111111", "222222"):
        for _d in _pin_try:
            asyncio.run(jb.reply(_s11c, f"(pressed {_d})"))
    check(
        "pin switch: wrong entries after the switch fail the ladder",
        (_s11c.owner_challenge or {}).get("failed") is True,
    )

    # (d) No PIN configured: the ask falls through
    # untouched — no switch, no invitation, no attempt;
    # the turn is the model's, exactly as before .1.
    _set_phrase_slots(OWNER_CHALLENGE_PHRASE=_DUMMY_PHRASE)
    _s11d = _gate_session(_STEVE)
    jb._dispatch_tool(_s11d, "list_upcoming_events", {})
    _rnd = asyncio.run(jb.reply(_s11d, _SWITCH_ASK))
    check(
        "pin switch: unconfigured, the ask gets the model, not the invitation",
        "Here is what I found." in _rnd
        and "key it in instead" not in _rnd,
    )
    check(
        "pin switch: unconfigured, the ladder stays at the phrase stage",
        _s11d.owner_challenge.get("stage") == "phrase",
    )
    check(
        "pin switch: unconfigured, no attempt is spent",
        _s11d.owner_challenge.get("attempts") == 0,
    )

    # (e) Ordinary conversation while armed is
    # unaffected, and the phrase still opens outright.
    _set_phrase_slots(
        OWNER_CHALLENGE_PHRASE=_DUMMY_PHRASE,
        OWNER_PIN_HASH=brain_mod.hash_owner_pin(_DUMMY_PIN),
    )
    _s11e = _gate_session(_STEVE)
    jb._dispatch_tool(_s11e, "list_upcoming_events", {})
    _rne = asyncio.run(jb.reply(_s11e, "we have rain coming this weekend"))
    check(
        "pin switch: ordinary talk still reaches the model",
        "Here is what I found." in _rne,
    )
    check(
        "pin switch: ordinary talk leaves the ladder untouched",
        _s11e.owner_challenge.get("stage") == "phrase"
        and _s11e.owner_challenge.get("attempts") == 0,
    )
    asyncio.run(jb.reply(_s11e, _DUMMY_PHRASE))
    check(
        "pin switch: the correct phrase still verifies outright",
        _s11e.owner_verified is True,
    )

    # The switch is the owner's: a non-Steve session has
    # no ladder for the ask to move.
    _s11f = _gate_session(_SHAWNA)
    check(
        "pin switch: a non-Steve caller's ask is never consumed",
        jb._challenge_pre_reply(_s11f, _SWITCH_ASK) is None,
    )
finally:
    google_tools.execute_tool = _real_exec11
    jb._call_anthropic = _real_call11
    for _k, _v in _switch_env.items():
        if _v is None:
            os.environ.pop(_k, None)
        else:
            os.environ[_k] = _v

print()
if failures:
    print("TEST FAILED:", len(failures), "check(s):", failures)
    sys.exit(1)
print("ALL TOOL TESTS PASSED")
