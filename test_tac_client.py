"""SPIKE test — drives tac_app (TAC relay-only mode + JessieBrain)
with a simulated Twilio ConversationRelay client, in-process via
Starlette's TestClient so the test can also inspect the adapter's
brain sessions (the opt-in verdict is server-internal state).

TACFastAPIServer enforces Twilio signature validation on every
route, so the client signs exactly as Twilio would, using the
spike's dummy auth token (twilio.request_validator.RequestValidator).

Verifies:
  1. POST /twiml returns ConversationRelay TwiML carrying our
     welcome greeting and the derived wss:// URL.
  2. Prompt round-trips return {"type": "text", ..., "last": true}.
  3. The setup-time opt-in gate ran inside brain.Session.setup with
     the caller's real number: Steve's number -> opted_in True, a
     stranger's number -> opted_in False.
  4. A sign-off turn produces the goodbye text frame AND then a
     {"type": "end", "handoffData": ...} frame (the hang-up fix).
  5. DTMF is delivered as a brain turn, as app.py handles it.
  6. On socket close, the end-of-call hooks fire and the sweep runs
     (brain session popped; sweep outcome printed).

Run:  .venv/bin/python test_tac_client.py
"""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("PHONE_MSG_FILE", os.path.join(HERE, "phone-messages.jsonl"))
os.environ.setdefault("OPTINS_FILE", os.path.join(HERE, "optins-live.jsonl"))
os.environ.setdefault("TAC_ANALYTICS_DISABLED", "true")

from twilio.request_validator import RequestValidator

import phonemsg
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


def run_call(client, call_sid, from_number, script):
    """One simulated call. `script` is a list of steps; returns the
    brain session captured mid-call for verdict assertions."""
    headers = {"x-twilio-signature": sign("ws://testserver/ws")}
    captured = {}
    with client.websocket_connect("/ws", headers=headers) as ws:
        ws.send_json(
            {
                "type": "setup",
                "sessionId": "spike-session-" + call_sid[-4:],
                "callSid": call_sid,
                "from": from_number,
                "to": "+13853816262",
                "direction": "inbound",
                "callType": "PSTN",
                "callStatus": "in-progress",
                "accountSid": tac_app.config.account_sid,
            }
        )
        for step in script:
            kind = step[0]
            if kind == "prompt":
                ws.send_json(
                    {"type": "prompt", "voicePrompt": step[1], "last": True}
                )
                frame = ws.receive_json()
                check(
                    f"[{call_sid[-4:]}] prompt {step[1]!r} -> text frame, last=true",
                    frame.get("type") == "text" and frame.get("last") is True,
                    f"got {frame!r}",
                )
                print("   JESSIE:", frame.get("token", ""))
                if step[1].startswith("Hello"):
                    check(
                        "first reply introduces Jessie",
                        "Jessie" in frame.get("token", ""),
                    )
            elif kind == "capture_session":
                captured["session"] = tac_app._brain_sessions.get(call_sid)
            elif kind == "dtmf":
                ws.send_json({"type": "dtmf", "digit": step[1]})
                frame = ws.receive_json()
                check(
                    f"[{call_sid[-4:]}] dtmf {step[1]} -> spoken reply frame",
                    frame.get("type") == "text" and bool(frame.get("token")),
                    f"got {frame!r}",
                )
                print("   JESSIE (dtmf):", frame.get("token", ""))
            elif kind == "expect_end":
                frame = ws.receive_json()
                ok = frame.get("type") == "end"
                detail = f"got {frame!r}"
                if ok:
                    try:
                        hd = json.loads(frame.get("handoffData", ""))
                        ok = hd.get("reason") == "caller_farewell"
                        detail = f"handoffData={hd!r}"
                    except Exception as exc:  # noqa: BLE001
                        ok = False
                        detail = f"handoffData unparseable: {exc}"
                check(f"[{call_sid[-4:]}] sign-off -> end frame", ok, detail)
    return captured


def main():
    client = TestClient(tac_app.app)

    # 1. TwiML
    form = {
        "From": "+18017079100",
        "To": "+13853816262",
        "CallSid": "CAspike00000000000000000000000000",
        "AccountSid": tac_app.config.account_sid,
        "Direction": "inbound",
    }
    resp = client.post(
        "/twiml",
        data=form,
        headers={"X-Twilio-Signature": sign("http://testserver/twiml", form)},
    )
    body = resp.text
    check("POST /twiml -> 200", resp.status_code == 200, f"got {resp.status_code}")
    check(
        "TwiML carries our welcome greeting",
        "Hi, this is Jessie, Steve's assistant. What's on your mind?" in body,
    )
    check(
        "TwiML carries derived wss URL + TTS defaults",
        "wss://127.0.0.1:8911/ws" in body
        and 'ttsProvider="Amazon"' in body
        and 'voice="Danielle-Neural"' in body,
        body.replace("\n", " ")[:220],
    )

    # 2-4, 6. Steve's call: gate verdict opted_in, message prompt, hang-up.
    steve_sid = "CAspike00000000000000000000000ste".replace("ste", "001")
    steve_sid = "CAspike" + "0" * 21 + "0001"
    captured = run_call(
        client,
        steve_sid,
        "+18017079100",
        [
            ("prompt", "Hello, who is this?"),
            ("prompt", "Please tell Steve I called about the notebook."),
            ("capture_session",),
            ("prompt", "That's all, thanks. Goodbye."),
            ("expect_end",),
        ],
    )
    bs = captured.get("session")
    check("brain session existed during Steve's call", bs is not None)
    if bs is not None:
        verdict = bs.caller_optin or {}
        check(
            "opt-in gate verdict reached the brain (Steve -> opted_in)",
            verdict.get("opted_in") is True
            and verdict.get("number") == "+18017079100",
            f"verdict={verdict!r}",
        )
        check(
            "brain session carries the real caller number",
            bs.from_number == "+18017079100" and bs.call_sid == steve_sid,
            f"from={bs.from_number!r} sid={bs.call_sid!r}",
        )
    check(
        "end-of-call hooks fired after close (sweep popped the session)",
        wait_until(lambda: steve_sid not in tac_app._brain_sessions),
    )
    msgs = phonemsg.read_messages(limit=5)
    swept = [m for m in msgs if m.get("call_sid") == steve_sid]
    print(
        "INFO sweep-saved message for Steve's call:",
        swept[0].get("message") if swept else "(none — sweep outcome printed above)",
    )

    # 3b, 5. Stranger's call: verdict opted_in False; DTMF works.
    stranger_sid = "CAspike" + "0" * 21 + "0002"
    captured = run_call(
        client,
        stranger_sid,
        "+18015550100",
        [
            ("dtmf", "1"),
            ("prompt", "Hello, who is this?"),
            ("capture_session",),
        ],
    )
    bs = captured.get("session")
    if bs is not None:
        verdict = bs.caller_optin or {}
        check(
            "opt-in gate verdict reached the brain (stranger -> not opted in)",
            verdict.get("opted_in") is False
            and verdict.get("number") == "+18015550100",
            f"verdict={verdict!r}",
        )
    else:
        check("brain session existed during stranger's call", False)
    check(
        "end-of-call hooks fired for stranger call too",
        wait_until(lambda: stranger_sid not in tac_app._brain_sessions),
    )

    print()
    if FAILURES:
        print("SPIKE TEST FAILED:", FAILURES)
        sys.exit(1)
    print("SPIKE TEST PASSED: TAC relay-only + JessieBrain, all behaviors verified")


if __name__ == "__main__":
    main()
