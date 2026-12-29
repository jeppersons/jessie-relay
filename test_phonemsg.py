"""Local tests for the phone-message mailbox (phonemsg.py + brain wiring).

Run:  python3 test_phonemsg.py
No network to Anthropic/Google (the Anthropic call is stubbed); the
sink POST is exercised against a local stub HTTP server. Proves:
1. save_message persists a record with Denver timestamp, caller number
   from the session, name, and message; read_messages returns it.
2. The brain's tool loop dispatches save_phone_message (with the
   session attached) even while the Google tools are dark, and the
   model sees the saved result.
3. A configured sink receives the POST; a dead sink is reported in the
   result but the local copy still saves (ok stays True).
4. Empty name/message is refused (ok=False) so the model must use the
   fallback wording.
5. Same-call duplicate saves (section 5 below).
6. Call logging (Dec 28, 2026, brain 2026-12-28.1):
   save_call_log files one record per call (source "call-log",
   kind "call_log", duration carried), a repeat for the same
   call sid writes nothing, and recall never returns a
   call-log record as if it were a caller's message.
7. The urgent flag (Dec 28, 2026, brain 2026-12-28.7):
   save_phone_message carries an urgent input; a save with
   urgent=True files the record with "urgent": True on it and
   the result says so, a routine record carries no flag, and
   a repeat save that adds urgency to a dictation already
   saved on the call updates the one record in place
   (urgent_marked=True) instead of writing a second.
"""

import asyncio
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

for name in (
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "GOOGLE_REFRESH_TOKEN",
    "OPENAI_API_KEY",
    "MESSAGE_SINK_URL",
    "MESSAGE_SINK_TOKEN",
):
    os.environ.pop(name, None)

tmp = tempfile.mkdtemp(prefix="phonemsg-test-")
os.environ["PHONE_MSG_FILE"] = os.path.join(tmp, "phone-messages.jsonl")

import brain as brain_mod  # noqa: E402
import phonemsg  # noqa: E402

failures = []


def check(label, condition):
    print(("PASS" if condition else "FAIL"), "-", label)
    if not condition:
        failures.append(label)


class FakeSession:
    from_number = "+18015550100"
    call_sid = "CAtest00000000000000000000000001"


# 1. Direct save + read-back --------------------------------------------
res = json.loads(
    phonemsg.execute_save(
        FakeSession(),
        {
            "caller_name": "Test Caller",
            "message": "Please tell Steve the test mailbox works.",
            "callback_number": "+18015550100",
        },
    )
)
check("save ok", res.get("ok") is True and res.get("saved") is True)
check("sink not configured noted", res.get("sink") == "not_configured")
msgs = phonemsg.read_messages()
check("one message stored", len(msgs) == 1)
if msgs:
    m = msgs[0]
    check("caller name stored", m["caller_name"] == "Test Caller")
    check("message stored", "test mailbox works" in m["message"])
    check("caller number from session", m["caller_number"] == "+18015550100")
    check("denver timestamp present", m["ts"].endswith(("-07:00", "-06:00")))
    check("id present", bool(m["id"]))

# 2. Brain tool loop dispatches save_phone_message -----------------------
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
                    "id": "toolu_msg1",
                    "name": "save_phone_message",
                    "input": {
                        "caller_name": "Loop Tester",
                        "message": "Steve, the tool loop saved this.",
                    },
                }
            ],
        }
    result = json.loads(messages[-1]["content"][0]["content"])
    assert result["ok"] is True and result["saved"] is True
    return {
        "stop_reason": "end_turn",
        "content": [{"type": "text", "text": "Got it — Steve will get it word for word."}],
    }


jb._call_anthropic = fake_call
session = jb.new_session()
session.setup({"callSid": "CAloop", "from": "+18015550199", "to": "+13853816262"})
reply = asyncio.run(jb.reply(session, "Yes, that's right, please save it."))
check("tool loop made 2 model calls", calls["n"] == 2)
check("tool loop final text", "word for word" in reply)
msgs = phonemsg.read_messages()
check("loop message stored", any(m["caller_name"] == "Loop Tester" for m in msgs))
check(
    "loop caller number from setup",
    any(m["caller_number"] == "+18015550199" for m in msgs),
)

# 3. Sink: live stub receives; dead sink reported, local copy kept -------
received = []


class SinkHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        received.append((self.headers.get("Authorization"), json.loads(body)))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


