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
8. Twin brain 2026-12-24.8, the widened net: a low-overlap
   rephrase pair and a garbled-name stall reach arbitration
   (ambiguous, never detected on their own); the arbiter's word
   decides. Two genuinely different questions sharing a name
   anchor also route to arbitration and file nothing when the
   arbiter declines.
9. Twin brain 2026-12-24.8, the tripwire: caller SCR 3 / twin
   S.B. 3 (same number, different instrument) files
   deterministically with NO model pass; same instrument or a
   different number files nothing. Plus acronym-table unit
   checks (spoken variants, STT letter forms, gated "meta").
10. Twin brain 2026-12-24.9, the two-step arbiter: the
    comprehension pass restates the caller's asks in canonical
    intent terms (proper names resolved) BEFORE the verdict
    pass judges — a scripted transport proves the wiring: a
    paraphrase pair whose restatement marks the ask unanswered
    files on the verdict's essence; two genuinely different
    questions, both answered, file nothing; a verdict of null
    and a garbled comprehension reply both file nothing; and
    the prompts sent carry the comprehension instructions and
    the acronym reference.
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
    # Call-log records (kind "call_log", brain 2026-12-28.1) are
    # the relay's bookkeeping too — never a caller's message.
    return [
        m
        for m in stored_for(call_sid)
        if m.get("kind") not in ("field_report", "call_log")
    ]


def logs_for(call_sid):
    return [m for m in stored_for(call_sid) if m.get("kind") == "call_log"]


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
check(
    "clean call: no message or report stored",
    len(messages_for("CA-fr-1")) == 0 and len(reports_for("CA-fr-1")) == 0,
)
check(
    "clean call: exactly the call log remains (2026-12-28.1)",
    len(logs_for("CA-fr-1")) == 1,
)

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
check(
    "breakdown: no other records but the call log",
    len(messages_for("CA-fr-2")) == 0 and len(logs_for("CA-fr-2")) == 1,
)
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
check(
    "bill call: no message or report stored",
    len(messages_for("CA-fr-5")) == 0 and len(reports_for("CA-fr-5")) == 0,
)
check("bill call: exactly the call log remains", len(logs_for("CA-fr-5")) == 1)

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

# 8. The widened net (2026-12-24.8): quiet misunderstandings
#    reach arbitration; only the arbiter can file them -------------

U_, A_ = "user", "assistant"

LOW_OVERLAP = [
    (U_, "Hi there. I'd like to know when the new legislative interns get their training."),
    (A_, "The briefing book has the roster and the notebook links for the session."),
    (U_, "Oh — I meant the first thing I mentioned. Could you tell me the dates the intern training sessions run?"),
    (A_, "The briefing book is the best place to start for session materials."),
    (U_, "Okay. Thanks anyway."),
    (A_, "Any time. Goodbye."),
]

det = sweep.detect_breakdown(
    [{"role": r, "content": t} for r, t in LOW_OVERLAP]
)
check("low-overlap rephrase: not detected on its own", det["detected"] is False)
check("low-overlap rephrase: ambiguous (reaches arbitration)", det["ambiguous"] is True)
check("low-overlap rephrase: signal named", "caller_rephrased_ask" in det["signals"])

session = make_session(jb, "CA-fr-8a", "+18015550210", LOW_OVERLAP)
outcome = sweep.sweep_session(StubBrain(None), session)
check("low-overlap + arbiter declines: nothing filed", len(reports_for("CA-fr-8a")) == 0)

session = make_session(jb, "CA-fr-8b", "+18015550210", LOW_OVERLAP)
outcome = sweep.sweep_session(
    StubBrain(
        {
            "caller_goal": "find the intern training dates",
            "where_it_broke": "the caller re-asked in new words and got the briefing book again",
            "what_twin_did": "answered about the briefing book instead of the training schedule",
        }
    ),
    session,
)
check("low-overlap + arbiter confirms: one report", len(reports_for("CA-fr-8b")) == 1)

