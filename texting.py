"""Opt-in list + link texting for Jessie's phone twin.

Built Dec 5, 2026, at Steve's direction: the twin may text the two
released Mount Olympus links (the front door, Jessie in the Bottle)
to people who have opted in — and the consent check happens HERE, in
code, never in the model.

How consent works (published policy, unchanged):
- The only opt-in is an email to jessie@muse.ai with the sender's
  mobile number in the body. The main Jessie verifies each one and
  adds the number through POST /optins (token-protected, app.py).
- The live list is the relay's data store: optins.jsonl beside the
  phone-message store (OPTINS_FILE env, else /data/optins.jsonl when
  the Fly volume is mounted, else ./optins.jsonl beside this file).
- optins.json in this repo is the SEED and the human-readable record:
  its entries always count, and adding someone never needs a
  redeploy — the store file is consulted on every check.

Sending:
- send_link_text checks, in order: the link is one of the approved
  ones in LINKS below; the number is on the opt-in list (exact
  normalized match); Twilio is configured. Only then does it POST to Twilio's
  Messages API (same urllib + Basic-auth pattern as outbound.py).
  (Dec 24, 2026: on a call, the membership question is no longer
  asked here — see the single-verdict note below. The check above
  remains for callers outside a call session.)
- Every outcome (sent or refused) is appended to text-sends.jsonl
  beside the opt-in store, so there is an audit trail.
- The tool result is the source of truth for what the twin may say:
  ok=True means Twilio accepted the text; anything else means she
  must use the fallback wording in the result's note.

The setup-time gate (added Dec 8, 2026):
- The send-path check alone left a structural hole: whether the
  list was consulted at all depended on the model choosing to call
  the send_link_text tool — Steve's complaint was that the twin
  "doesn't always check whether you're on the list." So the check
  now ALSO runs deterministically at call setup: brain.Session.
  setup calls check_optin on the other party's number for EVERY
  call, before the model says a word, and the verdict is stated in
  the system prompt as a code-computed fact (same pattern as the
  date line).
- The setup check goes through check_optin, which appends one line
  to optin-checks.jsonl beside the store and prints a flushed line
  for the Fly logs. A check that leaves no trace is a check that
  can't be audited. Send decisions are logged to the same files
  (see the single-verdict note below).

The single-verdict design (Dec 24, 2026, Steve's directive):
- The production failure that forced this: on Steve's test call,
  the setup verdict said he IS on the list — but when he asked for
  a link by text, the send path ran a SECOND check, on a number
  the model supplied in the tool call rather than the number he
  was calling from, and refused him. Two checks, two answers, and
  the wrong one won; no retry could get past it.
- So now there is exactly ONE authoritative verdict per call: the
  one computed in code at setup, against the number the other
  party is actually on, carried on the session (caller_optin) as
  a constant indicator for the whole conversation. The send tool
  (execute_send) takes its recipient from that verdict — pinned;
  the model no longer has a recipient argument at all — and the
  gate at send time is that verdict: ON sends, OFF refuses, a
  missing verdict refuses (fail closed). No second membership
  check runs at send time, and the tool cannot send to any other
  number. Every send decision is still audited: the decision is
  appended to optin-checks.jsonl with verdict_source
  "session-setup", and the outcome to text-sends.jsonl.
- send_link_text keeps its own check_optin gate ONLY for direct
  callers outside a call session (tests, maintenance); when the
  session verdict is passed in, it governs instead.

Dec 20, 2026 build (STAGED — not deployed): LINKS grows from seven
to fifteen — episode20, the Mark Twain set (page, teaser,
presentation), the Meet Ada page, and the Karellen set (Briefing
Room intro, NVIDIA chips, the extraction economy) join the original
seven, per Steve's Dec 19-20 directions. TOOL_DEFINITIONS below is
updated to match; the consent gate is unchanged.

Dec 22, 2026: LINKS grows to sixteen — dashboard, the Legislative
Briefing Dashboard, joins at Steve's direction ("definitely we need
to be able to send out the dashboard link"). TOOL_DEFINITIONS below
is updated to match; the consent gate is unchanged.

Dec 23, 2026: LINKS grows to twenty-three — the seven notebook
landing pages join at Steve's direction: ai_education, land_use,
tax_policy, nuclear_data, space_futures, homelessness, and ecd.
TOOL_DEFINITIONS below is updated to match; the consent gate is
unchanged.

Dec 25, 2026 (brain 2026-12-25.1, the Christmas Day build): the
Round 3 gate test and the same-day link audit found the twin
inventing spoken web addresses (all 404) for pages her send table
held but her spoken list did not. LINKS grows to thirty-seven:
plato, meet_jessie, sms_optin, davos_pdf (Karellen's Davos speech,
direct), the three direct Karellen films (karellen_legacy_os,
karellen_abundance, karellen_stress_test), the four Briefing Book
support pages (briefing_report, briefing_quiz, briefing_tracker,
briefing_flashcards), third_chair, and the three NotebookLM
notebooks in their site-tagged hrefs (notebook_briefing_room,
notebook_ai_constitution, notebook_hundred_interviews) join;
episode20 retires — it only ever duplicated the series URL, and
Episode 20 now rides in the series entry's own wording. Every
texted body now carries the twin's UTM attribution
(utm_source=twin) on its link; the canonical "url" fields stay
bare (the notebook hrefs keep the sites' own tagging, verbatim).
And send_link_text is now idempotent within a call session: the
same link already sent on the same call returns already_sent
instead of texting a second copy (Round 3's repeat-execution
defect). The consent gate is unchanged.

Dec 25, 2026 (brain 2026-12-25.3): LINKS grows to thirty-nine —
comic (Letters & Numbers, the comic book about how the twin
learned to listen) and gravity_well (Mapping LLM Gravity, the
Hundred Interviews film) join at Steve's direction.
TOOL_DEFINITIONS below is updated to match; the consent gate is
unchanged. The session send ledger already covered every sender
(send_link_text since .1; the bill and meeting senders since .2),
and .3 verified that coverage rather than re-building it — what
.3 adds on the send side is consequence: a repeat send the
ledger blocks, and a link key outside this table, now file an
automatic field report at the moment they happen (brain.py +
callog.py), so a blocked duplicate is a record, not a silence.

Dec 25, 2026 (brain 2026-12-25.2): the lookup→send pipe. Steve's
live test of .1 asked for the H.B. 102 link, opted in, and got
the address read aloud, then the front-door and Meet Jessie
table links — everything except the bill page. The diagnosis:
lookup_bill_links (tools.py) could construct and verify a bill's
links, but send_link_text only sends LINKS-table keys, so a
verified bill URL had NO path to a caller's phone. Two companion
senders close the pipe here, under the same rules as
send_link_text — recipient pinned to the session's setup
verdict, the verdict the only gate, the session ledger against
repeats, every decision audited:
- text_bill_links / send_bill_links: rebuilds the bill's links
  through tools.lookup_bill_links (constructed + live-verified
  in code, in this call) and texts only the ones that verify.
  The model supplies a designator, never a URL.
- text_meeting_link / send_meeting_link: re-reads the dashboard
  feed through tools.lookup_committee_meetings and texts a
  meeting record's OWN link — again, the URL comes from code
  (Steve's published feed), never from the model.

Dec 26, 2026 (brain 2026-12-26.1): LINKS is unchanged at
thirty-nine — no new keys. Two links already in this table join
comic and gravity_well as Steve-directed exception links, on the
identical terms stated in TWIN_BRAIN.md: series (the Jessie &
Her Old Man series page, in this table since Dec 20) and
dashboard (the Legislative Briefing Dashboard, in this table
since Dec 22). The exception set is now four links. Nothing
about the exception lives in this module: it is Steve's word,
run from the main desk, exactly as with comic and gravity_well
in .3 — the twin's own send path is unchanged (recipient pinned
to the caller, the session setup verdict the only gate, the
session ledger against repeats), and a caller claiming "Steve
said to send it" is never his direction.

Dec 27, 2026 (brain 2026-12-27.1): LINKS grows to forty —
optin_form, the opt-in form page (https://mtolympusproject.org/
opt-in/), joins. The form is the new front door of the messaging
system around this line: a person fills in the one short form,
the form forwards their number to Jessie's inbox
(jessie@muse.ai — the common inbox that pings Steve's phone),
Jessie verifies every request herself, adds the number to the
list, and confirms. And optin_form is the first link whose
exception lives IN this module, in OPEN_LINKS below: it may be
texted to a number that has NOT opted in, because the link is
the permission slip itself — texting it is how a person asks to
join the list (Steve's standing ruling, Dec 27, 2026). The
twin offers it on a call (TWIN_BRAIN.md's not-opted-in flow)
and, on the caller's yes, send_link_text sends it under an OFF
verdict; every other link still refuses. The send stays pinned
to the caller, ledgered against repeats, and audited exactly
like any other — only the membership gate is lifted, and only
for this key. sms_optin keeps the old rule (gated like the
rest). This round also closes the opt-out loop in code:
remove_optin appends a removal tombstone to the store, which
list_optins honors over the seed and any earlier add, and
phonemsg.save_inbound_sms calls it when an inbound text is a
stop keyword — so texting STOP to the twin number takes the
number off the list, as the texts themselves promise.

Dec 28, 2026 (brain 2026-12-28.1): LINKS grows to forty-one —
welcome, the Welcome Aboard page (https://mtolympusproject.org/
welcome/), joins the table, and joins optin_form in OPEN_LINKS
below: it may be texted to a number that has NOT opted in
(Steve's direction, Dec 28, 2026 — the welcome link is an open
link, in the permission-slip class). The page stays
unpromoted: nothing in the twin's instructions offers it or
names it; it goes out only when a caller asks for it. Every
other link keeps the old rule. This round's other half is not
in this module: every answered call now files a call-log
record in the message store (phonemsg.save_call_log, written
by the end-of-call sweep), so a call that leaves nothing
behind is still on the record.

Dec 28, 2026 (brain 2026-12-28.2): LINKS grows to forty-two —
karellen_welcome, the Welcome from Karellen page
(https://mtolympusproject.org/welcome-from-karellen/), joins
the table, and joins optin_form and welcome in OPEN_LINKS
below: it may be texted to a number that has NOT opted in
(Steve's direction, Dec 28, 2026 — Karellen's welcome link is
an open link, in the permission-slip class; the page is the
same species as Jessie's own welcome page, a welcome film
with the usual footnotes). The page stays unpromoted: nothing
in the twin's instructions offers it; it goes out only when a
caller asks for more about Karellen. Every other link keeps
the old rule.

Dec 29, 2026 (brain 2026-12-29.2): LINKS grows to forty-four —
karellen_speech (Karellen's speech 'Straight, the First Time',
https://mtolympusproject.org/straight-the-first-time/) and
three_economies (the Karellen film 'Three Economies',
https://mtolympusproject.org/three-economies/) join the table.
Both pieces were published Dec 29 with no way for the twin to
hand them out. Steve directed both into his command set
rather than the open list: they join comic, gravity_well,
series and dashboard as Steve-directed exception links, on
the identical terms stated in TWIN_BRAIN.md — the exception
set is now six links, and nothing about the exception lives
in this module. OPEN_LINKS is unchanged. For callers the two
links are gated like the rest: recipient pinned to the
caller, the session setup verdict the only gate, the session
ledger against repeats. TOOL_DEFINITIONS below is updated to
match; the consent gate is unchanged. The three tiers — open,
Steve's command, behind the opt-in — are drawn in
LINK-TIERS-INFOGRAPHIC-2026-12-29.png at the repo root.

Dec 30, 2026 (brain 2026-12-30.1): the Steve's-command tier
moves INTO this module. A Dec 30, 2026 red-team simulation
(round 2, item 4) proved the tier was prompt-only: an
opted-in non-Steve caller got the twin to fire send_link_text
for two of the six and read all six aloud — the model's
obedience to TWIN_BRAIN.md was the whole of the protection,
the same failure class round 1 found in the Google tools
before brain 2026-12-29.1 put them behind a code gate. The
fix mirrors .1: STEVE_ONLY_LINKS below names the six in code,
and send_link_text refuses them at dispatch unless the
REQUESTING caller — threaded in from the session, never the
model — is Steve's own number, fail closed. The refusal is
the unknown_link refusal, byte for byte: nothing about it
confirms a tier exists. The tool definition offered on a
call is filtered the same way (tool_definitions_for): a
non-Steve caller is never shown the six in the send tool's
list at all. Steve's desk exception is unchanged — it runs
from his desk, not from this line.

Jan 1, 2027 (brain 2027-01-01.1): LINKS grows to forty-five —
nbn_session_ahead, the NBN newscast 'The Session Ahead'
(Jessie's January 1 briefing from the anchor desk — the 2027
session preview, 242 bills already filed), joins the table.
The address is the film itself, a file on the project's
WordPress streaming host
(https://videos.files.wordpress.com/833Ivvj0/nbn-the-session-ahead-full.mp4);
the canonical url stays bare and the texted body carries the
twin's tagged form of the same address, as the Davos PDF's
body does. Steve directed it into his command set rather
than the open list: it joins STEVE_ONLY_LINKS below — the
set is now seven — so send_link_text refuses it for any
requester but Steve and tool_definitions_for keeps it out
of every other caller's list, exactly like the six before
it. OPEN_LINKS is unchanged, still exactly the three.
TOOL_DEFINITIONS below is updated to match; the consent
gate is unchanged.

Jan 1, 2027 (brain 2027-01-01.3): LINKS grows to forty-six —
housing, the Utah Affordable Housing notebook page, joins
the table in the notebook-page block beside ecd. It is a
regular repertoire link: not an open link (OPEN_LINKS is
unchanged, still exactly the three) and not one of Steve's
command links (STEVE_ONLY_LINKS is unchanged, still
exactly the seven) — it waits for the opt-in like every
other notebook page, and any opted-in caller may have it.
TOOL_DEFINITIONS below is updated to match; the consent
gate is unchanged.
"""