server = HTTPServer(("127.0.0.1", 0), SinkHandler)
threading.Thread(target=server.serve_forever, daemon=True).start()
os.environ["MESSAGE_SINK_URL"] = f"http://127.0.0.1:{server.server_port}/jessie-phone-msg"
os.environ["MESSAGE_SINK_TOKEN"] = "test-sink-token"
res = json.loads(
    phonemsg.execute_save(FakeSession(), {"caller_name": "Sink Tester", "message": "Sink check."})
)
check("sink delivered", res.get("sink", "").startswith("delivered"))
check("sink got the record", len(received) == 1 and received[0][1]["caller_name"] == "Sink Tester")
check("sink got bearer header", received[0][0] == "Bearer test-sink-token")

os.environ["MESSAGE_SINK_URL"] = "http://127.0.0.1:1/dead"
res = json.loads(
    phonemsg.execute_save(FakeSession(), {"caller_name": "Dead Sink", "message": "Still saved locally."})
)
check("dead sink still ok locally", res.get("ok") is True)
check("dead sink reported", res.get("sink", "").startswith("failed"))
os.environ.pop("MESSAGE_SINK_URL", None)
os.environ.pop("MESSAGE_SINK_TOKEN", None)
server.shutdown()

# 4. Refusals -------------------------------------------------------------
res = json.loads(phonemsg.execute_save(FakeSession(), {"caller_name": "", "message": "x"}))
check("empty name refused", res.get("ok") is False)
res = json.loads(phonemsg.execute_save(FakeSession(), {"caller_name": "X", "message": "  "}))
check("empty message refused", res.get("ok") is False)

# 5. Same-call duplicate save refused (Dec 25, 2026, brain
# 2026-12-25.1): Round 3 saved one caller's message two and three
# times on a single call. The same call sid + the same message
# text (whitespace/case-normalized) now returns already_saved and
# writes nothing; a different message, or the same words on a
# different call, still saves.
before = len(phonemsg.read_messages())
dup_session = FakeSession()
dup_session.call_sid = "CAtest-dup-05"
first = json.loads(
    phonemsg.execute_save(
        dup_session,
        {"caller_name": "Dup Tester", "message": "Please pass this along once."},
    )
)
check("first save ok", first.get("ok") is True and first.get("saved") is True)
second = json.loads(
    phonemsg.execute_save(
        dup_session,
        {"caller_name": "Dup Tester", "message": "Please pass this along once."},
    )
)
check(
    "exact repeat returns already_saved",
    second.get("ok") is True and second.get("already_saved") is True,
)
drifted = json.loads(
    phonemsg.execute_save(
        dup_session,
        {"caller_name": "Dup Tester", "message": "  please   pass this along ONCE. "},
    )
)
check(
    "whitespace/case drift still counts as the same message",
    drifted.get("already_saved") is True,
)
check(
    "only one record written for the three attempts",
    len(phonemsg.read_messages()) == before + 1,
)
different = json.loads(
    phonemsg.execute_save(
        dup_session,
        {"caller_name": "Dup Tester", "message": "A different second message."},
    )
)
check(
    "a genuinely different message on the same call still saves",
    different.get("ok") is True and different.get("already_saved") is not True,
)
other_call = FakeSession()
other_call.call_sid = "CAtest-dup-06"
same_words = json.loads(
    phonemsg.execute_save(
        other_call,
        {"caller_name": "Dup Tester", "message": "Please pass this along once."},
    )
)
check(
    "same words on a DIFFERENT call still save",
    same_words.get("ok") is True and same_words.get("already_saved") is not True,
)

# 6. Call logging (Dec 28, 2026, brain 2026-12-28.1): one
# call-log record per answered call — the bare fact of the call
# (timestamp, caller, duration, one plain line) in the same
# store, so a call that leaves nothing behind is still on the
# record. A repeat for the same call sid writes nothing, and
# recall never surfaces one as a caller's message.
log_session = FakeSession()
log_session.call_sid = "CAtest-log-01"
before = len(phonemsg.read_messages(limit=1000))
res = phonemsg.save_call_log(log_session, "Log Tester", 125)
check("call log saves", res.get("ok") is True and res.get("saved") is True)
recs = [
    m for m in phonemsg.read_messages(limit=1000) if m["call_sid"] == "CAtest-log-01"
]
check("exactly one call-log record", len(recs) == 1)
if recs:
    m = recs[0]
    check("call-log source", m["source"] == "call-log")
    check("call-log kind", m["kind"] == "call_log")
    check("call-log caller name", m["caller_name"] == "Log Tester")
    check("call-log caller number", m["caller_number"] == "+18015550100")
    check("call-log duration seconds", m["duration"] == 125)
    check(
        "call-log default line",
        m["message"] == "Call — no message left.",
    )
