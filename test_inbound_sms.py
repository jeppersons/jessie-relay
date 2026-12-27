"""Tests for the inbound SMS door (Dec 20, 2026): POST /sms in
tac_app.py (and app.py) + phonemsg.save_inbound_sms.

Run:  .venv/bin/python test_inbound_sms.py
No network: the route is driven in-process with Starlette's
TestClient and the stores are temp files. Proves:
1. save_inbound_sms files a text from an opted-in number under the
   name on the opt-in list, in the standard record shape, with
   source="inbound-sms".
2. A text from a number NOT on the list is still filed (the door
   is for everyone who was texted a link and replies — most are
   not opted in), named "Text message (name not stated)".
3. An empty body is refused and saves nothing.
4. POST /sms (tac_app, the production entrypoint) answers 200
   with an EMPTY TwiML <Response></Response> — no <Message>, no
   auto-reply — and the text lands in the store.
5. A STOP body gets the same empty TwiML: keywords are never
   ANSWERED; Twilio's own opt-out layer is unchanged.
6. The saved texts appear in GET /messages (the main Jessie's
   poll), newest first, with source="inbound-sms".
7. app.py (rollback entrypoint) exposes the same route with the
   same behavior.
8. STOP removes the opt-in (Dec 27, 2026, brain 2026-12-27.1):
   a whole-message stop keyword, any case, takes the sender's
   number off the relay opt-in list in code (texting.
   remove_optin, honored by is_opted_in / list_optins — the
   same store the /optins endpoints read); an ordinary text
   does not; a STOP from a never-listed number is a harmless
   no-op; a removed number can be re-added.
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
    "TWILIO_AUTH_TOKEN",
    "TWILIO_ACCOUNT_SID",
    "TWILIO_API_KEY",
    "TWILIO_API_SECRET",
):
    os.environ.pop(name, None)

tmp = tempfile.mkdtemp(prefix="inbound-sms-test-")
os.environ["PHONE_MSG_FILE"] = os.path.join(tmp, "phone-messages.jsonl")
os.environ["OPTINS_FILE"] = os.path.join(tmp, "optins.jsonl")
os.environ["PHONE_MSG_TOKEN"] = "test-token-for-sms-suite"
os.environ["PUBLIC_HOST"] = "relay.example.test"
os.environ.setdefault("TAC_ANALYTICS_DISABLED", "true")

import phonemsg  # noqa: E402

FAILURES = []


def check(label, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + label + (f" — {detail}" if detail else ""))
    if not cond:
        FAILURES.append(label)


def records():
    return phonemsg._read_all_records()


# -- 1. opted-in number: name resolved from the list ----------------
# +18017079100 is Steve's number, on the seed opt-in list
# (optins.json) under "Steve Jepperson".
before = len(records())
result = phonemsg.save_inbound_sms(
    "+18017079100", "Got the Twain link — thanks!", "SMtest0001"
)
check("opted-in sms saves", result.get("ok") is True, str(result))
recs = records()
check("one record added", len(recs) == before + 1)
rec = recs[-1]
check("source is inbound-sms", rec.get("source") == "inbound-sms", rec.get("source", ""))
check(
    "caller_name from opt-in list",
    rec.get("caller_name") == "Steve Jepperson",
    rec.get("caller_name", ""),
)
check("caller_number canonical", rec.get("caller_number") == "+18017079100")
check("callback is the sender number", rec.get("callback_number") == "+18017079100")
check("message stored verbatim", rec.get("message") == "Got the Twain link — thanks!")
check("call_sid is None for a text", rec.get("call_sid") is None)
check("record has id and ts", bool(rec.get("id")) and bool(rec.get("ts")))

# -- 2. unknown number: filed, not-stated name -----------------------
result = phonemsg.save_inbound_sms(
    "+15551234567", "Who is this? I got a link from this number.", "SMtest0002"
)
check("unknown-number sms saves", result.get("ok") is True, str(result))
rec = records()[-1]
check(
    "unknown texter name placeholder",
    rec.get("caller_name") == "Text message (name not stated)",
    rec.get("caller_name", ""),
)
check("unknown texter number kept", rec.get("caller_number") == "+15551234567")

# -- 3. empty body refused --------------------------------------------
before = len(records())
result = phonemsg.save_inbound_sms("+18017079100", "   ", "SMtest0003")
check("empty body refused", result.get("ok") is False, str(result))
check("empty body saved nothing", len(records()) == before)

# -- 4/5/6. the live route on tac_app ---------------------------------
# tac_app needs the Twilio Agent Connect SDK ("tac"), which ships in
# the relay's venv / Docker image but is NOT installed in a bare
# system Python (e.g. Steve's PC, where this gate also runs). The
# route behavior is verified wherever the SDK exists; where it does
# not, skip 4-6 cleanly instead of failing the whole gate. Sections
# 1-3 above are the mandatory core and always run.
try:
    import tac_app  # noqa: E402
    from fastapi.testclient import TestClient  # noqa: E402
except Exception as exc:
    tac_app = None
    print(f"SKIP tac_app route checks 4-6 (SDK not installed here): {exc}")

if tac_app is not None:
    client = TestClient(tac_app.app)
    resp = client.post(
        "/sms",
        data={
            "From": "+18017079100",
            "To": "+13853816262",
            "Body": "Running late — the link worked, thanks!",
            "MessageSid": "SMtest0004",
        },
    )
    check("POST /sms returns 200", resp.status_code == 200, str(resp.status_code))
    check(
        "POST /sms returns empty TwiML",
        "<Response></Response>" in resp.text,
        resp.text[:120],
    )
    check("POST /sms sends no auto-reply", "<Message" not in resp.text)
    rec = records()[-1]
    check(
        "route filed the text",
        rec.get("message") == "Running late — the link worked, thanks!"
        and rec.get("source") == "inbound-sms",
        json.dumps(rec)[:160],
    )

    resp = client.post(
        "/sms",
        data={"From": "+15551234567", "Body": "STOP", "MessageSid": "SMtest0005"},
    )
    check("STOP body still 200", resp.status_code == 200)
    check(
        "STOP gets no auto-reply either",
        "<Response></Response>" in resp.text and "<Message" not in resp.text,
        resp.text[:120],
    )

    resp = client.get(
        "/messages", headers={"Authorization": "Bearer test-token-for-sms-suite"}
    )
    check("GET /messages answers", resp.status_code == 200, str(resp.status_code))
    feed = resp.json().get("messages", []) if resp.status_code == 200 else []
    sms_in_feed = [m for m in feed if m.get("source") == "inbound-sms"]
    check(
        "inbound texts visible in /messages feed",
        len(sms_in_feed) >= 4,
        f"{len(sms_in_feed)} sms records in feed",
    )

# -- 7. rollback entrypoint parity -------------------------------------
# app.py needs no TAC SDK, but it does need fastapi + a TestClient
# (httpx). Same rule as 4-6: skip cleanly where those are missing.
try:
    import app as legacy_app  # noqa: E402
    from fastapi.testclient import TestClient  # noqa: E402
except Exception as exc:
    legacy_app = None
    print(f"SKIP app.py route checks 7 (deps not installed here): {exc}")

if legacy_app is not None:
    legacy = TestClient(legacy_app.app)
    before = len(records())
    resp = legacy.post(
        "/sms",
        data={
            "From": "+18017079100",
            "Body": "Rollback parity check.",
            "MessageSid": "SMtest0006",
        },
    )
    check("app.py POST /sms returns 200", resp.status_code == 200, str(resp.status_code))
    check(
        "app.py POST /sms empty TwiML",
        "<Response></Response>" in resp.text and "<Message" not in resp.text,
        resp.text[:120],
    )
    check("app.py route filed the text", len(records()) == before + 1)

# -- 8. STOP takes the number off the relay opt-in list ---------------
import texting  # noqa: E402

texting.add_optin("Stop Test", "+15557654321", source="test")
check("stop-test number starts opted in", texting.is_opted_in("+15557654321"))
result = phonemsg.save_inbound_sms(
    "+15557654321", "Running late, sorry", "SMtest0101"
)
check("ordinary text saves", result.get("ok") is True, str(result))
check("ordinary text keeps the opt-in", texting.is_opted_in("+15557654321"))
result = phonemsg.save_inbound_sms("+15557654321", "stop", "SMtest0102")
check("lowercase stop saves as a record", result.get("ok") is True, str(result))
check("lowercase stop removed the opt-in", not texting.is_opted_in("+15557654321"))
texting.add_optin("Stop Test", "+15557654321", source="test")
check("number can be re-added after a stop", texting.is_opted_in("+15557654321"))
result = phonemsg.save_inbound_sms("+15557654321", "UNSUBSCRIBE", "SMtest0103")
check("UNSUBSCRIBE saves as a record", result.get("ok") is True, str(result))
check("UNSUBSCRIBE removed the opt-in", not texting.is_opted_in("+15557654321"))
texting.add_optin("Stop Test", "+15557654321", source="test")
result = phonemsg.save_inbound_sms(
    "+15557654321", "please stop texting me", "SMtest0104"
)
check("a sentence containing stop saves", result.get("ok") is True, str(result))
check(
    "a sentence is not a keyword — opt-in untouched",
    texting.is_opted_in("+15557654321"),
)
result = phonemsg.save_inbound_sms("+15559990000", "STOP", "SMtest0105")
check("stop from a never-listed number still saves", result.get("ok") is True, str(result))
check("never-listed number stays unlisted", not texting.is_opted_in("+15559990000"))

print()
if FAILURES:
    print(f"{len(FAILURES)} INBOUND SMS TEST(S) FAILED")
    sys.exit(1)
print("ALL INBOUND SMS TESTS PASSED")
