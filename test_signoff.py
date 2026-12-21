"""Tests for the widened deterministic sign-off detection
(brain.py _is_farewell, Dec 20, 2026 / brain 2026-12-20.2).

Run:  .venv/bin/python test_signoff.py
No network: the brain runs in demo mode (no API key), which is
enough — end_call is set in JessieBrain.reply AFTER the reply is
produced, in code, on every path. Proves:
1. The whole goodbye spectrum IS a sign-off — including the
   Dec 20 holes: "sign off" (bare imperative), "I need to go",
   "end the call", and sign-offs carrying trailing filler
   ("you can hang up NOW", "hang up PLEASE", "I have to go NOW").
2. Sentences that merely MENTION a sign-off, or keep talking,
   never end the call ("I will sign off on the form now",
   "please don't hang up yet", "hang up the picture...").
3. End to end: a demo-brain reply to a sign-off sets
   session.end_call (the flag tac_app.py turns into the
   ConversationRelay "end" frame); a working question does not.
"""

import asyncio
import os
import sys
import tempfile

for name in (
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "GOOGLE_REFRESH_TOKEN",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "MESSAGE_SINK_URL",
    "MESSAGE_SINK_TOKEN",
):
    os.environ.pop(name, None)

tmp = tempfile.mkdtemp(prefix="signoff-test-")
os.environ["PHONE_MSG_FILE"] = os.path.join(tmp, "phone-messages.jsonl")
os.environ["OPTINS_FILE"] = os.path.join(tmp, "optins.jsonl")

import brain as brain_mod  # noqa: E402

FAILURES = []


def check(label, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + label + (f" — {detail}" if detail else ""))
    if not cond:
        FAILURES.append(label)


SIGN_OFFS = [
    # the classic closers
    "Goodbye", "bye", "Bye bye", "thanks bye", "thank you bye",
    "talk to you later", "see you later", "catch you later",
    "have a good night", "take care", "that's all",
    "That's all for now", "that's it", "I'm done", "we're done",
    "gotta go", "I gotta go", "I have to go", "all set",
    "I'm all set", "thanks", "thank you",
    # the Dec 20, 2026 holes
    "Sign off", "signing off", "I need to go", "End the call",
    "Let's end the call", "You can hang up", "I have to hang up",
    "Nope, that's all", "We're done here", "That'll do",
    "Wrap it up", "See you soon", "Talk to you soon",
    # trailing filler must not defeat the match
    "You can hang up now.", "Okay, you can hang up now",
    "Hang up, please", "I have to go now", "That's all, thanks",
    "Sign off now please", "goodbye now",
]

NOT_SIGN_OFFS = [
    "I will sign off on the form now",          # signing a document
    "Can you sign off on this for me?",         # asking for a signature
    "What does sign off mean in this process?", # asking about the phrase
    "That's all I need to know about the budget",  # still talking
    "Please don't hang up yet",                 # the opposite request
    "Hang up the picture on the wall",          # hanging a picture
    "I need to go to the store",                # going somewhere, mid-chat
    "End the call to the office",               # a call as a noun phrase
    "Thanks for the update on the Niederhauser property",
    "Tell Steve that's all in the report",      # quoting, not closing
    "See you at the meeting tomorrow",          # a plan, not a goodbye
    "What is the land use notebook?",           # an ordinary question
]

for text in SIGN_OFFS:
    check(f"sign-off: {text!r}", brain_mod._is_farewell(text) is True)

for text in NOT_SIGN_OFFS:
    check(f"not a sign-off: {text!r}", brain_mod._is_farewell(text) is False)

# -- end to end through the demo brain --------------------------------
jb = brain_mod.JessieBrain()

session = jb.new_session()
reply = asyncio.run(jb.reply(session, "You can hang up now."))
check("reply produced for sign-off", bool(reply))
check("end_call set on 'you can hang up now'", session.end_call is True)

session = jb.new_session()
asyncio.run(jb.reply(session, "Sign off."))
check("end_call set on 'sign off'", session.end_call is True)

session = jb.new_session()
asyncio.run(jb.reply(session, "What is the land use notebook?"))
check("end_call NOT set on a question", session.end_call is False)

print()
if FAILURES:
    print(f"{len(FAILURES)} SIGN-OFF TEST(S) FAILED")
    sys.exit(1)
print("ALL SIGN-OFF TESTS PASSED")
