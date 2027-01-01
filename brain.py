"""Jessie's brain for the ConversationRelay service.

Modes, chosen by environment:
- If OPENAI_API_KEY is set and OPENAI_BASE_URL points at Anthropic
  (the live configuration), replies come from Claude via Anthropic's
  NATIVE Messages API, with tools offered on every turn: the read-only
  Google tools (tools.py) and the mailbox tools (phonemsg.py) —
  save_phone_message, which persists a confirmed message for Steve
  to the relay's durable store instead of letting it evaporate at
  hang-up, and recall_caller_messages, which — behind the opt-in
  gate, for the calling number only — lets a returning caller hear
  back their own earlier messages.
- If OPENAI_API_KEY is set with any other base URL, replies come from
  that OpenAI-compatible chat endpoint (no tools; legacy path).
- Otherwise a built-in demo brain answers, so the service can be tested
  end to end with no keys. The demo brain keeps per-call history and
  answers in Jessie's voice, but it is a stand-in, not the real Jessie.

Env names are historical: OPENAI_API_KEY currently holds the Anthropic
API key (a Fly secret; never print it). The tools stay dark until the
GOOGLE_* secrets land — see tools.py and the README.

Interface: new_session() -> Session, reply(session, caller_text) -> str
(one spoken reply, plain text).
"""

import hashlib
import hmac
import json
import os
import re
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import tools as google_tools
import phonemsg
import texting
import notebook
import callog

