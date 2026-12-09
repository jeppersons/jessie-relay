"""Local tests for outbound calling (outbound.py + tac_app.py + brain.py).

Run:  python3 test_outbound.py
No network, no real credentials: the Twilio REST call is faked by
monkeypatching outbound.create_call, and endpoint functions are
called directly with hand-built Starlette requests. Proves:
1. /call-me rejects a missing/wrong token (401).
2. /call-me rejects a number outside the allowlist (403) and never
   touches Twilio for it.
3. /call-me answers 503 when the Twilio secrets are unset.
4. /call-me success parks the brief and returns Twilio's SID/status.
5. The brief store: set/consume is one-use, and stale briefs expire.
6. /voice-outbound bridges the brief by CallSid (TAC's relay-only
   session never surfaces <Parameter>s); the adapter-built session
   for that CallSid carries the brief, the outbound framing, and
   the opt-in verdict for the dialed number.
7. A simulated outbound setup frame lands the brief on the brain
   session, in its system prompt, and in the demo brain's first reply.
"""

import asyncio
import json
import os
import urllib.parse

for name in (
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "GOOGLE_REFRESH_TOKEN",
    "OPENAI_API_KEY",
    "TWILIO_ACCOUNT_SID",
    "TWILIO_AUTH_TOKEN",
    "ALLOWED_CALL_NUMBERS",
    "PUBLIC_HOST",
):
    os.environ.pop(name, None)
os.environ["PHONE_MSG_TOKEN"] = "test-token-placeholder"

from starlette.requests import Request  # noqa: E402

import tac_app as app_mod  # noqa: E402
import brain as brain_mod  # noqa: E402
import outbound  # noqa: E402

failures = []


def check(label, condition):
    print(("PASS" if condition else "FAIL"), "-", label)
    if not condition:
        failures.append(label)


def make_request(method="POST", body=b"", headers=None, query=""):
    scope = {
        "type": "http",
        "method": method,
        "path": "/",
        "headers": [
            (k.lower().encode(), v.encode()) for k, v in (headers or {}).items()
        ],
        "query_string": query.encode(),
        "server": ("testserver", 80),
        "scheme": "http",
        "client": ("testclient", 1234),
    }

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(scope, receive)


AUTH = {"Authorization": "Bearer test-token-placeholder"}
STEVE = "+18017079100"
STRANGER = "+18015550199"

# 1. Auth failure ---------------------------------------------------------
resp = asyncio.run(app_mod.call_me(make_request(body=b"{}")))
check("/call-me with no token -> 401", resp.status_code == 401)
resp = asyncio.run(
    app_mod.call_me(
        make_request(body=b"{}", headers={"Authorization": "Bearer wrong"})
    )
)
check("/call-me with wrong token -> 401", resp.status_code == 401)

# 2. Allowlist rejection (Twilio never touched) ---------------------------
twilio_calls = []


def fake_create_call(to, url):
    twilio_calls.append((to, url))
    return 201, {"sid": "CAfake00000000000000000000000001", "status": "queued"}


outbound.create_call = fake_create_call
os.environ["TWILIO_ACCOUNT_SID"] = "ACtestplaceholder"
os.environ["TWILIO_AUTH_TOKEN"] = "test-auth-token-placeholder"
body = json.dumps({"to": STRANGER, "brief": "should never be dialed"}).encode()
resp = asyncio.run(app_mod.call_me(make_request(body=body, headers=AUTH)))
check("/call-me to a non-allowlisted number -> 403", resp.status_code == 403)
check("allowlist rejection placed no Twilio call", twilio_calls == [])
check(
    "allowlist rejection parked no brief",
    outbound.consume_brief(STRANGER) == "",
)

# 3. Missing Twilio secrets -> 503 ----------------------------------------
os.environ.pop("TWILIO_ACCOUNT_SID")
os.environ.pop("TWILIO_AUTH_TOKEN")
body = json.dumps({"to": STEVE, "brief": "test brief"}).encode()
resp = asyncio.run(app_mod.call_me(make_request(body=body, headers=AUTH)))
check("/call-me without Twilio secrets -> 503", resp.status_code == 503)
check(
    "503 body names the missing configuration",
    b"twilio credentials not configured" in resp.body,
)
check("503 placed no Twilio call", twilio_calls == [])