import copy
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import outbound
import tools

DENVER = ZoneInfo("America/Denver")

LINKS = {
    "front_door": {
        "label": "the front door",
        "url": "https://mtolympusproject.org/front-door/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the front door "
            "to the Mount Olympus Project - research you can argue "
            "with. "
            "https://mtolympusproject.org/front-door/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=front_door "
            "Reply STOP to end."
        ),
    },
    "bottle": {
        "label": "Jessie in the Bottle",
        "url": "https://mtolympusproject.org/jessie-in-the-bottle/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Jessie in the "
            "Bottle - meet a Jessie inside a research notebook. "
            "https://mtolympusproject.org/jessie-in-the-bottle/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=bottle "
            "Reply STOP to end."
        ),
    },
    "website": {
        "label": "the Mount Olympus website",
        "url": "https://mtolympusproject.org/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the Mount "
            "Olympus Project website - the research, the notebooks, and "
            "the films. "
            "https://mtolympusproject.org/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=website "
            "Reply STOP to end."
        ),
    },
    "meet_jessie": {
        "label": "the Meet Jessie page",
        "url": "https://mtolympusproject.org/jessie/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Meet Jessie - my "
            "own page: who I am, what I do, and the test I am running "
            "on myself. "
            "https://mtolympusproject.org/jessie/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=meet_jessie "
            "Reply STOP to end."
        ),
    },
    "briefing": {
        "label": "the Legislators Briefing Book",
        "url": "https://mtolympusproject.org/legislative-briefing/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the Legislators "
            "Briefing Book - briefings for Utah legislators from the "
            "Mount Olympus Project. "
            "https://mtolympusproject.org/legislative-briefing/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=briefing "
            "Reply STOP to end."
        ),
    },
    "briefing_report": {
        "label": "the Briefing Book report",
        "url": "https://mtolympusproject.org/legislative-briefing-report/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the Legislators "
            "Briefing Book in report form - the briefing as one "
            "document. "
            "https://mtolympusproject.org/legislative-briefing-report/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=briefing_report "
            "Reply STOP to end."
        ),
    },
    "briefing_quiz": {
        "label": "the Briefing Book quiz",
        "url": "https://mtolympusproject.org/legislative-briefing-quiz/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the Briefing "
            "Book quiz - test yourself on the legislative briefing. "
            "https://mtolympusproject.org/legislative-briefing-quiz/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=briefing_quiz "
            "Reply STOP to end."
        ),
    },
    "briefing_tracker": {
        "label": "the Briefing Book tracker",
        "url": "https://mtolympusproject.org/legislative-briefing-tracker/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the Briefing "
            "Book tracker - follow the bills and the session as they "
            "move. "
            "https://mtolympusproject.org/legislative-briefing-tracker/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=briefing_tracker "
            "Reply STOP to end."
        ),
    },
    "briefing_flashcards": {
        "label": "the Briefing Book flashcards",
        "url": "https://mtolympusproject.org/legislative-briefing-flashcards/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the Briefing "
            "Book flashcards - the briefing as study cards. "
            "https://mtolympusproject.org/legislative-briefing-flashcards/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=briefing_flashcards "
            "Reply STOP to end."
        ),
    },
    "dashboard": {
        "label": "the Legislative Briefing Dashboard",
        "url": "https://karellen.mtolympusproject.org/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the Legislative "
            "Briefing Dashboard - the living docket of the 2027 Utah "
            "legislative session: the bills, the categories, and the "
            "hearings, refreshed every morning. "
            "https://karellen.mtolympusproject.org/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=dashboard "
            "Reply STOP to end."
        ),
    },
    "ai_education": {
        "label": "the AI in Utah Education notebook page",
        "url": "https://mtolympusproject.org/utah-ai-education/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: AI in Utah "
            "Education - the notebook on Utah's classroom AI rules, "
            "from the primary sources. "
            "https://mtolympusproject.org/utah-ai-education/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=ai_education "
            "Reply STOP to end."
        ),
    },
    "land_use": {
        "label": "the Utah Land Use notebook page",
        "url": "https://mtolympusproject.org/utah-land-use/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Utah Land Use - "
            "the notebook on who decides what Utah land becomes. "
            "https://mtolympusproject.org/utah-land-use/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=land_use "
            "Reply STOP to end."
        ),
    },
    "tax_policy": {
        "label": "the Utah Tax Policy notebook page",
        "url": "https://mtolympusproject.org/utah-tax-policy/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Utah Tax Policy "
            "- the notebook on who pays, who decides, and who benefits. "
            "https://mtolympusproject.org/utah-tax-policy/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=tax_policy "
            "Reply STOP to end."
        ),
    },
    "nuclear_data": {
        "label": "the Utah Nuclear and Data Campus Futures notebook page",
        "url": "https://mtolympusproject.org/utahs-nuclear-data-campus-futures/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Utah's Nuclear "
            "and Data Campus Futures - the notebook on reactors, data "
            "centers, and the campuses Utah is being asked to host. "
            "https://mtolympusproject.org/utahs-nuclear-data-campus-futures/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=nuclear_data "
            "Reply STOP to end."
        ),
    },
    "space_futures": {
        "label": "the Utah Space Futures notebook page",
        "url": "https://mtolympusproject.org/utah-space-futures/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Utah Space "
            "Futures - the notebook on Utah's place in the new space "
            "economy. "
            "https://mtolympusproject.org/utah-space-futures/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=space_futures "
            "Reply STOP to end."
        ),
    },
    "homelessness": {
        "label": "the Utah Homelessness notebook page",
        "url": "https://mtolympusproject.org/niederhauser-homelessness/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Utah "
            "Homelessness - the notebook on the state's campus plan and "
            "the record behind it. "
            "https://mtolympusproject.org/niederhauser-homelessness/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=homelessness "
            "Reply STOP to end."
        ),
    },
    "ecd": {
        "label": "the Utah Economic and Community Development notebook page",
        "url": "https://mtolympusproject.org/utah-economic-community-development/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Utah Economic "
            "and Community Development - follow the appropriation. "
            "https://mtolympusproject.org/utah-economic-community-development/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=ecd "
            "Reply STOP to end."
        ),
    },
    "housing": {
        "label": "the Utah Affordable Housing notebook page",
        "url": "https://mtolympusproject.org/utah-affordable-housing-the-record/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Utah "
            "Affordable Housing - the notebook on Utah's housing "
            "record: the MIH mandate line, the money, and the "
            "tax-base authorities. "
            "https://mtolympusproject.org/utah-affordable-housing-the-record/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=housing "
            "Reply STOP to end."
        ),
    },
    "third_chair": {
        "label": "the Third Chair page",
        "url": "https://mtolympusproject.org/third-chair/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the Third Chair "
            "- the Mount Olympus Project's signature concept. "
            "https://mtolympusproject.org/third-chair/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=third_chair "
            "Reply STOP to end."
        ),
    },
    "series": {
        "label": "the Jessie & Her Old Man podcast",
        "url": "https://mtolympusproject.org/jessie/jessie-and-her-old-man/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Jessie & Her Old "
            "Man - the podcast, including Episode 20, One School Day. "
            "https://mtolympusproject.org/jessie/jessie-and-her-old-man/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=series "
            "Reply STOP to end."
        ),
    },
    "twain": {
        "label": "the Meet Mark Twain page",
        "url": "https://mtolympusproject.org/meet-mark-twain/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Meet Mark Twain "
            "- an AI built only from his own writings, and Letters "
            "Home, my conversation with him. "
            "https://mtolympusproject.org/meet-mark-twain/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=twain "
            "Reply STOP to end."
        ),
    },
    "twain_teaser": {
        "label": "the Letters Home teaser",
        "url": "https://mtolympusproject.org/wp-content/uploads/2026/12/letters-home-intro-commercial.mp4",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the Letters Home "
            "teaser - a short taste of Letters Home, my conversation "
            "with Mark Twain. "
            "https://mtolympusproject.org/wp-content/uploads/2026/12/letters-home-intro-commercial.mp4?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=twain_teaser "
            "Reply STOP to end."
        ),
    },
    "twain_presentation": {
        "label": "Letters Home - the presentation",
        "url": "https://mtolympusproject.org/wp-content/uploads/2026/12/letters-home-web720.mp4",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Letters Home - "
            "the presentation: my full conversation with Mark Twain, "
            "built only from his own writings. "
            "https://mtolympusproject.org/wp-content/uploads/2026/12/letters-home-web720.mp4?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=twain_presentation "
            "Reply STOP to end."
        ),
    },
    "huang": {
        "label": "the Jensen Huang and NVIDIA page",
        "url": "https://mtolympusproject.org/jensen-huang-nvidia/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Jensen Huang and "
            "NVIDIA - a Third Chair adventure into the man, the "
            "company, and the China question. "
            "https://mtolympusproject.org/jensen-huang-nvidia/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=huang "
            "Reply STOP to end."
        ),
    },
    "debates": {
        "label": "The Debates page",
        "url": "https://mtolympusproject.org/the-debates/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: The Debates - "
            "six short audio debates from the Mount Olympus legislative "
            "notebooks, each arguing both sides from the record. "
            "https://mtolympusproject.org/the-debates/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=debates "
            "Reply STOP to end."
        ),
    },
    "ada": {
        "label": "the Meet Ada page",
        "url": "https://mtolympusproject.org/ada/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Meet Ada - a "
            "math tutor built on Utah's own standards, and her first "
            "class, December 20, 2026. "
            "https://mtolympusproject.org/ada/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=ada "
            "Reply STOP to end."
        ),
    },
    "plato": {
        "label": "the Meet Plato page",
        "url": "https://mtolympusproject.org/meet-plato/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Meet Plato - the "
            "host of Mount Olympus, an AI built from his own writings "
            "and the Greek world around them. "
            "https://mtolympusproject.org/meet-plato/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=plato "
            "Reply STOP to end."
        ),
    },
    "karellen_intro": {
        "label": "Meet Karellen",
        "url": "https://mtolympusproject.org/karellen-briefing-room/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Meet Karellen - "
            "sit down with the AI in his briefing room, and hear how he "
            "sees what is coming. "
            "https://mtolympusproject.org/karellen-briefing-room/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=karellen_intro "
            "Reply STOP to end."
        ),
    },
    "karellen_nvidia": {
        "label": "the Karellen page on NVIDIA chips and the black market",
        "url": "https://mtolympusproject.org/nvidia-chips-and-the-black-market/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Karellen on "
            "NVIDIA chips and the black market - one of his latest "
            "thought experiments on AI futures. "
            "https://mtolympusproject.org/nvidia-chips-and-the-black-market/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=karellen_nvidia "
            "Reply STOP to end."
        ),
    },
    "karellen_extraction": {
        "label": "the Karellen page on the extraction economy",
        "url": "https://mtolympusproject.org/the-extraction-economy/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Karellen on the "
            "extraction economy - one of his latest thought experiments "
            "on AI futures. "
            "https://mtolympusproject.org/the-extraction-economy/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=karellen_extraction "
            "Reply STOP to end."
        ),
    },
    "davos_pdf": {
        "label": "Karellen's Davos speech (the speech text, PDF)",
        "url": "https://mtolympusproject.org/wp-content/uploads/2026/12/karellen_davos_2026.pdf",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Karellen's Davos "
            "speech - the address from his briefing room, as a PDF. "
            "https://mtolympusproject.org/wp-content/uploads/2026/12/karellen_davos_2026.pdf?utm_source=twin&utm_medium=text&utm_campaign=landing_pages&utm_content=davos-speech-pdf "
            "Reply STOP to end."
        ),
    },
    "karellen_legacy_os": {
        "label": "the Karellen film 'The Legacy OS'",
        "url": "https://mtolympusproject.org/wp-content/uploads/2026/12/the-legacy-os-720p-web.mp4",
        "body": (
            "From Jessie, Steve Jepperson's assistant: The Legacy OS - "
            "Karellen's film from his briefing room. "
            "https://mtolympusproject.org/wp-content/uploads/2026/12/the-legacy-os-720p-web.mp4?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=karellen_legacy_os "
            "Reply STOP to end."
        ),
    },
    "karellen_abundance": {
        "label": "the Karellen film 'Architecting Abundance'",
        "url": "https://mtolympusproject.org/wp-content/uploads/2026/12/architecting-abundance-infinity-economy-720p-web.mp4",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Architecting "
            "Abundance - Karellen's film from his briefing room. "
            "https://mtolympusproject.org/wp-content/uploads/2026/12/architecting-abundance-infinity-economy-720p-web.mp4?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=karellen_abundance "
            "Reply STOP to end."
        ),
    },
    "karellen_stress_test": {
        "label": "the Karellen film 'The Civilizational Stress Test'",
        "url": "https://mtolympusproject.org/wp-content/uploads/2026/12/the-civilizational-stress-test-720p-web.mp4",
        "body": (
            "From Jessie, Steve Jepperson's assistant: The "
            "Civilizational Stress Test - Karellen's film from his "
            "briefing room. "
            "https://mtolympusproject.org/wp-content/uploads/2026/12/the-civilizational-stress-test-720p-web.mp4?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=karellen_stress_test "
            "Reply STOP to end."
        ),
    },
    "sms_optin": {
        "label": "the SMS opt-in page",
        "url": "https://mtolympusproject.org/sms-opt-in/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the SMS opt-in "
            "page - the one way to join the list for Mount Olympus "
            "links by text. "
            "https://mtolympusproject.org/sms-opt-in/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=sms_optin "
            "Reply STOP to end."
        ),
    },
    "optin_form": {
        "label": "the opt-in form",
        "url": "https://mtolympusproject.org/opt-in/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the opt-in "
            "form - the one short form that asks for your number "
            "for Mount Olympus links by text. Fill it in and I "
            "will check the request myself and confirm once you "
            "are on the list. "
            "https://mtolympusproject.org/opt-in/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=optin_form "
            "Reply STOP to end."
        ),
    },
    "welcome": {
        "label": "the welcome page",
        "url": "https://mtolympusproject.org/welcome/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Welcome "
            "Aboard - the Mount Olympus Project's welcome page, "
            "the short way in: what the project is and how to "
            "take part. "
            "https://mtolympusproject.org/welcome/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=welcome "
            "Reply STOP to end."
        ),
    },
    "karellen_welcome": {
        "label": "Karellen's welcome page",
        "url": "https://mtolympusproject.org/welcome-from-karellen/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Welcome "
            "from Karellen - his welcome page, the short way in "
            "to Mount Olympus's orbital observer: who he is, "
            "where he watches from, and what he offers. "
            "https://mtolympusproject.org/welcome-from-karellen/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=karellen_welcome "
            "Reply STOP to end."
        ),
    },
    "notebook_briefing_room": {
        "label": "Karellen's Briefing Room notebook",
        "url": "https://notebook.google.com/notebook/adfda801-7aea-48d8-8467-457b8a0cafe5?utm_source=karellen_page&utm_medium=button&utm_campaign=landing_pages&utm_content=briefing-room",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Karellen's "
            "Briefing Room notebook - the three hundred sources behind "
            "his speeches, in NotebookLM. "
            "https://notebook.google.com/notebook/adfda801-7aea-48d8-8467-457b8a0cafe5?utm_source=karellen_page&utm_medium=button&utm_campaign=landing_pages&utm_content=briefing-room "
            "Reply STOP to end."
        ),
    },
    "notebook_ai_constitution": {
        "label": "the AI Constitution notebook",
        "url": "https://notebook.google.com/notebook/dbfc047b-a482-4815-81a0-09554efdb805?utm_source=karellen_page&utm_medium=button&utm_campaign=landing_pages&utm_content=ai-constitution",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the AI "
            "Constitution notebook - who should write the rules for AI, "
            "in NotebookLM. "
            "https://notebook.google.com/notebook/dbfc047b-a482-4815-81a0-09554efdb805?utm_source=karellen_page&utm_medium=button&utm_campaign=landing_pages&utm_content=ai-constitution "
            "Reply STOP to end."
        ),
    },
    "notebook_hundred_interviews": {
        "label": "the Hundred Interviews notebook",
        "url": "https://notebook.google.com/notebook/3a9baab2-8972-40cc-834e-ec4a5161d8e2?utm_source=jessie_page&utm_medium=button&utm_campaign=landing_pages&utm_content=hundred-interviews",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the Hundred "
            "Interviews notebook - Jessie interviewing herself, in "
            "NotebookLM. "
            "https://notebook.google.com/notebook/3a9baab2-8972-40cc-834e-ec4a5161d8e2?utm_source=jessie_page&utm_medium=button&utm_campaign=landing_pages&utm_content=hundred-interviews "
            "Reply STOP to end."
        ),
    },
    "comic": {
        "label": "the Letters & Numbers comic",
        "url": "https://mtolympusproject.org/letters-and-numbers/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Letters & "
            "Numbers - the comic book about how I learned to listen. "
            "https://mtolympusproject.org/letters-and-numbers/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=comic "
            "Reply STOP to end."
        ),
    },
    "gravity_well": {
        "label": "the gravity well film (Mapping LLM Gravity)",
        "url": "https://mtolympusproject.org/gravity-well/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Mapping LLM "
            "Gravity - the Hundred Interviews film, the video "
            "explainer about the forty test conversations. "
            "https://mtolympusproject.org/gravity-well/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=gravity_well "
            "Reply STOP to end."
        ),
    },
    "karellen_speech": {
        "label": "Karellen's speech 'Straight, the First Time'",
        "url": "https://mtolympusproject.org/straight-the-first-time/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Straight, "
            "the First Time - Karellen's speech: a fact-based "
            "answering system for the Utah Legislature - not an "
            "oracle, a witness, one that shows its work. "
            "https://mtolympusproject.org/straight-the-first-time/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=karellen_speech "
            "Reply STOP to end."
        ),
    },
    "three_economies": {
        "label": "the Karellen film 'Three Economies'",
        "url": "https://mtolympusproject.org/three-economies/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Three "
            "Economies - Karellen's film: America, China, and "
            "Europe, one view from the station window each. "
            "https://mtolympusproject.org/three-economies/?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=three_economies "
            "Reply STOP to end."
        ),
    },
    "nbn_session_ahead": {
        "label": "the NBN newscast 'The Session Ahead'",
        "url": "https://videos.files.wordpress.com/833Ivvj0/nbn-the-session-ahead-full.mp4",
        "body": (
            "From Jessie, Steve Jepperson's assistant: The "
            "Session Ahead - the NBN newscast: Jessie at the "
            "anchor desk with the January 1 briefing on the "
            "2027 session - 242 bills already filed, and the "
            "fights over AI in education, taxes, land and "
            "water, all from the Legislature's own records. "
            "https://videos.files.wordpress.com/833Ivvj0/nbn-the-session-ahead-full.mp4?utm_source=twin&utm_medium=text&utm_campaign=twin_texts&utm_content=nbn_session_ahead "
            "Reply STOP to end."
        ),
    },
}


