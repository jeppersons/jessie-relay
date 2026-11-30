"""Simulated Twilio ConversationRelay client for local testing.

Connects to ws://127.0.0.1:8911/ws, sends a setup frame and two prompt
frames exactly as Twilio would, and prints the text tokens that come back.
Exits non-zero if any expected reply is missing.
"""

import asyncio
import json
import sys

import websockets

URI = "ws://127.0.0.1:8911/ws"


async def main():
    async with websockets.connect(URI) as ws:
        await ws.send(json.dumps({
            "type": "setup",
            "sessionId": "test-session-1",
            "callSid": "CAtest00000000000000000000000000",
            "from": "+18015550100",
            "to": "+13853816262",
        }))
        replies = []
        for prompt in ("Hello, who is this?", "Please tell Steve I called about the notebook."):
            await ws.send(json.dumps({
                "type": "prompt",
                "voicePrompt": prompt,
                "last": True,
            }))
            raw = await asyncio.wait_for(ws.recv(), timeout=10)
            msg = json.loads(raw)
            assert msg.get("type") == "text", f"unexpected frame: {msg}"
            assert msg.get("last") is True, f"turn not closed: {msg}"
            replies.append(msg.get("token", ""))
            print("CALLER:", prompt)
            print("JESSIE:", msg.get("token", ""))
        assert "Jessie" in replies[0], "first reply should introduce Jessie"
        assert replies[1], "second reply empty"
        print("TEST PASSED: setup + 2 prompts answered, turns closed with last=true")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:  # noqa: BLE001
        print("TEST FAILED:", exc)
        sys.exit(1)