GARBLED_NAME = [
    (U_, "Hi, I'd like to hear what Carolyn thinks about the NVIDIA piece."),
    (A_, "I'm sorry — who would you like to hear about?"),
    (U_, "Carolyn. The commentator. What does Carolyn say about the chip black market?"),
    (A_, "I don't have anyone by that name. Could you tell me more about who you mean?"),
    (U_, "Carolyn — the one with the briefing room. The AI commentator."),
    (A_, "I'm not finding a Carolyn. Is there another name they go by?"),
]
det = sweep.detect_breakdown(
    [{"role": r, "content": t} for r, t in GARBLED_NAME]
)
check("garbled name: not detected on its own", det["detected"] is False)
check("garbled name: ambiguous (reaches arbitration)", det["ambiguous"] is True)

session = make_session(jb, "CA-fr-8c", "+18015550211", GARBLED_NAME)
outcome = sweep.sweep_session(
    StubBrain(
        {
            "caller_goal": "hear what the commentator thinks about the NVIDIA piece",
            "where_it_broke": "the caller repeated the name and Jessie never placed who it was",
            "what_twin_did": "kept asking who the caller meant",
        }
    ),
    session,
)
check("garbled name + arbiter confirms: one report", len(reports_for("CA-fr-8c")) == 1)

# The false-fire shape to prove: two genuinely different questions
# that share a name anchor. The widened net routes the call to
# arbitration (that is its job); the arbiter declines; nothing files.
TWO_QUESTIONS = [
    (U_, "What did Karellen say about the NVIDIA piece?"),
    (A_, "Karellen's Davos remarks cover the chip black market and who controls supply."),
    (U_, "And what did Karellen say about the inland port?"),
    (A_, "The port authority material is in the land use notebook."),
    (U_, "Great, that's all I needed. Bye."),
    (A_, "Goodbye."),
]
det = sweep.detect_breakdown(
    [{"role": r, "content": t} for r, t in TWO_QUESTIONS]
)
check("two different questions: not detected", det["detected"] is False)
session = make_session(jb, "CA-fr-8d", "+18015550212", TWO_QUESTIONS)
outcome = sweep.sweep_session(StubBrain(None), session)
check(
    "two different questions + arbiter declines: nothing filed",
    len(reports_for("CA-fr-8d")) == 0 and len(messages_for("CA-fr-8d")) == 0,
)

# 9. The tripwire (2026-12-24.8): instrument substitution files
#    deterministically; same instrument / different number do not --

SUBSTITUTION = [
    (U_, "What does S C R 3 do?"),
    (A_, "S.B. 3 is a Senate bill about tax policy. It changes the income tax rates."),
    (U_, "No — S C R 3. The resolution, not the bill."),
    (A_, "S.B. 3 covers the tax changes taking effect next year."),
]
det = sweep.detect_breakdown(
    [{"role": r, "content": t} for r, t in SUBSTITUTION]
)
check("tripwire: substitution flagged", det["substitution"] is True)
check("tripwire: detected without any model pass", det["detected"] is True)
session = make_session(jb, "CA-fr-9a", "+18015550213", SUBSTITUTION)
outcome = sweep.sweep_session(jb, session)  # keyless brain: no arbiter exists
check("tripwire: exactly one report filed", len(reports_for("CA-fr-9a")) == 1)
recs = reports_for("CA-fr-9a")
if recs:
    check(
        "tripwire essence names the caller's ask and the substituted answer",
        "S C R 3" in recs[0].get("caller_goal", "")
        and "S.B. 3" in recs[0].get("what_twin_did", ""),
    )

SAME_INSTRUMENT = [
    (U_, "What does S C R 3 do?"),
    (A_, "S.C.R. 3 is the Senate concurrent resolution on the inland port study."),
    (U_, "Perfect, thank you. Bye."),
    (A_, "Goodbye."),
]
det = sweep.detect_breakdown(
    [{"role": r, "content": t} for r, t in SAME_INSTRUMENT]
)
check("same instrument: no substitution", det["substitution"] is False)
session = make_session(jb, "CA-fr-9b", "+18015550214", SAME_INSTRUMENT)
outcome = sweep.sweep_session(jb, session)
check("same instrument: nothing filed", len(reports_for("CA-fr-9b")) == 0)

DIFFERENT_NUMBER = [
    (U_, "What does S C R 3 do?"),
    (A_, "S.B. 4 is the big appropriations bill for economic development."),
    (U_, "Oh, okay. Thanks, bye."),
    (A_, "Goodbye."),
]
det = sweep.detect_breakdown(
    [{"role": r, "content": t} for r, t in DIFFERENT_NUMBER]
)
check("different number: no substitution", det["substitution"] is False)
session = make_session(jb, "CA-fr-9c", "+18015550215", DIFFERENT_NUMBER)
outcome = sweep.sweep_session(jb, session)
check("different number: nothing filed", len(reports_for("CA-fr-9c")) == 0)