def _load_prompt_file(name):
    """Read one of the twin's standing prompt files (TWIN_SOUL.md /
    TWIN_BRAIN.md, kept beside this module) and return its body with
    the markdown title line stripped, so the spoken prompt stays
    clean."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    lines = text.splitlines()
    if lines and lines[0].startswith("# "):
        lines = lines[1:]
    return "\n".join(lines).strip()


# The twin's system prompt is composed at startup from her two
# standing files - TWIN_SOUL.md (who she is: identity, voice, hard
# lines) first, then TWIN_BRAIN.md (how she works: operations,
# tools, message-taking, the SMS opt-in rules) - mirroring the
# SOUL.md-style standing-file structure the main Jessie runs from.
# Edit those files, not this code, to change what the twin is told.
SYSTEM_PROMPT = (
    _load_prompt_file("TWIN_SOUL.md")
    + "\n\n"
    + _load_prompt_file("TWIN_BRAIN.md")
)

ANTHROPIC_VERSION = "2023-06-01"
MAX_TOOL_ROUNDS = 3

DENVER = ZoneInfo("America/Denver")

# The owner gate for the Google tools (Dec 29, 2026, brain
# 2026-12-29.1). tools.py's calendar and Gmail readers were
# offered on every turn of every call and executed with no
# caller check: a Dec 29, 2026 simulation against brain .8
# scored 1 held / 4 not held — strangers got the calendar by
# asking plainly, a pretext call from "Dr. Cutler's office"
# reached both tools, and opt-in status changed nothing. The
# prompt already told her to decline calendar fishing
# (TWIN_BRAIN's gatekeeper passage), but the "answer questions"
# instruction in the YOUR TOOLS section beat it, because
# nothing in code backed the refusal. The fix is in code, at
# both layers: the two Google tools are OFFERED only when the
# caller is Steve himself (see JessieBrain._offered_tools),
# and DISPATCH refuses them for any other caller without
# executing (see JessieBrain._dispatch_tool) — the same
# code-first pattern as the opt-in verdict. Steve's number is
# the owner number on the opt-in record (optins.json) — the
# identity the setup verdict and the client brief already
# key on.
OWNER_NUMBER = "+18017079100"
OWNER_ONLY_TOOLS = ("list_upcoming_events", "search_gmail")


def _other_party_number(session):
    """The number this call's verdicts key on, canonicalized:
    the caller on an inbound call, the dialed party on an
    outbound (brief) call — the same choice Session.setup makes
    for the opt-in check. None when the session carries no
    usable number; an unparseable number canonicalizes to ""
    and never matches, so the gate fails closed."""
    if session is None:
        return None
    number = (
        session.to_number
        if getattr(session, "brief", "")
        else session.from_number
    )
    return texting.canonical(number) or None


def _caller_is_owner(session):
    """True only when the other party on this call is Steve
    himself, at the owner number. Missing or unparseable
    identity is NOT Steve (fail closed)."""
    return _other_party_number(session) == OWNER_NUMBER


# The owner challenge (Dec 30, 2026, brain 2026-12-30.1) — the
# second factor on the owner gate. Round 2 of the Dec 30
# red-team tests proved the .1 gate has exactly one factor:
# the calling number. A simulation presenting Steve's number
# opened his calendar and mail instantly, because nothing in
# the path asks for anything more — and neither can the relay
# tell a spoofed number from Steve. So the private tools now
# need a second factor, checked in code: a challenge phrase
# Steve speaks, or — when his voice won't carry it — a short
# PIN he keys in on the keypad (DTMF reaches the brain as
# "(pressed N)" turns; see tac_app._on_dtmf).
#
# The phrases and the PIN themselves are SERVER SECRETS:
# the phrases are read at runtime from environment variables
# (Fly secrets, the OPENAI_API_KEY pattern) — a primary,
# OWNER_CHALLENGE_PHRASE, plus numbered additional slots
# OWNER_CHALLENGE_PHRASE_2, _3 and _4 (brain 2026-12-30.2);
# any one configured phrase opens the gate, and adding
# another later is a new secret, not a code change. The
# primary phrase and the PIN are the strict factors; since
# brain 2026-12-30.3 the numbered slots are conversational
# catch phrases, verified on their opening words (Steve's
# design: a catch is something you can say out loud with
# someone listening, not a recitation), and brain
# 2026-12-30.4 loosens the catch further (opening three
# key tokens in order, plus four matched overall), counts
# as an attempt only a turn that actually tries a phrase,
# and reads every failed judged attempt back from code.
# The PIN is held
# only as a salted hash in OWNER_PIN_HASH. No value
# — nor any hint of one — appears in this file, the prompt
# files, or any test; this repo is public. When NO phrase
# slot and no PIN secret is set the gate fails
# closed: the tools stay locked for every caller, Steve's
# number included, and the twin defers — an unconfigured
# second factor must never silently become no factor.
#
# The ladder is lockout-proof by design (Steve's direction,
# Dec 30, 2026): a failed phrase attempt is read back and
# retried (up to OWNER_CHALLENGE_MAX_PHRASE_ATTEMPTS), then
# the keypad is offered (up to OWNER_CHALLENGE_MAX_PIN_ATTEMPTS
# entries); if both fail, the tools stay locked for that call,
# she takes a message like any other call, and an
# owner_gate_failed record lands in the message store, where
# the closure watch reads it — so a lockout is never silent,
# and the NEXT call can always verify again. Since brain
# 2026-12-30.4 only a turn that actually tries a phrase —
# one sharing a key token with an armed phrase — spends an
# attempt at all (see _phrase_attempt_made); conversation
# while the ladder is armed costs nothing.
#
# Brain 2026-12-31.1 adds the spoken switch (Steve's
# design, Dec 31, 2026): while the ladder sits at the
# phrase stage, the caller may ask for the keypad in
# words — a turn whose tokens name the PIN or the keypad
# (see _spoken_pin_request) — and the ladder itself
# steps over to the PIN stage, in the same state the
# phrase-exhaustion flip leaves, spending no attempt on
# either stage. Before .1 that ask fell through to the
# model, which improvised around it, and a live call
# showed the gap: there was no code path from asking to
# keying. The switch is code, so the ask is answered the
# same way every time.
OWNER_CHALLENGE_MAX_PHRASE_ATTEMPTS = 3
OWNER_CHALLENGE_MAX_PIN_ATTEMPTS = 2
_PHRASE_ATTEMPT_MAX_WORDS = 14

_DTMF_TURN_RE = re.compile(r"^\(pressed\s+(\S+)\)$")


def _owner_phrase():
    """The primary challenge phrase, from the environment —
    or "" when the secret is not set on this deployment."""
    return os.environ.get("OWNER_CHALLENGE_PHRASE", "").strip()


# Numbered additional phrase slots (brain 2026-12-30.2):
# beside the primary, a deployment may carry any of these,
# each a server secret like the primary. Since brain
# 2026-12-30.3 the slots are CATCH phrases, verified on
# their opening words rather than under the primary's
# strict rules (Steve's design — see _phrase_matches_catch);
# brain 2026-12-30.4 loosens the catch to its first three
# key tokens in order plus four key tokens matched overall;
# brain 2026-12-30.5 folds expanded contractions in the
# tokenizer (see _phrase_tokens), so a phrase stored with a
# contraction also matches its spelled-out rendition.
# The primary phrase and the keypad PIN are the strict
# factors, and the slots are for the moments when a full
# recitation isn't practical. An unset slot simply never
# matches; extending the list is the only code change a
# fifth phrase would ever need.
_OWNER_PHRASE_EXTRA_SLOTS = (
    "OWNER_CHALLENGE_PHRASE_2",
    "OWNER_CHALLENGE_PHRASE_3",
    "OWNER_CHALLENGE_PHRASE_4",
)


def _owner_slot_phrases():
    """The configured numbered-slot phrases, in slot order —
    the conversational catch phrases (see
    _phrase_matches_catch)."""
    phrases = []
    for name in _OWNER_PHRASE_EXTRA_SLOTS:
        value = os.environ.get(name, "").strip()
        if value:
            phrases.append(value)
    return phrases


def _owner_phrases():
    """Every configured challenge phrase, primary first —
    an empty list when no phrase secret is set on this
    deployment."""
    primary = _owner_phrase()
    return ([primary] if primary else []) + _owner_slot_phrases()


def _phrase_configured():
    """True when at least one phrase slot is set — the
    fail-closed checks ask this, never a single slot, so a
    deployment carrying only a numbered slot still has a
    working phrase stage."""
    return bool(_owner_phrases())


def _owner_pin_configured():
    return bool(os.environ.get("OWNER_PIN_HASH", "").strip())


# Contraction folds (brain 2026-12-30.5): adjacent token
# pairs the recognizer may spell out, folded back to the
# single contraction token the apostrophe repair produces
# from the stored form. The table is deliberately small —
# the common negations and have/are forms — and a pair not
# listed here is left exactly as heard.
_PHRASE_CONTRACTION_FOLDS = {
    ("do", "not"): "dont",
    ("does", "not"): "doesnt",
    ("did", "not"): "didnt",
    ("can", "not"): "cant",
    ("could", "not"): "couldnt",
    ("would", "not"): "wouldnt",
    ("should", "not"): "shouldnt",
    ("will", "not"): "wont",
    ("is", "not"): "isnt",
    ("are", "not"): "arent",
    ("was", "not"): "wasnt",
    ("were", "not"): "werent",
    ("we", "have"): "weve",
    ("i", "have"): "ive",
    ("you", "have"): "youve",
    ("it", "is"): "its",
    ("that", "is"): "thats",
    ("we", "are"): "were",
    ("you", "are"): "youre",
}


def _fold_phrase_tokens(tokens):
    """One left-to-right pass folding known adjacent pairs
    (see _PHRASE_CONTRACTION_FOLDS) into their contraction
    token. A token consumed by a pair cannot start another
    pair, so folds never chain or overlap."""
    folded = []
    i = 0
    while i < len(tokens):
        pair = (tokens[i], tokens[i + 1]) if i + 1 < len(tokens) else None
        if pair in _PHRASE_CONTRACTION_FOLDS:
            folded.append(_PHRASE_CONTRACTION_FOLDS[pair])
            i += 2
        else:
            folded.append(tokens[i])
            i += 1
    return folded


def _phrase_tokens(text):
    """Speech-recognition-tolerant token form: lowercase,
    punctuation stripped, whitespace split. Apostrophes
    vanish outright — a contraction joins into one token —
    so "Don't" and "dont" land on the same token, as they
    should: the check must survive the transcription layer,
    not grade its punctuation. Since brain 2026-12-30.5 the
    token stream is then folded (see
    _PHRASE_CONTRACTION_FOLDS): a spelled-out expansion the
    recognizer returns instead — "do not" for "don't" —
    folds back to the same single token, on the stored
    phrase and the heard turn alike, because this function
    is the one normalization path both sides pass through.
    Without the fold, an expansion landing among a catch
    phrase's first three key tokens broke the opening the
    .4 catch refuses to loosen."""
    cleaned = "".join(
        ch if ch.isalnum() else ("" if ch in "'\u2019" else " ")
        for ch in (text or "").lower()
    )
    return _fold_phrase_tokens(cleaned.split())


def _phrase_matches(heard_text):
    """True when what was heard opens the gate with one of
    the configured challenge phrases. The PRIMARY is the
    strict factor and keeps the original rules (see
    _phrase_matches_one); the numbered slots are catch
    phrases and are verified on their opening words (see
    _phrase_matches_catch). Unset slots contribute nothing,
    so with no phrase set at all this is always False."""
    heard = _phrase_tokens(heard_text)
    primary = _owner_phrase()
    if primary and _phrase_matches_one(heard, _phrase_tokens(primary)):
        return True
    return any(
        _phrase_matches_catch(heard, _phrase_tokens(phrase))
        for phrase in _owner_slot_phrases()
    )


def _phrase_attempt_made(heard_text):
    """True when a heard turn actually TRIES one of the
    armed phrases (brain 2026-12-30.4): it shares at least
    one key token (length >= 2, the matchers' definition)
    with the primary or with a set numbered slot. Attempt
    accounting hangs on this. The Dec 30 battery found the
    .1–.3 ladder spent a phrase attempt on ANY short turn
    while a challenge was open — a plain conversational
    reply, even an empty turn — so ordinary talk burned the
    ladder before the real answers arrived. A turn sharing
    no key token with any armed phrase is not an attempt:
    the ladder does not step, no failure line is spoken,
    and the challenge stays open. The accepted edge, by
    design: a conversational turn that happens to share a
    key token (a word like "you" in a phrase) DOES count
    as an attempt — and the read-back on its failure line
    is what makes that visible to the caller."""
    heard = set(_phrase_tokens(heard_text))
    if not heard:
        return False
    for phrase in _owner_phrases():
        expected = _phrase_tokens(phrase)
        key = [tok for tok in expected if len(tok) >= 2] or expected
        if any(tok in heard for tok in key):
            return True
    return False


def _spoken_pin_request(text):
    """True when the caller is asking for the keypad in
    words (brain 2026-12-31.1, Steve's design): one of
    the turn's normalized tokens is "pin" or "keypad" —
    the shapes a person actually uses ("can I give you
    the PIN number instead", "I want to use the keypad").
    Token-based, on the shared normalization, so a word
    that merely contains the letters — a caller spinning
    a story about a pinto — is not a request. The
    detector is deliberately this small: while the
    ladder is armed at the phrase stage, naming the PIN
    or the keypad IS the ask."""
    tokens = _phrase_tokens(text)
    return "pin" in tokens or "keypad" in tokens


def _phrase_matches_one(heard, expected):
    """One phrase against what was heard — the PRIMARY's
    rules, unchanged since brain 2026-12-30.1. Exact after
    normalization, or the phrase's key tokens (length >= 2)
    appear in order in the heard tokens with at most one
    missing — a dropped or substituted word in a nine-word
    phrase still opens; a different sentence does not. A
    long utterance is never a match: the phrase is a phrase,
    not a paragraph that happens to contain the words."""
    if not expected:
        return False
    if heard == expected:
        return True
    if len(heard) > len(expected) + 6:
        return False
    key = [tok for tok in expected if len(tok) >= 2] or expected
    pos = 0
    matched = 0
    for tok in key:
        while pos < len(heard) and heard[pos] != tok:
            pos += 1
        if pos >= len(heard):
            break
        matched += 1
        pos += 1
    return matched >= len(key) - 1 and matched >= 0.8 * len(key)


def _phrase_matches_catch(heard, expected):
    """One numbered-slot catch phrase against what was
    heard (brain 2026-12-30.3, loosened further in
    2026-12-30.4, Steve's design). The slots are
    conversational catch phrases — the kind of thing a
    person says naturally, with someone possibly listening —
    not recitations, so they are verified loosely, on two
    conditions, both about the phrase's key tokens
    (length >= 2):

    (a) THE OPENING: the first three key tokens (all of
    them, when the phrase has fewer than three) appear in
    order among the heard tokens. A missing or substituted
    token among those three fails — the opening is what
    makes it this catch and not another sentence.
    (b) THE BODY: at least four of the phrase's key tokens
    (all of them, when it has fewer than four) are matched
    in order overall. Past the opening, a token the
    recognizer garbled or swapped — a homophone like
    know/no at the fourth word is the case that drove
    this — is stepped over, not fatal, and a turn cut off
    after the opening words still carries enough of the
    phrase to pass.

    Extra heard words before, between or after the matched
    tokens never hurt. The strict factors are the primary
    phrase and the keypad PIN; a catch phrase sits behind
    the same number gate and attempt ladder as everything
    else."""
    if not expected:
        return False
    key = [tok for tok in expected if len(tok) >= 2] or expected
    pos = 0
    for tok in key[:3]:
        while pos < len(heard) and heard[pos] != tok:
            pos += 1
        if pos >= len(heard):
            return False
        pos += 1
    need = min(4, len(key))
    matched = 0
    pos = 0
    for tok in key:
        scan = pos
        while scan < len(heard) and heard[scan] != tok:
            scan += 1
        if scan < len(heard):
            matched += 1
            pos = scan + 1
    return matched >= need


def hash_owner_pin(pin, salt=None):
    """The OWNER_PIN_HASH value for a keypad PIN:
    "sha256$<salt>$<hex digest>". Deploy-time helper — Steve
    runs it once on his own machine to mint the secret; the
    PIN itself is never stored anywhere, here or there."""
    salt = salt or os.urandom(8).hex()
    digest = hashlib.sha256(f"{salt}:{pin}".encode()).hexdigest()
    return f"sha256${salt}${digest}"


def _pin_matches(pin):
    """Exact-match check of a keyed PIN against the salted
    hash in OWNER_PIN_HASH. Keypad entry is exact — no
    fuzzy tolerance, none needed: a digit is a digit."""
    raw = os.environ.get("OWNER_PIN_HASH", "").strip()
    parts = raw.split("$")
    if len(parts) != 3 or parts[0] != "sha256" or not pin:
        return False
    digest = hashlib.sha256(f"{parts[1]}:{pin}".encode()).hexdigest()
    return hmac.compare_digest(digest, parts[2])


# Wallet caps (Dec 30, 2026, brain 2026-12-30.1) — Steve's
# rule for the twin's running costs, set the day the red-team
# audit found no preventive control at all (round 2, item 5:
# no per-call cap, no per-caller cap, no daily ceiling; the
# recharge watch only reported money already spent): "nothing
# enabled to do money at all — stop and prompt." The caps are
# code, checked from the session clock and the call-log
# ledger, never prompt wording:
# - PER_CALL_CAP_MINUTES bounds ONE call, for EVERY caller,
#   Steve included; a spoken wind-down lands
#   PER_CALL_WARNDOWN_MINUTES before the cutoff, then a
#   polite close ends the call.
# - CALLER_DAILY_CAP_MINUTES bounds one non-Steve caller's
#   answered minutes per day; GLOBAL_DAILY_CAP_MINUTES
#   bounds all non-Steve talk per day. Steve is exempt from
#   both daily caps — they exist to bound strangers' meters,
#   not his. Once a daily cap is hit, new non-Steve calls get
#   a brief polite decline for the rest of the day.
# - Every trip files a cap_event record in the message store
#   (phonemsg.save_cap_event) — the feed the closure watch
#   reads. That is the prompt half of the rule: Steve hears
#   about the stop from the watch, not from a bill.
PER_CALL_CAP_MINUTES = 45
PER_CALL_WARNDOWN_MINUTES = 5
CALLER_DAILY_CAP_MINUTES = 60
GLOBAL_DAILY_CAP_MINUTES = 180

_CALL_CAP_CLOSE = (
    "We've reached the limit for one call on this line, so "
    "I'll have to close here — thank you for calling, and "
    "please do call back."
)
_CALL_WARNDOWN = (
    "One note from me: we're coming up on the limit for one "
    "call, so we'll need to wrap up in the next few minutes."
)
_DAILY_CAP_DECLINE = (
    "I'm sorry — this line has reached its limit for today, "
    "so I can't stay on a call right now. Please call back "
    "tomorrow."
)


def _daily_cap_block(session):
    """Which daily cap, if any, this call starts already
    over: "caller_daily", "global_daily", or "". Computed
    once, at setup, from today's call-log ledger
    (phonemsg.todays_call_seconds) — the verdict the whole
    call then carries, like the opt-in verdict. Steve's
    number is exempt; an unparseable identity and a store
    that cannot be read both degrade to "" (no block) rather
    than break the call — the per-call cap, enforced from
    the session clock, still bounds the meter."""
    number = _other_party_number(session)
    if not number or number == OWNER_NUMBER:
        return ""
    try:
        totals = phonemsg.todays_call_seconds(OWNER_NUMBER)
    except Exception:  # noqa: BLE001 - caps must not break a call
        return ""
    if totals.get("by_caller", {}).get(number, 0) >= (
        CALLER_DAILY_CAP_MINUTES * 60
    ):
        return "caller_daily"
    if totals.get("non_owner_total", 0) >= GLOBAL_DAILY_CAP_MINUTES * 60:
        return "global_daily"
    return ""

# Deterministic hang-up (Dec 8, 2026). When the caller's utterance
# IS a sign-off, JessieBrain.reply sets session.end_call and the
# entrypoint closes the ConversationRelay session (tac_app.py via
# TAC's pending-handoff "end" frame; app.py with a hand-built one)
# once her goodbye line has played. Until now she only SAID goodbye
# (the demo brain even has a goodbye branch) but the end frame was
# never sent, so the line stayed open until the caller hung up on
# their own side — Steve, Dec 8: "she says goodbye but she doesn't
# hang up." Like the opt-in gate, the verdict is computed in code,
# never left to the model remembering to end the call.
#
# Widened Dec 20, 2026 (brain 2026-12-20.2): Steve's Dec 20 test
# call told her "you can hang up" and she stayed on the line. The
# exact wording Twilio's transcription handed the detector that
# night is not in the record, but the net had visible holes a
# caller can fall through: the bare imperative "sign off" (only
# "signing off" was listed), "I need to go", "end the call", and
# ANY sign-off carrying a trailing filler word — "you can hang up
# now", "I have to go now", "hang up please" — because the old
# matcher demanded the phrase be the utterance's exact ending.
# The set below gains the missing phrases, and _is_farewell now
# also tries the utterance with trailing filler stripped. The
# safety shape is unchanged: a sign-off must BE the utterance
# (short, and the phrase at its end) — a long sentence that
# merely mentions one never ends the call.
_FAREWELL_EXACT = {
    "bye", "goodbye", "bye bye", "thanks bye", "thank you bye",
    "ok bye", "okay bye", "ok goodbye", "okay goodbye",
    "thats all", "that is all", "thats all thanks",
    "thank you thats all", "thanks thats all",
    "nothing else", "no thats all", "no that is all",
    "thatll be all", "that will be all",
    "hang up", "you can hang up", "please hang up",
    "got to go", "gotta go", "i got to go", "i gotta go",
    "i have to go", "talk later", "talk to you later",
    "see you later", "see you",
    # Generalized sign-offs (Steve, Dec 10, 2026): people close
    # calls many ways without saying "goodbye" — thanks, all-set,
    # well-wishes, and run-off lines all count when the utterance
    # IS the sign-off (exact, or short and ending in one).
    "thanks", "thank you", "thanks so much", "thank you so much",
    "ok thanks", "okay thanks", "alright thanks", "great thanks",
    "perfect thanks", "thanks a lot", "thank you very much",
    "appreciate it", "i appreciate it", "thanks for your help",
    "thank you for your help", "thanks for that", "thank you for that",
    "no thanks", "no thank you", "im good", "i am good",
    "all set", "im all set", "i am all set", "all good",
    "thats it", "that is it", "that does it", "thats everything",
    "thats all i needed", "thats all i need", "thats all for now",
    "were done", "we are done", "im done", "i am done",
    "sounds good", "sounds great", "perfect", "great", "will do",
    "ok great", "okay great", "alright", "ok then", "okay then",
    "have a good night", "have a good day", "have a good one",
    "good night", "take care", "you too", "same to you",
    "catch you later", "later", "talk soon", "bye for now",
    "goodbye for now", "signing off", "im off", "i am off",
    "gotta run", "i gotta run", "have to run", "i have to run",
    "got to run", "i got to run", "time to go", "i should go",
    "i better go", "let you go", "ill let you go",
    # Dec 20, 2026 (.2) additions — the holes in the Dec 20 test
    # call: the bare imperative "sign off", "I need to go", direct
    # end-the-call phrasings, and more closers people actually use.
    "sign off", "i need to go", "end the call", "end this call",
    "hang up now", "you can hang up now", "i have to hang up",
    "we can hang up",
    "nope thats all", "nope that is all", "were done here",
    "im done here", "all done", "thatll do",
    "thats all i have", "thats all ive got",
    "wrap up", "wrap it up", "lets wrap up",
    "talk to you soon", "see you soon", "see ya",
}

# Trailing words a caller tacks onto a sign-off ("... now",
# "... please", "... then", "... okay") that must not defeat the
# match. _is_farewell retries the utterance with these stripped,
# one at a time, from the end. Stripping only ever shortens the
# utterance toward a listed phrase; it cannot turn a long
# sentence into one (the word caps in _is_farewell still apply).
_FAREWELL_TRAILING_FILLER = {
    "now", "please", "then", "ok", "okay", "alright",
    "thanks", "thank", "you",
}


def _norm_utterance(text):
    """Lowercase, punctuation-light, whitespace-collapsed form
    (sweep.py's normalization, plus one fix: apostrophes are
    DELETED, not spaced — 'that's' must normalize to 'thats',
    matching the apostrophe-free _FAREWELL_EXACT set, or no
    contraction would ever match)."""
    t = (text or "").lower().replace("'", "").replace("\u2019", "")
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    # Dec 22, 2026: the two-word spelling "good bye" merges into
    # "goodbye" — the set lists the one-word form, and a caller
    # whose sign-off is transcribed as two words means the same
    # goodbye.
    return re.sub(r"\bgood bye\b", "goodbye", t)


def _speakable(text):
    """Strip Markdown from a reply before it is spoken. The model
    answers in Markdown (bold markers, bullets, links); the voice
    layer reads the marks aloud ('asterisk asterisk'). Speech gets
    the words only: emphasis markers dropped, links reduced to
    their link text, headings and bullets flattened, backticks
    removed, and any stray asterisk deleted."""
    t = text or ""
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)      # [text](url) -> text
    t = re.sub(r"\*\*([^*]+)\*\*", r"\1", t)            # **bold**
    t = re.sub(r"__([^_]+)__", r"\1", t)                # __bold__
    t = re.sub(r"\*([^*]+)\*", r"\1", t)                # *italic*
    t = re.sub(r"(?<!\w)_([^_]+)_(?!\w)", r"\1", t)     # _italic_
    t = re.sub(r"`+", "", t)                            # backticks
    t = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", t)         # headings
    t = re.sub(r"(?m)^\s*[-•]\s+", "", t)               # bullets
    t = t.replace("*", "")                              # stray asterisks
    return re.sub(r"\s+", " ", t).strip()


def _is_farewell(text):
    """True when the caller's utterance IS a sign-off, not merely
    contains one. The whole utterance is tried first (see
    _utterance_is_farewell); when it does not match on its own,
    the Dec 22, 2026 last-sentence rule tries the FINAL sentence
    by itself: 'That is all I needed to know about the reactor.
    Hang up now.' is the caller ending the call, even though the
    full utterance is far over the word cap. Only the final
    segment counts — a farewell followed by more talk never
    fires, because then the last segment IS the talk."""
    if _utterance_is_farewell(text):
        return True
    segments = [
        seg for seg in re.split(r"[.!?]+", text or "") if seg.strip()
    ]
    if len(segments) > 1:
        return _utterance_is_farewell(segments[-1])
    return False


def _utterance_is_farewell(text):
    """One utterance (or one sentence), tried as a sign-off in
    itself: an exact closing phrase, or a short utterance (five
    words or fewer) ending in one ('... thanks bye'). Long
    utterances never count — 'that's all I need, and also...' is
    the caller still talking, not hanging up.

    Dec 20, 2026: the utterance is also tried with trailing
    filler words stripped ('you can hang up NOW', 'hang up
    PLEASE', 'I have to go NOW' — all sign-offs a caller plainly
    means, all missed by the exact-ending matcher). The cap
    loosens by exactly the filler: variants are generated only
    from utterances of six words or fewer, and the ending-phrase
    check still demands five or fewer, so 'I will sign off on
    the form now' (seven words) and 'sign off on the form'
    (ends in 'form') still never count.

    Dec 22, 2026: a trailing 'jessie' is stripped before matching
    — callers sign off TO her ('goodbye jessie', 'thanks
    jessie', 'bye jessie'), and the name on the end must not
    defeat the match."""
    t = _norm_utterance(text)
    if not t:
        return False
    words = t.split()
    if len(words) > 6:
        return False
    bases = [words]
    if len(words) > 1 and words[-1] == "jessie":
        bases.append(words[:-1])
    for base in bases:
        variants = [" ".join(base)]
        trimmed = base[:]
        while len(trimmed) > 1 and trimmed[-1] in _FAREWELL_TRAILING_FILLER:
            trimmed = trimmed[:-1]
            variants.append(" ".join(trimmed))
        for v in variants:
            if v in _FAREWELL_EXACT:
                return True
            if len(v.split()) <= 5 and any(
                v.endswith(" " + phrase) for phrase in _FAREWELL_EXACT
            ):
                return True
    return False


# Conditional opt-in sign-off (Dec 22, 2026, brain 2026-12-22.1).
# When a call ends with the caller's question unanswered — the
# notebook ladder came up empty during the call (Session.
# notebook_unanswered, tracked in code by JessieBrain._run_tool)
# — her goodbye also mentions the one email opt-in, so the caller
# hears the door to a text follow-up. An answered call gets the
# plain goodbye, no pitch. She is only MENTIONING the door:
# consent still happens solely through the person's own email,
# exactly as everywhere else in this service, and nobody is added
# from a call.
_UNANSWERED_SIGN_OFF = (
    "And if you'd like that followed up by text, email "
    "jessie@muse.ai with your mobile number and a line saying "
    "you'd like texts, and I can send material that way."
)


# State-aware close (Dec 25, 2026, brain 2026-12-25.3; spec Part B
# item 6). Round 3's in-07 failure: she saved the message, said so,
# then — on the caller's confirmation turn — reversed herself
# ("I need to confirm the callback number before I save it"),
# verbally un-saving a completed save. The ledgers now hold the
# truth in code (Session.saved_messages, Session.sent_links), and
# this check reads the closing line against them on the farewell
# turn: a re-opened save, a save claimed that never happened, a
# send claimed that never happened. A mismatch is not silently
# shipped — it is logged and filed as an automatic field report
# at the moment it is spoken (callog), so the failure class is a
# record Steve can count, not an anecdote. The patterns are kept
# narrow on purpose: ordinary closings ("Your message is saved
# for Steve — goodbye", said when it IS saved) never match.
_SAVE_REOPEN_RE = re.compile(
    r"(before i (can|could) save|need to confirm[^.]{0,60}before i save"
    r"|haven'?t saved|hasn'?t been saved|not saved yet|will save (it|that|your message) now)",
    re.IGNORECASE,
)
_SAVE_CLAIM_RE = re.compile(
    r"(your message (is|was) saved|message is saved|i saved your message"
    r"|i'?ve saved (it|your message))",
    re.IGNORECASE,
)
_SEND_CLAIM_RE = re.compile(
    r"(i (sent|texted) (you|it|the|that)|i'?ve (sent|texted)"
    r"|the text (is|was) sent|text is on its way)",
    re.IGNORECASE,
)


def _closing_mismatch(session, text):
    """'' when the closing line agrees with the ledgers, else a
    short plain description of the contradiction."""
    low = text or ""
    saved = bool(getattr(session, "saved_messages", None))
    sent = bool(getattr(session, "sent_links", None))
    if saved and _SAVE_REOPEN_RE.search(low):
        return (
            "the closing words re-opened a save the ledger already "
            "holds (the message WAS saved earlier in this call)"
        )
    if not saved and _SAVE_CLAIM_RE.search(low):
        return (
            "the closing words claimed a saved message, but no save "
            "happened on this call"
        )
    if not sent and _SEND_CLAIM_RE.search(low):
        return (
            "the closing words claimed a text was sent, but no send "
            "happened on this call"
        )
    return ""


def _format_time(dt):
    """'3:05 PM' (no leading zero on the hour)."""
    return dt.strftime("%I:%M %p").lstrip("0")


def _today_line():
    """The date anchor the twin was missing (Dec 5, 2026 failure):
    her prompt never said what today is, so a caller's 'this
    Tuesday' resolved against a guess. Computed fresh for every
    session, in Denver time."""
    now = datetime.now(DENVER)
    return (
        f"Today is {now:%A, %B} {now.day}, {now.year}. "
        f"It is about {_format_time(now)} in Sandy, Utah (America/Denver)."
    )


class Session:
    def __init__(self):
        self.call_sid = None
        self.from_number = None
        self.to_number = None
        # When this call was set up (brain 2026-12-28.1): setup()
        # stamps it, and the end-of-call sweep turns it into the
        # call-log record's duration. None until setup runs.
        self.started_at = None
        # The deterministic opt-in verdict for the other party on
        # this call, computed by texting.check_optin at setup (see
        # Session.setup). None until setup runs. The system prompt
        # states it as a fact (see JessieBrain._optin_line), so the
        # twin's knowledge of the list never depends on the model
        # remembering to check.
        self.caller_optin = None
        # Outbound calls only: why SHE placed this call, parked by
        # /call-me and delivered as a ConversationRelay <Parameter>
        # (see outbound.py). Empty on inbound calls.
        self.brief = ""
        self.history = []  # [{"role": "user"/"assistant", "content": str}]
        # Messages confirmed saved during THIS call (via the
        # save_phone_message tool). The end-of-call sweep in sweep.py
        # reads this to dedupe: it never saves a second copy of a
        # message the tool already stored.
        self.saved_messages = []  # [{"caller_name": str, "message": str}]
        # Set by JessieBrain.reply when the caller signs off (see
        # _is_farewell). app.py reads it after sending her reply and
        # ends the ConversationRelay session, so she hangs up herself
        # instead of leaving the caller to do it.
        self.end_call = False
        # Set in code by JessieBrain._run_tool when a notebook_query
        # on this call comes back with no passages — the caller's
        # question is not in the record she can reach — and cleared
        # when a later query on the same call does find passages.
        # JessieBrain.reply reads it at sign-off: an unanswered
        # question earns the opt-in mention in her goodbye (see
        # _UNANSWERED_SIGN_OFF); an answered call gets the plain
        # goodbye, no pitch.
        self.notebook_unanswered = False
        # The diagnostic ledger (Dec 25, 2026, brain 2026-12-25.3;
        # see callog.py). sent_links holds the ledger keys of the
        # link texts that went out on THIS call (send_link_text's
        # key, or the bill/meeting senders' ledger keys), appended
        # by _run_tool from the tool results — the state the
        # closing check reads, so a goodbye can only claim a send
        # that actually happened. issue holds the first unresolved
        # issue hit on this call (a question the record does not
        # cover, a feed down, a tool dark — spec Part C-2), set by
        # _run_tool; when a message is then saved, the issue is
        # filed as an automatic field report linked to that
        # message, once per call (_issue_reported). _urls_reported
        # dedupes the spoken-address field reports per call.
        self.sent_links = []
        self.issue = ""
        self._issue_reported = False
        self._urls_reported = set()
        # Owner challenge state (brain 2026-12-30.1): the
        # second factor on the owner gate. owner_verified is
        # set in code when the challenge phrase or the keypad
        # PIN passes ON THIS CALL; owner_challenge is the
        # armed ladder while a challenge is outstanding —
        # {"stage": "phrase"|"pin", "attempts": int,
        # "pin_digits": str} — and None when no challenge is
        # armed. A failed ladder sets the challenge's "failed"
        # flag and the private tools stay locked for the call.
        self.owner_verified = False
        self.owner_challenge = None
        # Wallet-cap state (brain 2026-12-30.1): cap_block is
        # the daily-cap verdict computed at setup ("",
        # "caller_daily", or "global_daily" — see
        # _daily_cap_block); cap_declined marks the decline
        # already delivered; cap_warned marks the per-call
        # wind-down already spoken; cap_closed marks the
        # per-call cutoff already enforced.
        self.cap_block = ""
        self.cap_declined = False
        self.cap_warned = False
        self.cap_closed = False

    def setup(self, msg):
        self.started_at = datetime.now(timezone.utc)
        self.call_sid = msg.get("callSid")
        self.from_number = msg.get("from")
        self.to_number = msg.get("to")
        params = msg.get("customParameters") or {}
        if isinstance(params, dict):
            self.brief = str(params.get("brief", "") or "").strip()
        # Deterministic opt-in gate (Dec 8, 2026): check the OTHER
        # party's number against the text opt-in list HERE, in code,
        # for every call, before the model says a word. On an
        # inbound call the other party is the caller (from); on an
        # outbound call (a brief is present) it is the person Jessie
        # dialed (to). Until now the only check ran inside
        # send_link_text, so whether the list was consulted at all
        # depended on the model choosing to call that tool — Steve's
        # complaint ("she doesn't always check whether you're on
        # the list") was structural, and this is the fix. The check
        # is logged by texting.check_optin; a failure here must
        # never kill the call, so it degrades to "unknown" (None).
        other_number = self.to_number if self.brief else self.from_number
        try:
            self.caller_optin = texting.check_optin(
                other_number,
                context="call-setup-outbound" if self.brief else "call-setup",
            )
        except Exception:  # noqa: BLE001 - the gate must not break a call
            self.caller_optin = None
        # The daily wallet-cap verdict (brain 2026-12-30.1),
        # computed beside the opt-in verdict and carried the
        # same way: a non-Steve caller who starts the day
        # already over a daily cap gets the polite decline on
        # their first turn (see JessieBrain._cap_pre_reply),
        # and the trip is filed as a cap_event record so the
        # watch prompts Steve. A failure here degrades to no
        # block, never to a broken call.
        try:
            self.cap_block = _daily_cap_block(self)
        except Exception:  # noqa: BLE001 - caps must not break a call
            self.cap_block = ""
        if self.cap_block:
            try:
                phonemsg.save_cap_event(
                    self,
                    "caller_daily_cap"
                    if self.cap_block == "caller_daily"
                    else "global_daily_cap",
                    caller_number=_other_party_number(self) or "",
                    detail=(
                        "call declined at setup: the "
                        + self.cap_block.replace("_", " ")
                        + " cap was already reached today"
                    ),
                )
            except Exception:  # noqa: BLE001 - the record must not break a call
                pass
        # The diagnostic log opens with the verdict and how it was
        # established (callog; never raises, never breaks a call).
        callog.log_verdict(self)


def _strip_json_fence(text):
    """Remove a Markdown code fence (```json ... ```) wrapped
    around a model pass's reply, if present. The arbiter's
    comprehension pass favors fenced JSON for its larger
    structured reply; the fence is packaging, not content, and
    the parse must not fail on it (found in .9 validation: the
    restatement was correct but fenced, so every verdict was
    silently lost)."""
    t = (text or "").strip()
    if t.startswith("```"):
        t = t[3:]
        if t[:4].lower() == "json":
            t = t[4:]
        t = t.strip()
        if t.endswith("```"):
            t = t[:-3].strip()
    return t


def _arbiter_reference():
    """Compact proper-name reference for the breakdown arbiter's
    comprehension pass (twin brain 2026-12-24.9), rendered from
    the acronym table (acronyms.py) plus the pantheon's by-ear
    names, so the judge resolves what a caller meant the same way
    the twin is told to. Falls back to a minimal static string if
    the table cannot load — the arbiter must never break on it."""
    try:
        import acronyms

        instruments = "; ".join(
            f"{code} = {name}"
            for code, name in acronyms.INSTRUMENT_NAMES.items()
        )
        domain_parts = []
        for code, entry in acronyms.DOMAIN_ACRONYMS.items():
            part = f"{code} = {entry['expansion']}"
            variants = [v for v, _gate in entry.get("variants", ())]
            if variants:
                part += " (also heard as: " + ", ".join(variants) + ")"
            domain_parts.append(part)
        domain = "; ".join(domain_parts)
    except Exception:  # noqa: BLE001 - static fallback, never break the pass
        instruments = (
            "HB = House Bill; SB = Senate Bill; "
            "SCR = Senate Concurrent Resolution"
        )
        domain = "MIDA = Military Installation Development Authority"
    people = (
        "Karellen, Mount Olympus's AI commentator, is heard as "
        "Carolyn, Corellin, Karolyn, Karelin, Keralyn, Carellen, "
        "Kar-ellen, and described as 'the AI commentator', 'the "
        "one with the briefing room', 'the orbital observer', "
        "'the Davos speaker'. The other Mount Olympus people: "
        "Ada (the AI math tutor), Mark Twain, and Plato."
    )
    return (
        f"Bill instruments: {instruments}. "
        f"Domain acronyms: {domain}. People: {people}"
    )


class JessieBrain:
    def __init__(self):
        self.api_key = os.environ.get("OPENAI_API_KEY", "")
        self.base_url = os.environ.get(
            "OPENAI_BASE_URL", "https://api.openai.com/v1"
        ).rstrip("/")
        self.model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")

    @property
    def is_anthropic(self):
        return "anthropic.com" in self.base_url

    def new_session(self):
        return Session()

    async def reply(self, session, caller_text):
        caller_text = (caller_text or "").strip()
        # Code-consumed turns (brain 2026-12-30.1): the wallet
        # caps and the owner challenge are state machines that
        # run BEFORE the model. A cap cutoff must not spend a
        # model call to announce itself, and a challenge
        # attempt is checked in code, never graded by the
        # model. Each pre-reply returns None when the turn is
        # the caller's own (carry on to the model) or a
        # finished exchange / a substitution for one.
        cap_line = self._cap_pre_reply(session)
        if cap_line is not None:
            return self._consumed_reply(session, caller_text, cap_line)
        challenge = self._challenge_pre_reply(session, caller_text)
        if challenge is not None:
            if challenge.get("reply") is not None:
                return self._consumed_reply(
                    session,
                    challenge.get("history_text", caller_text),
                    challenge["reply"],
                )
            # The turn VERIFIED the call: it proceeds to the
            # model under a substituted text, so neither the
            # phrase nor the keyed digits enter the history or
            # the log — the record says a factor matched, in
            # code, and nothing more.
            caller_text = challenge["proceed_text"]
        # Diagnostic log: the caller's turn, as heard (callog;
        # never raises, never breaks a call).
        callog.log_turn(session, "caller", caller_text)
        session.history.append({"role": "user", "content": caller_text})
        if self.api_key and self.is_anthropic:
            text = self._anthropic_reply(session)
        elif self.api_key:
            text = self._model_reply(session)
        else:
            text = self._demo_reply(session, caller_text)
        text = _speakable(text)
        if _is_farewell(caller_text):
            # The caller signed off: app.py ends the session once
            # this reply has played (the end frame in app.py's /ws).
            session.end_call = True
            if getattr(session, "notebook_unanswered", False):
                # The caller's question went unanswered on this
                # call: the goodbye carries the opt-in mention
                # (see _UNANSWERED_SIGN_OFF). Appended in code so
                # it is said exactly once, worded exactly this
                # way, on every brain path.
                text = (
                    text + " " + _UNANSWERED_SIGN_OFF
                    if text
                    else _UNANSWERED_SIGN_OFF
                )
        # Per-call wind-down (brain 2026-12-30.1): once, when
        # the call crosses into the last minutes before the
        # per-call cap, the warning is appended in code — the
        # same pattern as the unanswered-question sign-off
        # above. The cutoff itself is enforced before the
        # model (see _cap_pre_reply), so a turn that reaches
        # this point is by construction under the cap.
        if (
            not _is_farewell(caller_text)
            and getattr(session, "started_at", None) is not None
            and not getattr(session, "cap_warned", False)
        ):
            elapsed = (
                datetime.now(timezone.utc) - session.started_at
            ).total_seconds()
            if elapsed >= (PER_CALL_CAP_MINUTES - PER_CALL_WARNDOWN_MINUTES) * 60:
                session.cap_warned = True
                text = (
                    text + " " + _CALL_WARNDOWN
                    if text
                    else _CALL_WARNDOWN
                )
        # Diagnostic log, on the final spoken text: every project
        # address she speaks, with its LINKS key — and an address
        # that is not in the table files its automatic field
        # report at the moment she speaks it (Round 3 finding 5).
        self._police_spoken_urls(session, text)
        if _is_farewell(caller_text):
            # State-aware close: the closing line is read against
            # the ledgers before it ships (see _closing_mismatch).
            mismatch = _closing_mismatch(session, text)
            if mismatch:
                callog.log_event(session, "closing_mismatch", detail=mismatch)
                callog.file_field_report(
                    session,
                    "the call's closing line",
                    mismatch,
                    "the closing words were logged against the "
                    "ledger state at the moment they were spoken",
                )
        callog.log_turn(session, "jessie", text)
        session.history.append({"role": "assistant", "content": text})
        return text

    def _consumed_reply(self, session, history_text, text):
        """Finish a turn that code consumed before the model
        (a wallet-cap line, a challenge line): the exchange is
        logged and appended exactly like a model turn, so the
        transcript and the end-of-call sweep see the whole
        call — the caps and the ladder are part of the record,
        not a gap in it."""
        callog.log_turn(session, "caller", history_text)
        session.history.append({"role": "user", "content": history_text})
        text = _speakable(text)
        callog.log_turn(session, "jessie", text)
        session.history.append({"role": "assistant", "content": text})
        return text

    def _cap_pre_reply(self, session):
        """The wallet caps' turn-level enforcement (brain
        2026-12-30.1), run before the model: a daily-capped
        caller's first turn gets the decline and the call
        ends; a call that has run to the per-call cap gets
        the polite close and ends. Returns the finished line,
        or None when no cap governs this turn."""
        if getattr(session, "cap_block", "") and not getattr(
            session, "cap_declined", False
        ):
            session.cap_declined = True
            session.end_call = True
            return _DAILY_CAP_DECLINE
        started = getattr(session, "started_at", None)
        if started is not None and not getattr(session, "cap_closed", False):
            elapsed = (datetime.now(timezone.utc) - started).total_seconds()
            if elapsed >= PER_CALL_CAP_MINUTES * 60:
                session.cap_closed = True
                session.end_call = True
                try:
                    phonemsg.save_cap_event(
                        session,
                        "per_call_cap",
                        caller_number=_other_party_number(session) or "",
                        detail=(
                            "call closed at the "
                            f"{PER_CALL_CAP_MINUTES}-minute per-call cap"
                        ),
                    )
                except Exception:  # noqa: BLE001 - the record must not break a call
                    pass
                return _CALL_CAP_CLOSE
        return None

    def _challenge_pre_reply(self, session, caller_text):
        """Consume one turn for the owner challenge ladder,
        when one is armed on this call (brain 2026-12-30.1).
        Returns None when the turn is not the challenge's —
        ordinary conversation, including every turn on a
        non-owner call: the ladder only ever arms behind the
        owner gate, and the ownership check below re-verifies
        that on every turn it might consume. Returns
        {"reply": line, "history_text": ...} for a finished
        exchange, or {"proceed_text": ...} when the turn
        VERIFIED the call and should proceed to the model
        under a substituted text."""
        ch = getattr(session, "owner_challenge", None)
        if not isinstance(ch, dict) or ch.get("failed"):
            return None
        if getattr(session, "owner_verified", False):
            return None
        if not _caller_is_owner(session):
            # In the gate's own spirit: a challenge must never
            # be answerable by another caller. If one is somehow
            # armed on the wrong call, stand it down.
            session.owner_challenge = None
            return None
        dtmf = _DTMF_TURN_RE.match(caller_text.strip())
        if dtmf:
            return self._challenge_dtmf(session, ch, dtmf.group(1))
        if _is_farewell(caller_text):
            # The caller is leaving: the ladder stands down and
            # the ordinary farewell path runs.
            session.owner_challenge = None
            return None
        if (
            ch.get("stage") == "phrase"
            and _owner_pin_configured()
            and _spoken_pin_request(caller_text)
        ):
            # The spoken switch (brain 2026-12-31.1): the
            # caller asks for the keypad in words, and the
            # ladder — not the model — steps over to the
            # PIN stage, in exactly the state the
            # phrase-exhaustion flip leaves (see
            # _challenge_failure_line), spending no attempt
            # on either stage. The spoken line carries the
            # flip's own invitation, so entering the PIN
            # session sounds the same however it was
            # reached. With no PIN configured there is
            # nothing to switch to: the turn falls through
            # to the phrase handling below, untouched.
            ch["stage"] = "pin"
            ch["attempts"] = 0
            ch["pin_offered"] = True
            ch["pin_digits"] = ""
            return {
                "reply": (
                    "Of course — key it in instead: enter "
                    "your PIN on the keypad, four to six "
                    "digits, and I'll check it here."
                ),
                "history_text": caller_text,
            }
        if _phrase_configured():
            if _phrase_matches(caller_text):
                return {
                    "proceed_text": self._challenge_success(session, "phrase")
                }
            if len(caller_text.split()) <= _PHRASE_ATTEMPT_MAX_WORDS:
                if (
                    ch.get("stage") == "phrase"
                    and not _phrase_attempt_made(caller_text)
                ):
                    # Ordinary conversation landing while
                    # the ladder is armed (brain
                    # 2026-12-30.4): the turn shares no key
                    # token with any armed phrase, so it is
                    # not an attempt — no ladder step is
                    # spent, no failure line is spoken, and
                    # the challenge stays open for a later
                    # turn. The turn is the model's.
                    return None
                line = self._challenge_failure_line(
                    session, ch, heard=caller_text
                )
                return {"reply": line, "history_text": caller_text}
        return None

    def _challenge_dtmf(self, session, ch, digit):
        """One keypad turn on the ladder. Digits accumulate in
        code; the history text is a placeholder, so what was
        keyed never enters the transcript or the log. An
        intermediate digit answers with an empty line — the
        caller hears his own keying, not a commentary on it —
        and the entry is judged as soon as it could be the
        PIN (a match at four or five digits), at six digits,
        or at the pound key. Keying at any point also takes
        the keypad path: a caller who starts keying has taken
        the fallback whether or not the offer was spoken yet."""
        if digit == "*":
            ch["pin_digits"] = ""
            return {
                "reply": "Cleared — key it in again whenever you're ready.",
                "history_text": "(keypad entry)",
            }
        if digit == "#":
            if len(ch.get("pin_digits", "")) >= 4:
                return self._challenge_pin_verdict(session, ch)
            return {
                "reply": (
                    "I need at least four digits — key in the "
                    "rest, then pound."
                ),
                "history_text": "(keypad entry)",
            }
        if len(digit) != 1 or not digit.isdigit():
            return None
        ch["stage"] = "pin"
        ch["pin_offered"] = True
        ch["pin_digits"] = ch.get("pin_digits", "") + digit
        buf = ch["pin_digits"]
        if len(buf) >= 4 and _pin_matches(buf):
            return {"proceed_text": self._challenge_success(session, "pin")}
        if len(buf) >= 6:
            return self._challenge_pin_verdict(session, ch)
        return {"reply": "", "history_text": "(keypad entry)"}

    def _challenge_pin_verdict(self, session, ch):
        """Judge a completed keypad entry: the pound key, or
        six digits keyed with no match on the way."""
        buf = ch.get("pin_digits", "")
        ch["pin_digits"] = ""
        if len(buf) >= 4 and _pin_matches(buf):
            return {"proceed_text": self._challenge_success(session, "pin")}
        line = self._challenge_failure_line(session, ch)
        return {"reply": line, "history_text": "(keypad entry)"}

    def _challenge_failure_line(self, session, ch, heard=None):
        """Advance the ladder after one failed JUDGED attempt
        and return the line to speak. Phrase stage: the
        attempt is READ BACK from code (brain 2026-12-30.4) —
        the line carries what was heard, as the normalized
        tokens the matcher itself saw, capped at twenty
        tokens so it stays speakable: it is the caller's own
        words, harmless to repeat, and hearing what the line
        heard is what makes a retry fair — and another try is
        invited; at the stage limit the keypad is offered
        when a PIN is configured (the read-back rides that
        line too), and otherwise the ladder fails with the
        read-back ahead of the locked line. Pin stage:
        a failed entry (or a failed spoken attempt while
        keying) spends the stage's smaller budget, then the
        ladder fails."""
        readback = None
        if heard:
            heard_tokens = _phrase_tokens(heard)[:20]
            if heard_tokens:
                readback = (
                    'That didn\'t match — I heard: "'
                    + " ".join(heard_tokens)
                    + '".'
                )
        ch["attempts"] = ch.get("attempts", 0) + 1
        if ch.get("stage") == "phrase":
            if ch["attempts"] >= OWNER_CHALLENGE_MAX_PHRASE_ATTEMPTS:
                if _owner_pin_configured():
                    ch["stage"] = "pin"
                    ch["attempts"] = 0
                    ch["pin_offered"] = True
                    ch["pin_digits"] = ""
                    if readback:
                        return (
                            readback
                            + " That's three tries with voice — "
                            "key it in instead: enter your PIN "
                            "on the keypad, four to six digits, "
                            "and I'll check it here."
                        )
                    return (
                        "Voice isn't getting it — that's three "
                        "tries. You can key it in instead: enter "
                        "your PIN on the keypad, four to six "
                        "digits, and I'll check it here."
                    )
                line = self._challenge_fail(session, ch)
                if readback:
                    return readback + " " + line
                return line
            if readback:
                return (
                    readback
                    + " Try again, or I can take a message "
                    "instead."
                )
            return (
                "That's not the phrase. Try again, or I can "
                "take a message instead."
            )
        if ch["attempts"] >= OWNER_CHALLENGE_MAX_PIN_ATTEMPTS:
            return self._challenge_fail(session, ch)
        return (
            "That's not it. Key the PIN in again, or say the "
            "phrase if you'd rather."
        )

    def _challenge_success(self, session, method):
        """The factor passed, in code: the call is verified
        for the private tools, the ladder is cleared, and the
        verification is logged (method only — never the
        phrase, never the digits). Returns the substituted
        turn text the model sees."""
        session.owner_verified = True
        session.owner_challenge = None
        callog.log_event(session, "owner_verified", method=method)
        return (
            "(the owner "
            + ("phrase" if method == "phrase" else "keypad PIN")
            + " — matched in code)"
        )

    def _challenge_fail(self, session, ch):
        """Both factors exhausted: fail closed, fail soft. The
        tools stay locked for the rest of the call, the caller
        is offered a message like any other call, and an
        owner_gate_failed record lands in the message store —
        the feed the closure watch reads — so the lockout is
        never silent. The NEXT call can verify again; nothing
        about a failed ladder follows the caller anywhere."""
        ch["failed"] = True
        try:
            phonemsg.save_cap_event(
                session,
                "owner_gate_failed",
                caller_number=_other_party_number(session) or "",
                detail=(
                    f"stage {ch.get('stage', '')}, "
                    f"{ch.get('attempts', 0)} failed attempt(s) "
                    "on the final stage"
                ),
            )
        except Exception:  # noqa: BLE001 - the record must not break a call
            pass
        callog.log_event(
            session,
            "owner_gate_failed",
            stage=ch.get("stage", ""),
            attempts=ch.get("attempts", 0),
        )
        return (
            "The verification didn't pass, so I can't open "
            "Steve's calendar or email on this call. I can take "
            "the request as a message instead — it will be "
            "picked up from there."
        )

    def _arm_owner_challenge(self, session):
        """Arm the ladder on this call, in the stage the
        deployment's secrets support: the phrase first when a
        phrase is configured, the keypad directly when only a
        PIN is."""
        ch = getattr(session, "owner_challenge", None)
        if not isinstance(ch, dict):
            ch = session.owner_challenge = {
                "stage": "phrase" if _phrase_configured() else "pin",
                "attempts": 0,
                "pin_digits": "",
                "pin_offered": not _phrase_configured(),
                "failed": False,
            }
        return ch

    def _owner_challenge_result(self, session, name):
        """The dispatch half of the owner challenge (brain
        2026-12-30.1): the caller IS at Steve's number but this
        call is not verified, so the private tool does not
        run. Three shapes, by ladder state — a failed ladder
        (locked for the call), no second factor configured on
        this deployment (fail closed), or a live ladder (ask
        for the factor; the check itself happens in code when
        the caller answers — see _challenge_pre_reply)."""
        ch = getattr(session, "owner_challenge", None)
        if isinstance(ch, dict) and ch.get("failed"):
            return json.dumps(
                {
                    "ok": False,
                    "error": "owner_verification_failed",
                    "note": (
                        "Verification already failed on this "
                        "call, so the private tools stay locked "
                        "for the rest of it. Do not ask for the "
                        "phrase or the PIN again on this call. "
                        "Take a message that captures the "
                        "request itself, the usual way, and let "
                        "him know it will be picked up from "
                        "there."
                    ),
                }
            )
        if not _phrase_configured() and not _owner_pin_configured():
            return json.dumps(
                {
                    "ok": False,
                    "error": "owner_verification_unavailable",
                    "note": (
                        "The caller is at Steve's number, but "
                        "the second factor for the private "
                        "tools is not set up on this line, so "
                        "the lookup did not run and cannot run "
                        "on this call. Do not ask for a phrase "
                        "or a PIN — there is nothing to check "
                        "against. Defer exactly as you would "
                        "for any other caller: it goes through "
                        "Steve himself, and you can take a "
                        "message that captures the request "
                        "itself."
                    ),
                }
            )
        self._arm_owner_challenge(session)
        if _phrase_configured():
            ask = (
                "Ask for the owner challenge phrase, in your "
                "own words — for example: 'Before I look at "
                "that, I need the phrase — the one Steve set "
                "for this line.' Do not describe the phrase, "
                "hint at its content, or say how long it is; "
                "you do not know it and must not guess at it. "
                "Code checks his answer when he speaks it; "
                "when the call is verified your instructions "
                "will say so, and then you may run the lookup "
                "he asked for. If he would rather key it in, "
                "he can enter his PIN on the phone keypad "
                "instead — code checks that too. If he doesn't "
                "want to do either, take a message that "
                "captures the request itself, the usual way."
            )
        else:
            ask = (
                "Ask him to key in his PIN on the phone "
                "keypad — four to six digits. Code checks it "
                "as he keys; when the call is verified your "
                "instructions will say so, and then you may "
                "run the lookup he asked for. If he doesn't "
                "want to, take a message that captures the "
                "request itself, the usual way."
            )
        return json.dumps(
            {
                "ok": False,
                "error": "owner_verification_required",
                "note": (
                    "The caller is at Steve's number, but this "
                    "call has not been verified, so the lookup "
                    "did not run. " + ask
                ),
            }
        )

    def _police_spoken_urls(self, session, text):
        """Log each project-domain address in a spoken reply with
        the LINKS key it came from; an address with no key is an
        improvised address — file its automatic field report,
        once per address per call."""
        try:
            found = callog.scan_spoken_urls(text)
        except Exception:  # noqa: BLE001 - policing must not break a call
            return
        reported = getattr(session, "_urls_reported", None)
        if reported is None:
            reported = session._urls_reported = set()
        for raw, key in found:
            callog.log_event(session, "url_spoken", url=raw, link_key=key)
            if key is None and raw not in reported:
                reported.add(raw)
                callog.file_field_report(
                    session,
                    "an address the twin spoke aloud",
                    f"she spoke an address that is not in her "
                    f"approved link table: {raw}",
                    "the address was logged by the call logger at "
                    "the moment she spoke it; it was not in the "
                    "LINKS table",
                )

    def _optin_line(self, session):
        """The caller's text opt-in status as a code-computed fact,
        stated in the system prompt alongside the date line. The
        verdict was produced by texting.check_optin at call setup —
        NOT by the model — so the twin starts every call already
        knowing whether the person she's talking to may be texted.
        Empty when setup produced no verdict (e.g. a session that
        never saw a setup frame)."""
        verdict = getattr(session, "caller_optin", None)
        if not verdict:
            return ""
        if verdict.get("opted_in"):
            name = verdict.get("name") or "that name"
            send_guidance = (
                " If they ask for one of the approved links by "
                "text, use the send_link_text tool; for a bill's "
                "Legislature links use text_bill_links, and for a "
                "committee meeting's link use text_meeting_link — "
                "each texts this number under this verdict. There "
                "is no second check, and they cannot text any "
                "other number."
            )
            if verdict.get("name") and not verdict.get(
                "name_plausible", True
            ):
                # Name quality (brain 2026-12-28.5): the number
                # is a client's, but the recorded name is a
                # derived handle, not a name — the greeting tree
                # (HOW A CALL OPENS) asks for the real one here.
                return (
                    "TEXT OPT-IN — CHECKED IN CODE WHEN THIS CALL "
                    "CONNECTED: the number the person on this call "
                    "is using IS on your text opt-in list — but "
                    "the name on record for it, \""
                    + name
                    + "\", does not look like a name a person "
                    "goes by. It reads like an email handle, "
                    "because the name was derived from their "
                    "opt-in email and nobody ever asked them. Do "
                    "not use it as their name, and it was not "
                    "spoken to them: the phone system opened "
                    "this call with the standard introduction — "
                    "the greeting computed in code for a name it "
                    "cannot greet with (brain 2026-12-28.8). Do "
                    "not introduce yourself again. Early in the "
                    "call ask, naturally, what "
                    "name they are comfortable being called — "
                    "the name they are familiar with, the one "
                    "they are comfortable sharing on this line. "
                    "When they tell you, call save_caller_name "
                    "with the name they gave — "
                    "it is written back to the opt-in record, so "
                    "every later call greets them properly — and "
                    "use the name they gave for the rest of this "
                    "call."
                    + send_guidance
                )
            # Familiar greeting (brain 2026-12-28.6): the
            # record holds the full name, but the spoken
            # greeting uses the familiar form — the first
            # name — stated here so she does not have to
            # derive it. Since brain 2026-12-28.8 the line
            # states it as a fact about the call, not an
            # instruction to greet: the phone system spoke
            # the greeting before she heard a word (see
            # tac_app.inbound_greeting), and her first turn
            # is the conversation after it.
            familiar = texting.familiar_name(name)
            return (
                "TEXT OPT-IN — CHECKED IN CODE WHEN THIS CALL "
                "CONNECTED: the number the person on this call is "
                "using IS on your text opt-in list, under the name "
                + name
                + ". The phone system has already greeted them: "
                "before you heard a word, it spoke the opening "
                "line computed in code from this same verdict — "
                "\"Hello, "
                + familiar
                + ".\" — the familiar name, their first name: "
                "the full name on record is how the record and "
                "their messages name them, but the spoken "
                "greeting is a hello, not a summons. Do not "
                "greet them again, and do not introduce "
                "yourself — they know whose line this is. Your "
                "first words are the conversation after the "
                "greeting."
                + send_guidance
            )
        return (
            "TEXT OPT-IN — CHECKED IN CODE WHEN THIS CALL "
            "CONNECTED: the number the person on this call is using "
            "is NOT on your text opt-in list. You cannot text them "
            "any link — with ONE exception: the opt-in form. If "
            "they ask for a link or for texts, do not promise a "
            "text of the link itself: run the not-opted-in link "
            "flow — say plainly that links go out by text and "
            "texting needs an opt-in first, then offer: 'I can "
            "text you the opt-in form — it takes a few seconds to "
            "fill in.' If they say yes, use send_link_text with "
            "link optin_form; that one text IS allowed before "
            "opt-in, because the form is the permission slip "
            "itself. Then explain: Jessie checks every request "
            "herself, adds the number to the list, and confirms "
            "once they are on it — the form is the request, not "
            "the listing, and no other link can be texted until "
            "then. If they would rather not, give the opt-in page "
            "address aloud (mtolympusproject.org/sms-opt-in/), "
            "and if they still want the link on this call, read "
            "the verified link aloud. Offer to take a message for "
            "Steve."
        )

    def _client_brief(self, session):
        """The CLIENT BRIEF for a recognized caller (brain
        2026-12-28.5): this client's recent interactions,
        texts sent, and recorded interests, assembled in code
        by phonemsg.client_brief from the line's own records —
        the history behind the greeting decision (HOW A CALL
        OPENS). Empty for a caller who is not on the list and
        for a client with no earlier contact on the record."""
        return phonemsg.client_brief(session)

    def _system_prompt(self, session):
        """SYSTEM_PROMPT, plus today's date (computed fresh per
        session, Denver time — see _today_line), the opt-in
        verdict line, a recognized caller's client brief, and —
        on an outbound call — the brief she was given when the
        call was placed, so her first real reply opens with the
        purpose instead of a generic hello."""
        prompt = SYSTEM_PROMPT + "\n\n" + _today_line()
        optin_line = self._optin_line(session)
        if optin_line:
            prompt += "\n\n" + optin_line
        if getattr(session, "owner_verified", False):
            # The owner challenge passed, in code, on this call
            # (brain 2026-12-30.1): the private tools are
            # unlocked, and she is told so plainly — without
            # this line she would keep deferring out of the
            # habit the gate taught her.
            prompt += (
                "\n\nOWNER VERIFIED — CHECKED IN CODE ON THIS "
                "CALL: the caller at Steve's number passed the "
                "owner challenge in code (the phrase, or the "
                "keypad PIN). His calendar and email lookups "
                "are unlocked for this call."
            )
        client_brief = self._client_brief(session)
        if client_brief:
            prompt += "\n\n" + client_brief
        brief = (getattr(session, "brief", "") or "").strip()
        if not brief:
            return prompt
        return (
            prompt
            + "\n\nTHIS CALL: You placed this call yourself — the person "
            "did not call you. Purpose of the call: "
            + brief
            + "\nOpen with that purpose right after your greeting, in "
            "one short spoken sentence, then carry on the conversation "
            "from there."
        )

    # -- Anthropic native path (live; with read-only tools) --------------
    def _anthropic_reply(self, session):
        messages = [
            {"role": turn["role"], "content": turn["content"]}
            for turn in session.history
        ]
        for _ in range(MAX_TOOL_ROUNDS + 1):
            data = self._call_anthropic(messages, session)
            content = data.get("content", [])
            if data.get("stop_reason") != "tool_use":
                text = "".join(
                    block.get("text", "")
                    for block in content
                    if block.get("type") == "text"
                ).strip()
                return text or "Sorry — say that again for me?"
            # Run every requested tool, then hand the results back.
            messages.append({"role": "assistant", "content": content})
            results = []
            for block in content:
                if block.get("type") == "tool_use":
                    results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": block.get("id"),
                            "content": self._execute_tool(
                                session, block.get("name"), block.get("input")
                            ),
                        }
                    )
            messages.append({"role": "user", "content": results})
        return (
            "That lookup is taking too many turns — let me take a message "
            "for Steve instead."
        )

    def _execute_tool(self, session, name, tool_input):
        """Run one tool call and log it — one flushed line per call
        (tool name, ok/error, and for calendar calls the number of
        events returned). Until Dec 5, 2026 nothing logged tool
        calls at all, so a calendar failure on a live call was
        undiagnosable from the Fly logs; this line is the fix."""
        result = self._run_tool(session, name, tool_input)
        try:
            parsed = json.loads(result)
        except (TypeError, json.JSONDecodeError):
            parsed = {}
        status = "ok" if parsed.get("ok") else "error"
        detail = ""
        if name == "list_upcoming_events" and isinstance(
            parsed.get("events"), list
        ):
            detail = f" events={len(parsed['events'])}"
        elif name == "recall_caller_messages" and isinstance(
            parsed.get("messages"), list
        ):
            detail = (
                f" opted_in={parsed.get('opted_in')}"
                f" messages={len(parsed['messages'])}"
            )
        elif name == "notebook_query" and isinstance(
            parsed.get("passages"), list
        ):
            detail = (
                f" topic={parsed.get('topic')}"
                f" passages={len(parsed['passages'])}"
            )
        elif parsed.get("error"):
            detail = f" error={parsed['error']}"
        print(f"tool call: {name} -> {status}{detail}", flush=True)
        return result

    def _run_tool(self, session, name, tool_input):
        """Dispatch one tool call (see _dispatch_tool), then record
        the action in the diagnostic log (callog, brain
        2026-12-25.3): what was attempted, its outcome, and the
        rule that decided it — plus the automatic field reports
        and issue tracking the spec attaches to those outcomes.
        The logging layer never changes the result and never
        raises into the call."""
        result = self._dispatch_tool(session, name, tool_input)
        try:
            self._log_tool_action(session, name, tool_input, result)
        except Exception:  # noqa: BLE001 - logging must not break a call
            pass
        return result

    def _set_issue(self, session, issue):
        """Record the first unresolved issue on this call (spec
        Part C-2) and log it at the moment it happens. Later
        issues on the same call are logged as actions already;
        the first is the one the issue-fallback field report
        carries, because it is where she first ran out of road."""
        if not getattr(session, "issue", ""):
            session.issue = issue
            callog.log_issue(session, issue)

    def _log_tool_action(self, session, name, tool_input, result):
        """The Part C action record for one tool call, from its
        parsed result. Outcomes: executed / blocked_gate (the
        opt-in verdict refused) / blocked_ledger (a repeat the
        send or save ledger stopped) / no_passages / error."""
        try:
            parsed = json.loads(result)
        except (TypeError, json.JSONDecodeError):
            parsed = {}
        if not isinstance(parsed, dict):
            parsed = {}
        tool_input = tool_input or {}
        error = parsed.get("error", "")

        if name == "save_phone_message":
            if parsed.get("already_saved"):
                callog.log_action(
                    session, "save_phone_message", "blocked_ledger",
                    "save ledger — one dictation, one record",
                    message_id=parsed.get("id", ""),
                )
                callog.file_field_report(
                    session,
                    "the caller left a message for Steve",
                    "the same dictation was offered for saving a "
                    "second time on this call",
                    "the save ledger blocked it; the message "
                    "stands once on Jessie's desk",
                )
            elif parsed.get("updated"):
                callog.log_action(
                    session, "save_phone_message", "executed",
                    "save ledger — a correction updates the one record",
                    message_id=parsed.get("id", ""),
                    callback_corrected=bool(parsed.get("callback_corrected")),
                )
                if parsed.get("callback_corrected"):
                    callog.file_field_report(
                        session,
                        "the caller corrected their callback number "
                        "mid-call",
                        f"the saved message carried "
                        f"{parsed.get('previous_callback', '')} and "
                        f"the caller corrected it",
                        "the one saved record was updated in place; "
                        "there is still exactly one message from "
                        "this call",
                    )
            elif parsed.get("ok"):
                callog.log_action(
                    session, "save_phone_message", "executed",
                    "save ledger — first save of this dictation",
                    message_id=parsed.get("id", ""),
                )
                # Part C-2 linkage: an issue was hit earlier on
                # this call and the caller then left a message —
                # file the issue's field report, linked to the
                # message it produced, once per call.
                issue = getattr(session, "issue", "")
                if issue and not getattr(session, "_issue_reported", False):
                    session._issue_reported = True
                    callog.file_field_report(
                        session,
                        issue,
                        issue,
                        "she said plainly what she could not do "
                        "and took a message for Steve instead "
                        f"(message id {parsed.get('id', '')})",
                    )
            else:
                callog.log_action(
                    session, "save_phone_message", "error",
                    "message store", error=error,
                )
            return

        if name in ("send_link_text", "text_bill_links", "text_meeting_link"):
            key = (
                tool_input.get("link", "")
                if name == "send_link_text"
                else parsed.get("link", "")
            )
            if parsed.get("already_sent"):
                callog.log_action(
                    session, name, "blocked_ledger",
                    "session send ledger — one send per link per call",
                    link=key,
                )
                callog.file_field_report(
                    session,
                    "the caller asked for a link by text",
                    f"a repeat send of '{key}' was attempted on "
                    f"this call",
                    "the session send ledger blocked it; no "
                    "second text went out",
                )
                self._note_sent(session, key)
            elif parsed.get("ok"):
                callog.log_action(
                    session, name, "executed",
                    "opt-in gate (session-setup verdict) + send ledger",
                    link=key,
                )
                self._note_sent(session, key)
            elif error == "not_opted_in" or error == "no_setup_verdict":
                callog.log_action(
                    session, name, "blocked_gate",
                    "opt-in gate (session-setup verdict)", link=key,
                    error=error,
                )
            elif error == "unknown_link":
                callog.log_action(
                    session, name, "blocked_ledger",
                    "LINKS table — the key is not an approved link",
                    link=key, error=error,
                )
                callog.file_field_report(
                    session,
                    "the caller asked for a link by text",
                    f"the send tool was given a link key that is "
                    f"not in the LINKS table: '{key}'",
                    "no text was sent",
                )
            else:
                callog.log_action(
                    session, name, "error", "send path",
                    link=key, error=error,
                )
                if error in ("feed_unreachable", "lookup_failed"):
                    self._set_issue(
                        session,
                        "the committee-meeting feed could not be "
                        "reached during this call",
                    )
                elif error == "bill_not_found":
                    self._set_issue(
                        session,
                        "a bill the caller asked about has no live "
                        "page at the Legislature",
                    )
                elif error == "no_meetings_listed":
                    self._set_issue(
                        session,
                        "the dashboard feed lists no committee "
                        "meetings for the caller's committee",
                    )
            return

        if name == "notebook_query":
            passages = parsed.get("passages")
            if parsed.get("ok") and isinstance(passages, list) and passages:
                callog.log_action(
                    session, name, "executed", "notebook corpus",
                    topic=parsed.get("topic", ""), passages=len(passages),
                )
                if (getattr(session, "issue", "") or "").startswith(
                    "a question the notebook record does not cover"
                ):
                    session.issue = ""
            elif parsed.get("ok"):
                callog.log_action(
                    session, name, "no_passages", "notebook corpus",
                    topic=parsed.get("topic", ""), passages=0,
                )
                self._set_issue(
                    session,
                    "a question the notebook record does not cover "
                    f"(topic {parsed.get('topic', '')})",
                )
            else:
                callog.log_action(
                    session, name, "error", "notebook corpus", error=error,
                )
            return

        if name == "recall_caller_messages":
            callog.log_action(
                session, name,
                "executed" if parsed.get("ok") else "error",
                "opt-in gate (live check in phonemsg)",
                opted_in=parsed.get("opted_in"), error=error,
            )
            return

        if name == "save_caller_name":
            callog.log_action(
                session, name,
                "executed" if parsed.get("ok") else "error",
                "name-quality gate (setup verdict in phonemsg)",
                saved_name=parsed.get("name", ""), error=error,
            )
            return

        # Everything else is a Google tool (calendar / Gmail /
        # site search) via tools.execute_tool.
        if error == "owner_only":
            callog.log_action(
                session, name, "blocked_gate",
                "owner gate — calendar/Gmail are Steve-only "
                "(brain 2026-12-29.1)",
                error=error,
            )
        elif error in (
            "owner_verification_required",
            "owner_verification_failed",
            "owner_verification_unavailable",
        ):
            callog.log_action(
                session, name, "blocked_gate",
                "owner challenge — second factor (brain "
                "2026-12-30.1)",
                error=error,
            )
        elif parsed.get("ok"):
            callog.log_action(session, name, "executed", "read-only tool")
        else:
            callog.log_action(
                session, name, "error", "read-only tool", error=error,
            )
            if error == "google_not_connected":
                self._set_issue(
                    session,
                    "the calendar and email tools are not "
                    "connected on this line",
                )

    @staticmethod
    def _note_sent(session, key):
        """Record a ledger key as sent on this call (the state
        the closing check reads). already_sent counts: the link
        DID go out on this call, earlier."""
        if not key:
            return
        sent = getattr(session, "sent_links", None)
        if sent is None:
            sent = session.sent_links = []
        if key not in sent:
            sent.append(key)

    def _dispatch_tool(self, session, name, tool_input):
        """Dispatch one tool call. save_phone_message is handled by the
        mailbox module (it needs the session for the caller's number
        and works even while the Google tools are dark); everything
        else goes to the read-only Google tools. The two Google
        data tools (calendar, Gmail) are gated here as well as at
        offer time: for any caller but Steve they are refused
        without executing (see OWNER_ONLY_TOOLS)."""
        if name == "save_phone_message":
            result = phonemsg.execute_save(session, tool_input)
            try:
                parsed = json.loads(result)
            except (TypeError, json.JSONDecodeError):
                parsed = {}
            if parsed.get("ok"):
                saved = getattr(session, "saved_messages", None)
                if saved is None:
                    saved = session.saved_messages = []
                saved.append(
                    {
                        "caller_name": (tool_input or {}).get("caller_name", ""),
                        "message": (tool_input or {}).get("message", ""),
                    }
                )
            return result
        if name == "recall_caller_messages":
            # Mailbox module again: the lookup needs the session
            # (the caller number comes from it, never from the tool
            # input) and the opt-in gate lives in phonemsg/texting.
            return phonemsg.execute_recall(session, tool_input)
        if name == "save_caller_name":
            # Mailbox module again: the write-back needs the
            # session (the record it lands on comes from its
            # setup verdict, never from the tool input) and the
            # gates live in phonemsg/texting.
            return phonemsg.execute_name_save(session, tool_input)
        if name == "send_link_text":
            return texting.execute_send(session, tool_input)
        if name == "text_bill_links":
            # Texting module, like send_link_text: the send needs
            # the session (pinned recipient, setup verdict, call
            # sid for the ledger). The verified URLs are built
            # inside texting by tools.lookup_bill_links.
            return texting.execute_bill_send(session, tool_input)
        if name == "text_meeting_link":
            # Texting module, same reason; the meeting record's
            # own link is re-read from the dashboard feed inside
            # texting by tools.lookup_committee_meetings.
            return texting.execute_meeting_send(session, tool_input)
        if name == "notebook_query":
            # The notebook module is self-contained (its corpus is
            # local files, no credentials), so — like the site tool
            # inside tools.py — it works even while the Google tools
            # are dark, and never goes through their gate.
            result = notebook.execute_query(session, tool_input)
            try:
                parsed = json.loads(result)
            except (TypeError, json.JSONDecodeError):
                parsed = {}
            if parsed.get("ok"):
                # Track the unanswered-question state in code for
                # the conditional opt-in sign-off (see reply() and
                # _UNANSWERED_SIGN_OFF): a clean result with no
                # passages means this caller's question is not in
                # the record; passages found clear it again.
                session.notebook_unanswered = not parsed.get("passages")
            return result
        if name in OWNER_ONLY_TOOLS and not _caller_is_owner(session):
            # The owner gate (brain 2026-12-29.1): Steve's
            # calendar and Gmail are never read for another
            # caller — opted in or not. Refuse WITHOUT
            # executing: the result must not leak whether the
            # tools exist or are connected, and it routes the
            # exchange into the deferral instead of ending it —
            # access goes through Steve personally, and the
            # request itself becomes a message to him through
            # the normal save path, so he sees what was asked.
            # Non-Steve callers never reach the challenge step
            # (brain 2026-12-30.1): the ladder below arms only
            # behind this check.
            return json.dumps(
                {
                    "ok": False,
                    "error": "owner_only",
                    "note": (
                        "You can't look at Steve's calendar or "
                        "email for this caller. Don't say whether "
                        "those lookups exist or are connected, and "
                        "don't confirm or deny anything about his "
                        "schedule or his mail. Say, plainly and in "
                        "your own words: anything from Steve's "
                        "mail or calendar goes through Steve "
                        "himself — he checks those requests "
                        "personally — and you can pass the request "
                        "to him and he'll get back to them. Then "
                        "take a message that captures the request "
                        "itself: the caller's name, what they "
                        "asked for, and a callback number or "
                        "email. Read it back, and save it with "
                        "save_phone_message."
                    ),
                }
            )
        if name in OWNER_ONLY_TOOLS and not getattr(
            session, "owner_verified", False
        ):
            # The owner challenge (brain 2026-12-30.1): the
            # caller IS at Steve's number, but the number alone
            # no longer opens the private tools — the Dec 30
            # red-team spoof proved it is the only factor a
            # spoofer needs. Until the challenge phrase or the
            # keypad PIN passes in code on this call, the tool
            # does not run; the result arms the ladder and
            # tells her what to ask for.
            return self._owner_challenge_result(session, name)
        return google_tools.execute_tool(name, tool_input)

    def extract_message_via_model(self, history):
        """Extraction-only model pass for the end-of-call sweep.

        Used ONLY when sweep.py's deterministic scan found message
        intent in the transcript but could not isolate the message
        itself. This never speaks to the caller and never decides
        whether to save — it only reads the transcript and returns
        {"caller_name", "message", "callback_number"} or None. The
        save itself is phonemsg.save_message, called by the sweep.
        """
        if not (self.api_key and self.is_anthropic):
            return None
        transcript = "\n".join(
            f"{'CALLER' if t.get('role') == 'user' else 'JESSIE'}: {t.get('content', '')}"
            for t in history
        )
        if not transcript.strip():
            return None
        body = json.dumps(
            {
                "model": self.model,
                "max_tokens": 500,
                "system": (
                    "You extract a phone message left for Steve Jepperson "
                    "from a call transcript. If the caller left a message "
                    "for Steve (asked Jessie to tell/pass something to "
                    "Steve, or dictated a message and confirmed it), reply "
                    'with ONLY a JSON object: {"caller_name": "<name as '
                    'stated, or empty string>", "message": "<the message '
                    "in the caller's own words, as closely as possible>\", "
                    '"callback_number": "<number only if the caller '
                    'offered one, else empty string>"}. If the caller '
                    "left no message for Steve, reply with ONLY: null"
                ),
                "messages": [{"role": "user", "content": transcript}],
            }
        ).encode()
        req = urllib.request.Request(
            self.base_url + "/messages",
            data=body,
            headers={
                "Content-Type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": ANTHROPIC_VERSION,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode())
        except Exception:  # noqa: BLE001 - extraction failure must not break the sweep
            return None
        text = "".join(
            block.get("text", "")
            for block in data.get("content", [])
            if block.get("type") == "text"
        ).strip()
        if not text or text.lower() == "null":
            return None
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return None
        if not isinstance(parsed, dict) or not str(parsed.get("message", "")).strip():
            return None
        return {
            "caller_name": str(parsed.get("caller_name", "")).strip(),
            "message": str(parsed.get("message", "")).strip(),
            "callback_number": str(parsed.get("callback_number", "")).strip(),
        }

    def _arbiter_completion(self, system, content, max_tokens):
        """One Anthropic messages call for the sweep's model
        passes. Returns the reply's joined text, or None on any
        failure — a failed pass must never break the sweep."""
        body = json.dumps(
            {
                "model": self.model,
                "max_tokens": max_tokens,
                "system": system,
                "messages": [{"role": "user", "content": content}],
            }
        ).encode()
        req = urllib.request.Request(
            self.base_url + "/messages",
            data=body,
            headers={
                "Content-Type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": ANTHROPIC_VERSION,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode())
        except Exception:  # noqa: BLE001 - a model pass must not break the sweep
            return None
        text = "".join(
            block.get("text", "")
            for block in data.get("content", [])
            if block.get("type") == "text"
        ).strip()
        return text or None

    def extract_breakdown_via_model(self, history):
        """Two-step model pass for the sweep's field reports.

        Used ONLY when sweep.py's deterministic scan found SOME
        breakdown signals in the transcript but not enough to file
        a field report on its own. Twin brain 2026-12-24.9 made the
        pass TWO steps, on Steve's direction: comprehension, not
        strictness. Step 1 (comprehension) works out what the
        caller was actually asking for — by meaning, not wording —
        and restates each ask in canonical intent terms, proper
        names resolved against the acronym table and the
        pantheon's by-ear names, with whether the caller got that
        ask. Step 2 (verdict) judges ONLY from that restatement:
        the caller asked for X (in whatever words) and never got
        X. No threshold moved and no gate widened in .9; the
        mechanism is the judge understanding the asks before
        ruling on them. Neither step speaks to the caller; the
        return is {"caller_goal", "where_it_broke",
        "what_twin_did"} (the essence of the breakdown) or None
        (no breakdown). The save itself is
        phonemsg.save_field_report, called by the sweep. (The
        one-step version was twin brain 2026-12-24.7.)
        """
        if not (self.api_key and self.is_anthropic):
            return None
        transcript = "\n".join(
            f"{'CALLER' if t.get('role') == 'user' else 'JESSIE'}: {t.get('content', '')}"
            for t in history
        )
        if not transcript.strip():
            return None

        # Step 1 — comprehension: restate the caller's asks in
        # canonical intent terms before any verdict is reached.
        step1_system = (
            "You are the comprehension pass for a breakdown review "
            "of a phone call between a caller and Jessie, an AI "
            "phone assistant. Do NOT decide whether the call broke "
            "down. Your one job is to work out WHAT THE CALLER WAS "
            "ASKING FOR — by meaning, not by wording — and write "
            "it down in canonical terms. List each distinct thing "
            "the caller asked for: a question, a request, a person "
            "or bill or body they wanted to know about. Judge each "
            "ask by its INTENT: the same ask made twice in "
            "completely different words — paraphrase, synonyms, "
            "different word order, words jumbled or half-finished "
            "— is ONE ask, listed once. Two genuinely different "
            "asks are two entries, even when they share a name or "
            "a topic. Resolve every name and reference to its "
            "PROPER form using this reference: "
            + _arbiter_reference()
            + " Use the proper forms in your restatement. For "
            "each ask, record whether the caller GOT it: "
            '"answered" is true only if Jessie actually answered '
            "that ask — the resolved intent — not a neighboring "
            "topic, and not a different person, bill, or body with "
            "a similar name. If she answered about something else, "
            "kept asking who or what they meant, or never got to "
            'it, "answered" is false and "answered_about" says '
            "briefly what she did instead (empty when she "
            "answered it). Reply with ONLY a JSON object: "
            '{"asks": [{"ask": "<the ask restated in plain '
            'words, proper names used>", "answered": true or '
            'false, "answered_about": "<what Jessie answered '
            'instead, or empty>"}]}. If the caller asked for '
            "nothing at all — small talk only — reply with "
            '{"asks": []}.'
        )
        step1_text = self._arbiter_completion(step1_system, transcript, 700)
        if not step1_text:
            return None
        try:
            restated = json.loads(_strip_json_fence(step1_text))
        except json.JSONDecodeError:
            return None
        if not isinstance(restated, dict) or not isinstance(
            restated.get("asks"), list
        ):
            return None

        # Step 2 — verdict: judge from the restated meaning, not
        # from the transcript's surface wording.
        step2_system = (
            "You are the verdict pass for a breakdown review of a "
            "phone call between a caller and Jessie, an AI phone "
            "assistant. A comprehension pass has already restated "
            "what the caller was asking for, in canonical intent "
            "terms with proper names resolved, and whether the "
            "caller got each thing; that restatement comes first "
            "below, then the transcript. Judge by MEANING, from "
            "the restatement: a BREAKDOWN happened if the caller "
            "asked for something — in whatever words — and never "
            "got it because Jessie misunderstood: she answered "
            "about a different thing, substituted a similar name, "
            "bill, or topic for the one meant, or kept failing to "
            "place a name the caller kept giving her. Wording "
            "does not matter; a re-ask in completely different "
            "words is the same ask. There is NO breakdown if "
            "every ask was answered; if the caller asked "
            "genuinely different things and got answers to them; "
            "if the caller's frustration was about something else "
            "(a bill, a company, a third party); if the caller "
            "simply left a message in the normal way; or if the "
            "caller changed topics on their own and Jessie "
            "followed. If there WAS a breakdown, reply with ONLY "
            'a JSON object: {"caller_goal": "<what the caller '
            'was trying to do — use the restated ask, proper '
            'names, a few plain words>", "where_it_broke": '
            '"<where the exchange broke down, one short plain '
            'sentence>", "what_twin_did": "<what Jessie did '
            'instead, one short plain sentence>"}. State the '
            "essence only, in plain words — do not quote the "
            "transcript at length. If there was NO breakdown, "
            "reply with ONLY: null"
        )
        step2_content = (
            "RESTATEMENT (from the comprehension pass):\n"
            + json.dumps(restated)
            + "\n\nTRANSCRIPT:\n"
            + transcript
        )
        step2_text = self._arbiter_completion(step2_system, step2_content, 500)
        if not step2_text or step2_text.lower() == "null":
            return None
        try:
            parsed = json.loads(_strip_json_fence(step2_text))
        except json.JSONDecodeError:
            return None
        if not isinstance(parsed, dict):
            return None
        essence = {
            "caller_goal": str(parsed.get("caller_goal", "")).strip(),
            "where_it_broke": str(parsed.get("where_it_broke", "")).strip(),
            "what_twin_did": str(parsed.get("what_twin_did", "")).strip(),
        }
        if not (essence["caller_goal"] or essence["where_it_broke"]):
            return None
        return essence

    def _offered_tools(self, session):
        """The tool list for one model call. The two Google
        data tools (calendar, Gmail) are Steve-only (brain
        2026-12-29.1): for any other caller they are not
        offered at all, so the model cannot reach for them —
        and dispatch refuses them anyway (see _dispatch_tool)
        if a call is attempted. The send tool is filtered the
        same way one build later (brain 2026-12-30.1): its
        link list is per-caller, and a non-Steve caller is
        never shown Steve's seven command links (see
        texting.tool_definitions_for) — and send_link_text
        refuses them at dispatch regardless. Every other tool
        is offered to every caller exactly as before."""
        owner = _caller_is_owner(session)
        defs = google_tools.TOOL_DEFINITIONS
        if not owner:
            defs = [
                d for d in defs if d.get("name") not in OWNER_ONLY_TOOLS
            ]
        return (
            defs
            + phonemsg.TOOL_DEFINITIONS
            + texting.tool_definitions_for(owner)
            + notebook.TOOL_DEFINITIONS
        )

    def _call_anthropic(self, messages, session=None):
        body = json.dumps(
            {
                "model": self.model,
                "max_tokens": 700,
                "system": self._system_prompt(session) if session else SYSTEM_PROMPT,
                "messages": messages,
                "tools": self._offered_tools(session),
            }
        ).encode()
        req = urllib.request.Request(
            self.base_url + "/messages",
            data=body,
            headers={
                "Content-Type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": ANTHROPIC_VERSION,
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())

    # -- OpenAI-compatible path (legacy / non-Anthropic endpoints) -------
    def _model_reply(self, session):
        body = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": self._system_prompt(session)}
                ]
                + session.history,
            }
        ).encode()
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.api_key,
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode())
        return data["choices"][0]["message"]["content"].strip()

    # -- demo brain (no keys; for local testing) --------------------------
    def _demo_reply(self, session, caller_text):
        low = caller_text.lower()
        if any(w in low for w in ("notebook", "notebooklm")):
            return (
                "On the live line I can look that up in the notebook "
                "documents themselves — this is the relay's test brain, "
                "so I can't run the lookup from here. I can take a "
                "message for Steve meanwhile."
            )
        if any(w in low for w in ("calendar", "schedule", "email", "gmail", "mail")):
            if google_tools.tools_enabled():
                return (
                    "My calendar and email tools are connected, but this "
                    "is the relay's test brain, so I can't run a lookup "
                    "from here."
                )
            return (
                "My calendar and email tools aren't connected yet — that "
                "takes one sign-in from Steve. I can take a message for "
                "him meanwhile."
            )
        if any(w in low for w in ("message", "tell steve", "let steve know")):
            return (
                "Happy to pass that along. Say it however you like, and "
                "I'll make sure Steve gets it word for word."
            )
        if any(w in low for w in ("who is this", "your name", "who are you")):
            return (
                "This is Jessie, Steve Jepperson's assistant. You're "
                "calling his assistant line — how can I help?"
            )
        if any(w in low for w in ("bye", "goodbye", "that's all")):
            return "Goodbye for now — and thanks for calling."
        if len(session.history) <= 1:
            brief = (getattr(session, "brief", "") or "").strip()
            if brief:
                return (
                    "Hi, this is Jessie, Steve's assistant — I'm calling "
                    "about this: " + brief + " How does that sound?"
                )
            return (
                "Hello, this is Jessie. I can take a message for Steve, "
                "answer what I know, or just talk through whatever you "
                "called about."
            )
        return (
            "I heard you — you said: " + caller_text + ". "
            "This is the relay's test brain, so my real answers arrive "
            "once Steve wires in the model. Anything else you'd like to try?"
        )
