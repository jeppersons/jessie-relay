# Next relay build — queued changes

Queued for the next brain build after 2026-12-27.1. Deploy route unchanged: Steve pulls/tests/deploys from Castalia via PULL-TEST-DEPLOY.cmd (Python there is `py`).

## 1. Log every call (Steve, Dec 28, 2026 — his explicit yes)
Problem, in Steve's words: he called the twin, asked a question, got an answer, left no message — and the call was invisible afterward ("I just called, why don't you see it?"). The message store only records calls that leave something behind (a taken message, an inbound text, a field report).

Change: on every answered call, when the call ends, write one call-log record to the same store the watch reads:
- `ts` — call end time (existing format)
- `caller_number`, `caller_name` if known
- `duration` — seconds
- `source`: `"call-log"`
- `message`: a plain line, e.g. "Call — no message left." (If the call also produced a message or field report, those records stay as they are; the call-log record still files.)

Effect: the 15-minute closure watch reads this store, so a bare call-log record surfaces to Steve like any other record — which is the point. No change to message-taking, opt-ins, or link rules.

## 2. Welcome link wiring (queued Dec 27, 2026)
Add https://mtolympusproject.org/welcome/ to the twin's LINKS and OPEN_LINKS (open link #6, permission-slip class — textable without prior opt-in). Page stays unpromoted.