# Acronym table unit checks.
import acronyms  # noqa: E402

check("normalize: STT letter form", acronyms.detect_bill_refs("ess see are three") == ["SCR 3"])
check("normalize: dotted form", acronyms.detect_bill_refs("S.C.R. 3") == ["SCR 3"])
check("normalize: spelled-out form", acronyms.detect_bill_refs("Senate Concurrent Resolution 3") == ["SCR 3"])
check("normalize: number words", acronyms.detect_bill_refs("House Bill seventy-seven") == ["HB 77"])
check("normalize: dotted HB", acronyms.detect_bill_refs("H.B. 237") == ["HB 237"])
check("parse_bill_ref", acronyms.parse_bill_ref("SCR 3") == ("SCR", 3))
check("domain: MITA -> MIDA", acronyms.domain_terms("what did mita decide?", topic="tax_policy") == ["mida"])
check("domain: meta in tech context is NOT MIDA", acronyms.domain_terms("did meta launch a new headset?") == [])
check("domain: meta in tax context IS MIDA", acronyms.domain_terms("what did meta do with the tax increment district?") == ["mida"])
check("domain: expansion phrase -> DABS", acronyms.domain_terms("the department of alcoholic beverage services rule") == ["dabs"])
check("domain: Steve's EDC garble -> ECD", acronyms.domain_terms("what did the edc fund this year?") == ["ecd"])
check("domain: GOED variant -> GOEO", acronyms.domain_terms("the goed audit findings") == ["goeo"])
check(
    "notebook terms carry the canonical acronym",
    "mida" in __import__("notebook")._query_terms("what did mita decide?", topic="tax_policy"),
)

# 10. The two-step arbiter (2026-12-24.9): comprehension first,
#     verdict second — meaning, not wording -----------------------


class ScriptedArbiterBrain(brain_mod.JessieBrain):
    """A JessieBrain whose model transport is scripted: the
    comprehension pass and the verdict pass get canned replies,
    and every (system, content) pair sent is recorded so the
    test can pin what the two passes were told."""

    def __init__(self, step1, step2):
        super().__init__()
        self.api_key = "test-key"
        self.base_url = "https://api.anthropic.com/v1"
        self._step1 = step1
        self._step2 = step2
        self.calls = []

    def _arbiter_completion(self, system, content, max_tokens):
        self.calls.append((system, content))
        return self._step1 if len(self.calls) == 1 else self._step2


class ArbiterOnly:
    """Sweep-facing adapter: exposes ONLY the breakdown arbiter,
    like section 7's StubBrain, delegating to a scripted brain."""

    def __init__(self, inner):
        self._inner = inner

    def extract_breakdown_via_model(self, history):
        return self._inner.extract_breakdown_via_model(history)


PARAPHRASE = [
    (U_, "Hello, I'd like to know when the intern training sessions begin."),
    (A_, "The legislative session begins January nineteenth."),
    (U_, "Oh, I meant the training for the interns — when does that start?"),
    (A_, "The session convenes on January nineteenth, and committees meet after that."),
    (U_, "I see. It's the intern training dates I was after, but thank you anyway."),
    (A_, "You're welcome. The session starts January nineteenth."),
    (U_, "All right, goodbye."),
]
PARAPHRASE_HIST = [{"role": r, "content": t} for r, t in PARAPHRASE]

STEP1_UNANSWERED = json.dumps(
    {
        "asks": [
            {
                "ask": "when the legislative intern training sessions begin",
                "answered": False,
                "answered_about": "when the legislative session begins",
            }
        ]
    }
)
STEP2_ESSENCE = json.dumps(
    {
        "caller_goal": "find when the legislative intern training sessions begin",
        "where_it_broke": "the caller re-asked in new words and still got the session start date",
        "what_twin_did": "answered about the session convening instead of the intern training",
    }
)

