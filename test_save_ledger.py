"""Local tests for the save ledger (phonemsg.py, brain 2026-12-25.3).

Run:  python3 test_save_ledger.py
No network. Proves the spec Part B rules in code:
1. A first save persists one record.
2. An exact repeat on the same call returns already_saved and
   writes nothing.
3. A DRIFTED repeat (Round 3's failure shape: a pronoun swapped,
   wording shifted) is still recognized as the same dictation —
   already_saved, one record.
4. A repeat carrying a DIFFERENT callback number is a correction:
   the one record is updated in place (same id, new number),
   updated=True, callback_corrected=True.
5. The twin's own number offered as a callback is dropped, never
   stored.
6. A genuinely different second message from the same caller on
   the same call is a second record — the ledger blocks repeats,
   not messages.
"""

import json
import os
import sys
import tempfile

for name in ("MESSAGE_SINK_URL", "MESSAGE_SINK_TOKEN", "OPENAI_API_KEY"):
    os.environ.pop(name, None)

tmp = tempfile.mkdtemp(prefix="save-ledger-test-")
os.environ["PHONE_MSG_FILE"] = os.path.join(tmp, "phone-messages.jsonl")

import phonemsg  # noqa: E402

failures = []


def check(label, condition):
    print(("PASS" if condition else "FAIL"), "-", label)
    if not condition:
        failures.append(label)


class FakeSession:
    from_number = "+18015550142"
    to_number = "+13853816262"  # the twin's own line
    call_sid = "CA-ledger-test-0001"


S = FakeSession()
MSG = (
    "Sam Ellery called about S.C.R. 3 and the AI education policy, "
    "and he would like a call back at this number."
)
DRIFTED = (
    "Sam Ellery called about S.C.R. 3 and the AI education policy, "
    "and she would like a call back at this number please."
)

# 1. First save ------------------------------------------------------------
res = phonemsg.save_message(S, "Sam Ellery", MSG, callback_number="+18015550142")
check("first save ok", res.get("ok") is True and res.get("saved") is True)
first_id = res.get("id")
records = [r for r in phonemsg._read_all_records() if r.get("kind") != "field_report"]
check("one record after first save", len(records) == 1)

# 2. Exact repeat ----------------------------------------------------------
res = phonemsg.save_message(S, "Sam Ellery", MSG, callback_number="+18015550142")
check("exact repeat already_saved", res.get("already_saved") is True)
records = [r for r in phonemsg._read_all_records() if r.get("kind") != "field_report"]
check("still one record after exact repeat", len(records) == 1)

# 3. Drifted repeat --------------------------------------------------------
res = phonemsg.save_message(S, "Sam Ellery", DRIFTED, callback_number="+18015550142")
check("drifted repeat already_saved", res.get("already_saved") is True)
records = [r for r in phonemsg._read_all_records() if r.get("kind") != "field_report"]
check("still one record after drifted repeat", len(records) == 1)

# 4. Callback correction ---------------------------------------------------
res = phonemsg.save_message(S, "Sam Ellery", MSG, callback_number="+18015559999")
check("correction updated", res.get("updated") is True)
check("correction flagged", res.get("callback_corrected") is True)
check("correction keeps the record id", res.get("id") == first_id)
records = [r for r in phonemsg._read_all_records() if r.get("kind") != "field_report"]
check("still one record after correction", len(records) == 1)
if records:
    check(
        "record carries the corrected number",
        records[0].get("callback_number") == "+18015559999",
    )
    check("record counts the update", records[0].get("updates") == 1)

# 5. The twin's own number as callback -------------------------------------
S2 = FakeSession()
S2.call_sid = "CA-ledger-test-0002"
res = phonemsg.save_message(
    S2, "Sam Ellery", "A different caller entirely, about the dashboard.",
    callback_number="+13853816262",
)
check("twin-number save itself ok", res.get("ok") is True)
rec2 = [r for r in phonemsg._read_all_records() if r.get("call_sid") == S2.call_sid]
check(
    "twin's own number dropped as callback",
    bool(rec2) and rec2[0].get("callback_number") == "",
)

# 6. A genuinely different second message ----------------------------------
res = phonemsg.save_message(
    S,
    "Sam Ellery",
    "Also tell Steve the interns briefing moved to Thursday morning "
    "and the room changed to the senate building.",
    callback_number="+18015559999",
)
check("different message saves", res.get("ok") is True and res.get("saved") is True)
records = [
    r
    for r in phonemsg._read_all_records()
    if r.get("kind") != "field_report" and r.get("call_sid") == S.call_sid
]
check("two records for two dictations", len(records) == 2)

# 7. execute_save wording for an update ------------------------------------
out = json.loads(
    phonemsg.execute_save(
        S,
        {
            "caller_name": "Sam Ellery",
            "message": MSG,
            "callback_number": "+18015558888",
        },
    )
)
check("execute_save reports the update", out.get("updated") is True)
check(
    "execute_save note says updated in place",
    "UPDATED in place" in (out.get("note") or ""),
)

print()
if failures:
    print(f"{len(failures)} FAILURE(S)")
    sys.exit(1)
print("all save-ledger checks passed")
