"""Local tests for caller recall (phonemsg.recall_caller_messages +
brain wiring), Dec 8, 2026 — the Stefan test.

Run:  python3 test_recall.py
No network: the Anthropic call is stubbed, the message store and
the LIVE opt-in store are temp files. The opt-in store is stubbed
at the texting layer (OPTINS_FILE + texting.add_optin — the same
write path POST /optins uses), so the live-store read path is what
ships and what is tested.

Proves:
1. Stefan scenario: a message saved in call 1 from Steve's number
   (+18017079100, on the seed opt-in list) is recalled in call 2
   from the same number — through brain._run_tool AND through the
   full tool loop — while a message saved in the current call is
   not passed off as an earlier one.
2. A non-opted-in number gets NO message content back — not even
   its own — and the raw result leaks nobody's text.
3. Cross-number: caller B (opted in via the live store) recalls
   B's messages only; A's and C's content never appears.
4. The lookup uses the SESSION's caller number: a number placed
   in the tool input (as a caller might state out loud, or a model
   might pass) is ignored.
5. Legacy fallback: records with no stored caller_number match on
   callback_number / opt-in entry name, behind the same gate.
6. A session with no caller number fails cleanly (ok=False).
"""

import asyncio
import json
import os
import sys
import tempfile
from datetime import datetime
from zoneinfo import ZoneInfo

for name in (
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "GOOGLE_REFRESH_TOKEN",
    "OPENAI_API_KEY",
    "MESSAGE_SINK_URL",
    "MESSAGE_SINK_TOKEN",
):
    os.environ.pop(name, None)

tmp = tempfile.mkdtemp(prefix="recall-test-")
os.environ["PHONE_MSG_FILE"] = os.path.join(tmp, "phone-messages.jsonl")
os.environ["OPTINS_FILE"] = os.path.join(tmp, "optins.jsonl")

import brain as brain_mod  # noqa: E402
import phonemsg  # noqa: E402
import texting  # noqa: E402
import tools as google_tools  # noqa: E402

failures = []


def check(label, condition):
    print(("PASS" if condition else "FAIL"), "-", label)
    if not condition:
        failures.append(label)


A = "+18017079100"  # Steve — on the repo seed opt-in list
B = "+18015550199"  # added below through the live store
C = "+18015550100"  # never opted in

STEFAN_MSG = "Stefan here — the workshop package arrived, tell Steve it is on his desk."
B_MSG = "B's private note: the blue folder is ready."
C_MSG = "C's message that must never be read back."
CURRENT_MSG = "A note from the current call that recall must skip."
LEGACY_A_MSG = "Legacy note with no stored number."
LEGACY_B_MSG = "Legacy note keyed by callback number."


class FakeSession:
    def __init__(self, from_number, call_sid):
        self.from_number = from_number
        self.call_sid = call_sid


# Opt B in through the LIVE store (the POST /optins write path).
entry = texting.add_optin("Caller B", B, source="test")
check("B added to live opt-in store", entry is not None and entry["number"] == B)
check("B verdict from live store", texting.check_optin(B, context="test")["opted_in"] is True)
check("C not on the list", texting.check_optin(C, context="test")["opted_in"] is False)

# Call 1 for each caller: one saved message each.
for sess, name, msg, cb in (
    (FakeSession(A, "CArecallA1"), "Stefan", STEFAN_MSG, "801-707-9100"),
    (FakeSession(B, "CArecallB1"), "Caller B", B_MSG, ""),
    (FakeSession(C, "CArecallC1"), "Caller C", C_MSG, ""),
    (FakeSession(A, "CArecallA2"), "Stefan", CURRENT_MSG, ""),
):
    res = json.loads(
        phonemsg.execute_save(
            sess, {"caller_name": name, "message": msg, "callback_number": cb}
        )
    )
    assert res.get("ok") is True, res

