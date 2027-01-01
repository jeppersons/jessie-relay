"""DTMF end-to-end test — the keypad path, pinned at BOTH ends.

Why this file exists (brain 2027-01-01.2): the keypad PIN was
built Dec 30, 2026 and every test passed, yet it never worked
on a live call. The Jan 1, 2027 proof calls found why: the
<ConversationRelay> TwiML never carried dtmfDetection="true",
and Twilio's default for that attribute is false — with
detection off, Twilio sends no {"type": "dtmf"} messages at
all, so tac_app._on_dtmf was unreachable in production. The
older tests could not see it: test_tac_client.py and
test_tac_socket.py simulate the Twilio client and inject the
dtmf frame themselves, proving only the leg DOWNSTREAM of
Twilio (TAC dispatch -> _on_dtmf -> brain). This file pins
the leg they bypass, and re-proves the downstream leg at the
PIN stage itself:

  1. The SERVED TwiML asks for the frames: POST /voice (Steve's
     number and a stranger's) returns dtmfDetection="true"
     (and reportInputDuringAgentSpeech="dtmf", so a keypress
     that lands while she is speaking is reported too), and
     tac_app._relay_twiml (the outbound TwiML) carries the
     attribute as well.
  2. A full keypad PIN entry over the socket: a simulated call
     from Steve's number, the ladder armed at the PIN stage in
     exactly the state the spoken switch leaves, a SYNTHETIC
     test PIN (invented for this file, hashed in-process with
     the brain's own hash_owner_pin — not Steve's PIN, which
     exists only as a Fly secret) — then real dtmf frames,
     digit by digit. Asserts the brain receives the turns as
     "(pressed N)" strings in order, the PIN buffer accumulates
     prefix by prefix, intermediate digits answer with silence
     (an empty text frame), and the final digit verifies the
     call (owner_verified set in code).

Run:  .venv/bin/python test_tac_dtmf.py
"""

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("PHONE_MSG_FILE", os.path.join(HERE, "phone-messages.jsonl"))
os.environ.setdefault("OPTINS_FILE", os.path.join(HERE, "optins-live.jsonl"))
os.environ["PUBLIC_HOST"] = "relay.example.test"
os.environ.setdefault("TAC_ANALYTICS_DISABLED", "true")

import brain as brain_mod

# Synthetic fixture PIN — five digits chosen for this test only.
TEST_PIN = "86420"
os.environ["OWNER_PIN_HASH"] = brain_mod.hash_owner_pin(
    TEST_PIN, salt="0123456789abcdef"
)

from twilio.request_validator import RequestValidator

import tac_app
from fastapi.testclient import TestClient

validator = RequestValidator(tac_app.config.auth_token)
FAILURES = []


def check(label, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + label + (f" — {detail}" if detail else ""))
    if not cond:
        FAILURES.append(label)


def sign(url, params=None):
    return validator.compute_signature(url, params or {})


def wait_until(pred, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.1)
    return pred()


def voice_twiml(client, from_number, call_sid):
    form = {
        "From": from_number,
        "To": "+13853816262",
        "CallSid": call_sid,
        "AccountSid": tac_app.config.account_sid,
        "Direction": "inbound",
    }
    resp = client.post(
        "/voice",
        data=form,
        headers={"X-Twilio-Signature": sign("http://testserver/voice", form)},
    )
    return resp