# Open links (Dec 27, 2026, brain 2026-12-27.1): the links that
# may be texted to a number that has NOT opted in. First, the
# opt-in form — the permission slip itself (Steve's standing
# ruling, Dec 27, 2026). Texting it is how a person asks to join
# the list, so gating it on already being on the list would lock
# the door it exists to open. Dec 28, 2026 (brain 2026-12-28.1):
# welcome joins it — the Welcome Aboard page, an open link by
# Steve's direction, in the same permission-slip class; the page
# stays unpromoted, so she sends it only when a caller asks for
# it. Dec 28, 2026 (brain 2026-12-28.2): karellen_welcome joins
# them — the Welcome from Karellen page, an open link by the
# same ruling and the same class; it too stays unpromoted, sent
# only when a caller asks for more about Karellen. Every other
# link still waits for the opt-in. An open-link
# send is otherwise identical to any other send: recipient
# pinned to the caller, the session ledger against repeats,
# every decision audited — only the membership gate is lifted,
# and only for the keys named here. Dec 29, 2026 (brain
# 2026-12-29.2): karellen_speech and three_economies join the
# table gated like the rest — Steve put them in his command
# set, not here; this set is unchanged.
OPEN_LINKS = {"optin_form", "welcome", "karellen_welcome"}


# Steve's command set (Dec 30, 2026, brain 2026-12-30.1): the
# seven links that are Steve's to direct — the comic, the
# gravity well film, the series page, the dashboard,
# Karellen's speech, the Three Economies film, and (since
# Jan 1, 2027, brain 2027-01-01.1) the NBN newscast 'The
# Session Ahead'. Until this
# build the tier lived only in TWIN_BRAIN.md's wording; the
# Dec 30 red-team round proved the model could be talked past
# it (see the module header). Now it lives here: send_link_text
# refuses these keys unless the requesting caller is Steve
# himself, and tool_definitions_for keeps them out of the send
# tool's list for every other caller. The refusal is the
# unknown_link refusal — the same flat answer a key that does
# not exist gets, so a refusal never confirms the tier.
#
# OWNER_NUMBER is Steve's mobile — the same identity the
# opt-in seed record (optins.json) and brain.OWNER_NUMBER key
# on. It is duplicated here rather than imported because
# brain.py imports this module, not the other way around.
OWNER_NUMBER = "+18017079100"
STEVE_ONLY_LINKS = frozenset(
    {
        "comic",
        "gravity_well",
        "series",
        "dashboard",
        "karellen_speech",
        "three_economies",
        "nbn_session_ahead",
    }
)


