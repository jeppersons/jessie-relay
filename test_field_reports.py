"""Local tests for field reports (sweep.py + phonemsg.py, twin
brain 2026-12-24.7).

Run:  python3 test_field_reports.py
No network (model passes are stubbed where exercised). Proves:
1. A clean Q&A call files NOTHING — no message, no field report.
2. A breakdown call (caller asks one thing three ways, the twin
   answers a different thing, the caller flags the miss and gives
   up) files exactly ONE field report carrying the three essence
   elements, kind="field_report", an "unknown caller" name when no
   name was stated, and NO transcript dump. A re-sweep of the same
   session files no second report.
3. A call with a breakdown AND a clean confirmed message on a
   different topic saves the message AND files the report (the
   breakdown is distinct from the message's content).
4. A call whose "breakdown" IS the saved message's content (the
   twin garbled the read-back of the very message being left)
   saves the message and files NO report.
5. Frustration aimed at a third party (a power bill) files
   nothing: no message, no report.
6. Recall never returns a field report: messages_for_number
   skips kind="field_report" records even for the caller's own
   number, while read_messages (the watch feed) still shows it.
7. Ambiguous signals (ask repeated twice + one "never mind") do
   not file on their own; the model pass arbitrates — a stub
   returning None files nothing, a stub returning an essence
   files exactly one report with the model's essence.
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

tmp = tempfile.mkdtemp(prefix="field-report-test-")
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


def reports_for(call_sid):
    return [m for m in stored_for(call_sid) if m.get("kind") == "field_report"]


def messages_for(call_sid):
    return [m for m in stored_for(call_sid) if m.get("kind") != "field_report"]


def make_session(jb, call_sid, from_number, history):
    session = jb.new_session()
    session.setup({"callSid": call_sid, "from": from_number, "to": "+13853816262"})
    session.history = [
        {"role": role, "content": text} for role, text in history
    ]
    return session


jb = brain_mod.JessieBrain()  # no API key: deterministic paths only

# 1. Clean Q&A -> nothing ---------------------------------------------
session = make_session(
    jb,
    "CA-fr-1",
    "+18015550201",
    [
        ("user", "Hi Jessie, how's the weather looking in Sandy today?"),
        ("assistant", "Sunny and cold — a good day for a jacket."),
        ("user", "That's all I needed, thanks."),
        ("assistant", "Anytime. Goodbye for now."),
    ],
)
outcome = sweep.sweep_session(jb, session)
check("clean call: no message saved", outcome.get("saved") is False)
check(
    "clean call: no field report",
    outcome.get("field_report", {}).get("field_report") is False,
)
check("clean call: store empty for the call", len(stored_for("CA-fr-1")) == 0)

# 2. Breakdown -> exactly one field report, essence only ---------------
BREAKDOWN = [
    ("user", "Hi, can you tell me how to get the link to the briefing book page?"),
    ("assistant", "The weather in Sandy today is sunny and cold."),
    ("user", "No, I mean the briefing book — how do I get the link to it?"),
    ("assistant", "It will stay sunny through the weekend, with a high near forty."),
    ("user", "That's not what I asked. I asked about the briefing book link."),
    ("assistant", "Sorry — the forecast is all I have in front of me."),
    ("user", "Never mind. Forget it."),
]
session = make_session(jb, "CA-fr-2", "+18015550202", BREAKDOWN)
outcome = sweep.sweep_session(jb, session)
check("breakdown: no message saved", outcome.get("saved") is False)
check(
    "breakdown: report filed",
    outcome.get("field_report", {}).get("field_report") is True,
)
recs = reports_for("CA-fr-2")
check("breakdown: exactly one report", len(recs) == 1)
check("breakdown: no other records", len(stored_for("CA-fr-2")) == 1)
if recs:
    r = recs[0]
    check("report kind flagged", r.get("kind") == "field_report")
    check("report source is the sweep", r.get("source") == "field-report-sweep")
    check("report goal present", "briefing book" in r.get("caller_goal", ""))
    check("report break point present", "not what I asked" in r.get("where_it_broke", ""))
    check("report twin action present", "sunny through the weekend" in r.get("what_twin_did", ""))
    check("report name not fabricated", r.get("caller_name") == "unknown caller")
    blob = json.dumps(r)
    check("no transcript dump: first wrong answer absent", "sunny and cold" not in blob)
    check("no transcript dump: give-up turn absent", "Never mind" not in blob)
    check("essence stays short", len(r.get("message", "")) < 700)
outcome = sweep.sweep_session(jb, session)
check(
    "re-sweep files no second report",
    outcome.get("field_report", {}).get("field_report") is False
    and len(reports_for("CA-fr-2")) == 1,
)

# 3. Breakdown + distinct confirmed message -> both --------------------
session = make_session(
    jb,
    "CA-fr-3",
    "+18015550203",
    [
        ("user", "Hi, this is Dana Whitfield. What time does the library talk start on Saturday?"),
        ("assistant", "The talk is about the history of the valley."),
        ("user", "That's not what I asked — I asked what time it starts."),
        ("assistant", "It starts at the library on Saturday."),
        ("user", "Forget it. Different thing — can I leave a message for Steve?"),
        ("assistant", "Of course. What's the message?"),
        ("user", "Tell Steve the Henderson meeting moved to Friday at three."),
        ("assistant", "Got it — the Henderson meeting moved to Friday at three. Is that right?"),
        ("user", "Yes, that's right."),
        ("assistant", "Perfect, I'll pass that along."),
    ],
)
outcome = sweep.sweep_session(jb, session)
check("mixed call: message saved", outcome.get("saved") is True)
check(
    "mixed call: report filed",
    outcome.get("field_report", {}).get("field_report") is True,
)
check("mixed call: exactly one message", len(messages_for("CA-fr-3")) == 1)
check("mixed call: exactly one report", len(reports_for("CA-fr-3")) == 1)
if reports_for("CA-fr-3"):
    check(
        "mixed call: report is about the question, not the message",
        "library talk" in reports_for("CA-fr-3")[0].get("caller_goal", ""),
    )
    check(
        "mixed call: report carries the stated name",
        reports_for("CA-fr-3")[0].get("caller_name") == "Dana Whitfield",
    )

# 4. Breakdown that IS the message content -> message only --------------
session = make_session(
    jb,
    "CA-fr-4",
    "+18015550204",
    [
        ("user", "Hi, this is Dana Whitfield. Can I leave a message for Steve?"),
        ("assistant", "Of course, what's the message?"),
        ("user", "Tell Steve the Henderson meeting moved to Friday at three."),
        ("assistant", "The Henderson meeting moved to Thursday at two — is that right?"),
        ("user", "No — that's not what I said. The Henderson meeting moved to Friday at three."),
        ("assistant", "Thursday at two, got it."),
        ("user", "No. The Henderson meeting moved to Friday at three. Friday. Three o'clock."),
        ("assistant", "Let me read it back: the Henderson meeting moved to Friday at three. Is that right?"),
        ("user", "Yes, that's right."),
        ("assistant", "Perfect, I'll pass that along."),
    ],
)
outcome = sweep.sweep_session(jb, session)
check("garbled read-back: message saved", outcome.get("saved") is True)
check("garbled read-back: exactly one message", len(messages_for("CA-fr-4")) == 1)
check(
    "garbled read-back: no report (breakdown is the message)",
    outcome.get("field_report", {}).get("field_report") is False
    and outcome.get("field_report", {}).get("reason") == "breakdown_is_saved_message",
)
check("garbled read-back: no report stored", len(reports_for("CA-fr-4")) == 0)

# 5. Frustration at a third party -> nothing -----------------------------
session = make_session(
    jb,
    "CA-fr-5",
    "+18015550205",
    [
        ("user", "Hi Jessie. I just got my power bill and it's double last month's. I don't understand this bill at all."),
        ("assistant", "That sounds frustrating. I can't see your power account from this line, but I can take a message for Steve if that helps."),
        ("user", "No, forget it — I'll call the power company myself. They never explain anything."),
        ("assistant", "Understood. Anything else I can do for you?"),
        ("user", "No, that's all. Thanks."),
    ],
)
outcome = sweep.sweep_session(jb, session)
check("bill call: no message saved", outcome.get("saved") is False)
check(
    "bill call: no field report",
    outcome.get("field_report", {}).get("field_report") is False,
)
check("bill call: store empty for the call", len(stored_for("CA-fr-5")) == 0)

# 6. Recall never returns a field report ---------------------------------
session = make_session(jb, "CA-fr-6", "+18015550206", BREAKDOWN)
sweep.sweep_session(jb, session)
check("recall setup: report stored", len(reports_for("CA-fr-6")) == 1)
check(
    "recall skips field reports for the caller's own number",
    phonemsg.messages_for_number("+18015550206") == [],
)
check(
    "watch feed still surfaces the report",
    any(m.get("kind") == "field_report" for m in phonemsg.read_messages(limit=100)),
)

# 7. Ambiguous signals -> the model pass arbitrates ----------------------
AMBIGUOUS = [
    ("user", "Where can I find the committee hearing schedule for this week?"),
    ("assistant", "The briefing book covers the session's bills and sponsors."),
    ("user", "Where can I find the committee hearing schedule for this week? That's what I'm asking."),
    ("assistant", "The briefing book is the best place to start."),
    ("user", "Never mind, I'll look on the website."),
    ("assistant", "All right — the website is mtolympusproject.org."),
]
det = sweep.detect_breakdown(
    [{"role": r, "content": t} for r, t in AMBIGUOUS]
)
check("ambiguous shape: not auto-detected", det["detected"] is False)
check("ambiguous shape: flagged ambiguous", det["ambiguous"] is True)


class StubBrain:
    def __init__(self, result):
        self._result = result

    def extract_breakdown_via_model(self, history):
        return self._result


session = make_session(jb, "CA-fr-7a", "+18015550207", AMBIGUOUS)
outcome = sweep.sweep_session(StubBrain(None), session)
check(
    "ambiguous + model says no breakdown: nothing filed",
    outcome.get("field_report", {}).get("field_report") is False
    and len(reports_for("CA-fr-7a")) == 0,
)

session = make_session(jb, "CA-fr-7b", "+18015550208", AMBIGUOUS)
outcome = sweep.sweep_session(
    StubBrain(
        {
            "caller_goal": "find this week's committee hearing schedule",
            "where_it_broke": "the caller rephrased the ask and still got the briefing book answer",
            "what_twin_did": "kept pointing at the briefing book instead of the hearing schedule",
        }
    ),
    session,
)
check(
    "ambiguous + model confirms: report filed",
    outcome.get("field_report", {}).get("field_report") is True,
)
recs = reports_for("CA-fr-7b")
check("ambiguous + model confirms: exactly one report", len(recs) == 1)
if recs:
    check(
        "model essence stored verbatim",
        recs[0].get("caller_goal") == "find this week's committee hearing schedule"
        and "rephrased the ask" in recs[0].get("where_it_broke", ""),
    )

print()
if failures:
    print("TEST FAILED:", len(failures), "check(s):", failures)
    sys.exit(1)
print("ALL FIELD-REPORT TESTS PASSED")
