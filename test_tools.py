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

print()
if failures:
    print("TEST FAILED:", len(failures), "check(s):", failures)
    sys.exit(1)
print("ALL TOOL TESTS PASSED")