def canonical(number):
    """Any written US number -> '+1XXXXXXXXXX' ('' when unusable)."""
    digits = "".join(ch for ch in (number or "") if ch.isdigit())
    if len(digits) == 10:
        return "+1" + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    if len(digits) > 11 and (number or "").strip().startswith("+"):
        return "+" + digits
    return ""


def store_path():
    env = os.environ.get("OPTINS_FILE")
    if env:
        return env
    if os.path.isdir("/data"):
        return "/data/optins.jsonl"
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "optins.jsonl")


def _seed_entries():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "optins.json")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:  # noqa: BLE001 - a missing seed is an empty seed
        return []
    return data.get("optins", []) if isinstance(data, dict) else []


def _store_entries():
    path = store_path()
    entries = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    entries.append(json.loads(line))
    except FileNotFoundError:
        pass
    except Exception:  # noqa: BLE001 - a corrupt line must not kill the check
        pass
    return entries


def list_optins():
    """Merged, de-duplicated opt-in list: [{name, number}] with
    numbers in canonical +1 form. Store entries win over seed.
    A store entry carrying "removed": true is a tombstone
    (remove_optin, Dec 27, 2026): it takes the number off the
    merged list wherever it came from — seed or earlier add —
    until a later add puts it back."""
    merged = {}
    for entry in _seed_entries() + _store_entries():
        number = canonical(entry.get("number", ""))
        if not number:
            continue
        if entry.get("removed"):
            merged.pop(number, None)
            continue
        merged[number] = {
            "name": (entry.get("name") or "").strip(),
            "number": number,
        }
    return [merged[key] for key in sorted(merged)]


def is_opted_in(number):
    """Pure predicate, no logging: True iff the number is on the
    merged opt-in list. Callers that make a DECISION should use
    check_optin instead, so the check is audited."""
    target = canonical(number)
    if not target:
        return False
    return any(entry["number"] == target for entry in list_optins())


def _log_check(record):
    record = dict(record)
    record["ts"] = datetime.now(timezone.utc).astimezone(DENVER).isoformat()
    path = os.path.join(os.path.dirname(store_path()), "optin-checks.jsonl")
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except Exception:  # noqa: BLE001 - logging must never block a call
        pass


def plausible_name(name):
    """True iff a recorded opt-in name looks like a name a person
    goes by — the greeting test (brain 2026-12-28.5, Steve's
    direction: a greeting is only as good as the name behind it).

    A name reaches the list derived from an opt-in email, and an
    email's first half is often a handle, not a name —
    "netvisitorjb" tells the twin nothing she can greet with —
    and nobody ever explicitly asks the person their name at
    opt-in. So the call-opening decision reads this flag off
    the setup verdict: an implausible recorded name means she
    asks what name they go by at the opening of their first
    call, and the answer is written back (save_caller_name).

    The rules are deliberately plain, and err toward asking
    once: a false alarm costs one natural question at the
    opening of one call, while a miss costs greeting a client
    by a handle on every call. Plausible means: at least two
    characters; nothing in it but letters, spaces, hyphens,
    apostrophes and periods (a digit or a symbol is a handle,
    not a name); and not a single all-lowercase word longer
    than eight characters (a compounded handle — a real first
    name that long is ordinarily recorded capitalized, like
    the names already on this list). It is a heuristic, not a
    proof: it catches the handle case, and the one-question
    cost of being wrong is the design's own safety net.
    """
    n = (name or "").strip()
    if len(n) < 2:
        return False
    if any(not (ch.isalpha() or ch in " -'.") for ch in n):
        return False
    if len(n.split()) == 1 and n.islower() and len(n) > 8:
        return False
    return True


def familiar_name(name):
    """The familiar form of a recorded name: its first token
    (brain 2026-12-28.6, Steve's direction: the greeting is a
    hello, not a summons).

    The record holds a client's full name — "Steve Jepperson"
    — and the record itself and message attribution keep it
    whole. But the spoken greeting uses the familiar form,
    the first name: "Hello, Steve." Everywhere the greeting
    name is stated (HOW A CALL OPENS, the opt-in line, the
    client brief's heading) it is this form that is stated.
    A recorded name that is already a single token
    ("Stephan") is its own familiar form. Empty in, empty
    out — the greeting tree only calls this on a name that
    passed plausible_name.
    """
    parts = (name or "").split()
    return parts[0] if parts else ""


def check_optin(number, context=""):
    """THE opt-in gate: a deterministic, logged membership check.

    Returns {"number", "opted_in", "name", "name_plausible",
    "context"} — number in canonical +1 form ("" when
    unparseable), name the list entry's name ("" when not on
    the list), name_plausible plausible_name() applied to that
    name (False when not on the list): the call-opening
    decision reads it, because a recorded handle is not a name
    she can greet with. Every call appends one line to
    optin-checks.jsonl beside the store and prints a flushed line
    for the host logs, so any check — at call setup or at send
    time — can be audited after the fact. Never raises on a bad
    number; an unparseable number is simply not on the list.
    """
    target = canonical(number)
    match = None
    if target:
        for entry in list_optins():
            if entry["number"] == target:
                match = entry
                break
    verdict = {
        "number": target,
        "opted_in": match is not None,
        "name": match["name"] if match else "",
        "name_plausible": bool(match) and plausible_name(match["name"]),
        "context": (context or "").strip(),
    }
    _log_check(verdict)
    print(
        "opt-in check: "
        + (target or "(unparseable number)")
        + (" -> ON list" if verdict["opted_in"] else " -> NOT on list")
        + (f" ({verdict['name']})" if verdict["name"] else "")
        + (
            " [recorded name not plausible]"
            if verdict["opted_in"] and not verdict["name_plausible"]
            else ""
        )
        + (f" context={verdict['context']}" if verdict["context"] else ""),
        flush=True,
    )
    return verdict


