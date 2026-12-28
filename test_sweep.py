"""Local tests for the end-of-call message sweep (sweep.py).

Run:  python3 test_sweep.py
No network (model extraction is stubbed where exercised). Proves:
1. A transcript where the caller left a confirmed message but the
   in-call tool never fired -> the sweep saves exactly one record,
   with the caller's name, the number from the setup frame, the
   message as spoken, and source="end-of-call-sweep". (This is the
   Nov 30 failure shape: the twin "took" the message conversationally
   and hung up without calling save_phone_message.)
2. A transcript whose message WAS saved in-call via the tool -> the
   sweep saves no duplicate (and brain._execute_tool records the
   in-call save on the session for the dedupe).
3. A transcript with no message-taking -> no message is stored,
   but the call itself is logged (Dec 28, 2026, brain
   2026-12-28.1): exactly one call-log record, source
   "call-log", line "Call — no message left.", with a duration.
   Every section below likewise expects one call-log record
   alongside whatever the call filed.
4. A direct dictation from Steve's own number ("tell Steve ..."),
   with no read-back confirmation -> saved once, named via the
   known-caller map.
5. Message intent the deterministic scan cannot isolate (message
   dictated before the offer, confirmed after) -> the extraction-only
   model pass supplies the text and the sweep still saves it; when
   the extractor returns nothing, nothing is saved.
6. Dictated content with NO confirmation evidence and no direct
   dictation -> not saved (the sweep does not invent messages).
"""

import json
import os
import sys
import tempfile

for name in (
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "GOOGLE_REFRESH_TOKEN",
    "OPENAI_API_KEY",
    "MESSAGE_SINK_URL",
    "MESSAGE_SINK_TOKEN",
):
    os.environ.pop(name, None)

tmp = tempfile.mkdtemp(prefix="sweep-test-")
os.environ["PHONE_MSG_FILE"] = os.path.join(tmp, "phone-messages.jsonl")

import brain as brain_mod  # noqa: E402
import phonemsg  # noqa: E402
import sweep  # noqa: E402

failures = []


def check(label, condition):
    print(("PASS" if condition else "FAIL"), "-", label)
    if not condition:
        failures.append(label)


def stored_for(call_sid):
    return [m for m in phonemsg.read_messages(limit=100) if m["call_sid"] == call_sid]


def msgs_for(call_sid):
    return [m for m in stored_for(call_sid) if m["source"] != "call-log"]


def logs_for(call_sid):
    return [m for m in stored_for(call_sid) if m["source"] == "call-log"]


def make_session(jb, call_sid, from_number, history):
    session = jb.new_session()
    session.setup({"callSid": call_sid, "from": from_number, "to": "+13853816262"})
    session.history = [
        {"role": role, "content": text} for role, text in history
    ]
    return session


jb = brain_mod.JessieBrain()  # no API key: deterministic paths only

DANA_HISTORY = [
    ("user", "Hi, this is Dana Whitfield. Can I leave a message for Steve?"),
    ("assistant", "Of course, Dana. What's the message?"),
    ("user", "Tell Steve the Henderson meeting moved to Friday at three."),
    ("assistant", "Got it — the Henderson meeting moved to Friday at three. Is that right?"),
    ("user", "Yes, that's right."),
    ("assistant", "Perfect, I'll pass that along. Thanks for calling."),
]

# 1. Left message, tool never fired -> sweep saves exactly one -------
session = make_session(jb, "CA-sweep-1", "+18015550111", DANA_HISTORY)
outcome = sweep.sweep_session(jb, session)
check("sweep reports saved", outcome.get("saved") is True)
recs = msgs_for("CA-sweep-1")
check("exactly one message record stored", len(recs) == 1)
if recs:
    m = recs[0]
    check("caller name extracted", m["caller_name"] == "Dana Whitfield")
    check("caller number from setup", m["caller_number"] == "+18015550111")
    check("message as spoken", "Henderson meeting moved to Friday" in m["message"])
    check("request text not in message", "leave a message" not in m["message"])
    check("source is the sweep", m["source"] == "end-of-call-sweep")
logs = logs_for("CA-sweep-1")
check("call logged", outcome.get("call_log", {}).get("call_log") is True and len(logs) == 1)
if logs:
    check("call-log line for a message call", logs[0]["message"] == "Call — message left.")
    check("call-log duration counted", isinstance(logs[0]["duration"], int) and logs[0]["duration"] >= 0)
    check("call-log caller named", logs[0]["caller_name"] == "Dana Whitfield")
# A second sweep of the same session must not duplicate either.
outcome = sweep.sweep_session(jb, session)
check("re-sweep does not duplicate", outcome.get("saved") is False and len(stored_for("CA-sweep-1")) == 2)

# 2. In-call tool save -> sweep adds no duplicate ---------------------
session = make_session(jb, "CA-sweep-2", "+18015550111", DANA_HISTORY)
tool_result = json.loads(
    jb._execute_tool(
        session,
        "save_phone_message",
        {
            "caller_name": "Dana Whitfield",
            "message": "Tell Steve the Henderson meeting moved to Friday at three.",
        },
    )
)
check("in-call tool save ok", tool_result.get("ok") is True)
check("in-call save tracked on session", len(session.saved_messages) == 1)
check("one record after tool save", len(stored_for("CA-sweep-2")) == 1)
outcome = sweep.sweep_session(jb, session)
check("sweep skips already-saved", outcome.get("saved") is False and outcome.get("reason") == "already_saved_in_call")
check("one message record plus the call log", len(msgs_for("CA-sweep-2")) == 1 and len(logs_for("CA-sweep-2")) == 1)
if msgs_for("CA-sweep-2"):
    check("surviving record is the tool's", msgs_for("CA-sweep-2")[0]["source"] == "in-call-tool")

