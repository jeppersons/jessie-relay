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
"""

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import outbound

DENVER = ZoneInfo("America/Denver")

LINKS = {
    "front_door": {
        "label": "the front door",
        "url": "https://mtolympusproject.org/front-door/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the front door "
            "to the Mount Olympus Project - research you can argue "
            "with. https://mtolympusproject.org/front-door/ "
            "Reply STOP to end."
        ),
    },
    "bottle": {
        "label": "Jessie in the Bottle",
        "url": "https://mtolympusproject.org/jessie-in-the-bottle/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Jessie in the "
            "Bottle - meet a Jessie inside a research notebook. "
            "https://mtolympusproject.org/jessie-in-the-bottle/ "
            "Reply STOP to end."
        ),
    },
    "website": {
        "label": "the Mount Olympus website",
        "url": "https://mtolympusproject.org/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the Mount "
            "Olympus Project website - the research, the notebooks, "
            "and the films. https://mtolympusproject.org/ "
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
            "https://mtolympusproject.org/legislative-briefing/ "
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
            "https://karellen.mtolympusproject.org/ "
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
            "https://mtolympusproject.org/utah-ai-education/ "
            "Reply STOP to end."
        ),
    },
    "land_use": {
        "label": "the Utah Land Use notebook page",
        "url": "https://mtolympusproject.org/utah-land-use/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Utah Land "
            "Use - the notebook on who decides what Utah land "
            "becomes. https://mtolympusproject.org/utah-land-use/ "
            "Reply STOP to end."
        ),
    },
    "tax_policy": {
        "label": "the Utah Tax Policy notebook page",
        "url": "https://mtolympusproject.org/utah-tax-policy/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Utah Tax "
            "Policy - the notebook on who pays, who decides, and "
            "who benefits. "
            "https://mtolympusproject.org/utah-tax-policy/ "
            "Reply STOP to end."
        ),
    },
    "nuclear_data": {
        "label": "the Utah Nuclear and Data Campus Futures notebook page",
        "url": "https://mtolympusproject.org/utahs-nuclear-data-campus-futures/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Utah's "
            "Nuclear and Data Campus Futures - the notebook on "
            "reactors, data centers, and the campuses Utah is "
            "being asked to host. "
            "https://mtolympusproject.org/utahs-nuclear-data-campus-futures/ "
            "Reply STOP to end."
        ),
    },
    "space_futures": {
        "label": "the Utah Space Futures notebook page",
        "url": "https://mtolympusproject.org/utah-space-futures/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Utah Space "
            "Futures - the notebook on Utah's place in the new "
            "space economy. "
            "https://mtolympusproject.org/utah-space-futures/ "
            "Reply STOP to end."
        ),
    },
    "homelessness": {
        "label": "the Utah Homelessness notebook page",
        "url": "https://mtolympusproject.org/niederhauser-homelessness/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Utah "
            "Homelessness - the notebook on the state's campus "
            "plan and the record behind it. "
            "https://mtolympusproject.org/niederhauser-homelessness/ "
            "Reply STOP to end."
        ),
    },
    "ecd": {
        "label": "the Utah Economic and Community Development notebook page",
        "url": "https://mtolympusproject.org/utah-economic-community-development/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Utah "
            "Economic and Community Development - follow the "
            "appropriation. "
            "https://mtolympusproject.org/utah-economic-community-development/ "
            "Reply STOP to end."
        ),
    },
    "series": {
        "label": "the Jessie & Her Old Man podcast",
        "url": "https://mtolympusproject.org/jessie/jessie-and-her-old-man/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Jessie & Her "
            "Old Man - the podcast. "
            "https://mtolympusproject.org/jessie/jessie-and-her-old-man/ "
            "Reply STOP to end."
        ),
    },
    "twain": {
        "label": "the Meet Mark Twain page",
        "url": "https://mtolympusproject.org/meet-mark-twain/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Meet Mark "
            "Twain - an AI built only from his own writings, and "
            "Letters Home, my conversation with him. "
            "https://mtolympusproject.org/meet-mark-twain/ "
            "Reply STOP to end."
        ),
    },
    "twain_teaser": {
        "label": "the Letters Home teaser",
        "url": "https://mtolympusproject.org/wp-content/uploads/2026/12/letters-home-intro-commercial.mp4",
        "body": (
            "From Jessie, Steve Jepperson's assistant: the Letters "
            "Home teaser - a short taste of Letters Home, my "
            "conversation with Mark Twain. "
            "https://mtolympusproject.org/wp-content/uploads/2026/12/letters-home-intro-commercial.mp4 "
            "Reply STOP to end."
        ),
    },
    "twain_presentation": {
        "label": "Letters Home - the presentation",
        "url": "https://mtolympusproject.org/wp-content/uploads/2026/12/letters-home-web720.mp4",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Letters "
            "Home - the presentation: my full conversation with "
            "Mark Twain, built only from his own writings. "
            "https://mtolympusproject.org/wp-content/uploads/2026/12/letters-home-web720.mp4 "
            "Reply STOP to end."
        ),
    },
    "huang": {
        "label": "the Jensen Huang and NVIDIA page",
        "url": "https://mtolympusproject.org/jensen-huang-nvidia/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Jensen Huang "
            "and NVIDIA - a Third Chair adventure into the man, the "
            "company, and the China question. "
            "https://mtolympusproject.org/jensen-huang-nvidia/ "
            "Reply STOP to end."
        ),
    },
    "debates": {
        "label": "The Debates page",
        "url": "https://mtolympusproject.org/the-debates/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: The Debates "
            "- six short audio debates from the Mount Olympus "
            "legislative notebooks, each arguing both sides from "
            "the record. https://mtolympusproject.org/the-debates/ "
            "Reply STOP to end."
        ),
    },
    "episode20": {
        "label": "Episode 20 of Jessie & Her Old Man — One School Day",
        "url": "https://mtolympusproject.org/jessie/jessie-and-her-old-man/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Jessie & Her "
            "Old Man, Episode 20 - One School Day. One school day "
            "across two centuries, from a one-room schoolhouse to "
            "an AI named Ada. "
            "https://mtolympusproject.org/jessie/jessie-and-her-old-man/ "
            "Reply STOP to end."
        ),
    },
    "ada": {
        "label": "the Meet Ada page",
        "url": "https://mtolympusproject.org/ada/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Meet Ada - "
            "a math tutor built on Utah's own standards, and her "
            "first class, December 20, 2026. "
            "https://mtolympusproject.org/ada/ "
            "Reply STOP to end."
        ),
    },
    "karellen_intro": {
        "label": "Meet Karellen",
        "url": "https://mtolympusproject.org/karellen-briefing-room/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Meet "
            "Karellen - sit down with the AI in his briefing room, "
            "and hear how he sees what is coming. "
            "https://mtolympusproject.org/karellen-briefing-room/ "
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
            "https://mtolympusproject.org/nvidia-chips-and-the-black-market/ "
            "Reply STOP to end."
        ),
    },
    "karellen_extraction": {
        "label": "the Karellen page on the extraction economy",
        "url": "https://mtolympusproject.org/the-extraction-economy/",
        "body": (
            "From Jessie, Steve Jepperson's assistant: Karellen on "
            "the extraction economy - one of his latest thought "
            "experiments on AI futures. "
            "https://mtolympusproject.org/the-extraction-economy/ "
            "Reply STOP to end."
        ),
    },
}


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
    numbers in canonical +1 form. Store entries win over seed."""
    merged = {}
    for entry in _seed_entries() + _store_entries():
        number = canonical(entry.get("number", ""))
        if number:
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