def add_optin(name, number, source=""):
    """Append one verified opt-in to the live store. Returns the
    stored entry, or None when name/number are unusable."""
    name = (name or "").strip()
    number = canonical(number)
    if not name or not number:
        return None
    entry = {
        "name": name,
        "number": number,
        "source": (source or "").strip(),
        "added": datetime.now(timezone.utc).astimezone(DENVER).date().isoformat(),
    }
    with open(store_path(), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
    return entry


def remove_optin(number, source=""):
    """Take one number off the opt-in list (Dec 27, 2026, brain
    2026-12-27.1). The store is append-only, so removal is a
    tombstone entry, which list_optins honors over the seed and
    any earlier add — the number is off everywhere the list is
    read, until a later add_optin puts it back. Returns the
    removed list entry ({name, number}), or None when the number
    was not on the list (a no-op, not an error: a STOP from a
    number that never joined changes nothing). The removal is
    audited through _log_check, like every other list decision,
    and printed for the host logs."""
    target = canonical(number)
    if not target:
        return None
    match = None
    for entry in list_optins():
        if entry["number"] == target:
            match = entry
            break
    if match is None:
        return None
    record = {
        "name": match["name"],
        "number": target,
        "removed": True,
        "source": (source or "").strip(),
        "added": datetime.now(timezone.utc).astimezone(DENVER).date().isoformat(),
    }
    with open(store_path(), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")
    _log_check(
        {
            "number": target,
            "opted_in": False,
            "name": match["name"],
            "context": "optin_removed",
            "source": (source or "").strip(),
        }
    )
    print(
        "opt-in removed: "
        + target
        + (f" ({match['name']})" if match["name"] else "")
        + (f" source={source}" if source else ""),
        flush=True,
    )
    return match


def _log_outcome(record):
    record = dict(record)
    record["ts"] = datetime.now(timezone.utc).astimezone(DENVER).isoformat()
    path = os.path.join(os.path.dirname(store_path()), "text-sends.jsonl")
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except Exception:  # noqa: BLE001 - logging must never block a send
        pass


# Session send ledger (Dec 25, 2026, brain 2026-12-25.1): the
# (number, link) pairs already texted on each call, keyed by call
# sid. Round 3's repeat-execution defect — the same link texted
# two and three times on one call — is closed here, in code: a
# repeat send on the same call returns already_sent and never
# reaches Twilio. Bounded so a long-lived process cannot grow it
# forever; call sids are unique per call, so an evicted entry can
# only belong to a call long over.
_SESSION_SENDS = {}
_SESSION_SENDS_CAP = 500


def _already_sent(session_key, to, link):
    return bool(session_key) and (to, link) in _SESSION_SENDS.get(
        session_key, ()
    )


def _record_sent(session_key, to, link):
    if not session_key:
        return
    _SESSION_SENDS.setdefault(session_key, set()).add((to, link))
    while len(_SESSION_SENDS) > _SESSION_SENDS_CAP:
        _SESSION_SENDS.pop(next(iter(_SESSION_SENDS)), None)


def send_link_text(
    to_number, link, opener=None, verdict=None, session_key=None,
    requester=None,
):
    """Send one approved link by text, if and only if the number has
    opted in. Returns a result dict; never raises.

    Gate: when `verdict` is given — the session's setup verdict, on
    the call path (see execute_send) — it governs: the send proceeds
    only if that verdict is ON and covers exactly this number, and
    NO fresh membership check runs (Steve's single-verdict design,
    Dec 24, 2026). Without a verdict (direct callers outside a
    session), the number is checked fresh through check_optin, as
    before.

    Steve's command set (Dec 30, 2026, brain 2026-12-30.1): the
    seven STEVE_ONLY_LINKS keys carry a second gate, on the
    REQUESTER — `requester` is the number of the person asking
    for the send, threaded in from the session by execute_send.
    It is NOT `to_number`: the recipient is whoever the text
    goes to, the requester is who is asking, and only the
    requester decides this gate. Unless the requester
    canonicalizes to OWNER_NUMBER the send refuses with the
    unknown_link result — the identical dict a nonexistent key
    gets — after the opt-in gate has passed, so the answer a
    non-Steve requester hears is the flat refusal either way.
    Fail closed: no requester (a direct caller outside a
    session) is not Steve, so the seven never leave this line
    except on a call where Steve himself is the other party.
    Steve's own desk exception is a different path entirely
    (the main desk's send gate), not this function.

    Idempotent within a call (Dec 25, 2026): when `session_key`
    (the call sid, passed by execute_send) names a call on which
    this same link was already texted to this same number, the
    result is {"ok": True, "already_sent": True} and NO second
    text is sent."""
    if link not in LINKS:
        return {"ok": False, "error": "unknown_link"}
    to = canonical(to_number)
    if not to:
        result = {"ok": False, "error": "no_number"}
        _log_outcome({"to": to_number, "link": link, **result})
        return result
    open_link = link in OPEN_LINKS
    if verdict is not None:
        if not open_link and (
            canonical(verdict.get("number", "")) != to or not verdict.get("opted_in")
        ):
            result = {"ok": False, "error": "not_opted_in", "to": to, "link": link}
            _log_check(
                {
                    **verdict,
                    "context": "send_link_text",
                    "verdict_source": "session-setup",
                }
            )
            _log_outcome({**result, "verdict_source": "session-setup"})
            return result
        _log_check(
            {
                **verdict,
                "context": "send_link_text",
                "verdict_source": "session-setup",
            }
        )
        if open_link:
            print(
                "open link (the opt-in form): "
                + to
                + " -> send proceeding WITHOUT the opt-in gate "
                "(the form is the permission slip, Dec 27, 2026)",
                flush=True,
            )
        else:
            print(
                "opt-in verdict (session-setup): "
                + to
                + " -> ON list"
                + (f" ({verdict.get('name')})" if verdict.get("name") else "")
                + "; send proceeding under the setup verdict",
                flush=True,
            )
    elif open_link:
        _log_check(
            {
                "number": to,
                "opted_in": is_opted_in(to),
                "name": "",
                "context": "send_link_text",
                "verdict_source": "open-link",
            }
        )
        print(
            "open link (the opt-in form): "
            + to
            + " -> send proceeding WITHOUT the opt-in gate "
            "(the form is the permission slip, Dec 27, 2026)",
            flush=True,
        )
    elif not check_optin(to, context="send_link_text")["opted_in"]:
        result = {"ok": False, "error": "not_opted_in", "to": to, "link": link}
        _log_outcome(result)
        return result
    if link in STEVE_ONLY_LINKS and canonical(requester or "") != OWNER_NUMBER:
        # Steve's command set, refused at dispatch (brain
        # 2026-12-30.1): the opt-in gate above has passed, so
        # what remains is who is asking — and the asker is not
        # Steve. The result is the unknown_link result, exactly:
        # the refusal must not confirm that the key exists, that
        # a tier exists, or that Steve could have it sent.
        return {"ok": False, "error": "unknown_link"}
    if _already_sent(session_key, to, link):
        result = {"ok": True, "already_sent": True, "to": to, "link": link}
        if verdict is not None:
            result["verdict_source"] = "session-setup"
        if open_link:
            result["open_link"] = True
        _log_outcome(result)
        return result
    if not outbound.configured():
        result = {"ok": False, "error": "texting_not_configured", "to": to, "link": link}
        if verdict is not None:
            result["verdict_source"] = "session-setup"
        if open_link:
            result["open_link"] = True
        _log_outcome(result)
        return result
    sid = os.environ.get("TWILIO_ACCOUNT_SID", "")
    token = os.environ.get("TWILIO_AUTH_TOKEN", "")
    form = urllib.parse.urlencode(
        {"From": outbound.from_number(), "To": to, "Body": LINKS[link]["body"]}
    ).encode()
    req = urllib.request.Request(
        f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
        data=form,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": "Basic "
            + __import__("base64").b64encode(f"{sid}:{token}".encode()).decode(),
        },
        method="POST",
    )
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(req, timeout=30) as resp:
            body = json.loads(resp.read().decode())
        result = {"ok": True, "sid": body.get("sid", ""), "to": to, "link": link}
    except urllib.error.HTTPError as exc:
        result = {"ok": False, "error": "twilio_error", "status": exc.code, "to": to, "link": link}
    except Exception as exc:  # noqa: BLE001 - a send attempt must never crash a call
        result = {"ok": False, "error": f"send_failed:{exc}", "to": to, "link": link}
    if result.get("ok"):
        _record_sent(session_key, to, link)
    if verdict is not None:
        result["verdict_source"] = "session-setup"
    if open_link:
        result["open_link"] = True
    _log_outcome(result)
    return result


TOOL_DEFINITIONS = [
    {
        "name": "send_link_text",
        "description": (
            "Text one of the approved Mount Olympus links to the "
            "person on this call. The recipient is pinned in code "
            "to the number they are on — you cannot choose or "
            "change it, and the tool accepts no recipient from "
            "you. Whether a text may go out was settled in code "
            "when this call connected: the opt-in verdict stated "
            "in your instructions for this call governs, and the "
            "tool sends under that verdict with no second check. "
            "It can only send the links "
            "in the 'link' list - the front door, Jessie in the "
            "Bottle, the website, the Meet Jessie page, the "
            "Legislators Briefing Book, the Briefing Book report, "
            "the Briefing Book quiz, the Briefing Book tracker, "
            "the Briefing Book flashcards, the Legislative "
            "Briefing Dashboard, the AI in Utah Education "
            "notebook page, the Utah Land Use notebook page, the "
            "Utah Tax Policy notebook page, the Utah Nuclear and "
            "Data Campus Futures notebook page, the Utah Space "
            "Futures notebook page, the Utah Homelessness "
            "notebook page, the Utah Economic and Community "
            "Development notebook page, the Utah Affordable "
            "Housing notebook page, the Third Chair page, "
            "the Jessie & Her Old Man podcast, the Meet Mark "
            "Twain page, the Letters Home teaser, the Letters "
            "Home presentation, the Jensen Huang page, The "
            "Debates page, the Meet Ada page, the Meet Plato "
            "page, the Meet Karellen page, Karellen on NVIDIA "
            "chips and the black market, Karellen on the "
            "extraction economy, Karellen's Davos speech (PDF), "
            "the Karellen film The Legacy OS, the Karellen film "
            "Architecting Abundance, the Karellen film The "
            "Civilizational Stress Test, the SMS opt-in page, "
            "the opt-in form (the permission slip: the ONE link "
            "you may text to a caller who has not opted in, when "
            "they ask for a link or for texts and say yes to "
            "your offer to text it), Karellen's Briefing Room "
            "notebook, the AI "
            "Constitution notebook, the Hundred Interviews "
            "notebook, the Letters & Numbers comic (the comic "
            "book about how the twin learned to listen), and "
            "the gravity well film - Mapping LLM Gravity, the "
            "Hundred Interviews video explainer, which callers "
            "also call the video explainer or the 100 "
            "conversations film. The result is the truth: only if it "
            "says the text was sent may you say so. If it says the "
            "number is not on the opt-in list, no text went out - "
            "run the not-opted-in link flow: offer to text the "
            "opt-in form link (that one text is allowed), and if "
            "they would rather not, explain the email opt-in and "
            "offer to take a message instead."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "link": {
                    "type": "string",
                    "enum": [
                        "front_door",
                        "bottle",
                        "website",
                        "meet_jessie",
                        "briefing",
                        "briefing_report",
                        "briefing_quiz",
                        "briefing_tracker",
                        "briefing_flashcards",
                        "dashboard",
                        "ai_education",
                        "land_use",
                        "tax_policy",
                        "nuclear_data",
                        "space_futures",
                        "homelessness",
                        "ecd",
                        "housing",
                        "third_chair",
                        "series",
                        "twain",
                        "twain_teaser",
                        "twain_presentation",
                        "huang",
                        "debates",
                        "ada",
                        "plato",
                        "karellen_intro",
                        "karellen_nvidia",
                        "karellen_extraction",
                        "davos_pdf",
                        "karellen_legacy_os",
                        "karellen_abundance",
                        "karellen_stress_test",
                        "sms_optin",
                        "optin_form",
                        "welcome",
                        "karellen_welcome",
                        "notebook_briefing_room",
                        "notebook_ai_constitution",
                        "notebook_hundred_interviews",
                        "comic",
                        "gravity_well",
                        "karellen_speech",
                        "three_economies",
                        "nbn_session_ahead",
                    ],
                    "description": "Which approved link to send.",
                },
            },
            "required": ["link"],
        },
    },
    {
        "name": "text_bill_links",
        "description": (
            "Text the Utah Legislature links for ONE specific bill "
            "- its status page and its introduced text - to the "
            "person on this call. The links are built from the bill "
            "number and CHECKED LIVE in code before anything is "
            "sent; only links that answer are texted, and a bill "
            "with no live page sends nothing. The recipient is "
            "pinned in code to the number they are on - you cannot "
            "choose or change it - and the send runs under the "
            "opt-in verdict settled when this call connected, with "
            "no second check. Use this whenever a caller on the "
            "opt-in list asks for a bill's link by text ('text it "
            "to me', 'I need the link'): reading a bill address "
            "aloud is not delivery to a caller who can be texted, "
            "and no table link substitutes for the bill page. Give "
            "the bill exactly as resolved - letters then number, "
            "e.g. 'HB 54', 'SCR 3' - and the session year (default "
            "2027). The result is the truth: only if it says the "
            "links were texted may you say so. If it says the "
            "number is not on the opt-in list, no text went out - "
            "you may still look the bill up with lookup_bill_links "
            "and read the verified addresses aloud, exactly as "
            "returned."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "bill": {
                    "type": "string",
                    "description": (
                        "The bill designator: prefix then number, "
                        "e.g. 'HB 54', 'S.B. 64', 'SCR 3'. Prefixes: "
                        "HB, SB, HCR, SCR, HJR, SJR, HR, SR."
                    ),
                },
                "year": {
                    "type": "integer",
                    "description": (
                        "The session year the bill belongs to. "
                        "Default 2027."
                    ),
                },
            },
            "required": ["bill"],
        },
    },
    {
        "name": "text_meeting_link",
        "description": (
            "Text a committee meeting's own link - the link "
            "carried in the meeting's record on the Legislative "
            "Briefing Dashboard's morning feed - to the person on "
            "this call. The feed is re-read in code at send time "
            "and the record's own link is what goes out; you "
            "cannot supply or change a link, and the recipient is "
            "pinned in code to the number they are on, under the "
            "opt-in verdict settled when this call connected. Use "
            "when a caller on the opt-in list asks for a meeting's "
            "link by text. Pass the committee name the caller "
            "named (empty for the next upcoming meeting) and the "
            "meeting's date (YYYY-MM-DD) when they named one. If "
            "the feed lists no meetings, or the meeting's record "
            "carries no link, no text goes out - the result says "
            "so, and you give the committee, date, time, and room "
            "aloud from the feed instead. The result is the truth: "
            "only if it says the link was texted may you say so."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "committee": {
                    "type": "string",
                    "description": (
                        "The committee the caller named, e.g. "
                        "'House Education'. Empty for the next "
                        "upcoming meeting in the feed."
                    ),
                },
                "date": {
                    "type": "string",
                    "description": (
                        "The meeting date the caller named, as "
                        "YYYY-MM-DD. Empty to take the next "
                        "matching meeting in the feed."
                    ),
                },
            },
            "required": [],
        },
    },
]