res = phonemsg.save_call_log(log_session, "Log Tester", 130)
check(
    "repeat call log returns already_logged",
    res.get("ok") is True and res.get("already_logged") is True,
)
check(
    "repeat call log wrote nothing",
    len(phonemsg.read_messages(limit=1000)) == before + 1,
)
bare_session = FakeSession()
bare_session.call_sid = "CAtest-log-02"
res = phonemsg.save_call_log(bare_session)
check("bare call log saves", res.get("ok") is True)
recs = [
    m for m in phonemsg.read_messages(limit=1000) if m["call_sid"] == "CAtest-log-02"
]
if recs:
    check("unknown caller name stays blank", recs[0]["caller_name"] == "")
    check("unknown duration is null", recs[0]["duration"] is None)
prior = phonemsg.messages_for_number("+18015550100")
check(
    "recall returns real messages but no call-log records",
    len(prior) > 0
    and all("call —" not in (p["message"] or "").lower() for p in prior),
)

# 7. The urgent flag (Dec 28, 2026, brain 2026-12-28.7): the
# message tree asks whether a message is urgent; when the
# caller says it is, the record is filed with the flag on it
# so Steve sees the flag first. The tool schema carries the
# input; a routine record carries no flag; a repeat save
# that adds urgency updates the one record in place.
tool_def = next(
    t for t in phonemsg.TOOL_DEFINITIONS if t["name"] == "save_phone_message"
)
check(
    "tool schema carries the urgent input",
    "urgent" in tool_def["input_schema"]["properties"],
)
urgent_session = FakeSession()
urgent_session.call_sid = "CAtest-urgent-01"
res = json.loads(
    phonemsg.execute_save(
        urgent_session,
        {
            "caller_name": "Urgent Tester",
            "message": "The hearing room changed, tell Steve today.",
            "urgent": True,
        },
    )
)
check("urgent save ok", res.get("ok") is True and res.get("saved") is True)
check("urgent result carries the flag", res.get("urgent") is True)
check("urgent noted for the model", "URGENT flag" in res.get("note", ""))
recs = [
    m
    for m in phonemsg.read_messages(limit=1000)
    if m["call_sid"] == "CAtest-urgent-01"
]
check("one urgent record written", len(recs) == 1)
if recs:
    check("record carries urgent True", recs[0].get("urgent") is True)
routine_session = FakeSession()
routine_session.call_sid = "CAtest-urgent-02"
res = json.loads(
    phonemsg.execute_save(
        routine_session,
        {"caller_name": "Routine Tester", "message": "No rush at all on this one."},
    )
)
check("routine save ok", res.get("ok") is True and res.get("saved") is True)
check("routine result carries no flag", res.get("urgent") is not True)
recs = [
    m
    for m in phonemsg.read_messages(limit=1000)
    if m["call_sid"] == "CAtest-urgent-02"
]
if recs:
    check("routine record carries no flag", "urgent" not in recs[0])
late_session = FakeSession()
late_session.call_sid = "CAtest-urgent-03"
first = json.loads(
    phonemsg.execute_save(
        late_session,
        {"caller_name": "Late Flag", "message": "Actually this one is time sensitive."},
    )
)
check("first save ok", first.get("ok") is True and first.get("saved") is True)
before = len(phonemsg.read_messages(limit=1000))
second = json.loads(
    phonemsg.execute_save(
        late_session,
        {
            "caller_name": "Late Flag",
            "message": "Actually this one is time sensitive.",
            "urgent": True,
        },
    )
)
check(
    "repeat save adding urgency updates in place",
    second.get("ok") is True and second.get("urgent_marked") is True,
)
check(
    "urgency update wrote no second record",
    len(phonemsg.read_messages(limit=1000)) == before,
)
recs = [
    m
    for m in phonemsg.read_messages(limit=1000)
    if m["call_sid"] == "CAtest-urgent-03"
]
check("still exactly one record for the call", len(recs) == 1)
if recs:
    check("the one record now carries the flag", recs[0].get("urgent") is True)

print()
if failures:
    print("TEST FAILED:", len(failures), "check(s):", failures)
    sys.exit(1)
print("ALL PHONE-MESSAGE TESTS PASSED")
