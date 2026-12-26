"""Local tests for the call logger (callog.py, brain 2026-12-25.3).

Run:  python3 test_callog.py
No network. Proves:
1. Verdict, turn, and action events land as JSON lines in
   call-log.jsonl beside the (sandboxed) message store, keyed by
   call sid, with the verdict's source stated.
2. scan_spoken_urls maps sanctioned spoken addresses to their
   LINKS keys, flags an invented project address (the Round 3
   defect) with key None, leaves verified lookup domains
   (le.utah.gov) alone, and flags a spoken NotebookLM address.
3. file_field_report writes a kind="field_report" record into the
   message store in phonemsg's shape — visible to read_messages,
   invisible to caller recall.
"""

import json
import os
import sys
import tempfile

for name in ("MESSAGE_SINK_URL", "MESSAGE_SINK_TOKEN", "OPENAI_API_KEY"):
    os.environ.pop(name, None)

tmp = tempfile.mkdtemp(prefix="callog-test-")
os.environ["PHONE_MSG_FILE"] = os.path.join(tmp, "phone-messages.jsonl")

import callog  # noqa: E402
import phonemsg  # noqa: E402

failures = []


def check(label, condition):
    print(("PASS" if condition else "FAIL"), "-", label)
    if not condition:
        failures.append(label)


class FakeSession:
    from_number = "+18015550142"
    to_number = "+13853816262"
    call_sid = "CA-callog-test-0001"
    caller_optin = {
        "number": "+18015550142",
        "opted_in": True,
        "name": "Sam Ellery",
        "context": "call-setup",
    }


S = FakeSession()

# 1. Events land in call-log.jsonl -----------------------------------------
callog.log_verdict(S)
callog.log_turn(S, "caller", "Can you text me the comic?")
callog.log_action(
    S, "send_link_text", "executed",
    "opt-in gate (session-setup verdict) + send ledger", link="comic",
)
callog.log_issue(S, "a question the notebook record does not cover (topic land_use)")

check("log path is beside the store", callog.log_path().startswith(tmp))
lines = []
with open(callog.log_path(), encoding="utf-8") as fh:
    for ln in fh:
        if ln.strip():
            lines.append(json.loads(ln))
check("four log lines written", len(lines) == 4)
events = {ln["event"] for ln in lines}
check(
    "verdict/turn/action/issue events present",
    events == {"verdict", "turn", "action", "issue"},
)
verdict_line = next(ln for ln in lines if ln["event"] == "verdict")
check(
    "verdict carries its source",
    verdict_line.get("source", "").startswith("session-setup"),
)
check(
    "verdict carries the verdict",
    verdict_line.get("verdict", {}).get("opted_in") is True,
)
check(
    "lines keyed by call sid",
    all(ln.get("call_sid") == S.call_sid for ln in lines),
)
action_line = next(ln for ln in lines if ln["event"] == "action")
check(
    "action carries outcome, rule, link",
    action_line.get("outcome") == "executed"
    and "opt-in gate" in action_line.get("rule", "")
    and action_line.get("link") == "comic",
)

# 2. Spoken-address scan ----------------------------------------------------
scan = dict()
for raw, key in callog.scan_spoken_urls(
    "The land use page is mtolympusproject.org/utah-land-use/ and "
    "the comic is at mtolympusproject.org/letters-and-numbers/."
):
    scan[raw] = key
check("table address maps to its key", scan.get("mtolympusproject.org/utah-land-use/") == "land_use")
check("comic address maps to its key", scan.get("mtolympusproject.org/letters-and-numbers/") == "comic")

bad = callog.scan_spoken_urls("Try mtolympusproject.org/land-use/ instead.")
check(
    "invented address flagged with no key",
    len(bad) == 1 and bad[0][1] is None,
)
bare = callog.scan_spoken_urls("The site is mtolympusproject.org.")
check("bare domain maps to website", len(bare) == 1 and bare[0][1] == "website")
dash = callog.scan_spoken_urls("The dashboard is at karellen.mtolympusproject.org.")
check("dashboard maps to its key", len(dash) == 1 and dash[0][1] == "dashboard")
acon = callog.scan_spoken_urls("See mtolympusproject.org/ai-constitution/.")
check(
    "spoken-only page recognized",
    len(acon) == 1 and acon[0][1] == "spoken-only",
)
nb = callog.scan_spoken_urls(
    "The notebook is notebook.google.com/notebook/3a9baab2-8972-40cc-834e-ec4a5161d8e2."
)
check("spoken notebook address flagged", len(nb) == 1 and nb[0][1] is None)
bill = callog.scan_spoken_urls(
    "The bill page is le.utah.gov/~2027/bills/static/HB0102.htm."
)
check("lookup domains are not policed", bill == [])

# 3. Automatic field reports -------------------------------------------------
rec = callog.file_field_report(
    S,
    "the caller asked for a link by text",
    "a repeat send of 'comic' was attempted on this call",
    "the session send ledger blocked it; no second text went out",
)
check("field report written", rec is not None and rec.get("kind") == "field_report")
check("field report source is automatic", rec.get("source") == "auto-field-report")
msgs = phonemsg.read_messages()
check(
    "field report surfaces in the message feed",
    any(m.get("id") == rec["id"] for m in msgs),
)
recall = phonemsg.messages_for_number("+18015550142")
check(
    "recall never returns a field report",
    all(m.get("message", "") != rec["message"] for m in recall),
)

print()
if failures:
    print(f"{len(failures)} FAILURE(S)")
    sys.exit(1)
print("all callog checks passed")