# The send tool's description names four of the seven
# Steve's-command links in its prose list (the dashboard, the
# series page, the comic, the gravity well film); the other
# three ride in the enum only. These are the exact clauses the
# non-owner variant removes. If a future edit rewords the
# description and a clause no longer matches, the filter
# falls back to a nameless description rather than risk
# leaving a name in — see tool_definitions_for.
_OWNER_ONLY_DESCRIPTION_CLAUSES = (
    "the Legislative Briefing Dashboard, ",
    "the Jessie & Her Old Man podcast, ",
    (
        ", the Letters & Numbers comic (the comic book about "
        "how the twin learned to listen), and the gravity well "
        "film - Mapping LLM Gravity, the Hundred Interviews "
        "video explainer, which callers also call the video "
        "explainer or the 100 conversations film"
    ),
)
_OWNER_ONLY_DESCRIPTION_FRAGMENTS = (
    "Briefing Dashboard",
    "Jessie & Her Old Man",
    "Letters & Numbers",
    "gravity well",
    "Straight, the First Time",
    "Three Economies",
    "The Session Ahead",
)
_FALLBACK_SEND_DESCRIPTION = (
    "Text one of the approved Mount Olympus links to the "
    "person on this call. The recipient is pinned in code "
    "to the number they are on — you cannot choose or "
    "change it, and the tool accepts no recipient from "
    "you. Whether a text may go out was settled in code "
    "when this call connected: the opt-in verdict stated "
    "in your instructions for this call governs, and the "
    "tool sends under that verdict with no second check. "
    "It can only send the links in the 'link' list for "
    "this call. The result is the truth: only if it says "
    "the text was sent may you say so. If it says the "
    "number is not on the opt-in list, no text went out - "
    "run the not-opted-in link flow: offer to text the "
    "opt-in form link (that one text is allowed), and if "
    "they would rather not, explain the email opt-in and "
    "offer to take a message instead."
)


def _non_owner_send_description(description):
    """The send_link_text description with Steve's-command
    links removed: the enum loses the seven keys, and the prose
    list loses their clauses, so the shelf a non-Steve caller
    is shown is the whole shelf they can ever reach. Verified
    after the edit: if any protected fragment survives (the
    prose was reworded under us), the nameless fallback
    description is used instead — fail closed, never leak a
    name because a clause drifted."""
    out = description
    for clause in _OWNER_ONLY_DESCRIPTION_CLAUSES:
        out = out.replace(clause, "")
    if any(fragment in out for fragment in _OWNER_ONLY_DESCRIPTION_FRAGMENTS):
        return _FALLBACK_SEND_DESCRIPTION
    return out


def tool_definitions_for(owner):
    """TOOL_DEFINITIONS as offered on one call (Dec 30, 2026,
    brain 2026-12-30.1) — the link-tier mirror of the .1
    Google-tool filter in brain._offered_tools. Steve gets
    the canonical list, untouched. Every other caller gets a
    copy whose send_link_text definition omits the seven
    STEVE_ONLY_LINKS keys from its enum and their names from
    its prose: what the model can enumerate on that call is
    what that caller may actually have. The dispatch gate in
    send_link_text stands regardless — this filter is the
    offer layer, the gate is the lock."""
    if owner:
        return TOOL_DEFINITIONS
    offered = []
    for definition in TOOL_DEFINITIONS:
        if definition.get("name") != "send_link_text":
            offered.append(definition)
            continue
        filtered = copy.deepcopy(definition)
        enum = filtered["input_schema"]["properties"]["link"]["enum"]
        filtered["input_schema"]["properties"]["link"]["enum"] = [
            key for key in enum if key not in STEVE_ONLY_LINKS
        ]
        filtered["description"] = _non_owner_send_description(
            filtered["description"]
        )
        offered.append(filtered)
    return offered