def main():
    client = TestClient(tac_app.app)

    # 1. The served TwiML asks Twilio for DTMF events.
    for label, number, sid in (
        ("Steve", "+18017079100", "CAdtmf" + "0" * 24 + "001"),
        ("stranger", "+18015550142", "CAdtmf" + "0" * 24 + "002"),
    ):
        resp = voice_twiml(client, number, sid)
        check(
            f"/voice TwiML for {label} carries dtmfDetection=\"true\"",
            resp.status_code == 200 and 'dtmfDetection="true"' in resp.text,
            resp.text.replace("\n", " ")[:240],
        )
        check(
            f"/voice TwiML for {label} carries "
            'reportInputDuringAgentSpeech="dtmf"',
            'reportInputDuringAgentSpeech="dtmf"' in resp.text,
        )
    out = tac_app._relay_twiml("relay.example.test", "Hi.")
    check(
        "outbound _relay_twiml carries dtmfDetection=\"true\"",
        'dtmfDetection="true"' in out,
        out.replace("\n", " ")[:240],
    )

    # 2. Full keypad PIN entry over the socket, at the PIN stage.
    turns = []
    orig_reply = tac_app.brain.reply

    async def recording_reply(session, caller_text):
        turns.append(caller_text)
        return await orig_reply(session, caller_text)

    tac_app.brain.reply = recording_reply
    call_sid = "CAdtmf" + "0" * 24 + "003"
    try:
        headers = {"x-twilio-signature": sign("ws://testserver/ws")}
        with client.websocket_connect("/ws", headers=headers) as ws:
            ws.send_json(
                {
                    "type": "setup",
                    "sessionId": "dtmf-session-003",
                    "callSid": call_sid,
                    "from": "+18017079100",
                    "to": "+13853816262",
                    "direction": "inbound",
                    "callType": "PSTN",
                    "callStatus": "in-progress",
                    "accountSid": tac_app.config.account_sid,
                }
            )
            ws.send_json(
                {"type": "prompt", "voicePrompt": "Hello, who is this?", "last": True}
            )
            frame = ws.receive_json()
            check(
                "opening prompt answered",
                frame.get("type") == "text" and frame.get("last") is True,
                f"got {frame!r}",
            )
            bs = tac_app._brain_sessions.get(call_sid)
            check("brain session exists for the keypad call", bs is not None)
            if bs is None:
                raise SystemExit("no brain session — cannot continue")
            # Arm the ladder at the PIN stage, in exactly the state
            # the spoken switch (brain 2026-12-31.1) leaves it.
            bs.owner_challenge = {
                "stage": "pin",
                "attempts": 0,
                "pin_digits": "",
                "pin_offered": True,
                "failed": False,
            }
            for i, digit in enumerate(TEST_PIN):
                ws.send_json({"type": "dtmf", "digit": digit})
                frame = ws.receive_json()
                check(
                    f"dtmf {digit} -> text frame, last=true",
                    frame.get("type") == "text" and frame.get("last") is True,
                    f"got {frame!r}",
                )
                if i < len(TEST_PIN) - 1:
                    ch = bs.owner_challenge or {}
                    check(
                        f"after digit {i + 1}: buffer holds the prefix, "
                        "reply is silence",
                        ch.get("pin_digits") == TEST_PIN[: i + 1]
                        and frame.get("token") == "",
                        f"buffer={ch.get('pin_digits')!r} token={frame.get('token')!r}",
                    )
            check(
                "final digit verified the call (owner_verified set in code)",
                bs.owner_verified is True,
                f"owner_verified={bs.owner_verified!r}",
            )
    finally:
        tac_app.brain.reply = orig_reply

    pressed = [t for t in turns if t.startswith("(pressed")]
    check(
        "brain received the turns as '(pressed N)' strings, in order",
        pressed == [f"(pressed {d})" for d in TEST_PIN],
        f"turns={pressed!r}",
    )
    check(
        "end-of-call hooks fired after close (sweep popped the session)",
        wait_until(lambda: call_sid not in tac_app._brain_sessions),
    )

    del os.environ["OWNER_PIN_HASH"]
    print()
    if FAILURES:
        print("DTMF TEST FAILED:", FAILURES)
        sys.exit(1)
    print("DTMF TEST PASSED: served TwiML enables detection; the keypad "
          "sequence reaches the brain as (pressed N) turns and verifies")


if __name__ == "__main__":
    main()
