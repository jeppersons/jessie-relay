"""Tests for the CallSid brief bridge on the TAC side (tac_app.py).

The TAC adapter never fetches /voice-outbound, so the brief
/call-me parked by callee number is invisible to it. The bridge:
app.py's /call-me ALSO parks the brief in outbound.py under the
Twilio CallSid (store_brief_for_sid), and tac_app._brain_session_for
consumes it by context.call_sid into Session.setup's
customParameters — the exact slot the old ConversationRelay setup
frame carried it in.

Drives _brain_session_for directly with a hand-built context (the
adapter only reads conversation_id, call_sid and
author_info.address off it). No network, no Twilio traffic.

Proves:
1. A brief parked by CallSid is consumed by the TAC session setup
   and lands on session.brief (and in the system prompt), and the
   store is drained — the adapter really consumed it.
2. One-use across sessions: a second conversation presenting the
   same CallSid gets no brief.
3. No brief parked -> session.brief stays '' and the session is
   framed as a plain inbound call.
4. Existing behavior unbroken: the same context returns the same
   cached brain session on its second turn.

Run:  .venv/bin/python test_tac_brief.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("PHONE_MSG_FILE", os.path.join(HERE, "phone-messages.jsonl"))
os.environ.setdefault("OPTINS_FILE", os.path.join(HERE, "optins-live.jsonl"))
os.environ.setdefault("TAC_ANALYTICS_DISABLED", "true")
for name in (
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "GOOGLE_REFRESH_TOKEN",
    "OPENAI_API_KEY",
):
    os.environ.pop(name, None)

import outbound  # noqa: E402
import tac_app  # noqa: E402

FAILURES = []


def check(label, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + label + (f" — {detail}" if detail else ""))
    if not cond:
        FAILURES.append(label)


class FakeAuthorInfo:
    def __init__(self, address):
        self.address = address


class FakeContext:
    """Just the attributes _brain_session_for reads off a TAC
    conversation context."""

    def __init__(self, conversation_id, call_sid, address):
        self.conversation_id = conversation_id
        self.call_sid = call_sid
        self.author_info = FakeAuthorInfo(address)


STEVE = "+18017079100"
SID = "CAbridge000000000000000000000001"
BRIEF = "tell Steve everything's great — the test call worked"

# 1. Parked by CallSid -> consumed by the TAC session setup ---------------
outbound.store_brief_for_sid(SID, BRIEF)
ctx = FakeContext("conv-bridge-1", SID, STEVE)
bs = tac_app._brain_session_for(ctx)
check(
    "brief parked by CallSid lands on the TAC brain session",
    bs.brief == BRIEF,
    f"brief={bs.brief!r}",
)
check(
    "adapter consumed the store (second consume gets '')",
    outbound.consume_brief_for_sid(SID) == "",
)
check(
    "brief is folded into the session system prompt",
    BRIEF in tac_app.brain._system_prompt(bs)
    and "You placed this call yourself" in tac_app.brain._system_prompt(bs),
)
check(
    "session carries the call SID",
    bs.call_sid == SID,
    f"call_sid={bs.call_sid!r}",
)

# 4. Same context again -> the same cached session ------------------------
check(
    "same context returns the cached session (no re-setup)",
    tac_app._brain_session_for(ctx) is bs,
)

# 2. One-use across sessions: same CallSid, new conversation --------------
ctx2 = FakeContext("conv-bridge-2", SID, STEVE)
bs2 = tac_app._brain_session_for(ctx2)
check(
    "second conversation with the same CallSid gets no brief",
    bs2 is not bs and bs2.brief == "",
    f"brief={bs2.brief!r}",
)

# 3. No brief parked -> empty brief, plain session --------------------------
ctx3 = FakeContext("conv-bridge-3", "CAbridge000000000000000000000099", STEVE)
bs3 = tac_app._brain_session_for(ctx3)
check(
    "no parked brief -> session.brief stays ''",
    bs3.brief == "",
    f"brief={bs3.brief!r}",
)

# Cleanup: leave the adapter's session table as we found it.
for cid in ("conv-bridge-1", "conv-bridge-2", "conv-bridge-3"):
    tac_app._brain_sessions.pop(cid, None)

print()
if FAILURES:
    print("TAC BRIEF TEST FAILED:", FAILURES)
    sys.exit(1)
print("TAC BRIEF TEST PASSED: CallSid bridge delivers the brief to the brain")