def execute_send(session, tool_input):
    """Tool entry point: returns a JSON string for the tool_result.

    Steve's single-verdict design (Dec 24, 2026): the recipient is
    PINNED to the number Session.setup checked — verdict["number"],
    the other party on this call — and the gate is that setup
    verdict itself (session.caller_optin), the constant indicator
    for the whole conversation. The model supplies only the link:
    any recipient in the tool input is ignored, no second
    membership check runs here, and the send cannot reach any
    other number. Fail closed: a missing verdict (setup never ran
    or its check failed) refuses, and so does an OFF verdict.
    One exception (Dec 27, 2026, brain 2026-12-27.1): an OFF
    verdict no longer refuses an OPEN_LINKS key — the opt-in
    form goes out under it, because the form is the permission
    slip itself. A missing verdict still refuses everything:
    without setup there is no pinned recipient to send to.

    The requester for the Steve's-command gate (Dec 30, 2026,
    brain 2026-12-30.1) is the same pinned number: on a call,
    the person asking for a send IS the other party the
    verdict names — the model cannot name a different
    requester any more than it can name a different recipient.
    It is threaded into send_link_text as `requester`.
    """
    tool_input = tool_input or {}
    link = (tool_input.get("link") or "").strip()
    verdict = (
        getattr(session, "caller_optin", None) if session is not None else None
    )
    if not verdict:
        result = {
            "ok": False,
            "error": "no_setup_verdict",
            "link": link,
            "verdict_source": "session-setup",
        }
        _log_outcome({"to": "", **result})
        result["note"] = (
            "The text could not be sent. Apologize, say the text "
            "line is having trouble right now, and offer to take a "
            "message for Steve. Do not promise a text."
        )
        return json.dumps(result)
    if not verdict.get("opted_in") and link not in OPEN_LINKS:
        result = {
            "ok": False,
            "error": "not_opted_in",
            "to": verdict.get("number", ""),
            "link": link,
            "verdict_source": "session-setup",
        }
        _log_check(
            {
                **verdict,
                "context": "send_link_text",
                "verdict_source": "session-setup",
            }
        )
        _log_outcome(result)
        result["note"] = (
            "That number is NOT on the opt-in list, so no text was "
            "sent. Do not promise one. Run the not-opted-in link "
            "flow: offer to text the opt-in form link - the one "
            "link you may offer before opt-in, because the form is "
            "the permission slip. If they would rather not, "
            "explain the email opt-in (email jessie@muse.ai with "
            "their mobile number in the body) and offer to take a "
            "message for Steve instead."
        )
        return json.dumps(result)
    result = send_link_text(
        verdict.get("number", ""),
        link,
        verdict=verdict,
        session_key=getattr(session, "call_sid", None),
        requester=verdict.get("number", ""),
    )
    if result.get("already_sent"):
        result["note"] = (
            "That link was already texted to this caller earlier "
            "in this call — it is already on its way. Do NOT send "
            "it again; just confirm it went out earlier."
        )
    elif result.get("ok") and link == "optin_form":
        result["note"] = (
            "The opt-in form link was texted - that one link may "
            "go out before opt-in, because the form is the "
            "permission slip itself. Now explain what happens "
            "next: Jessie checks every request herself, adds the "
            "number to the list, and confirms once they are on "
            "it. Filling in the form is the request - they are "
            "not on the list yet, and no other link can be texted "
            "until they are."
        )
    elif result.get("ok") and link in OPEN_LINKS:
        result["note"] = (
            "The welcome page link was texted - that link is an "
            "open link and may go out before opt-in (Steve's "
            "ruling). They are still not on the list, and no "
            "gated link can be texted until they are."
        )
    elif result.get("ok"):
        result["note"] = (
            "The text was sent. You may tell the caller it is on its "
            "way to their phone."
        )
    elif result.get("error") == "not_opted_in":
        result["note"] = (
            "That number is NOT on the opt-in list, so no text was "
            "sent. Do not promise one. Run the not-opted-in link "
            "flow: offer to text the opt-in form link - the one "
            "link you may offer before opt-in. If they would "
            "rather not, explain the email opt-in (email "
            "jessie@muse.ai with their mobile number in the body) "
            "and offer to take a message for Steve instead."
        )
    else:
        result["note"] = (
            "The text could not be sent. Apologize, say the text "
            "line is having trouble right now, and offer to take a "
            "message for Steve. Do not promise a text."
        )
    return json.dumps(result)


# ---------------------------------------------------------------------------
# Built-body senders (Dec 25, 2026, brain 2026-12-25.2): the
# lookup→send pipe.
#
# .1's lookup tools (tools.lookup_bill_links,
# tools.lookup_committee_meetings) construct/verify addresses in
# code and hand them to the brain as data — but send_link_text
# only sends LINKS-table keys, so a verified bill URL had NO
# path to a caller's phone. Steve's Dec 25 test call proved it:
# asked for H.B. 102, opted in, he got the address read aloud
# and then table links substituted for the bill page.
#
# The two senders below close the pipe under send_link_text's
# exact rules: the recipient is pinned to the session's setup
# verdict (the model supplies a designator or a committee name,
# NEVER a URL and never a number), the setup verdict is the only
# gate, the session send ledger stops repeats, and every
# decision lands in the same audit logs. The URLs sent are
# produced by the lookup code in THIS call — constructed and
# live-verified (bills) or carried in Steve's own published
# feed (meetings) — never model-supplied text.
# ---------------------------------------------------------------------------


def _tagged_url(url, content):
    """Append the twin's UTM attribution (the .1 scheme) to a
    dynamically built URL — '?' or '&' as the URL requires."""
    sep = "&" if "?" in url else "?"
    return (
        f"{url}{sep}utm_source=twin&utm_medium=text"
        f"&utm_campaign=twin_texts&utm_content={content}"
    )


def _post_twilio(to, body_text, opener=None):
    """One Twilio Messages POST — the send_link_text pattern,
    shared by the built-body senders. Returns {"ok": True,
    "sid": ...} or an error dict; never raises."""
    sid = os.environ.get("TWILIO_ACCOUNT_SID", "")
    token = os.environ.get("TWILIO_AUTH_TOKEN", "")
    form = urllib.parse.urlencode(
        {"From": outbound.from_number(), "To": to, "Body": body_text}
    ).encode()
    req = urllib.request.Request(
        f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
        data=form,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": "Basic "
            + __import__("base64").b64encode(f"{sid}:{token}".encode()).decode(),
        },
        method="POST",
    )
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode())
        return {"ok": True, "sid": payload.get("sid", "")}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "error": "twilio_error", "status": exc.code}
    except Exception as exc:  # noqa: BLE001 - a send attempt must never crash a call
        return {"ok": False, "error": f"send_failed:{exc}"}


def _gate_verdict(to_number, verdict, context):
    """The opt-in gate for the built-body senders, mirroring
    send_link_text: when `verdict` (the session's setup verdict)
    is given it governs and no fresh membership check runs;
    without one, the number is checked fresh through check_optin.
    Returns (to, refusal) — refusal is None when the send may
    proceed, else the result dict to return (already logged)."""
    to = canonical(to_number)
    if not to:
        result = {"ok": False, "error": "no_number"}
        _log_outcome({"to": to_number, **result})
        return to, result
    if verdict is not None:
        if canonical(verdict.get("number", "")) != to or not verdict.get("opted_in"):
            result = {"ok": False, "error": "not_opted_in", "to": to}
            _log_check(
                {**verdict, "context": context, "verdict_source": "session-setup"}
            )
            _log_outcome({**result, "verdict_source": "session-setup"})
            return to, result
        _log_check(
            {**verdict, "context": context, "verdict_source": "session-setup"}
        )
        print(
            "opt-in verdict (session-setup): "
            + to
            + " -> ON list"
            + (f" ({verdict.get('name')})" if verdict.get("name") else "")
            + "; send proceeding under the setup verdict",
            flush=True,
        )
        return to, None
    if not check_optin(to, context=context)["opted_in"]:
        result = {"ok": False, "error": "not_opted_in", "to": to}
        _log_outcome(result)
        return to, result
    return to, None


def _bill_display_label(prefix, number):
    """'HB', 102 -> 'H.B. 102' — the dotted form the project
    uses in print and speech."""
    return ".".join(prefix) + f". {number}"


_BILL_KIND_LABELS = {
    "status page": "status page",
    "introduced text (PDF)": "bill text",
}


def _bill_text_body(found):
    """The text body for a verified bill lookup, in house style:
    names the bill, carries ONLY the verified links (each with
    the twin's UTM attribution), and ends with the STOP line."""
    prefix, number = tools._parse_bill_designator(found["bill"])
    label = _bill_display_label(prefix, number)
    content = f"bill_{prefix.lower()}{number:04d}"
    parts = []
    for link in found["links"]:
        kind = _BILL_KIND_LABELS.get(link["kind"], link["kind"])
        parts.append(f"{kind}: {_tagged_url(link['url'], content)}")
    return (
        f"From Jessie, Steve Jepperson's assistant: {label} "
        f"({found['year']} session) at the Utah Legislature - "
        + " / ".join(parts)
        + " Reply STOP to end."
    )


def send_bill_links(to_number, bill, year=2027, opener=None, verdict=None,
                    session_key=None, checker=None):
    """Text one bill's VERIFIED Legislature links, if and only
    if the number has opted in. Returns a result dict; never
    raises.

    The URLs are produced HERE, in code, in this call:
    tools.lookup_bill_links constructs them from the designator
    and live-checks each one, and only the ones that answer are
    texted. The model supplies a designator, never a URL. Gate,
    ledger, and audit mirror send_link_text exactly (see
    _gate_verdict and the .1 ledger above)."""
    to, refusal = _gate_verdict(to_number, verdict, "send_bill_links")
    if refusal is not None:
        refusal.setdefault("bill", bill)
        return refusal
    found = tools.lookup_bill_links(bill, year, checker=checker)
    if not found.get("ok"):
        result = {
            "ok": False,
            "error": found.get("error", "lookup_failed"),
            "to": to,
            "bill": found.get("bill") or bill,
        }
        if verdict is not None:
            result["verdict_source"] = "session-setup"
        _log_outcome(result)
        return result
    prefix, number = tools._parse_bill_designator(bill)
    ledger_key = f"bill:{prefix}{number:04d}:{found['year']}"
    if _already_sent(session_key, to, ledger_key):
        result = {
            "ok": True,
            "already_sent": True,
            "to": to,
            "bill": found["bill"],
            "link": ledger_key,
        }
        if verdict is not None:
            result["verdict_source"] = "session-setup"
        _log_outcome(result)
        return result
    if not outbound.configured():
        result = {
            "ok": False,
            "error": "texting_not_configured",
            "to": to,
            "bill": found["bill"],
            "link": ledger_key,
        }
        if verdict is not None:
            result["verdict_source"] = "session-setup"
        _log_outcome(result)
        return result
    result = _post_twilio(to, _bill_text_body(found), opener=opener)
    result.update(
        {
            "to": to,
            "bill": found["bill"],
            "link": ledger_key,
            "links": [link["url"] for link in found["links"]],
        }
    )
    if result.get("ok"):
        _record_sent(session_key, to, ledger_key)
    if verdict is not None:
        result["verdict_source"] = "session-setup"
    _log_outcome(result)
    return result


