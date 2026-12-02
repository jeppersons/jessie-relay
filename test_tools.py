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


# 3. Fake Google credentials + stubbed Google HTTP ----------------------
os.environ["GOOGLE_CLIENT_ID"] = "fake-client-id"
os.environ["GOOGLE_CLIENT_SECRET"] = "fake-client-secret"
os.environ["GOOGLE_REFRESH_TOKEN"] = "fake-refresh-token"
check("tools enabled with env", google_tools.tools_enabled() is True)

google_tools._access_token = lambda: "fake-access-token"


def fake_get(url, token):
    assert token == "fake-access-token"
    if "calendars/primary/events" in url:
        return {
            "items": [
                {
                    "summary": "Movie Club",
                    "start": {"dateTime": "2026-12-07T13:45:00-07:00"},
                    "location": "Broadway Centre Cinemas",
                }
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
check(
    "event shaped",
    events["events"][0]["title"] == "Movie Club"
    and "Broadway" in events["events"][0]["location"],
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
check("demo notebook fallback", "main desk" in r1)
s2 = demo.new_session()
r2 = asyncio.run(demo.reply(s2, "What's on the calendar?"))
check("demo calendar dark line", "aren't connected yet" in r2)

print()
if failures:
    print("TEST FAILED:", len(failures), "check(s):", failures)
    sys.exit(1)
print("ALL TOOL TESTS PASSED")