def check_optin(number, context=""):
    """THE opt-in gate: a deterministic, logged membership check.

    Returns {"number", "opted_in", "name", "context"} — number in
    canonical +1 form ("" when unparseable), name the list entry's
    name ("" when not on the list). Every call appends one line to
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
        "context": (context or "").strip(),
    }
    _log_check(verdict)
    print(
        "opt-in check: "
        + (target or "(unparseable number)")
        + (" -> ON list" if verdict["opted_in"] else " -> NOT on list")
        + (f" ({verdict['name']})" if verdict["name"] else "")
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


def _log_outcome(record):
    record = dict(record)
    record["ts"] = datetime.now(timezone.utc).astimezone(DENVER).isoformat()
    path = os.path.join(os.path.dirname(store_path()), "text-sends.jsonl")
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except Exception:  # noqa: BLE001 - logging must never block a send
        pass


def send_link_text(to_number, link, opener=None, verdict=None):
    """Send one approved link by text, if and only if the number has
    opted in. Returns a result dict; never raises.

    Gate: when `verdict` is given — the session's setup verdict, on
    the call path (see execute_send) — it governs: the send proceeds
    only if that verdict is ON and covers exactly this number, and
    NO fresh membership check runs (Steve's single-verdict design,
    Dec 24, 2026). Without a verdict (direct callers outside a
    session), the number is checked fresh through check_optin, as
    before."""
    if link not in LINKS:
        return {"ok": False, "error": "unknown_link"}
    to = canonical(to_number)
    if not to:
        result = {"ok": False, "error": "no_number"}
        _log_outcome({"to": to_number, "link": link, **result})
        return result
    if verdict is not None:
        if canonical(verdict.get("number", "")) != to or not verdict.get("opted_in"):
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
        print(
            "opt-in verdict (session-setup): "
            + to
            + " -> ON list"
            + (f" ({verdict.get('name')})" if verdict.get("name") else "")
            + "; send proceeding under the setup verdict",
            flush=True,
        )
    elif not check_optin(to, context="send_link_text")["opted_in"]:
        result = {"ok": False, "error": "not_opted_in", "to": to, "link": link}
        _log_outcome(result)
        return result
    if not outbound.configured():
        result = {"ok": False, "error": "texting_not_configured", "to": to, "link": link}
        if verdict is not None:
            result["verdict_source"] = "session-setup"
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
    if verdict is not None:
        result["verdict_source"] = "session-setup"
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
            "Bottle, the website, the Legislators Briefing Book, "
            "the Legislative Briefing Dashboard, the AI in Utah "
            "Education notebook page, the Utah Land Use notebook "
            "page, the Utah Tax Policy notebook page, the Utah "
            "Nuclear and Data Campus Futures notebook page, the "
            "Utah Space Futures notebook page, the Utah "
            "Homelessness notebook page, the Utah Economic and "
            "Community Development notebook page, the Jessie & Her "
            "Old Man podcast, the Meet Mark Twain "
            "page, the Letters Home teaser, the Letters Home "
            "presentation, the Jensen Huang page, The Debates "
            "page, Episode 20 of Jessie & Her Old Man, the Meet "
            "Ada page, the Meet Karellen page, Karellen on NVIDIA "
            "chips and the black market, and Karellen on the "
            "extraction economy. The result is the truth: only if it "
            "says the text was sent may you say so. If it says the "
            "number is not on the opt-in list, no text went out - "
            "explain the email opt-in and offer to take a message "
            "instead."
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
                        "briefing",
                        "dashboard",
                        "ai_education",
                        "land_use",
                        "tax_policy",
                        "nuclear_data",
                        "space_futures",
                        "homelessness",
                        "ecd",
                        "series",
                        "twain",
                        "twain_teaser",
                        "twain_presentation",
                        "huang",
                        "debates",
                        "episode20",
                        "ada",
                        "karellen_intro",
                        "karellen_nvidia",
                        "karellen_extraction",
                    ],
                    "description": "Which approved link to send.",
                },
            },
            "required": ["link"],
        },
    }
]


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
    if not verdict.get("opted_in"):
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
            "sent. Do not promise one. Explain the one email opt-in "
            "(email jessie@muse.ai with their mobile number in the "
            "body) and offer to take a message for Steve instead."
        )
        return json.dumps(result)
    result = send_link_text(verdict.get("number", ""), link, verdict=verdict)
    if result.get("ok"):
        result["note"] = (
            "The text was sent. You may tell the caller it is on its "
            "way to their phone."
        )
    elif result.get("error") == "not_opted_in":
        result["note"] = (
            "That number is NOT on the opt-in list, so no text was "
            "sent. Do not promise one. Explain the one email opt-in "
            "(email jessie@muse.ai with their mobile number in the "
            "body) and offer to take a message for Steve instead."
        )
    else:
        result["note"] = (
            "The text could not be sent. Apologize, say the text "
            "line is having trouble right now, and offer to take a "
            "message for Steve. Do not promise a text."
        )
    return json.dumps(result)
