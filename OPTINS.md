# The text opt-in list — how it works and how it is enforced

Jessie's phone twin may text Mount Olympus links to people — but
only to people who have explicitly opted in, and the consent check
lives in code (`texting.py`), never in the model's judgment. This
file is the human-readable record of the mechanism. The machine
record is `optins.json` (the seed, in this repo) plus the relay's
live store (see below).

## Why the list exists

US messaging rules (A2P 10DLC / TCPA consent) require prior,
express consent before a service texts someone. Jessie's line is a
Twilio number, so the rule is simple and absolute: **no consent on
record, no text — to anyone, ever.** Every text the twin sends also
carries "Reply STOP to end," and an opt-out is honored by removing
the number from the list.

## How someone gets on the list

There is exactly one door, by design:

1. The person emails **jessie@muse.ai** with their **mobile number
   in the body** of the email. That is the whole opt-in: no web
   form, no verbal yes on a call, no "Steve said it was fine."
2. The main Jessie (Steve's assistant, not the phone twin) reads
   and verifies each consent email — sender, number, intent.
3. Only then is the number added, through the relay's
   token-protected `POST /optins` endpoint. The entry lands in the
   live store immediately; no redeploy is needed, and the twin's
   next check sees it.

## Where the list lives

- **Live store:** `optins.jsonl` on the relay's Fly volume
  (`/data/optins.jsonl`; path overridable with the `OPTINS_FILE`
  env var). Entries added via `POST /optins` go here.
- **Seed:** `optins.json` in this repo. Its entries always count.
- `texting.list_optins()` merges the two (store wins on duplicates)
  and normalizes every number to canonical `+1` form, so
  "801 707 9100", "(801) 707-9100" and "+18017079100" are the same
  person. The list is re-read on **every** check — nothing is
  cached — so additions and removals take effect on the next call.

## How the check is enforced (the Dec 8, 2026 gate)

All checks run through `texting.check_optin(number, context)`,
which returns a verdict and **logs it** — one line in
`optin-checks.jsonl` beside the store, plus a flushed line in the
host logs. A check that leaves no trace is a check that can't be
audited.

1. **At call setup (deterministic, every call).** When a
   ConversationRelay session connects, `brain.Session.setup` checks
   the other party's number — the caller on an inbound call, the
   dialed number on an outbound call — before the model says a
   word. The verdict rides on the session and is stated in the
   twin's system prompt as a code-computed fact (the same pattern
   as the date line), so she starts every call already knowing
   whether the person she's talking to may be texted. Before this
   gate existed, whether the list was consulted at all depended on
   the model choosing to call the send tool; that was the hole
   behind Steve's "she doesn't always check" complaint.
2. **Again at send time.** `send_link_text` re-checks the exact
   destination number in code before any network call, and refuses
   (error `not_opted_in`, no Twilio request attempted) when the
   number isn't listed. Only the approved links can be sent, and
   every send outcome — sent or refused — is appended to
   `text-sends.jsonl`.

The model can ask for a text; it cannot grant one. Consent is
decided by the list, in code, twice.

## The current list

One entry:

| Name | Number | Consented | Record |
|---|---|---|---|
| Steve Jepperson | +18017079100 | 2026-11-20 | Five consent emails on record — one on Nov 20, 2026 and four on Dec 5, 2026 — sent from Steve's three addresses (plato@mtolympusproject.org, jeppersons@msn.com, jeppersons@gmail.com), each naming this number. |

Growing the list means more verified consent emails through the
one door above — never a hand-edit of the store, and never a
number taken from a call.