# 3. No message-taking -> nothing stored -------------------------------
session = make_session(
    jb,
    "CA-sweep-3",
    "+18015550122",
    [
        ("user", "Hi Jessie, how's the weather looking in Sandy today?"),
        ("assistant", "Sunny and cold — a good day for a jacket."),
        ("user", "That's all I needed, thanks."),
        ("assistant", "Anytime. Goodbye for now."),
    ],
)
outcome = sweep.sweep_session(jb, session)
check("no-message call not saved", outcome.get("saved") is False)
check("no message record for chit-chat call", len(msgs_for("CA-sweep-3")) == 0)
logs = logs_for("CA-sweep-3")
check("chit-chat call still logged", len(logs) == 1)
if logs:
    check("bare-call line", logs[0]["message"] == "Call — no message left.")
    check("bare-call duration counted", isinstance(logs[0]["duration"], int) and logs[0]["duration"] >= 0)
    check("bare-call kind", logs[0]["kind"] == "call_log")

# 4. Steve's direct dictation, no read-back ----------------------------
session = make_session(
    jb,
    "CA-sweep-4",
    "+18017079100",
    [
        ("user", "Hi Jessie, can you pull up my calendar for tomorrow?"),
        ("assistant", "My calendar tools aren't connected yet — I can take a message for Steve meanwhile."),
        ("user", "Fine — tell Steve to send me my calendar for tomorrow morning."),
        ("assistant", "Will do."),
        ("user", "Thanks, bye."),
    ],
)
outcome = sweep.sweep_session(jb, session)
check("steve dictation saved", outcome.get("saved") is True)
recs = msgs_for("CA-sweep-4")
check("exactly one steve record", len(recs) == 1)
if recs:
    check("known-caller name applied", recs[0]["caller_name"] == "Steve Jepperson")
    check("steve message kept", "calendar for tomorrow" in recs[0]["message"])
logs = logs_for("CA-sweep-4")
check("steve call logged under his name", len(logs) == 1 and logs[0]["caller_name"] == "Steve Jepperson")

# 5. Intent the deterministic scan cannot isolate -> model pass ------
session = make_session(
    jb,
    "CA-sweep-5",
    "+18015550133",
    [
        ("user", "The Henderson report is on his desk, top drawer."),
        ("assistant", "Would you like me to take that as a message for Steve?"),
        ("user", "Yes please."),
    ],
)


class StubBrain:
    """Stands in for JessieBrain's extraction-only pass."""

    def __init__(self, result):
        self._result = result

    def extract_message_via_model(self, history):
        return self._result


outcome = sweep.sweep_session(
    StubBrain(
        {
            "caller_name": "Pat Henderson",
            "message": "The Henderson report is on his desk, top drawer.",
            "callback_number": "",
        }
    ),
    session,
)
check("model-pass message saved by sweep", outcome.get("saved") is True)
recs = msgs_for("CA-sweep-5")
check("exactly one model-pass record", len(recs) == 1)
if recs:
    check("model-pass name stored", recs[0]["caller_name"] == "Pat Henderson")
    check("model-pass source is sweep", recs[0]["source"] == "end-of-call-sweep")

session = make_session(
    jb,
    "CA-sweep-5b",
    "+18015550133",
    [
        ("user", "The Henderson report is on his desk, top drawer."),
        ("assistant", "Would you like me to take that as a message for Steve?"),
        ("user", "Yes please."),
    ],
)
outcome = sweep.sweep_session(StubBrain(None), session)
check("extractor returning nothing saves nothing", outcome.get("saved") is False)
check("no message record when extraction empty", len(msgs_for("CA-sweep-5b")) == 0)
check("call still logged when extraction empty", len(logs_for("CA-sweep-5b")) == 1)

# 6. Dictated content, no confirmation, no direct dictation ----------
session = make_session(
    jb,
    "CA-sweep-6",
    "+18015550144",
    [
        ("user", "Can I leave a message for Steve?"),
        ("assistant", "Sure, go ahead."),
        ("user", "The package arrived at the office."),
        ("assistant", "Okay."),
        ("user", "Bye."),
    ],
)
outcome = sweep.sweep_session(jb, session)
check("unconfirmed content not saved", outcome.get("saved") is False)
check("no message record for unconfirmed content", len(msgs_for("CA-sweep-6")) == 0)
check("unconfirmed call still logged", len(logs_for("CA-sweep-6")) == 1)

# 7. Steve's real failure shape: message embedded in a request, no
# name ever stated, twin just promises conversationally ------------
session = make_session(
    jb,
    "CA-sweep-7",
    "+18015550177",
    [
        ("user", "Hi, can you check my calendar for tomorrow?"),
        ("assistant", "My calendar tools aren't connected yet — I can take a message for Steve meanwhile."),
        ("user", "Never mind the calendar — I need Steve to send me the Henderson file before Friday. Just let him know, okay?"),
        ("assistant", "Of course — I'll let Steve know about the Henderson file."),
    ],
)
outcome = sweep.sweep_session(jb, session)
check("embedded-request message saved", outcome.get("saved") is True)
recs = msgs_for("CA-sweep-7")
check("exactly one embedded-request record", len(recs) == 1)
if recs:
    check("unnamed caller fallback", recs[0]["caller_name"] == "Phone caller (name not stated)")
    check("embedded message kept", "Henderson file before Friday" in recs[0]["message"])

print()
if failures:
    print("TEST FAILED:", len(failures), "check(s):", failures)
    sys.exit(1)
print("ALL SWEEP TESTS PASSED")