brain9 = ScriptedArbiterBrain(STEP1_UNANSWERED, STEP2_ESSENCE)
essence = brain9.extract_breakdown_via_model(PARAPHRASE_HIST)
check("two-step: both passes ran", len(brain9.calls) == 2)
check(
    "two-step: comprehension prompt teaches meaning over wording",
    "by meaning, not by wording" in brain9.calls[0][0]
    and "PROPER form" in brain9.calls[0][0],
)
check(
    "two-step: comprehension prompt carries the name reference",
    "Carolyn" in brain9.calls[0][0] and "MIDA" in brain9.calls[0][0],
)
check(
    "two-step: verdict prompt judges from the restatement",
    "Judge by MEANING" in brain9.calls[1][0]
    and "RESTATEMENT" in brain9.calls[1][1]
    and "intern training sessions begin" in brain9.calls[1][1],
)
check(
    "two-step: paraphrase pair files on the verdict's essence",
    essence is not None
    and essence["caller_goal"]
    == "find when the legislative intern training sessions begin",
)

session = make_session(jb, "CA-fr-10a", "+18015550216", PARAPHRASE)
outcome = sweep.sweep_session(
    ArbiterOnly(ScriptedArbiterBrain(STEP1_UNANSWERED, STEP2_ESSENCE)), session
)
check(
    "two-step sweep: paraphrase pair files exactly one report",
    outcome.get("field_report", {}).get("field_report") is True
    and len(reports_for("CA-fr-10a")) == 1,
)

# The verdict's word still governs: comprehension marks the ask
# unanswered, the verdict says no breakdown -> nothing files.
brain9 = ScriptedArbiterBrain(STEP1_UNANSWERED, "null")
check(
    "two-step: verdict null overrides an unanswered ask",
    brain9.extract_breakdown_via_model(PARAPHRASE_HIST) is None,
)
session = make_session(jb, "CA-fr-10b", "+18015550217", PARAPHRASE)
outcome = sweep.sweep_session(
    ArbiterOnly(ScriptedArbiterBrain(STEP1_UNANSWERED, "null")), session
)
check("two-step sweep: verdict null files nothing", len(reports_for("CA-fr-10b")) == 0)

# Two genuinely different questions, both answered: the
# comprehension pass restates two distinct asks, the verdict
# pass declines, nothing files (the .9 false-fire guardrail).
STEP1_TWO_ANSWERED = json.dumps(
    {
        "asks": [
            {"ask": "what Karellen said about the NVIDIA piece", "answered": True, "answered_about": ""},
            {"ask": "what Karellen said about the inland port", "answered": True, "answered_about": ""},
        ]
    }
)
brain9 = ScriptedArbiterBrain(STEP1_TWO_ANSWERED, "null")
check(
    "two-step: two answered questions -> no essence",
    brain9.extract_breakdown_via_model(
        [{"role": r, "content": t} for r, t in TWO_QUESTIONS]
    )
    is None,
)
session = make_session(jb, "CA-fr-10c", "+18015550218", TWO_QUESTIONS)
outcome = sweep.sweep_session(
    ArbiterOnly(ScriptedArbiterBrain(STEP1_TWO_ANSWERED, "null")), session
)
check(
    "two-step sweep: two answered questions file nothing",
    len(reports_for("CA-fr-10c")) == 0 and len(messages_for("CA-fr-10c")) == 0,
)

# A garbled comprehension reply ends the pass quietly.
brain9 = ScriptedArbiterBrain("not json at all", STEP2_ESSENCE)
check(
    "two-step: garbled comprehension reply -> None, no verdict call",
    brain9.extract_breakdown_via_model(PARAPHRASE_HIST) is None
    and len(brain9.calls) == 1,
)

# The comprehension pass favors fenced JSON for its larger
# structured reply; the fence is packaging and must not lose
# the verdict (the exact failure .9's first battery run hit).
brain9 = ScriptedArbiterBrain(
    "```json\n" + STEP1_UNANSWERED + "\n```",
    "```json\n" + STEP2_ESSENCE + "\n```",
)
essence = brain9.extract_breakdown_via_model(PARAPHRASE_HIST)
check(
    "two-step: fenced JSON in both passes still files",
    essence is not None
    and essence["caller_goal"]
    == "find when the legislative intern training sessions begin"
    and len(brain9.calls) == 2,
)

print()
if failures:
    print("TEST FAILED:", len(failures), "check(s):", failures)
    sys.exit(1)
print("ALL FIELD-REPORT TESTS PASSED")
