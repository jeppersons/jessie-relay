"""Production-entrypoint test — drives tac_app (Twilio Agent
Connect, relay-only mode, fronting the unmodified JessieBrain) with
a simulated Twilio ConversationRelay client, in-process via
Starlette's TestClient so the test can also inspect the adapter's
brain sessions (the opt-in verdict is server-internal state).

TACFastAPIServer enforces Twilio signature validation on TAC's
routes, so the client signs exactly as Twilio would, using the
auth token tac_app was configured with (the dummy fallback when
TWILIO_AUTH_TOKEN is unset — see tac_app.py).

Verifies:
  1. POST /voice returns TAC's ConversationRelay TwiML carrying
     the per-call welcome greeting chosen in code from the
     caller's number (brain 2026-12-28.8: the greeting lives at
     the TwiML layer, because Twilio speaks it before the brain
     runs): Steve's number -> "Hello, Steve."; a stranger -> the
     standard introduction. tac_app.inbound_greeting is also
     unit-checked directly for all three branches (recognized,
     stranger, handle-name record). Plus our TTS defaults and
     the wss:// URL derived from PUBLIC_HOST. An UNSIGNED /voice
     POST is rejected (403).
  2. Prompt round-trips return {"type": "text", ..., "last": true}.
  3. The opt-in gate ran inside brain.Session.setup with the
     caller's real number: Steve's number -> opted_in True, a
     stranger's number -> opted_in False.
  4. A sign-off turn produces the goodbye text frame AND then a
     {"type": "end", "handoffData": ...} frame (the hang-up fix).
  5. DTMF is delivered as a brain turn, as app.py handled it.
  6. On socket close, the end-of-call hooks fire and the sweep runs
     (brain session popped; sweep outcome printed).
  7. Caller recall works THROUGH the TAC path: a message saved in
     an earlier call from Steve's number is found by the
     recall_caller_messages tool during a later TAC call from the
     same number (the Stefan scenario, with the model stubbed the
     way test_recall.py stubs it).

Run:  .venv/bin/python test_tac_client.py
"""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("PHONE_MSG_FILE", os.path.join(HERE, "phone-messages.jsonl"))
os.environ.setdefault("OPTINS_FILE", os.path.join(HERE, "optins-live.jsonl"))
os.environ["PUBLIC_HOST"] = "relay.example.test"
os.environ.setdefault("TAC_ANALYTICS_DISABLED", "true")

from twilio.request_validator import RequestValidator

import phonemsg
import tac_app
import texting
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
                "sessionId": "tac-session-" + call_sid[-4:],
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
                captured.setdefault("replies", []).append(frame.get("token", ""))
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

    # 1. TwiML at /voice (the path the Twilio number already points at)
    form = {
        "From": "+18017079100",
        "To": "+13853816262",
        "CallSid": "CAtac000000000000000000000000000",
        "AccountSid": tac_app.config.account_sid,
        "Direction": "inbound",
    }
    resp = client.post(
        "/voice",
        data=form,
        headers={"X-Twilio-Signature": sign("http://testserver/voice", form)},
    )
    body = resp.text
    check("POST /voice -> 200", resp.status_code == 200, f"got {resp.status_code}")
    check(
        "TwiML greeting for Steve's number is 'Hello, Steve.' (brain .8)",
        'welcomeGreeting="Hello, Steve."' in body,
        body.replace("\n", " ")[:220],
    )
    check(
        "TwiML for Steve's number carries NO standard introduction",
        "Hi, this is Jessie, Steve's assistant. What's on your mind?"
        not in body,
    )
    # 1b. The greeting function itself, all three branches.
    check(
        "inbound_greeting: recognized + plausible -> 'Hello, Steve.'",
        tac_app.inbound_greeting("+18017079100") == "Hello, Steve.",
    )
    check(
        "inbound_greeting: stranger -> the standard introduction",
        tac_app.inbound_greeting("+18015550142") == tac_app.WELCOME,
    )
    texting.add_optin("netvisitorjb", "+18015550199", source="test")
    check(
        "inbound_greeting: handle record -> standard introduction "
        "(no handle is spoken as a greeting)",
        tac_app.inbound_greeting("+18015550199") == tac_app.WELCOME,
    )
    # 1c. A stranger's /voice TwiML carries the standard intro.
    sform = dict(form, From="+18015550142", CallSid="CAtac000000000000000000000000099")
    sresp = client.post(
        "/voice",
        data=sform,
        headers={"X-Twilio-Signature": sign("http://testserver/voice", sform)},
    )
    check(
        "TwiML greeting for a stranger is the standard introduction",
        sresp.status_code == 200
        and "Hi, this is Jessie, Steve's assistant. What's on your mind?"
        in sresp.text,
        f"got {sresp.status_code}",
    )
    check(
        "TwiML carries derived wss URL + TTS defaults",
        "wss://relay.example.test/ws" in body
        and 'ttsProvider="Amazon"' in body
        and 'voice="Danielle-Neural"' in body,
        body.replace("\n", " ")[:220],
    )
    bad = client.post("/voice", data=form)  # unsigned -> TAC rejects
    check(
        "unsigned POST /voice -> 403 (TAC signature validation is on)",
        bad.status_code == 403,
        f"got {bad.status_code}",
    )

    # 2-4, 6. Steve's call: gate verdict opted_in, message prompt, hang-up.
    steve_sid = "CAtac" + "0" * 24 + "001"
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
    stranger_sid = "CAtac" + "0" * 24 + "002"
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

    # 7. Recall through the TAC path (the Stefan scenario).
    class _PrevSession:
        from_number = "+18017079100"
        call_sid = "CAprev" + "0" * 24 + "001"

    saved = json.loads(
        phonemsg.execute_save(
            _PrevSession(),
            {
                "caller_name": "Stefan",
                "message": "Stefan here — the workshop package arrived, tell Steve it is on his desk.",
                "callback_number": "801-707-9100",
            },
        )
    )
    check("seed message saved from an earlier call", saved.get("ok") is True)

    jb = tac_app.brain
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
                        "id": "toolu_recall_tac",
                        "name": "recall_caller_messages",
                        "input": {},
                    }
                ],
            }
        result = json.loads(messages[-1]["content"][0]["content"])
        assert result["opted_in"] is True
        assert any(
            "workshop package arrived" in m["message"]
            for m in result["messages"]
        ), result
        return {
            "stop_reason": "end_turn",
            "content": [
                {"type": "text", "text": "Yes — Steve got your message about the package."}
            ],
        }

    jb._call_anthropic = fake_call
    recall_sid = "CAtac" + "0" * 24 + "003"
    try:
        captured = run_call(
            client,
            recall_sid,
            "+18017079100",
            [("prompt", "I'm Stefan — did Steve get my message?")],
        )
    finally:
        jb.api_key = ""
        del jb._call_anthropic
    replies = captured.get("replies", [])
    check("recall tool loop made 2 model calls", calls["n"] == 2)
    check(
        "recall answer reached the caller through TAC",
        bool(replies) and "got your message" in replies[0],
        f"replies={replies!r}",
    )
    check(
        "end-of-call hooks fired for the recall call too",
        wait_until(lambda: recall_sid not in tac_app._brain_sessions),
    )

    print()
    if FAILURES:
        print("PRODUCTION TAC TEST FAILED:", FAILURES)
        sys.exit(1)
    print("PRODUCTION TAC TEST PASSED: TAC relay-only + JessieBrain, all behaviors verified")


if __name__ == "__main__":
    main()