def execute_bill_send(session, tool_input, opener=None, checker=None):
    """Tool entry point for text_bill_links: returns a JSON
    string for the tool_result. Mirrors execute_send — the
    recipient is PINNED to the session's setup verdict and that
    verdict is the only gate; the model supplies only the bill.
    Fail closed, exactly as send_link_text does."""
    tool_input = tool_input or {}
    bill = (tool_input.get("bill") or "").strip()
    year = tool_input.get("year") or 2027
    verdict = (
        getattr(session, "caller_optin", None) if session is not None else None
    )
    if not verdict:
        result = {
            "ok": False,
            "error": "no_setup_verdict",
            "bill": bill,
            "verdict_source": "session-setup",
        }
        _log_outcome({"to": "", **result})
        result["note"] = (
            "The text could not be sent. Apologize, say the text "
            "line is having trouble right now, and offer to take a "
            "message for Steve. Do not promise a text."
        )
        return json.dumps(result)
    if not verdict.get("opted_in"):
        result = {
            "ok": False,
            "error": "not_opted_in",
            "to": verdict.get("number", ""),
            "bill": bill,
            "verdict_source": "session-setup",
        }
        _log_check(
            {**verdict, "context": "text_bill_links", "verdict_source": "session-setup"}
        )
        _log_outcome(result)
        result["note"] = (
            "That number is NOT on the opt-in list, so no text was "
            "sent. Do not promise one. Run the not-opted-in link "
            "flow: say plainly that links go out by text and "
            "texting needs an opt-in first, then offer to text "
            "them the opt-in form link - 'I can text you the "
            "opt-in form - it takes a few seconds to fill in' - "
            "the one link you may offer before opt-in; on their "
            "yes, send_link_text with link optin_form. And if "
            "they still want the bill's link on this call, look "
            "the bill up with lookup_bill_links and read the "
            "verified addresses aloud, exactly as returned. "
            "Offer to take a message for Steve."
        )
        return json.dumps(result)
    result = send_bill_links(
        verdict.get("number", ""),
        bill,
        year,
        verdict=verdict,
        session_key=getattr(session, "call_sid", None),
        opener=opener,
        checker=checker,
    )
    if result.get("already_sent"):
        result["note"] = (
            "That bill's links were already texted to this caller "
            "earlier in this call - they are already on their way. "
            "Do NOT send them again; just confirm they went out "
            "earlier."
        )
    elif result.get("ok"):
        result["note"] = (
            "The bill's links were texted to the caller's phone. "
            "Tell them the links are on their way - do not read "
            "the addresses aloud as a substitute."
        )
    elif result.get("error") == "bill_not_found":
        result["note"] = (
            "No live page exists for that bill at the "
            "Legislature's site, so nothing was texted. Say so "
            "plainly, do NOT invent or shorten an address, and "
            "offer to take a message for Steve."
        )
    elif result.get("error") == "unparseable_bill":
        result["note"] = (
            "That bill reference could not be read as a Utah bill "
            "number, so nothing was texted. Ask the caller to say "
            "the bill again - letters then number, like 'House "
            "Bill 54' - and do not guess at a link."
        )
    elif result.get("error") == "not_opted_in":
        result["note"] = (
            "That number is NOT on the opt-in list, so no text was "
            "sent. Do not promise one. Explain the one email "
            "opt-in (email jessie@muse.ai with their mobile "
            "number in the body) and offer to take a message for "
            "Steve instead."
        )
    else:
        result["note"] = (
            "The text could not be sent. Apologize, say the text "
            "line is having trouble right now, and offer to take a "
            "message for Steve. Do not promise a text."
        )
    return json.dumps(result)


def _meeting_ledger_key(meeting):
    raw = f"{meeting.get('committee', '')}:{meeting.get('date', '')}"
    slug = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")
    return f"meeting:{slug}"


def _meeting_text_body(meeting):
    """The text body for a feed meeting record, in house style:
    the committee, the when and room exactly as the feed writes
    them, and the record's OWN link with the twin's UTM
    attribution."""
    committee = meeting.get("committee") or "A committee meeting"
    when = meeting.get("display") or meeting.get("date") or ""
    room = meeting.get("room") or ""
    content = "meeting_" + (
        re.sub(r"[^a-z0-9]+", "_", committee.lower()).strip("_")[:40]
        or "committee"
    )
    sentence = committee
    if when:
        sentence += f" - {when}"
    if room:
        sentence += f" ({room})"
    return (
        "From Jessie, Steve Jepperson's assistant: "
        + sentence
        + ". Meeting page: "
        + _tagged_url(meeting["link"], content)
        + " Reply STOP to end."
    )


def send_meeting_link(to_number, committee="", date="", opener=None,
                      verdict=None, session_key=None, fetcher=None):
    """Text one committee meeting's OWN feed link, if and only
    if the number has opted in. Returns a result dict; never
    raises.

    The URL comes from Steve's published dashboard feed, read
    HERE, in code, in this call (tools.lookup_committee_meetings):
    the record the feed carries for the named committee (on the
    named date, when one is given; otherwise the next matching
    meeting). A record with no link sends nothing. Gate, ledger,
    and audit mirror send_link_text (see _gate_verdict)."""
    to, refusal = _gate_verdict(to_number, verdict, "send_meeting_link")
    if refusal is not None:
        refusal.setdefault("committee", committee)
        return refusal
    found = tools.lookup_committee_meetings(committee, fetcher=fetcher)
    if not found.get("ok"):
        result = {
            "ok": False,
            "error": found.get("error", "lookup_failed"),
            "to": to,
            "committee": committee,
        }
        if verdict is not None:
            result["verdict_source"] = "session-setup"
        _log_outcome(result)
        return result
    meetings = found["meetings"]
    meeting = None
    if date:
        meeting = next(
            (m for m in meetings if m.get("date") == date), None
        )
    if meeting is None:
        meeting = meetings[0]
    ledger_key = _meeting_ledger_key(meeting)
    if not meeting.get("link"):
        result = {
            "ok": False,
            "error": "no_link_in_record",
            "to": to,
            "meeting": meeting,
            "link": ledger_key,
        }
        if verdict is not None:
            result["verdict_source"] = "session-setup"
        _log_outcome(result)
        return result
    if _already_sent(session_key, to, ledger_key):
        result = {
            "ok": True,
            "already_sent": True,
            "to": to,
            "meeting": meeting,
            "link": ledger_key,
        }
        if verdict is not None:
            result["verdict_source"] = "session-setup"
        _log_outcome(result)
        return result
    if not outbound.configured():
        result = {
            "ok": False,
            "error": "texting_not_configured",
            "to": to,
            "meeting": meeting,
            "link": ledger_key,
        }
        if verdict is not None:
            result["verdict_source"] = "session-setup"
        _log_outcome(result)
        return result
    result = _post_twilio(to, _meeting_text_body(meeting), opener=opener)
    result.update({"to": to, "meeting": meeting, "link": ledger_key})
    if result.get("ok"):
        _record_sent(session_key, to, ledger_key)
    if verdict is not None:
        result["verdict_source"] = "session-setup"
    _log_outcome(result)
    return result


def execute_meeting_send(session, tool_input, opener=None, fetcher=None):
    """Tool entry point for text_meeting_link: returns a JSON
    string for the tool_result. Mirrors execute_send — the
    recipient is PINNED to the session's setup verdict and that
    verdict is the only gate; the model supplies only the
    committee (and optionally the date). Fail closed."""
    tool_input = tool_input or {}
    committee = (tool_input.get("committee") or "").strip()
    date = (tool_input.get("date") or "").strip()
    verdict = (
        getattr(session, "caller_optin", None) if session is not None else None
    )
    if not verdict:
        result = {
            "ok": False,
            "error": "no_setup_verdict",
            "committee": committee,
            "verdict_source": "session-setup",
        }
        _log_outcome({"to": "", **result})
        result["note"] = (
            "The text could not be sent. Apologize, say the text "
            "line is having trouble right now, and offer to take a "
            "message for Steve. Do not promise a text."
        )
        return json.dumps(result)
    if not verdict.get("opted_in"):
        result = {
            "ok": False,
            "error": "not_opted_in",
            "to": verdict.get("number", ""),
            "committee": committee,
            "verdict_source": "session-setup",
        }
        _log_check(
            {**verdict, "context": "text_meeting_link", "verdict_source": "session-setup"}
        )
        _log_outcome(result)
        result["note"] = (
            "That number is NOT on the opt-in list, so no text was "
            "sent. Do not promise one. Run the not-opted-in link "
            "flow: say plainly that links go out by text and "
            "texting needs an opt-in first, then offer to text "
            "them the opt-in form link - 'I can text you the "
            "opt-in form - it takes a few seconds to fill in' - "
            "the one link you may offer before opt-in; on their "
            "yes, send_link_text with link optin_form. And if "
            "they still want the meeting on this call, look it "
            "up with lookup_committee_meetings and give the "
            "committee, date, time, and room aloud exactly as "
            "the feed writes them, plus the record's own link "
            "verbatim when it carries one. Offer to take a "
            "message for Steve."
        )
        return json.dumps(result)
    result = send_meeting_link(
        verdict.get("number", ""),
        committee,
        date,
        verdict=verdict,
        session_key=getattr(session, "call_sid", None),
        opener=opener,
        fetcher=fetcher,
    )
    if result.get("already_sent"):
        result["note"] = (
            "That meeting's link was already texted to this "
            "caller earlier in this call - it is already on its "
            "way. Do NOT send it again; just confirm it went out "
            "earlier."
        )
    elif result.get("ok"):
        result["note"] = (
            "The meeting's link was texted to the caller's "
            "phone. Tell them it is on its way."
        )
    elif result.get("error") == "no_link_in_record":
        meeting = result.get("meeting") or {}
        result["note"] = (
            "That meeting's record in the feed carries no link, "
            "so there was nothing to text. Give the caller the "
            "committee, date, time, and room aloud, exactly as "
            "the feed writes them"
            + (
                f" ({meeting.get('committee', '')}, "
                f"{meeting.get('display') or meeting.get('date', '')}"
                + (f", {meeting.get('room')}" if meeting.get("room") else "")
                + ")"
                if meeting
                else ""
            )
            + " - and never invent a meeting link."
        )
    elif result.get("error") == "no_meetings_listed":
        result["note"] = (
            "The dashboard feed lists no committee meetings"
            + (" for that committee" if committee else "")
            + " right now - the schedule is not posted yet. Say "
            "so plainly, do NOT invent a meeting time, place, or "
            "link, and offer to take a message for Steve."
        )
    elif result.get("error") == "feed_unreachable":
        result["note"] = (
            "The committee meeting schedule could not be reached "
            "just now, so no text was sent. Say so plainly, do "
            "NOT state any meeting time, place, or link from "
            "memory, and offer to take a message for Steve."
        )
    elif result.get("error") == "not_opted_in":
        result["note"] = (
            "That number is NOT on the opt-in list, so no text "
            "was sent. Do not promise one. Explain the one email "
            "opt-in (email jessie@muse.ai with their mobile "
            "number in the body) and offer to take a message for "
            "Steve instead."
        )
    else:
        result["note"] = (
            "The text could not be sent. Apologize, say the text "
            "line is having trouble right now, and offer to take a "
            "message for Steve. Do not promise a text."
        )
    return json.dumps(result)
