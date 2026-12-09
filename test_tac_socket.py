"""SPIKE test 2 — same simulated ConversationRelay client, but over
a REAL socket against tac_app.py booted standalone (uvicorn via
TACFastAPIServer.start), with the Twilio signature computed for the
real ws://127.0.0.1:8911/ws URL. Proves the adapter works outside
the in-process TestClient, through TAC's real signature dependency.

Run the server first:
  PHONE_MSG_FILE=$PWD/phone-messages.jsonl OPTINS_FILE=$PWD/optins-live.jsonl \
    .venv/bin/python tac_app.py
Then:  .venv/bin/python test_tac_socket.py
"""

import asyncio
import json
import sys

import websockets
from twilio.request_validator import RequestValidator

TOKEN = "spike-dummy-auth-token"  # tac_app.py's default dummy value
URI = "ws://127.0.0.1:8911/ws"


async def main():
    sig = RequestValidator(TOKEN).compute_signature(URI, {})
    async with websockets.connect(
        URI, additional_headers={"x-twilio-signature": sig}
    ) as ws:
        await ws.send(
            json.dumps(
                {
                    "type": "setup",
                    "sessionId": "spike-socket-1",
                    "callSid": "CAspike0000000000000000000000099",
                    "from": "+18017079100",
                    "to": "+13853816262",
                    "direction": "inbound",
                }
            )
        )
        await ws.send(
            json.dumps(
                {"type": "prompt", "voicePrompt": "Hello, who is this?", "last": True}
            )
        )
        frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
        assert frame.get("type") == "text" and "Jessie" in frame.get("token", ""), frame
        print("JESSIE:", frame["token"])

        await ws.send(
            json.dumps(
                {"type": "prompt", "voicePrompt": "Goodbye.", "last": True}
            )
        )
        frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
        assert frame.get("type") == "text", frame
        print("JESSIE:", frame["token"])
        frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
        assert frame.get("type") == "end", frame
        print("END FRAME:", frame)
    print("SOCKET TEST PASSED: real boot, signed WS, prompt + end frame over the wire")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:  # noqa: BLE001
        print("SOCKET TEST FAILED:", exc)
        sys.exit(1)