# 4. Success: brief parked, SID/status returned ---------------------------
os.environ["TWILIO_ACCOUNT_SID"] = "ACtestplaceholder"
os.environ["TWILIO_AUTH_TOKEN"] = "test-auth-token-placeholder"
BRIEF = 'Remind Steve about the "eighth" & the clinic <prep>'
body = json.dumps({"to": STEVE, "brief": BRIEF}).encode()
resp = asyncio.run(app_mod.call_me(make_request(body=body, headers=AUTH)))
# Success returns a plain dict (FastAPI serializes it); errors are
# JSONResponses with a .body.
payload = resp if isinstance(resp, dict) else json.loads(resp.body)
check("/call-me success -> 200", isinstance(resp, dict) and payload.get("ok"))
check(
    "/call-me returns Twilio's call SID and status",
    payload.get("call_sid") == "CAfake00000000000000000000000001"
    and payload.get("status") == "queued",
)
check(
    "Twilio was asked to dial Steve from Jessie's number URL",
    len(twilio_calls) == 1
    and twilio_calls[0][0] == STEVE
    and twilio_calls[0][1].endswith("/voice-outbound"),
)

# 6. /voice-outbound bridges the parked brief by CallSid ------------------
OUT_SID = "CAoutbound00000000000000000000001"
form = urllib.parse.urlencode(
    {"To": STEVE, "From": "+13853816262", "CallSid": OUT_SID}
).encode()
resp = asyncio.run(
    app_mod.voice_outbound(
        make_request(
            body=form,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    )
)
twiml = resp.body.decode()
check(
    "outbound greeting says Jessie is calling about the brief",
    "calling about" in twiml,
)
check(
    "brief does NOT ride as a <Parameter> (TAC would never surface it)",
    "<Parameter" not in twiml,
)


class _Ctx:
    """Minimal stand-in for TAC's ConversationSession, carrying only
    what tac_app._brain_session_for reads."""

    def __init__(self, call_sid, address):
        self.conversation_id = call_sid
        self.call_sid = call_sid
        self.author_info = type("AI", (), {"address": address})()


bridged = app_mod._brain_session_for(_Ctx(OUT_SID, STEVE))
check("bridged brief lands on the adapter-built session", bridged.brief == BRIEF)
check(
    "bridged brief is folded into the session system prompt",
    BRIEF in app_mod.brain._system_prompt(bridged)
    and "You placed this call yourself" in app_mod.brain._system_prompt(bridged),
)
check(
    "outbound framing: from is Jessie, to is the callee",
    bridged.from_number == "+13853816262" and bridged.to_number == STEVE,
)
check(
    "opt-in gate ran on the dialed number (Steve -> opted in)",
    (bridged.caller_optin or {}).get("opted_in") is True,
)
app_mod._brain_sessions.pop(OUT_SID, None)

resp2 = asyncio.run(
    app_mod.voice_outbound(
        make_request(
            body=form,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    )
)
check(
    "brief store is one-use: second fetch has no brief in the greeting",
    "calling about" not in resp2.body.decode(),
)

# 5. Brief store expiry ----------------------------------------------------
outbound.store_brief(STEVE, "fresh brief", now=1000.0)
check(
    "stored brief is consumable within the TTL",
    outbound.consume_brief(STEVE, now=1000.0 + outbound.BRIEF_TTL_SECONDS - 1)
    == "fresh brief",
)
outbound.store_brief(STEVE, "stale brief", now=1000.0)
check(
    "stored brief is gone after the TTL",
    outbound.consume_brief(STEVE, now=1000.0 + outbound.BRIEF_TTL_SECONDS + 1)
    == "",
)

# 7. The brief reaches the brain session -----------------------------------
b = brain_mod.JessieBrain()
session = b.new_session()
session.setup(
    {
        "type": "setup",
        "sessionId": "test-outbound-1",
        "callSid": "CAtest00000000000000000000000002",
        "from": "+13853816262",
        "to": STEVE,
        "customParameters": {"brief": "wish Steve luck on Tuesday"},
    }
)
check("setup frame brief lands on the session", session.brief == "wish Steve luck on Tuesday")
check(
    "brief is folded into the session system prompt",
    "wish Steve luck on Tuesday" in b._system_prompt(session)
    and "You placed this call yourself" in b._system_prompt(session),
)
reply = asyncio.run(b.reply(session, "Hello?"))
check(
    "demo brain's first reply opens with the brief",
    "wish Steve luck on Tuesday" in reply,
)
plain = b.new_session()
plain.setup({"type": "setup", "callSid": "CAx", "from": STRANGER, "to": "+13853816262"})
check(
    "inbound setup (no customParameters) leaves the brief empty",
    plain.brief == ""
    and b._system_prompt(plain).startswith(brain_mod.SYSTEM_PROMPT)
    and "Today is " in b._system_prompt(plain),
)

print()
if failures:
    print("FAILURES:", len(failures))
    for label in failures:
        print(" -", label)
    raise SystemExit(1)
print("ALL OUTBOUND TESTS PASSED")