# Legacy records: no caller_number stored at all.
now = datetime.now(ZoneInfo("America/Denver")).isoformat()
with open(os.environ["PHONE_MSG_FILE"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps({
        "id": "legacyA", "ts": now, "call_sid": "CAlegacy1",
        "caller_name": "Steve Jepperson", "callback_number": "",
        "message": LEGACY_A_MSG, "source": "in-call-tool",
    }) + "\n")
    fh.write(json.dumps({
        "id": "legacyB", "ts": now, "call_sid": "CAlegacy2",
        "caller_name": "Someone Else", "callback_number": "801-555-0199",
        "message": LEGACY_B_MSG, "source": "in-call-tool",
    }) + "\n")

jb = brain_mod.JessieBrain()


def brain_session(number, call_sid):
    s = jb.new_session()
    s.setup({"callSid": call_sid, "from": number, "to": "+13853816262"})
    return s


def recall_via_brain(session, tool_input=None):
    return json.loads(jb._run_tool(session, "recall_caller_messages", tool_input or {}))


# 0. The tool is offered to the model. ------------------------------------
offered = [
    t["name"]
    for t in google_tools.TOOL_DEFINITIONS
    + phonemsg.TOOL_DEFINITIONS
    + texting.TOOL_DEFINITIONS
]
check("recall_caller_messages is offered", "recall_caller_messages" in offered)
recall_def = next(
    t for t in phonemsg.TOOL_DEFINITIONS if t["name"] == "recall_caller_messages"
)
check(
    "tool takes no number argument",
    recall_def["input_schema"]["properties"] == {}
    and recall_def["input_schema"]["required"] == [],
)

# 1. Stefan scenario, call 2 from the same number. ------------------------
res = recall_via_brain(brain_session(A, "CArecallA2"))
texts = [m["message"] for m in res.get("messages", [])]
check("A opted_in verdict", res.get("opted_in") is True)
check("A opt-in name from the list", res.get("optin_name") == "Steve Jepperson")
check("Stefan message recalled", STEFAN_MSG in texts)
check("current-call message excluded", CURRENT_MSG not in texts)
check("legacy name-fallback message recalled", LEGACY_A_MSG in texts)
check("newest first (legacy on top)", texts and texts[0] == LEGACY_A_MSG)
check("when-line is pre-worded", all(m["when"] for m in res["messages"]))
check("B content absent from A's recall", B_MSG not in texts and LEGACY_B_MSG not in texts)
check("C content absent from A's recall", C_MSG not in texts)

# 1b. The full tool loop: the model asks, the store answers. --------------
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
                    "id": "toolu_recall1",
                    "name": "recall_caller_messages",
                    "input": {},
                }
            ],
        }
    result = json.loads(messages[-1]["content"][0]["content"])
    assert result["opted_in"] is True
    assert any(STEFAN_MSG == m["message"] for m in result["messages"])
    return {
        "stop_reason": "end_turn",
        "content": [{"type": "text", "text": "Yes — Steve got your message about the package."}],
    }


jb._call_anthropic = fake_call
loop_session = brain_session(A, "CArecallA3")
reply = asyncio.run(jb.reply(loop_session, "I'm Stefan — did Steve get my message?"))
check("tool loop made 2 model calls", calls["n"] == 2)
check("tool loop final text", "got your message" in reply)
jb.api_key = ""

# 2. Non-opted-in number: no content, not even its own. -------------------
raw = phonemsg.execute_recall(FakeSession(C, "CArecallC2"), {})
res = json.loads(raw)
check("C opted_in verdict False", res.get("opted_in") is False)
check("C gets an empty message list", res.get("messages") == [])
check("C's own message NOT in raw result", C_MSG not in raw)
check("nobody's content in C's raw result", STEFAN_MSG not in raw and B_MSG not in raw)

# 3. Cross-number: B recalls B only. --------------------------------------
res = recall_via_brain(brain_session(B, "CArecallB2"))
texts = [m["message"] for m in res.get("messages", [])]
check("B opted_in verdict", res.get("opted_in") is True)
check("B recalls its own message", B_MSG in texts)
check("B recalls its legacy callback-keyed message", LEGACY_B_MSG in texts)
check("A content absent from B's recall", STEFAN_MSG not in texts and LEGACY_A_MSG not in texts)
check("C content absent from B's recall", C_MSG not in texts)

# 4. A number stated in the tool input is ignored. -------------------------
res = recall_via_brain(
    brain_session(A, "CArecallA9"),
    {"number": B, "caller_number": B, "to_number": B},
)
texts = [m["message"] for m in res.get("messages", [])]
check("input number ignored — still A's number", res.get("caller_number") == A)
check("input number ignored — A content returned", STEFAN_MSG in texts)
check("input number ignored — B content NOT returned", B_MSG not in texts)

# 6. No caller number on the session. --------------------------------------
res = json.loads(phonemsg.execute_recall(FakeSession(None, "CArecallNone"), {}))
check("no-number session refused cleanly", res.get("ok") is False and res.get("error") == "no_caller_number")

print()
if failures:
    print("TEST FAILED:", len(failures), "check(s):", failures)
    sys.exit(1)
print("ALL RECALL TESTS PASSED")
