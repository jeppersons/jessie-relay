"""PythonAnywhere endpoint: receive phone messages forwarded by the relay.

STATUS: NOT YET INSTALLED (Dec 1, 2026). The relay already POSTs here
when MESSAGE_SINK_URL / MESSAGE_SINK_TOKEN are set as Fly secrets; the
local Fly-volume store is the live, guaranteed copy until Steve
installs this. Installing is a Steve-side PythonAnywhere step:

1. Create a new web app (or a route on the existing Jessie app) that
   runs this file as its WSGI application, at the path
   /jessie-phone-msg.
2. Set the environment variable JESSIE_GATE_TOKEN on PythonAnywhere to
   the same gate token the other Jessie endpoints use — the relay
   presents it as `Authorization: Bearer <token>`. (Steve holds this
   value; never paste it into chat or commit it.)
3. Set the relay's Fly secrets:
     flyctl secrets set MESSAGE_SINK_URL=https://jeppersons.pythonanywhere.com/jessie-phone-msg MESSAGE_SINK_TOKEN=<gate token> -a jessie-relay
   (The token value goes from Steve's hands to the flyctl prompt —
   same transient pattern as the other relay secrets.)
4. To let the main Jessie read these through the existing read door,
   add a "phone" branch to jessie-read.py on PythonAnywhere so that
   /jessie-inbox?which=phone returns phone-messages.jsonl, mirroring
   the inbox/calls branches. Then `jessie_read.py phone 20` works with
   no helper change (the helper already passes `which` through).

Behavior: appends each POSTed message record as one JSON line to
phone-messages.jsonl beside this file. Rejects unauthenticated POSTs.
"""

import json
import os

STORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "phone-messages.jsonl")


def application(environ, start_response):
    def reply(status, payload):
        body = json.dumps(payload).encode()
        start_response(
            status,
            [("Content-Type", "application/json"), ("Content-Length", str(len(body)))],
        )
        return [body]

    if environ.get("REQUEST_METHOD") != "POST":
        return reply("405 Method Not Allowed", {"ok": False, "error": "POST only"})
    expected = os.environ.get("JESSIE_GATE_TOKEN", "")
    auth = environ.get("HTTP_AUTHORIZATION", "")
    if not expected or auth != "Bearer " + expected:
        return reply("401 Unauthorized", {"ok": False, "error": "unauthorized"})
    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
        record = json.loads(environ["wsgi.input"].read(length).decode())
        assert record.get("caller_name") and record.get("message")
    except Exception:  # noqa: BLE001
        return reply("400 Bad Request", {"ok": False, "error": "bad record"})
    with open(STORE, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")
    return reply("200 OK", {"ok": True, "stored": True, "id": record.get("id")})
