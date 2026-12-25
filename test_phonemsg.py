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

print()
if failures:
    print("TEST FAILED:", len(failures), "check(s):", failures)
    sys.exit(1)
print("ALL PHONE-MESSAGE TESTS PASSED")
