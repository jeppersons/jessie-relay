"""Outbound calls: Jessie (the twin) dials OUT through Twilio.

Used by app.py's POST /call-me and GET/POST /voice-outbound:

1. /call-me (token-protected, allowlist-only) asks Twilio's REST API
   to place a call from Jessie's number to an allowed number, with
   the call's TwiML URL pointing at /voice-outbound on this service.
2. The call's "brief" — why she's calling — cannot ride the Twilio
   API call itself, so /call-me parks it in a short-lived in-memory
   store keyed by the callee number. /voice-outbound consumes it
   (one use, ~10-minute expiry) and passes it to the
   ConversationRelay session as a <Parameter>, so the brain knows
   the purpose before the callee says a word.
3. A second store keys the same brief by the call's Twilio CallSid
   (the CallSid bridge): the TAC adapter (tac_app.py) never fetches
   /voice-outbound, so the number-keyed store is invisible to it —
   but the adapter does know the call's SID when it builds the
   brain session, so /call-me ALSO parks the brief under the SID
   the REST API returns, and the adapter consumes it from there.

Safety shape:
- Only numbers in ALLOWED_CALL_NUMBERS (env, comma-separated;
  default: Steve's mobile only) can ever be dialed. app.py enforces
  this BEFORE any Twilio call is made.
- Dialing needs TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN (Fly secrets).
  Until they are set, configured() is False and /call-me answers
  503 — the endpoint is safe to deploy first and arm later.
- The Twilio HTTP call goes through urllib (already the relay's
  HTTP style in brain.py); tests inject a fake opener, so nothing
  here ever touches the network in tests.
"""

import base64
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

# Jessie's own Twilio number (the From on every outbound call).
DEFAULT_FROM_NUMBER = "+13853816262"
# The allowlist default: Steve's mobile, and nobody else.
DEFAULT_ALLOWED_NUMBERS = "+18017079100"

BRIEF_TTL_SECONDS = 600  # a parked brief dies after ~10 minutes

# number (normalized) -> (brief, parked-at monotonic timestamp)
_briefs = {}

# CallSid -> (brief, parked-at monotonic timestamp). The CallSid
# bridge store: /call-me parks here too, under the SID the Twilio
# REST API returns, and the TAC adapter (tac_app.py) consumes from
# here — it never fetches /voice-outbound, so the number-keyed
# store above is invisible to it, but it does know the call's SID
# when it builds the brain session.
_briefs_by_sid = {}


def normalize_number(number):
    """'+1 (801) 707-9100' -> '+18017079100'. Keeps a leading '+'."""
    raw = (number or "").strip()
    digits = "".join(ch for ch in raw if ch.isdigit())
    if not digits:
        return ""
    return ("+" if raw.startswith("+") else "") + digits


def allowed_numbers():
    raw = os.environ.get("ALLOWED_CALL_NUMBERS", DEFAULT_ALLOWED_NUMBERS)
    return {
        normalize_number(part) for part in raw.split(",") if part.strip()
    }


def is_allowed(number):
    return normalize_number(number) in allowed_numbers()


def from_number():
    return os.environ.get("TWILIO_FROM_NUMBER", DEFAULT_FROM_NUMBER)


def configured():
    """True only when both Twilio REST credentials are present."""
    return bool(
        os.environ.get("TWILIO_ACCOUNT_SID", "")
        and os.environ.get("TWILIO_AUTH_TOKEN", "")
    )


# -- the brief store ------------------------------------------------------

def store_brief(number, brief, now=None):
    now = time.monotonic() if now is None else now
    _briefs[normalize_number(number)] = ((brief or "").strip(), now)


def consume_brief(number, now=None):
    """Pop the brief parked for this number. Returns '' when there is
    none or it has expired — an outbound call with no brief simply
    runs as a plain conversation."""
    now = time.monotonic() if now is None else now
    entry = _briefs.pop(normalize_number(number), None)
    if entry is None:
        return ""
    brief, parked_at = entry
    if now - parked_at > BRIEF_TTL_SECONDS:
        return ""
    return brief


def drop_brief(number):
    _briefs.pop(normalize_number(number), None)


# -- the CallSid brief store (for the TAC adapter) -------------------------

def store_brief_for_sid(sid, brief, now=None):
    """Park a brief under a Twilio CallSid. No-op without a SID —
    a failed create_call has no call and nothing to bridge to."""
    sid = (sid or "").strip()
    if not sid:
        return
    now = time.monotonic() if now is None else now
    _briefs_by_sid[sid] = ((brief or "").strip(), now)


def consume_brief_for_sid(sid, now=None):
    """Pop the brief parked for this CallSid. Same one-use / TTL
    semantics as consume_brief: '' when there is none or it has
    expired — a session with no bridged brief is simply a call
    with nothing pre-briefed."""
    now = time.monotonic() if now is None else now
    entry = _briefs_by_sid.pop((sid or "").strip(), None)
    if entry is None:
        return ""
    brief, parked_at = entry
    if now - parked_at > BRIEF_TTL_SECONDS:
        return ""
    return brief


def drop_brief_for_sid(sid):
    _briefs_by_sid.pop((sid or "").strip(), None)


# -- the Twilio REST call -------------------------------------------------

def create_call(to_number, twiml_url, opener=None):
    """Place the call via Twilio's REST API.

    Returns (http_status, parsed_json_dict). On an HTTP error from
    Twilio, returns Twilio's status and its error body instead of
    raising, so app.py can hand the caller a clean JSON answer.
    `opener` is injectable for tests (defaults to urlopen).
    """
    sid = os.environ.get("TWILIO_ACCOUNT_SID", "")
    token = os.environ.get("TWILIO_AUTH_TOKEN", "")
    form = urllib.parse.urlencode(
        {
            "From": from_number(),
            "To": normalize_number(to_number),
            "Url": twiml_url,
        }
    ).encode()
    req = urllib.request.Request(
        f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json",
        data=form,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": "Basic "
            + base64.b64encode(f"{sid}:{token}".encode()).decode(),
        },
        method="POST",
    )
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode())
        except Exception:  # noqa: BLE001 - a non-JSON error body is still an answer
            body = {"message": "Twilio returned an error"}
        return exc.code, body
