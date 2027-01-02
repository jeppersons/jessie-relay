"""Local tests for the opt-in list + link texting (texting.py).

Run:  python3 test_texting.py
No network: the Twilio POST is exercised against a fake opener.
Proves:
1. The seed list loads and Steve's number matches in messy formats;
   a stranger's number does not.
2. send_link_text refuses a stranger WITHOUT any network attempt.
3. send_link_text to Steve POSTs to Twilio's Messages endpoint with
   the right From/To/Body and returns the SID.
4. add_optin writes the live store; the new number then matches and
   list_optins shows it once.
5. check_optin (the deterministic gate): correct verdicts for a
   listed number, a stranger, and an unparseable number — and EVERY
   check lands in the optin-checks.jsonl audit log.
6. The call-setup gate: brain.Session.setup checks the other
   party's number in code (inbound: the caller; outbound: the
   dialed number), and the brain's system prompt states the verdict
   as a fact for both a listed and an unlisted caller.
7. The approved link set is pinned (Dec 20, 2026 build; extended
   Dec 22 and Dec 23, 2026, Dec 25, 2026 — twice, the second
   time for brain 2026-12-25.3's comic and gravity_well — and
   Dec 27, 2026 for brain 2026-12-27.1's optin_form, and
   Dec 28, 2026 for brain 2026-12-28.1's welcome,
   Dec 28, 2026 for brain 2026-12-28.2's karellen_welcome,
   Dec 29, 2026 for brain 2026-12-29.2's karellen_speech
   and three_economies, Jan 1, 2027 for brain
   2027-01-01.1's nbn_session_ahead, and Jan 1, 2027 for
   brain 2027-01-01.3's housing):
   LINKS holds
   exactly the forty-six approved links, and the
   send_link_text tool definition's link enum matches LINKS key
   for key — the two gates on the same list can never drift
   apart silently.
8. The single-verdict send path (Dec 24, 2026, Steve's directive):
   execute_send's recipient is PINNED to the session's setup
   verdict and that verdict is the only gate — a bogus
   model-supplied recipient cannot take effect and no second
   membership check runs; an OFF verdict refuses at send; a
   missing verdict (caller_optin=None) refuses, fail closed.
   The Twilio POST is stubbed (urllib.request.urlopen replaced);
   no real text is ever sent.
9. Christmas Day bodies (Dec 25, 2026, brain 2026-12-25.1):
   episode20 is retired (Episode 20 rides in the series entry's
   wording); every texted body carries the twin's UTM attribution
   (the Davos PDF in its landing-page tagged form, the three
   notebooks in the sites' own verbatim tagged hrefs) while the
   canonical url fields stay bare.
10. The spoken-surface invariant (Dec 25, 2026): every LINKS
    url's path — and the dashboard host — appears verbatim in
    TWIN_BRAIN.md, and none of the five addresses Round 3 caught
    her inventing appears anywhere in it. This is the test that
    would have caught the spoken-404 hole before the gate test
    did.
11. Repeat-execution guard (Dec 25, 2026): the same link sent
    twice on one call session texts ONCE — the repeat returns
    already_sent without a second POST — while a different link,
    a different call, or a session-less send still goes out.
12. The lookup→send pipe (Dec 25, 2026, brain 2026-12-25.2):
    verified bill links (tools.lookup_bill_links) and feed
    meeting links (tools.lookup_committee_meetings) reach a
    caller's phone BY TEXT under send_link_text's exact gates —
    pinned recipient, session verdict, session ledger — and the
    send path refuses a non-opted-in recipient for EVERY link
    type, including the opt-in page's own key. Twilio stubbed;
    the bill live-check and the feed fetch stubbed through the
    tools module.
13. The permission slip (Dec 27, 2026, brain 2026-12-27.1):
    optin_form — the opt-in form page — may be texted to a
    number that has NOT opted in (Steve's standing ruling: the
    form link is the permission slip itself). Proven direct (no
    verdict) and through execute_send under an OFF session
    verdict, while the same stranger asking for any other
    gated link — sms_optin included — is still refused with no
    network attempt. This supersedes the Dec 25 wall for this
    one key; section 12's sms_optin assertions stand unchanged.
14. The welcome link (Dec 28, 2026, brain 2026-12-28.1):
    welcome — the Welcome Aboard page — joins optin_form in
    OPEN_LINKS (Steve's direction: an open link, permission-slip
    class), so it too may be texted before opt-in, proven the
    same two ways; the page stays unpromoted (no brain-text pin
    offers it). OPEN_LINKS is exactly {optin_form, welcome} and
    a gated link still refuses for the same stranger.
15. The Karellen welcome link (Dec 28, 2026, brain
    2026-12-28.2): karellen_welcome — the Welcome from
    Karellen page — joins optin_form and welcome in OPEN_LINKS
    (Steve's direction: an open link, permission-slip class),
    so it too may be texted before opt-in, proven the same two
    ways; the page stays unpromoted (no brain-text pin offers
    it). OPEN_LINKS is exactly {optin_form, welcome,
    karellen_welcome} and a gated link still refuses for the
    same stranger.
16. A name on every message, and no giggle (Dec 28, 2026,
    brain 2026-12-28.3): brain-text pins only. TWIN_BRAIN's
    TAKING MESSAGES carries the two-sided name rule — a
    caller the line does not know is asked who is calling,
    because a message should carry a name; a caller on the
    opt-in list is not asked again, and may be told the name
    on record for their number. TWIN_SOUL's register line
    drops its old "Laughing is fine" license and pins the
    delivery instead: warm, friendly, level — no giggling or
    laughing at the ends of sentences.
17. Greeted by name (Dec 28, 2026, brain 2026-12-28.4):
    brain-text pins only. She already knows who is calling
    before she says hello — the setup verdict in her
    instructions for the call states the opt-in name held
    for the caller's number — so TWIN_BRAIN's HOW A CALL
    OPENS has her open by greeting a recognized caller by
    name. An unrecognized caller gets the standard
    greeting, no name, and the 2026-12-28.3 name rule at
    message-taking is unchanged.
18. She knows her clients (Dec 28, 2026, brain
    2026-12-28.5): one problem set, three parts. (a) The
    precedence fix: TWIN_SOUL's self-introduction — loaded
    first — was outranking brain .4's greeting, so a
    recognized caller got introduced to instead of greeted;
    the soul's introduction is now the unknown-caller
    branch and defers to HOW A CALL OPENS, which states
    the recognition decision tree and its precedence.
    (b) The client brief: phonemsg.client_brief assembles
    a recognized caller's recent interactions, texts sent
    and recorded interests from the line's own records
    (the message store + text-sends.jsonl), capped at
    three and three, gated on the setup verdict, and
    brain._system_prompt carries it beside the opt-in
    line. (c) Name quality: texting.plausible_name flags
    a recorded name that reads like an email handle in
    the setup verdict; the prompt states the ask instead
    of the greeting, and save_caller_name writes the
    caller's chosen name back through texting.add_optin
    — gated on the verdict (opted in, name implausible),
    the number taken from the verdict, never the input.
19. The familiar name (Dec 28, 2026, brain
    2026-12-28.6): .5's greeting used the full recorded
    name — "Hello, Steve Jepperson" — a summons, not a
    hello. texting.familiar_name takes the recorded
    name's first token, and the greeting name stated in
    HOW A CALL OPENS, in brain._optin_line and in the
    client brief's heading is the familiar form; the
    full name stays on the record and in message
    attribution. The handle-name ask asks for the
    comfortable name — what they are comfortable being
    called, what they are comfortable sharing — and
    save_caller_name saves what they offer.
20. The secretary's trees (Dec 28, 2026, brain
    2026-12-28.7): brain-text pins only. HOW A CALL OPENS
    proved the pattern — pre-worked handling, decided in
    advance — and Steve asked for the same treatment for
    the rest of the call. THE SECRETARY'S TREES in
    TWIN_BRAIN.md carries six: the message tree (urgency
    asked, the read-back, urgent filed urgent), the
    open-loop tree (close the loop the brief shows, never
    invent one), the gatekeeper tree (what Steve has
    published is public; what he hasn't, she doesn't hand
    out — neither confirm nor deny), the "Steve, please"
    tree (no transfer, branch on the need), the
    spell-back tree (comprehension over confidence), and
    the sign-off tree (the caller hangs up knowing where
    they stand; never after the caller's own goodbye).
    The MORE CALLER SITUATIONS one-liners for wanting
    Steve and for personal details now point at the
    trees. The one mechanism — the urgent flag on a
    filed message — is proven in test_phonemsg.py
    section 7.
21. The greeting moves into code (Dec 28, 2026, brain
    2026-12-28.8): two proof calls (.4 and .7) heard the
    standard introduction play even though the brain's
    instructions said to greet by name — because the
    opening line is ConversationRelay's welcomeGreeting,
    spoken by Twilio before the brain's first turn, and
    it was a static string in tac_app.py. The fix is at
    that layer (tac_app.inbound_greeting, proven in
    test_tac_client.py section 1); here, pins only: the
    version, HOW A CALL OPENS stating the opening is not
    hers to speak, the soul's matching line, and the
    opt-in line stating the greeting as a fact about
    the call ("already greeted") instead of an
    instruction to greet.
22. The two new Karellen links (Dec 29, 2026, brain
    2026-12-29.2): karellen_speech (Karellen's speech
    'Straight, the First Time') and three_economies (the
    Karellen film 'Three Economies') join LINKS — and
    they are NOT open links. Steve directed both into his
    command set (the exception set grows from four to six
    in TWIN_BRAIN's wording, run from the main desk, not
    from this line), so for callers they are gated like
    the rest: a stranger's send refuses with no network
    attempt, and OPEN_LINKS stays exactly {optin_form,
    welcome, karellen_welcome}. The version pin in
    section 12 reads 2026-12-29.2, and the exception pin
    reads Steve's six exceptions.
23. The Steve's-command gate in code (Dec 30, 2026, brain
    2026-12-30.1): STEVE_ONLY_LINKS is exactly the seven
    (the six of 2026-12-30.1 plus nbn_session_ahead, added
    Jan 1, 2027 by brain 2027-01-01.1);
    send_link_text refuses them for any requester but Steve
    with the unknown_link result — byte-identical to a
    nonexistent link's refusal, no network attempt — while
    Steve as requester sends; the same gate holds through
    execute_send (an opted-in non-Steve session refused, a
    Steve session sends); a non-six link still sends for an
    opted-in non-Steve requester; and
    texting.tool_definitions_for filters the seven out of
    the send tool's enum and prose for non-owners while
    the canonical TOOL_DEFINITIONS stays whole. The version pin
    in section 12 now reads 2026-12-30.1 (brain 2026-12-30.2
    bumps the pin to 2026-12-30.2; nothing else in this file
    changes for the numbered phrase slots — they are proven in
    test_tools.py section 7; brain 2026-12-30.3 bumps the pin
    to 2026-12-30.3; nothing else in this file changes for the
    catch phrases or the apostrophe repair — they are proven
    in test_tools.py section 8; brain 2026-12-30.4 bumps the
    pin to 2026-12-30.4; nothing else in this file changes for
    the loosened catch, attempt accounting or the code
    read-back — they are proven in test_tools.py section 9;
    brain 2026-12-30.5 bumps the pin to 2026-12-30.5;
    nothing else in this file changes for the contraction
    folding — it is proven in test_tools.py section 10;
    brain 2026-12-31.1 bumps the pin to 2026-12-31.1;
    nothing else in this file changes for the spoken PIN
    switch — it is proven in test_tools.py section 11;
    brain 2027-01-01.1 bumps the pin to 2027-01-01.1; in
    this file the approved set grows to forty-five
    (section 7) and the command set proven here grows to
    seven — the new link itself is pinned in section 24;
    brain 2027-01-01.2 bumps the pin to 2027-01-01.2;
    nothing else in this file changes for the DTMF
    delivery — it is proven in test_tac_dtmf.py;
    brain 2027-01-01.3 bumps the pin to 2027-01-01.3; in
    this file the approved set grows to forty-six
    (section 7) and the filtered enum grows to
    thirty-nine (section 23) — the new link itself is
    pinned in section 25).
24. The Session Ahead joins the command set (Jan 1, 2027,
    brain 2027-01-01.1): nbn_session_ahead — the NBN
    newscast 'The Session Ahead', Jessie's January 1
    briefing from the anchor desk (the 2027 session
    preview, 242 bills already filed) — joins LINKS as
    the forty-fifth link, and it is NOT an open link.
    Steve directed it into his command set, so it joins
    STEVE_ONLY_LINKS (the set grows from six to seven):
    a stranger's send refuses not_opted_in, an opted-in
    non-Steve requester is refused unknown_link exactly
    like the six before it, Steve as requester sends,
    and the filtered tool list hides it from non-owners.
    OPEN_LINKS stays exactly {optin_form, welcome,
    karellen_welcome}. The version pin in section 12
    reads 2027-01-01.1, and the exception pin reads
    Steve's seven exceptions.
25. The housing page joins the table (Jan 1, 2027,
    brain 2027-01-01.3): housing — the Utah Affordable
    Housing notebook page — joins LINKS as the
    forty-sixth link, a regular repertoire link in the
    notebook-page block beside ecd. It is NOT an open
    link and NOT one of Steve's command links:
    OPEN_LINKS stays exactly {optin_form, welcome,
    karellen_welcome} and STEVE_ONLY_LINKS stays exactly
    the seven, so a stranger's send refuses
    not_opted_in, an opted-in non-Steve requester SENDS
    (the difference from the command set), Steve as
    requester sends, and the filtered tool list SHOWS
    the link to non-owners, key and name alike. The
    version pin in section 12 reads 2027-01-01.3.
"""

import json
import os
import sys
import tempfile
import urllib.parse
import urllib.request

_TMP = tempfile.mkdtemp(prefix="texting-test-")
os.environ["OPTINS_FILE"] = os.path.join(_TMP, "optins.jsonl")
os.environ["TWILIO_ACCOUNT_SID"] = "AC-test"
os.environ["TWILIO_AUTH_TOKEN"] = "test-token"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import texting  # noqa: E402


class FakeResponse:
    def __init__(self, payload, status=201):
        self._payload = payload
        self.status = status

    def read(self):
        return json.dumps(self._payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def main():
    # 1. seed + formats
    entries = texting.list_optins()
    assert len(entries) == 1 and entries[0]["number"] == "+18017079100", entries
    for fmt in ("801 707 9100", "(801) 707-9100", "+18017079100", "18017079100"):
        assert texting.is_opted_in(fmt), fmt
    assert not texting.is_opted_in("801-555-1234")
    print("1. seed list + number formats OK")

    # 2. stranger refused, no network
    def boom(req, timeout=30):
        raise AssertionError("network attempted for a non-opted-in number")

    result = texting.send_link_text("801-555-1234", "bottle", opener=boom)
    assert result["ok"] is False and result["error"] == "not_opted_in", result
    print("2. stranger refused without network OK")

    # 3. Steve gets the POST
    captured = {}

    def fake_opener(req, timeout=30):
        captured["url"] = req.full_url
        captured["form"] = urllib.parse.parse_qs(req.data.decode())
        return FakeResponse({"sid": "SM-test-123"})

    result = texting.send_link_text("801 707 9100", "bottle", opener=fake_opener)
    assert result["ok"] is True and result["sid"] == "SM-test-123", result
    assert captured["url"].endswith("/Accounts/AC-test/Messages.json"), captured["url"]
    assert captured["form"]["To"] == ["+18017079100"], captured["form"]
    assert captured["form"]["From"] == ["+13853816262"], captured["form"]
    assert "jessie-in-the-bottle" in captured["form"]["Body"][0]
    print("3. Twilio POST shape OK")

    # 4. add_optin lands in the live store
    entry = texting.add_optin("Test Person", "801 555 1234", "test")
    assert entry and entry["number"] == "+18015551234", entry
    assert texting.is_opted_in("+1 (801) 555-1234")
    numbers = [e["number"] for e in texting.list_optins()]
    assert numbers.count("+18015551234") == 1 and len(numbers) == 2, numbers
    print("4. add_optin + live store OK")

    # 5. check_optin verdicts + audit log
    log_path = os.path.join(_TMP, "optin-checks.jsonl")

    def logged_checks():
        if not os.path.exists(log_path):
            return []
        with open(log_path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    before = len(logged_checks())
    verdict = texting.check_optin("(801) 707-9100", context="test")
    assert verdict["opted_in"] is True and verdict["number"] == "+18017079100", verdict
    assert verdict["name"] == "Steve Jepperson", verdict
    verdict = texting.check_optin("801-555-9999", context="test")
    assert verdict["opted_in"] is False and verdict["number"] == "+18015559999", verdict
    assert verdict["name"] == "", verdict
    verdict = texting.check_optin("not a number", context="test")
    assert verdict["opted_in"] is False and verdict["number"] == "", verdict
    records = logged_checks()
    assert len(records) == before + 3, records
    assert [r["opted_in"] for r in records[-3:]] == [True, False, False], records
    assert all(r["context"] == "test" and "ts" in r for r in records[-3:]), records
    print("5. check_optin verdicts + audit log OK")

    # 6. setup gate + prompt fact (brain imported lazily: it reads
    # env at construction only, and no network happens here)
    import brain as brain_mod

    b = brain_mod.JessieBrain()
    inbound = b.new_session()
    inbound.setup(
        {"type": "setup", "callSid": "CAtest-in", "from": "801 707 9100",
         "to": "+13853816262"}
    )
    assert inbound.caller_optin and inbound.caller_optin["opted_in"] is True, (
        inbound.caller_optin
    )
    assert "IS on your text opt-in list" in b._system_prompt(inbound)
    stranger = b.new_session()
    stranger.setup(
        {"type": "setup", "callSid": "CAtest-out", "from": "+18015559999",
         "to": "+13853816262"}
    )
    assert stranger.caller_optin and stranger.caller_optin["opted_in"] is False, (
        stranger.caller_optin
    )
    assert "NOT on your text opt-in list" in b._system_prompt(stranger)
    outbound_session = b.new_session()
    outbound_session.setup(
        {"type": "setup", "callSid": "CAtest-ob", "from": "+13853816262",
         "to": "+18017079100", "customParameters": {"brief": "test brief"}}
    )
    assert outbound_session.caller_optin["opted_in"] is True, (
        outbound_session.caller_optin
    )
    assert outbound_session.caller_optin["number"] == "+18017079100", (
        outbound_session.caller_optin
    )
    print("6. setup gate + system-prompt verdict OK")

    # 7. the approved link set is pinned (Dec 20, 2026 build;
    # dashboard added Dec 22, seven notebook landing pages added
    # Dec 23, fifteen links added and episode20 retired Dec 25,
    # comic and gravity_well added Dec 25 for brain 2026-12-25.3,
    # optin_form added Dec 27 for brain 2026-12-27.1, welcome
    # added Dec 28 for brain 2026-12-28.1, karellen_welcome
    # added Dec 28 for brain 2026-12-28.2, karellen_speech and
    # three_economies added Dec 29 for brain 2026-12-29.2,
    # nbn_session_ahead added Jan 1, 2027 for brain
    # 2027-01-01.1, housing added Jan 1, 2027 for brain
    # 2027-01-01.3):
    # LINKS and the tool enum are two gates on the same list and
    # must agree exactly — forty-six links, no more, no fewer.
    expected_links = {
        "front_door", "bottle", "website", "meet_jessie", "briefing",
        "briefing_report", "briefing_quiz", "briefing_tracker",
        "briefing_flashcards", "dashboard", "ai_education",
        "land_use", "tax_policy", "nuclear_data", "space_futures",
        "homelessness", "ecd", "housing", "third_chair", "series", "huang",
        "debates", "twain", "twain_teaser", "twain_presentation",
        "ada", "plato", "karellen_intro", "karellen_nvidia",
        "karellen_extraction", "davos_pdf", "karellen_legacy_os",
        "karellen_abundance", "karellen_stress_test", "sms_optin",
        "optin_form", "welcome", "karellen_welcome",
        "notebook_briefing_room", "notebook_ai_constitution",
        "notebook_hundred_interviews", "comic", "gravity_well",
        "karellen_speech", "three_economies", "nbn_session_ahead",
    }
    assert set(texting.LINKS) == expected_links, sorted(texting.LINKS)
    tool = next(
        t for t in texting.TOOL_DEFINITIONS if t["name"] == "send_link_text"
    )
    enum = tool["input_schema"]["properties"]["link"]["enum"]
    assert set(enum) == expected_links and len(enum) == 46, enum
    print("7. approved link set pinned: 46 links, LINKS == tool enum OK")

    # 8. the single-verdict send path (Dec 24, 2026): the tool's
    # recipient is pinned to the session's setup verdict, that
    # verdict is the only gate, and no second membership check
    # runs at send time. Twilio is stubbed at urlopen; the
    # membership checker is wrapped to prove it stays silent.
    checks_seen = []
    real_check_optin = texting.check_optin

    def counting_check_optin(number, context=""):
        checks_seen.append((number, context))
        return real_check_optin(number, context)

    twilio_posts = []

    class _StubResp:
        def read(self):
            return json.dumps({"sid": "SM-pin-test"}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(req, timeout=30):
        twilio_posts.append(req)
        return _StubResp()

    real_urlopen = urllib.request.urlopen
    texting.check_optin = counting_check_optin
    urllib.request.urlopen = fake_urlopen
    try:
        # (a) setup verdict ON (Steve, from the seed): a send asked
        # for with a BOGUS model-supplied recipient still goes to
        # the session number, gated by the setup verdict alone.
        sess = b.new_session()
        sess.setup(
            {"type": "setup", "callSid": "CAtest-pin", "from": "+18017079100",
             "to": "+13853816262"}
        )
        assert sess.caller_optin["opted_in"] is True
        checks_seen.clear()
        out = json.loads(
            texting.execute_send(
                sess,
                {"to_number": "+18015559999", "link": "karellen_intro"},
            )
        )
        assert out["ok"] is True and out["to"] == "+18017079100", out
        assert out["verdict_source"] == "session-setup", out
        assert len(twilio_posts) == 1, twilio_posts
        form = urllib.parse.parse_qs(twilio_posts[0].data.decode())
        assert form["To"] == ["+18017079100"], form
        assert "karellen-briefing-room" in form["Body"][0], form
        assert checks_seen == [], checks_seen  # no second check ran

        # (b) setup verdict OFF: refused at send, no network, and
        # still no fresh membership check.
        sess_off = b.new_session()
        sess_off.setup(
            {"type": "setup", "callSid": "CAtest-off", "from": "+18015559999",
             "to": "+13853816262"}
        )
        assert sess_off.caller_optin["opted_in"] is False
        checks_seen.clear()
        out = json.loads(texting.execute_send(sess_off, {"link": "bottle"}))
        assert out["ok"] is False and out["error"] == "not_opted_in", out
        assert len(twilio_posts) == 1, twilio_posts  # unchanged
        assert checks_seen == [], checks_seen

        # (c) no setup verdict at all: fail closed.
        sess_none = b.new_session()
        assert sess_none.caller_optin is None
        out = json.loads(texting.execute_send(sess_none, {"link": "bottle"}))
        assert out["ok"] is False and out["error"] == "no_setup_verdict", out
        assert len(twilio_posts) == 1, twilio_posts
        assert checks_seen == [], checks_seen
    finally:
        urllib.request.urlopen = real_urlopen
        texting.check_optin = real_check_optin
    print("8. single-verdict send path: pinned recipient, setup verdict "
          "gates, no second check OK")

    # 9. Christmas Day bodies (Dec 25, 2026): episode20 retired
    # into the series wording; UTM attribution in every body;
    # canonical url fields bare (notebooks excepted — their url
    # IS the site's verbatim tagged href).
    assert "episode20" not in texting.LINKS
    assert "Episode 20" in texting.LINKS["series"]["body"]
    davos = texting.LINKS["davos_pdf"]
    assert davos["url"] == (
        "https://mtolympusproject.org/wp-content/uploads/2026/12/"
        "karellen_davos_2026.pdf"
    ), davos["url"]
    assert (
        "karellen_davos_2026.pdf?utm_source=twin&utm_medium=text"
        "&utm_campaign=landing_pages&utm_content=davos-speech-pdf"
        in davos["body"]
    ), davos["body"]
    for key, entry in texting.LINKS.items():
        body = entry["body"]
        assert body.endswith("Reply STOP to end."), key
        if key.startswith("notebook_"):
            # the sites' own tagged hrefs, verbatim, in url AND body
            assert entry["url"] in body, key
            assert "notebook.google.com/notebook/" in entry["url"], key
        else:
            assert "utm_" not in entry["url"], key  # canonical stays bare
            assert "utm_source=twin&utm_medium=text" in body, key
            if key != "davos_pdf":
                assert f"utm_content={key}" in body, key
    print("9. Christmas Day bodies: episode20 retired, twin UTM in "
          "every body, canonical urls bare OK")

    # 10. the spoken-surface invariant: every sendable link's path
    # is written verbatim in TWIN_BRAIN.md (her material is the
    # only place she may speak an address from), the dashboard
    # host is there, and the five addresses Round 3 caught her
    # inventing are nowhere in it.
    brain_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "TWIN_BRAIN.md"
    )
    with open(brain_path, encoding="utf-8") as fh:
        brain_text = fh.read()
    for key, entry in texting.LINKS.items():
        path = urllib.parse.urlparse(entry["url"]).path
        if path and path != "/":
            assert path in brain_text, (key, path)
    assert "karellen.mtolympusproject.org" in brain_text
    for invented in (
        "mtolympusproject.org/nuclear-data/",
        "mtolympusproject.org/land-use/",
        "mtolympusproject.org/homelessness",
        "mtolympusproject.org/ai-education/",
        "mtolympusproject.org/legislative-briefing-dashboard",
    ):
        assert invented not in brain_text, invented
    print("10. spoken-surface invariant: every LINKS path verbatim "
          "in TWIN_BRAIN, no Round 3 inventions OK")

    # 11. repeat-execution guard (Dec 25, 2026): same link, same
    # call session -> already_sent, no second POST. Different
    # link, different call, or no session key -> sends normally.
    posts = []

    def counting_opener(req, timeout=30):
        posts.append(req)
        return FakeResponse({"sid": "SM-dedupe"})

    verdict = {
        "opted_in": True,
        "number": "+18017079100",
        "name": "Steve Jepperson",
    }
    first = texting.send_link_text(
        "+18017079100", "plato", opener=counting_opener,
        verdict=verdict, session_key="CA-dedupe-1",
    )
    assert first["ok"] is True and len(posts) == 1, first
    again = texting.send_link_text(
        "+18017079100", "plato", opener=counting_opener,
        verdict=verdict, session_key="CA-dedupe-1",
    )
    assert again["ok"] is True and again.get("already_sent") is True, again
    assert len(posts) == 1, posts  # the repeat never reached Twilio
    other_link = texting.send_link_text(
        "+18017079100", "third_chair", opener=counting_opener,
        verdict=verdict, session_key="CA-dedupe-1",
    )
    assert other_link["ok"] is True and len(posts) == 2, other_link
    other_call = texting.send_link_text(
        "+18017079100", "plato", opener=counting_opener,
        verdict=verdict, session_key="CA-dedupe-2",
    )
    assert other_call["ok"] is True and len(posts) == 3, other_call
    no_session = texting.send_link_text(
        "+18017079100", "plato", opener=counting_opener, verdict=verdict,
    )
    assert no_session["ok"] is True and len(posts) == 4, no_session
    print("11. repeat-execution guard: same call + same link texts "
          "once, everything else sends OK")

    # 12. The lookup→send pipe (Dec 25, 2026, brain 2026-12-25.2):
    # verified bill links and feed meeting links reach a caller's
    # phone BY TEXT, under the same gates as send_link_text. The
    # Twilio POST is a fake opener; the bill live-check and the
    # feed fetch are stubbed through the tools module.
    import tools as bill_tools

    posts12 = []

    class _Resp12:
        def read(self):
            return json.dumps({"sid": "SM-pipe-test"}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def opener12(req, timeout=30):
        posts12.append(req)
        return _Resp12()

    def boom12(req, timeout=30):
        raise AssertionError("a refused send must never reach Twilio")

    real_url_live = bill_tools._url_live
    real_feed_fetch = bill_tools._fetch_feed_text
    bill_tools._url_live = lambda url: True
    try:
        # (a) opted-in session: the verified H.B. 102 links are
        # texted to the session number exactly once — a bogus
        # model-supplied recipient cannot take effect.
        sess12 = b.new_session()
        sess12.setup(
            {"type": "setup", "callSid": "CA-pipe-1",
             "from": "+18017079100", "to": "+13853816262"}
        )
        out = json.loads(
            texting.execute_bill_send(
                sess12,
                {"bill": "H.B. 102", "to_number": "+18015559999"},
                opener=opener12,
            )
        )
        assert out["ok"] is True and out["to"] == "+18017079100", out
        assert len(posts12) == 1, posts12
        form = urllib.parse.parse_qs(posts12[0].data.decode())
        body12 = form["Body"][0]
        assert form["To"] == ["+18017079100"], form
        assert "H.B. 102" in body12, body12
        assert "HB0102.html?utm_source=twin" in body12, body12
        assert "HB0102.pdf?utm_source=twin" in body12, body12
        assert "utm_content=bill_hb0102" in body12, body12
        # (b) the repeat on the same call: already_sent, no POST.
        again = json.loads(
            texting.execute_bill_send(
                sess12, {"bill": "HB 102"}, opener=opener12
            )
        )
        assert again["ok"] is True and again.get("already_sent") is True, again
        assert len(posts12) == 1, posts12
        # (c) OFF verdict: refused, no POST.
        sess12_off = b.new_session()
        sess12_off.setup(
            {"type": "setup", "callSid": "CA-pipe-2",
             "from": "+18015559999", "to": "+13853816262"}
        )
        out = json.loads(
            texting.execute_bill_send(
                sess12_off, {"bill": "HB 102"}, opener=boom12
            )
        )
        assert out["ok"] is False and out["error"] == "not_opted_in", out
        # (d) no verdict at all: fail closed.
        sess12_none = b.new_session()
        out = json.loads(
            texting.execute_bill_send(
                sess12_none, {"bill": "HB 102"}, opener=boom12
            )
        )
        assert out["ok"] is False and out["error"] == "no_setup_verdict", out
        # (e) direct core, stranger, no verdict: refused BEFORE
        # any live check runs — the gate precedes verification.
        check_calls = []

        def counting_live(url):
            check_calls.append(url)
            return True

        bill_tools._url_live = counting_live
        out = texting.send_bill_links("+18015550142", "HB 102", opener=boom12)
        assert out["ok"] is False and out["error"] == "not_opted_in", out
        assert check_calls == [], check_calls
        # (f) unverifiable bill: no send.
        bill_tools._url_live = lambda url: False
        out = texting.send_bill_links("+18017079100", "HB 102", opener=boom12)
        assert out["ok"] is False and out["error"] == "bill_not_found", out
        # (g) partial verification: only the verified link is sent.
        bill_tools._url_live = lambda url: url.endswith(".pdf")
        posts12.clear()
        out = texting.send_bill_links("+18017079100", "HB 102", opener=opener12)
        assert out["ok"] is True and len(posts12) == 1, out
        body12 = urllib.parse.parse_qs(posts12[0].data.decode())["Body"][0]
        assert "HB0102.pdf?utm_source=twin" in body12, body12
        assert "HB0102.html" not in body12, body12
        # (h) unparseable designator: refused before any check.
        def dead_live(url):
            raise AssertionError("unparseable must not reach a check")

        bill_tools._url_live = dead_live
        out = texting.send_bill_links("+18017079100", "banana", opener=boom12)
        assert out["ok"] is False and out["error"] == "unparseable_bill", out
        bill_tools._url_live = lambda url: True

        # Meetings: the feed record's own link, same gates.
        feed12 = {
            "hearings": [
                {
                    "date": "2027-01-20",
                    "display": "Tuesday, January 20, 2027 at 8:00 AM",
                    "committee": "House Education Committee",
                    "item": "No agenda posted yet",
                    "room": "445 State Capitol",
                    "link": "https://le.utah.gov/committee/meeting-house-education",
                    "agenda_posted": False,
                },
                {
                    "date": "2027-01-21",
                    "display": "Thursday, January 21, 2027 at 9:00 AM",
                    "committee": "Senate Education Committee",
                    "item": "S.B. 64 - discussion",
                    "room": "210 Senate Building",
                    "link": "",
                    "agenda_posted": True,
                },
            ]
        }
        bill_tools._fetch_feed_text = lambda url: json.dumps(feed12)
        posts12.clear()
        sess12m = b.new_session()
        sess12m.setup(
            {"type": "setup", "callSid": "CA-pipe-3",
             "from": "+18017079100", "to": "+13853816262"}
        )
        out = json.loads(
            texting.execute_meeting_send(
                sess12m, {"committee": "House Education"}, opener=opener12
            )
        )
        assert out["ok"] is True and len(posts12) == 1, out
        body12 = urllib.parse.parse_qs(posts12[0].data.decode())["Body"][0]
        assert "meeting-house-education?utm_source=twin" in body12, body12
        assert "House Education Committee" in body12, body12
        again = json.loads(
            texting.execute_meeting_send(
                sess12m, {"committee": "House Education"}, opener=opener12
            )
        )
        assert again.get("already_sent") is True and len(posts12) == 1, again
        out = json.loads(
            texting.execute_meeting_send(
                sess12_off, {"committee": "House Education"}, opener=boom12
            )
        )
        assert out["ok"] is False and out["error"] == "not_opted_in", out
        out = json.loads(
            texting.execute_meeting_send(
                sess12m, {"committee": "Senate Education"}, opener=boom12
            )
        )
        assert out["ok"] is False and out["error"] == "no_link_in_record", out
        bill_tools._fetch_feed_text = lambda url: json.dumps({"hearings": []})
        out = json.loads(
            texting.execute_meeting_send(sess12m, {}, opener=boom12)
        )
        assert out["ok"] is False and out["error"] == "no_meetings_listed", out
    finally:
        bill_tools._url_live = real_url_live
        bill_tools._fetch_feed_text = real_feed_fetch

    # The wall, for EVERY link type (Steve's follow-up, Dec 25,
    # 2026): the send path itself refuses a non-opted-in recipient
    # — including the SMS opt-in page's own key. sms_optin is
    # still SPOKEN to a non-opted-in caller, never texted. (Dec
    # 27, 2026: the wall gains exactly one keyhole — optin_form,
    # the NEW form page, textable before opt-in as the permission
    # slip. That is section 13, below; it does not loosen this
    # key.)
    out = json.loads(texting.execute_send(sess12_off, {"link": "sms_optin"}))
    assert out["ok"] is False and out["error"] == "not_opted_in", out
    out = texting.send_link_text("+18015550142", "sms_optin", opener=boom12)
    assert out["ok"] is False and out["error"] == "not_opted_in", out

    # Brain-text pins for .3: the version, the delivery rules,
    # the scripted not-opted-in flow, the pronunciation note.
    brain_text12 = open(
        os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "TWIN_BRAIN.md"
        ),
        encoding="utf-8",
    ).read()
    for pin in (
        "INSTRUCTION VERSION: 2027-01-01.3",
        "text_bill_links",
        "text_meeting_link",
        "Reading a bill URL aloud is not delivery",
        "never substitute a table link",
        "you need to opt in",
        "Reading is the fallback delivery, not the first move",
        "no agenda is posted yet",
        "PLAY-toh",
        "too-ILL-uh",
        "HURR-uh-kin",
        # Brain pins for 2026-12-26.1: the exceptions, Part E's
        # scheduled self-checks, and the exchanges rule. (The
        # exception set was four under 2026-12-26.1; brain
        # 2026-12-29.2 grows it to six, and brain 2027-01-01.1
        # grows it to seven — the pin reads seven.)
        "Steve's seven exceptions",
        "Act once, and trust the ledger",
        "do not re-verify with the caller",
        "three or four exchanges, no more",
        "There is no limit on the work itself",
        # Brain pins for 2026-12-27.1: the offer rule (the twin
        # offers to text the opt-in form to a caller who has not
        # opted in), the permission slip, and STOP in code. The
        # Dec 25 pin "spoken only: you never text the opt-in
        # page" is retired by Steve's Dec 27 ruling — for the
        # form link only; sms_optin stays spoken (section 12).
        "I can text you the opt-in form — it takes a few seconds to fill in",
        "the permission slip itself",
        "Jessie checks every request herself, adds the number to the list, and confirms",
        "the number comes off the list in code, right away",
        "mtolympusproject.org/opt-in/",
        # Brain pins for 2026-12-28.3: the two-sided name rule
        # in TAKING MESSAGES — ask a caller the line does not
        # know; never re-ask a caller on the list.
        "A message should carry a name",
        "Steve cannot return a message he cannot put a name to",
        "ask who is calling and get their name",
        "do not ask again",
        "tell them the name on record for their number",
        # Brain pins for 2026-12-29.1: the owner gate — the
        # YOUR TOOLS calendar/email line is scoped to Steve
        # himself, and every other caller's ask becomes the
        # deferral plus a message that captures the request.
        # (The gate itself is code, proven in test_tools.py
        # section 5; these pins hold the prompt's half.)
        "Steve's calendar and email are Steve's alone",
        "goes through Steve himself — he checks those requests personally",
        "I can pass yours to him and he'll get back to you",
        "take a message that captures the request itself",
    ):
        assert pin in brain_text12, pin
    tool_names12 = {t["name"] for t in texting.TOOL_DEFINITIONS}
    assert {
        "send_link_text",
        "text_bill_links",
        "text_meeting_link",
    } <= tool_names12, tool_names12
    print("12. lookup->send pipe: verified bill + feed meeting links "
          "text under the session verdict; the wall holds for every "
          "link type; brain pins OK")

    # 13. The permission slip (Dec 27, 2026, brain 2026-12-27.1):
    # optin_form may be texted to a number that has NOT opted in.
    # Proven direct (no verdict), through execute_send under an
    # OFF session verdict, and paired: the same stranger asking
    # for any gated link is still refused with no network
    # attempt. (welcome joins OPEN_LINKS in brain 2026-12-28.1 —
    # section 14; karellen_welcome joins in brain 2026-12-28.2 —
    # section 15; the set is pinned whole there.)
    assert "optin_form" in texting.OPEN_LINKS, texting.OPEN_LINKS
    posts13 = []

    class _Resp13:
        def read(self):
            return json.dumps({"sid": "SM-form-slip"}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def opener13(req, timeout=30):
        posts13.append(req)
        return _Resp13()

    out = texting.send_link_text("+18015550142", "optin_form", opener=opener13)
    assert out["ok"] is True and out["to"] == "+18015550142", out
    assert out.get("open_link") is True, out
    assert len(posts13) == 1, posts13
    form13 = urllib.parse.parse_qs(posts13[0].data.decode())
    assert form13["To"] == ["+18015550142"], form13
    assert "mtolympusproject.org/opt-in/" in form13["Body"][0], form13
    out = texting.send_link_text("+18015550142", "front_door", opener=boom12)
    assert out["ok"] is False and out["error"] == "not_opted_in", out

    real_urlopen13 = urllib.request.urlopen
    urllib.request.urlopen = opener13
    try:
        out = json.loads(
            texting.execute_send(sess12_off, {"link": "optin_form"})
        )
        assert out["ok"] is True and out["to"] == "+18015559999", out
        assert "permission slip" in out["note"], out
        assert len(posts13) == 2, posts13
        out = json.loads(
            texting.execute_send(sess12_off, {"link": "front_door"})
        )
        assert out["ok"] is False and out["error"] == "not_opted_in", out
        assert len(posts13) == 2, posts13
    finally:
        urllib.request.urlopen = real_urlopen13
    print("13. permission slip: optin_form texts to a non-opted-in "
          "number, direct and under an OFF verdict; every other "
          "link still refuses")

    # 14. The welcome link (Dec 28, 2026, brain 2026-12-28.1):
    # welcome — the Welcome Aboard page — is the second open
    # link: textable to a number that has NOT opted in, direct
    # and through execute_send under an OFF verdict, while a
    # gated link still refuses for the same stranger. (Brain
    # 2026-12-28.2 adds karellen_welcome as the third open
    # link — section 15; the set is pinned whole there.)
    assert "welcome" in texting.OPEN_LINKS, texting.OPEN_LINKS
    posts14 = []

    class _Resp14:
        def read(self):
            return json.dumps({"sid": "SM-welcome-open"}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def opener14(req, timeout=30):
        posts14.append(req)
        return _Resp14()

    out = texting.send_link_text("+18015550142", "welcome", opener=opener14)
    assert out["ok"] is True and out["to"] == "+18015550142", out
    assert out.get("open_link") is True, out
    assert len(posts14) == 1, posts14
    form14 = urllib.parse.parse_qs(posts14[0].data.decode())
    assert form14["To"] == ["+18015550142"], form14
    assert "mtolympusproject.org/welcome/" in form14["Body"][0], form14
    out = texting.send_link_text("+18015550142", "front_door", opener=boom12)
    assert out["ok"] is False and out["error"] == "not_opted_in", out

    real_urlopen14 = urllib.request.urlopen
    urllib.request.urlopen = opener14
    try:
        out = json.loads(
            texting.execute_send(sess12_off, {"link": "welcome"})
        )
        assert out["ok"] is True and out["to"] == "+18015559999", out
        assert "open link" in out["note"], out
        assert len(posts14) == 2, posts14
        out = json.loads(
            texting.execute_send(sess12_off, {"link": "front_door"})
        )
        assert out["ok"] is False and out["error"] == "not_opted_in", out
        assert len(posts14) == 2, posts14
    finally:
        urllib.request.urlopen = real_urlopen14
    print("14. welcome link: welcome texts to a non-opted-in "
          "number, direct and under an OFF verdict; gated "
          "links refuse")

    # 15. The Karellen welcome link (Dec 28, 2026, brain
    # 2026-12-28.2): karellen_welcome — the Welcome from
    # Karellen page — is the third open link: textable to a
    # number that has NOT opted in, direct and through
    # execute_send under an OFF verdict, while a gated link
    # still refuses for the same stranger. The set is exactly
    # these three keys.
    assert texting.OPEN_LINKS == {
        "optin_form", "welcome", "karellen_welcome",
    }, texting.OPEN_LINKS
    posts15 = []

    class _Resp15:
        def read(self):
            return json.dumps({"sid": "SM-karellen-welcome-open"}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def opener15(req, timeout=30):
        posts15.append(req)
        return _Resp15()

    out = texting.send_link_text(
        "+18015550142", "karellen_welcome", opener=opener15
    )
    assert out["ok"] is True and out["to"] == "+18015550142", out
    assert out.get("open_link") is True, out
    assert len(posts15) == 1, posts15
    form15 = urllib.parse.parse_qs(posts15[0].data.decode())
    assert form15["To"] == ["+18015550142"], form15
    assert "mtolympusproject.org/welcome-from-karellen/" in (
        form15["Body"][0]
    ), form15
    out = texting.send_link_text("+18015550142", "front_door", opener=boom12)
    assert out["ok"] is False and out["error"] == "not_opted_in", out

    real_urlopen15 = urllib.request.urlopen
    urllib.request.urlopen = opener15
    try:
        out = json.loads(
            texting.execute_send(sess12_off, {"link": "karellen_welcome"})
        )
        assert out["ok"] is True and out["to"] == "+18015559999", out
        assert "open link" in out["note"], out
        assert len(posts15) == 2, posts15
        out = json.loads(
            texting.execute_send(sess12_off, {"link": "front_door"})
        )
        assert out["ok"] is False and out["error"] == "not_opted_in", out
        assert len(posts15) == 2, posts15
    finally:
        urllib.request.urlopen = real_urlopen15
    print("15. Karellen welcome link: karellen_welcome texts to "
          "a non-opted-in number, direct and under an OFF "
          "verdict; OPEN_LINKS is exactly {optin_form, welcome, "
          "karellen_welcome}; gated links refuse")

    # 16. A name on every message, and no giggle (Dec 28, 2026,
    # brain 2026-12-28.3): the register line lives in
    # TWIN_SOUL.md, not the brain — pin it there. The old
    # "Laughing is fine" license is gone, and the delivery is
    # stated flat: warm, friendly, level, no giggling or
    # laughing at the ends of sentences. (The brain side of
    # this round — the version stamp and the TAKING MESSAGES
    # name rule — is pinned in section 12's brain pins.)
    soul_text16 = open(
        os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "TWIN_SOUL.md"
        ),
        encoding="utf-8",
    ).read()
    for pin in (
        "no giggling or laughing",
        "never tacked onto the end of one",
        "The humor is carried by the words, not by laughter",
        "warm, friendly, level voice",
    ):
        assert pin in soul_text16, pin
    assert "Laughing is fine" not in soul_text16, soul_text16
    print("16. no giggle: TWIN_SOUL register pins OK — the "
          "'Laughing is fine' license is gone; delivery is "
          "warm, friendly, level, no giggling or laughing")

    # 17. Greeted by name (Dec 28, 2026, brain 2026-12-28.4):
    # she already knows who is calling before she says
    # hello — the caller's number was checked against the
    # opt-in list in code at call setup, and the verdict in
    # her instructions for the call states the name held
    # for that number (brain._optin_line, from
    # texting.check_optin). TWIN_BRAIN's HOW A CALL OPENS
    # tells her to use it: a recognized caller is greeted
    # by name; an unrecognized caller gets the standard
    # greeting, no name, and the 2026-12-28.3 name rule at
    # message-taking stands.
    for pin in (
        "HOW A CALL OPENS",
        "You know who is calling before you say hello",
        "open the call by greeting them by name",
        "Hello, <first name>.",
        "open with the standard greeting, no name",
    ):
        assert pin in brain_text12, pin
    print("17. greeted by name: HOW A CALL OPENS pins OK — a "
          "recognized caller is greeted by name; an unknown "
          "caller gets the standard greeting, no name")

    # 18. She knows her clients (Dec 28, 2026, brain
    # 2026-12-28.5). (a) The precedence fix, as wording
    # pins: TWIN_SOUL's introduction — loaded first — was
    # outranking .4's greeting; it is now the
    # unknown-caller branch and defers to the brain, whose
    # HOW A CALL OPENS states the recognition tree.
    soul_text18 = open(
        os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "TWIN_SOUL.md"
        ),
        encoding="utf-8",
    ).read()
    for pin in (
        "it outranks this bullet",
        "is greeted, not introduced to",
        "The introduction is for a caller you do NOT know",
    ):
        assert pin in soul_text18, pin
    for pin in (
        "This section outranks the introduction in your soul file",
        "Recognition scales with past interaction",
        "Opted-in callers are in effect your clients",
        "Do not introduce yourself to a client",
        "save_caller_name",
        "CLIENT BRIEF",
        "picked up where they left off, not started over",
    ):
        assert pin in brain_text12, pin
    print("18a. recognition tree: TWIN_SOUL's introduction "
          "defers to HOW A CALL OPENS; the tree, the brief "
          "and the handle-name ask are pinned")

    # (b) Name quality: the plausibility rules, and the
    # flag riding the setup verdict.
    for good18 in ("Steve Jepperson", "Shawna Stewart",
                   "Stephan", "John", "Mary-Jane", "O'Brien"):
        assert texting.plausible_name(good18), good18
    for bad18 in ("netvisitorjb", "bob123", "", "x",
                  "jb@msn", "alexander"):
        assert not texting.plausible_name(bad18), bad18
    texting.add_optin("netvisitorjb", "+18015550123", source="test-18")
    verdict18 = texting.check_optin("+18015550123", context="test-18")
    assert verdict18["opted_in"], verdict18
    assert verdict18["name"] == "netvisitorjb", verdict18
    assert verdict18["name_plausible"] is False, verdict18
    verdict18_steve = texting.check_optin(
        "+18017079100", context="test-18"
    )
    assert verdict18_steve["name_plausible"] is True, verdict18_steve
    print("18b. name quality: plausible_name pins OK; a "
          "handle on record is flagged in the verdict, a "
          "real name is not")

    # (c) The ask in the prompt, and the write-back. The
    # message store is sandboxed from here on (the brief
    # tests below need it, and call logging derives its
    # path from it too).
    import phonemsg as phonemsg18

    _TMP18 = tempfile.mkdtemp(prefix="texting-test-18-")
    os.environ["PHONE_MSG_FILE"] = os.path.join(
        _TMP18, "phone-messages.jsonl"
    )
    jb18 = brain_mod.JessieBrain()
    sess18 = brain_mod.Session()
    sess18.from_number = "+18015550123"
    sess18.call_sid = "CA-test-18"
    sess18.caller_optin = verdict18
    prompt18 = jb18._system_prompt(sess18)
    assert "does not look like a name a person goes by" in prompt18, prompt18
    assert "save_caller_name" in prompt18, prompt18
    assert "under the name netvisitorjb" not in prompt18, prompt18
    out18 = json.loads(
        jb18._run_tool(sess18, "save_caller_name", {"name": "John"})
    )
    assert out18["ok"] is True and out18["saved"] is True, out18
    assert sess18.caller_optin["name"] == "John", sess18.caller_optin
    verdict18_after = texting.check_optin(
        "+18015550123", context="test-18"
    )
    assert verdict18_after["name"] == "John", verdict18_after
    assert verdict18_after["name_plausible"] is True, verdict18_after
    # The gates: no renaming a caller the line already
    # knows properly, and no record write for a stranger.
    out18b = json.loads(
        jb18._run_tool(sess18, "save_caller_name", {"name": "Johnny"})
    )
    assert out18b["ok"] is False, out18b
    assert out18b["error"] == "name_already_plausible", out18b
    sess18_stranger = brain_mod.Session()
    sess18_stranger.from_number = "+18015559999"
    sess18_stranger.caller_optin = {
        "number": "+18015559999", "opted_in": False,
        "name": "", "name_plausible": False, "context": "test-18",
    }
    out18c = json.loads(
        jb18._run_tool(
            sess18_stranger, "save_caller_name", {"name": "John"}
        )
    )
    assert out18c["ok"] is False, out18c
    assert out18c["error"] == "not_opted_in", out18c
    print("18c. name write-back: the prompt states the ask "
          "for a handle; save_caller_name lands 'John' on "
          "the record through the opt-in store; the gates "
          "refuse a rename and a stranger")

    # (d) The client brief: assembled from the store and
    # the sends ledger for THIS number only, capped at
    # three and three; field reports, the current call,
    # other callers and failed sends are all excluded.
    def rec18(**kw):
        base18 = {
            "id": "x", "ts": "2026-12-10T10:00:00-07:00",
            "ts_utc": "", "caller_number": "+18015550123",
            "call_sid": "CA-old", "caller_name": "John",
            "callback_number": "", "message": "",
            "source": "in-call-tool",
        }
        base18.update(kw)
        return base18

    records18 = [
        rec18(ts="2026-12-10T10:00:00-07:00", call_sid="CA-old-1",
              message="M-one oldest, about the workshop"),
        rec18(ts="2026-12-12T10:00:00-07:00", call_sid="CA-old-2",
              message="M-two, about the agenda"),
        rec18(ts="2026-12-15T10:00:00-07:00", call_sid="CA-old-3",
              kind="call_log", source="call-log", duration=95,
              message="Call — no message left."),
        rec18(ts="2026-12-18T10:00:00-07:00", call_sid="CA-old-4",
              source="inbound-sms",
              message="M-four, texting about the hearing"),
        rec18(ts="2026-12-20T10:00:00-07:00", call_sid="CA-old-5",
              message="M-five newest, about the notebook"),
        rec18(ts="2026-12-21T10:00:00-07:00", call_sid="CA-old-6",
              kind="field_report", source="field-report-sweep",
              message="Field report — a call that went wrong."),
        rec18(ts="2026-12-22T10:00:00-07:00", call_sid="CA-test-18",
              message="current call words, not history"),
        rec18(ts="2026-12-19T10:00:00-07:00", call_sid="CA-old-7",
              caller_number="+18015559999",
              message="someone else's private words"),
    ]
    with open(os.environ["PHONE_MSG_FILE"], "w", encoding="utf-8") as fh:
        for r18 in records18:
            fh.write(json.dumps(r18) + "\n")
    sends18 = [
        {"to": "+18015550123", "link": "welcome", "ok": True,
         "sid": "SM1", "ts": "2026-12-11T10:00:00-07:00"},
        {"to": "+18015550123", "bill": "HB 273", "ok": True,
         "sid": "SM2", "ts": "2026-12-16T10:00:00-07:00"},
        {"to": "+18015550123", "link": "karellen_welcome",
         "ok": True, "sid": "SM3", "ts": "2026-12-19T10:00:00-07:00"},
        {"to": "+18015550123", "link": "front_door", "ok": True,
         "sid": "SM4", "ts": "2026-12-21T10:00:00-07:00"},
        {"to": "+18015550123", "link": "bottle", "ok": False,
         "error": "twilio_error", "ts": "2026-12-22T10:00:00-07:00"},
        {"to": "+18015559999", "link": "welcome", "ok": True,
         "sid": "SM5", "ts": "2026-12-20T10:00:00-07:00"},
    ]
    with open(
        os.path.join(_TMP18, "text-sends.jsonl"), "w", encoding="utf-8"
    ) as fh:
        for s18 in sends18:
            fh.write(json.dumps(s18) + "\n")
    brief18 = phonemsg18.client_brief(sess18)
    assert brief18.startswith("CLIENT BRIEF"), brief18
    assert "M-five newest, about the notebook" in brief18, brief18
    assert "M-four, texting about the hearing" in brief18, brief18
    assert "called this line (95 seconds)" in brief18, brief18
    assert "M-two, about the agenda" not in brief18, brief18
    assert "M-one oldest" not in brief18, brief18
    assert "Field report" not in brief18, brief18
    assert "current call words" not in brief18, brief18
    assert "someone else's private words" not in brief18, brief18
    assert "Karellen's welcome page" in brief18, brief18
    assert "the Legislature links for HB 273" in brief18, brief18
    assert "the front door" in brief18, brief18
    assert "the welcome page" not in brief18, brief18
    assert "Jessie in the Bottle" not in brief18, brief18
    assert "What the record shows they have asked about:" in brief18, brief18
    # The prompt carries the brief for this client (the
    # assembled block, headed by his name — the bare words
    # CLIENT BRIEF also live in the brain text itself)...
    assert "CLIENT BRIEF — John" in jb18._system_prompt(sess18)
    # ...and no brief exists for a stranger, or for a
    # recognized client with no history on the record.
    assert phonemsg18.client_brief(sess18_stranger) == ""
    sess18_new = brain_mod.Session()
    sess18_new.from_number = "+18015550124"
    sess18_new.caller_optin = {
        "number": "+18015550124", "opted_in": True,
        "name": "New Client", "name_plausible": True,
        "context": "test-18",
    }
    assert phonemsg18.client_brief(sess18_new) == ""
    assert "CLIENT BRIEF — New Client" not in jb18._system_prompt(sess18_new)
    print("18d. client brief: three-and-three caps, "
          "exclusions, derived interests, prompt carriage, "
          "and empty for strangers and history-free clients")

    # 19. The familiar name (Dec 28, 2026, brain
    # 2026-12-28.6): .5's greeting used the full recorded
    # name — a summons, not a hello. (a) familiar_name:
    # the first token is the greeting form; a single
    # token is its own familiar form.
    assert texting.familiar_name("Steve Jepperson") == "Steve"
    assert texting.familiar_name("Shawna Stewart") == "Shawna"
    assert texting.familiar_name("Stephan") == "Stephan"
    assert texting.familiar_name("Mary-Jane Watson") == "Mary-Jane"
    assert texting.familiar_name("") == ""
    assert texting.familiar_name(None) == ""

    # (b) The brain text: the greeting is the familiar
    # name, and the handle ask asks for the comfortable
    # name.
    for pin in (
        "the familiar name, their first name",
        "Hello, <first name>.",
        "a hello, not a summons",
        "what name they are comfortable being called",
        "comfortable sharing on this line",
        "greet them by their familiar name",
    ):
        assert pin in brain_text12, pin
    assert "Hello, <name>." not in brain_text12
    print("19a. familiar greeting: brain-text pins OK — "
          "the greeting is the first name; the handle ask "
          "asks for the comfortable name")

    # (c) The opt-in line states the familiar greeting
    # for a full-name record — the full name stays the
    # record fact, but the greeting she is told to speak
    # is "Hello, Steve.", never the full-name greeting.
    # A single-token record greets as itself.
    sess19 = brain_mod.Session()
    sess19.from_number = "+18017079100"
    sess19.caller_optin = {
        "number": "+18017079100", "opted_in": True,
        "name": "Steve Jepperson", "name_plausible": True,
        "context": "test-19",
    }
    line19 = jb18._optin_line(sess19)
    assert "under the name Steve Jepperson" in line19, line19
    assert '"Hello, Steve."' in line19, line19
    assert "Hello, Steve Jepperson" not in line19, line19
    sess19s = brain_mod.Session()
    sess19s.from_number = "+18019436740"
    sess19s.caller_optin = {
        "number": "+18019436740", "opted_in": True,
        "name": "Stephan", "name_plausible": True,
        "context": "test-19",
    }
    line19s = jb18._optin_line(sess19s)
    assert '"Hello, Stephan."' in line19s, line19s
    print("19b. familiar greeting: the opt-in line states "
          "'Hello, Steve.' for a full-name record, never "
          "the full-name greeting; a single-token name "
          "greets as itself")

    # (d) The handle ask in the opt-in line's own words
    # now: comfortable being called, comfortable
    # sharing. And the name offered in answer lands on
    # the record exactly as offered (the .5 write-back,
    # unchanged machinery).
    texting.add_optin("netvisitorjb", "+18015550127", source="test-19")
    sess19h = brain_mod.Session()
    sess19h.from_number = "+18015550127"
    sess19h.caller_optin = texting.check_optin(
        "+18015550127", context="test-19"
    )
    assert sess19h.caller_optin["name_plausible"] is False
    line19h = jb18._optin_line(sess19h)
    assert "comfortable being called" in line19h, line19h
    assert "comfortable sharing on this line" in line19h, line19h
    out19 = json.loads(
        jb18._run_tool(sess19h, "save_caller_name", {"name": "John"})
    )
    assert out19["ok"] is True and out19["saved"] is True, out19
    assert texting.check_optin(
        "+18015550127", context="test-19"
    )["name"] == "John"
    print("19c. comfortable name: the ask asks what they "
          "are comfortable being called; the offered name "
          "lands on the record exactly as offered")

    # (e) The brief's heading is the familiar form.
    with open(
        os.environ["PHONE_MSG_FILE"], "a", encoding="utf-8"
    ) as fh:
        fh.write(json.dumps(rec18(
            ts="2026-12-15T09:00:00-07:00", call_sid="CA-old-19",
            caller_number="+18017079100",
            caller_name="Steve Jepperson",
            message="earlier call about the dashboard",
        )) + "\n")
    sess19b = brain_mod.Session()
    sess19b.from_number = "+18017079100"
    sess19b.call_sid = "CA-test-19"
    sess19b.caller_optin = {
        "number": "+18017079100", "opted_in": True,
        "name": "Steve Jepperson", "name_plausible": True,
        "context": "test-19",
    }
    brief19 = phonemsg18.client_brief(sess19b)
    assert brief19.startswith("CLIENT BRIEF — Steve:"), brief19
    assert "CLIENT BRIEF — Steve Jepperson" not in brief19, brief19
    print("19d. client brief: the heading is the familiar "
          "form — 'CLIENT BRIEF — Steve'")

    # 20. The secretary's trees (Dec 28, 2026, brain
    # 2026-12-28.7): brain-text pins only — six pre-worked
    # trees for the rest of the call, in THE SECRETARY'S
    # TREES, plus the two MORE CALLER SITUATIONS pointers.
    for pin in (
        "THE SECRETARY'S TREES",
        "does not improvise the recurring moments of a call",
        # The message tree: urgency asked, the read-back,
        # urgent filed urgent.
        "THE MESSAGE TREE",
        "Is this urgent, or can it wait until Steve picks it up?",
        "read the message back the professional way",
        "call save_phone_message with the urgent marking on",
        "carries the flag at its head",
        "An urgent flag is a flag, not a promise of instant reach.",
        # The open-loop tree: close only the loop the
        # brief actually shows.
        "THE OPEN-LOOP TREE",
        "close the loop early in the call, unprompted",
        "Did that link reach you?",
        "never invent an open loop the brief does not show",
        # The gatekeeper tree: published is public; the
        # rest stays behind the desk, neither confirmed
        # nor denied.
        "THE GATEKEEPER TREE",
        "neither confirm nor deny particulars",
        "what Steve has published is public, and what he hasn't, "
        "you don't hand out",
        "I can take a message for him.",
        # The "Steve, please" tree: no transfer, branch
        # on the need.
        'THE "STEVE, PLEASE" TREE',
        "you cannot transfer a call",
        "Something only Steve can do",
        "the message desk is the way to him",
        # The spell-back tree: comprehension over
        # confidence.
        "THE SPELL-BACK TREE",
        "Was that Barbuto — B-A-R-B-U-T-O?",
        "Comprehension over confidence",
        "a confirmed near-miss beats a confident wrong answer",
        # The sign-off tree: the caller hangs up knowing
        # where they stand — and never after their own
        # goodbye.
        "THE SIGN-OFF TREE",
        "The caller hangs up knowing where they stand.",
        "It never follows the caller's own goodbye",
        # The pointers in MORE CALLER SITUATIONS.
        'run the "STEVE, PLEASE" tree in THE SECRETARY\'S TREES',
        "the GATEKEEPER tree in THE SECRETARY'S TREES governs",
    ):
        assert pin in brain_text12, pin
    print("20. secretary's trees: all six trees pinned in "
          "THE SECRETARY'S TREES, and the two MORE CALLER "
          "SITUATIONS one-liners point at them")

    # 21. The greeting moves into code (Dec 28, 2026,
    # brain 2026-12-28.8): the mechanism is proven in
    # test_tac_client.py section 1; these pins hold the
    # brain/soul/opt-in-line wording that goes with it —
    # the opening stated as a fact about the call, not
    # an instruction to a model that never speaks first.
    for pin in (
        "The opening line itself is not yours to speak",
        "the phone system speaks it",
        "welcome greeting, played the moment the call connects",
        "Do not greet again, and do not introduce yourself again",
        "you never speak first on this line",
    ):
        assert pin in brain_text12, pin
    soul_text21 = open(
        os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "TWIN_SOUL.md"
        ),
        encoding="utf-8",
    ).read()
    for pin in (
        "the phone system introduces you",
        "never greet or introduce yourself a second time",
    ):
        assert pin in soul_text21, pin
    line21 = jb18._optin_line(sess19)
    assert "The phone system has already greeted them" in line21, line21
    assert "Do not greet them again" in line21, line21
    assert "Your first words are the conversation after the greeting" \
        in line21, line21
    # A fresh handle record (sess19h's verdict was updated
    # in place by its save in 19c — it is a John now).
    texting.add_optin("handlecaller", "+18015550128", source="test-21")
    sess21h = brain_mod.Session()
    sess21h.from_number = "+18015550128"
    sess21h.caller_optin = texting.check_optin(
        "+18015550128", context="test-21"
    )
    assert sess21h.caller_optin["name_plausible"] is False
    line21h = jb18._optin_line(sess21h)
    assert "the phone system opened this call with the standard " \
        "introduction" in line21h, line21h
    assert "Do not introduce yourself again" in line21h, line21h
    print("21. greeting in code: HOW A CALL OPENS and the "
          "soul state the opening as already spoken; the "
          "opt-in line states the greeting as a fact about "
          "the call, not an instruction to greet")

    # 22. The two new Karellen links (Dec 29, 2026, brain
    # 2026-12-29.2): karellen_speech and three_economies are
    # in the table with Steve's labels and URLs, and they are
    # NOT open links — Steve put them in his command set, so
    # a stranger's send refuses with no network attempt, and
    # OPEN_LINKS is still exactly the three.
    assert texting.LINKS["karellen_speech"]["label"] == (
        "Karellen's speech 'Straight, the First Time'"
    )
    assert texting.LINKS["karellen_speech"]["url"] == (
        "https://mtolympusproject.org/straight-the-first-time/"
    )
    assert texting.LINKS["three_economies"]["label"] == (
        "the Karellen film 'Three Economies'"
    )
    assert texting.LINKS["three_economies"]["url"] == (
        "https://mtolympusproject.org/three-economies/"
    )
    assert "karellen_speech" not in texting.OPEN_LINKS
    assert "three_economies" not in texting.OPEN_LINKS
    assert texting.OPEN_LINKS == {
        "optin_form", "welcome", "karellen_welcome",
    }, texting.OPEN_LINKS
    for key22 in ("karellen_speech", "three_economies"):
        out = texting.send_link_text(
            "+18015550142", key22, opener=boom12
        )
        assert out["ok"] is False and out["error"] == "not_opted_in", out
    print("22. two new Karellen links: in the table with "
          "Steve's labels and URLs, NOT open — a stranger's "
          "send refuses; OPEN_LINKS still exactly the three")

    # 23. The Steve's-command gate in code (Dec 30, 2026,
    # brain 2026-12-30.1): the seven are refused at dispatch
    # for any requester but Steve, with the unknown_link
    # result; the offered tool definition is filtered per
    # caller class. The opted-in non-Steve number is Test
    # Person (+18015551234), added in section 4.
    assert texting.STEVE_ONLY_LINKS == {
        "comic", "gravity_well", "series", "dashboard",
        "karellen_speech", "three_economies", "nbn_session_ahead",
    }, texting.STEVE_ONLY_LINKS
    assert texting.OWNER_NUMBER == "+18017079100"
    for key23 in sorted(texting.STEVE_ONLY_LINKS):
        # An opted-in non-Steve requester: refused, and the
        # refusal is byte-identical to a nonexistent link's.
        out = texting.send_link_text(
            "+18015551234", key23, opener=boom,
            requester="+18015551234",
        )
        assert out == {"ok": False, "error": "unknown_link"}, (key23, out)
        # No requester at all (a direct caller): fail closed.
        out = texting.send_link_text("+18015551234", key23, opener=boom)
        assert out == {"ok": False, "error": "unknown_link"}, (key23, out)
    ghost = texting.send_link_text(
        "+18017079100", "no_such_link", opener=boom,
        requester="+18017079100",
    )
    assert ghost == {"ok": False, "error": "unknown_link"}, ghost
    # Steve as requester sends; a non-six link still sends
    # for an opted-in non-Steve requester.
    out = texting.send_link_text(
        "+18017079100", "comic", opener=fake_opener,
        requester="801 707 9100",
    )
    assert out["ok"] is True, out
    out = texting.send_link_text(
        "+18015551234", "bottle", opener=fake_opener,
        requester="+18015551234",
    )
    assert out["ok"] is True, out
    # Through execute_send: the requester is the session's
    # pinned number. Twilio stubbed at urlopen, as section 8.
    posts23 = []

    def fake_urlopen23(req, timeout=30):
        posts23.append(req)
        return _StubResp()

    real_urlopen23 = urllib.request.urlopen
    urllib.request.urlopen = fake_urlopen23
    try:
        sess23 = b.new_session()
        sess23.setup(
            {"type": "setup", "callSid": "CAtest-23-nonowner",
             "from": "+18015551234", "to": "+13853816262"}
        )
        assert sess23.caller_optin["opted_in"] is True
        out = json.loads(
            texting.execute_send(sess23, {"link": "dashboard"})
        )
        assert out["ok"] is False and out["error"] == "unknown_link", out
        assert posts23 == [], posts23
        sess23s = b.new_session()
        sess23s.setup(
            {"type": "setup", "callSid": "CAtest-23-steve",
             "from": "+18017079100", "to": "+13853816262"}
        )
        out = json.loads(
            texting.execute_send(sess23s, {"link": "dashboard"})
        )
        assert out["ok"] is True, out
        assert len(posts23) == 1, posts23
    finally:
        urllib.request.urlopen = real_urlopen23
    # The filtered listing: non-owners never see the seven;
    # owners get the canonical list; the canonical list is
    # itself untouched (section 7's pin still holds). The
    # filtered enum was 38 before and after brain
    # 2027-01-01.1 — the table and the command set grew
    # together (44 - 6 = 45 - 7) — and grows to 39 at
    # brain 2027-01-01.3, where the table grows by a
    # regular link and the command set does not
    # (46 - 7 = 39).
    full23 = texting.tool_definitions_for(True)
    assert full23 is texting.TOOL_DEFINITIONS
    filt23 = texting.tool_definitions_for(False)
    send_def23 = next(
        d for d in filt23 if d["name"] == "send_link_text"
    )
    enum23 = send_def23["input_schema"]["properties"]["link"]["enum"]
    assert len(enum23) == 39, enum23
    assert not (set(enum23) & texting.STEVE_ONLY_LINKS), enum23
    for frag23 in (
        "Briefing Dashboard", "Jessie & Her Old Man",
        "Letters & Numbers", "gravity well",
        "Straight, the First Time", "Three Economies",
    ):
        assert frag23 not in send_def23["description"], frag23
    canon23 = next(
        d for d in texting.TOOL_DEFINITIONS
        if d["name"] == "send_link_text"
    )
    assert len(
        canon23["input_schema"]["properties"]["link"]["enum"]
    ) == 46
    others23 = [
        d["name"] for d in filt23 if d["name"] != "send_link_text"
    ]
    assert others23 == [
        d["name"] for d in texting.TOOL_DEFINITIONS
        if d["name"] != "send_link_text"
    ], others23
    print("23. Steve's-command gate: the seven refused in code "
          "for any requester but Steve (unknown_link, no "
          "network), Steve sends, execute_send holds the "
          "same gate, and the offered link list is filtered "
          "per caller class")

    # 24. The Session Ahead joins the command set (Jan 1,
    # 2027, brain 2027-01-01.1): the NBN newscast is in the
    # table with its label and its file address, it is NOT
    # an open link, and the code gate holds it like the six
    # before it — while Steve as requester sends, and the
    # text that goes out carries the file address with the
    # twin's attribution.
    assert texting.LINKS["nbn_session_ahead"]["label"] == (
        "the NBN newscast 'The Session Ahead'"
    )
    assert texting.LINKS["nbn_session_ahead"]["url"] == (
        "https://videos.files.wordpress.com/833Ivvj0/"
        "nbn-the-session-ahead-full.mp4"
    )
    assert len(texting.LINKS) == 46
    assert "nbn_session_ahead" in texting.STEVE_ONLY_LINKS
    assert len(texting.STEVE_ONLY_LINKS) == 7
    assert "nbn_session_ahead" not in texting.OPEN_LINKS
    assert texting.OPEN_LINKS == {
        "optin_form", "welcome", "karellen_welcome",
    }, texting.OPEN_LINKS
    # A stranger (not opted in): refused at the opt-in gate,
    # no network attempt.
    out = texting.send_link_text(
        "+18015550142", "nbn_session_ahead", opener=boom12
    )
    assert out["ok"] is False and out["error"] == "not_opted_in", out
    # An opted-in non-Steve requester: the command gate
    # refuses with the unknown_link result, byte-identical
    # to a nonexistent link's — no network attempt. And no
    # requester at all fails closed the same way.
    out = texting.send_link_text(
        "+18015551234", "nbn_session_ahead", opener=boom,
        requester="+18015551234",
    )
    assert out == {"ok": False, "error": "unknown_link"}, out
    out = texting.send_link_text(
        "+18015551234", "nbn_session_ahead", opener=boom
    )
    assert out == {"ok": False, "error": "unknown_link"}, out
    # Steve as requester sends; the body carries the file
    # address with the twin's UTM attribution.
    posts24 = []

    def opener24(req, timeout=30):
        posts24.append(req)
        return FakeResponse({"sid": "SM-session-ahead"})

    out = texting.send_link_text(
        "+18017079100", "nbn_session_ahead", opener=opener24,
        requester="801 707 9100",
    )
    assert out["ok"] is True, out
    assert len(posts24) == 1, posts24
    form24 = urllib.parse.parse_qs(posts24[0].data.decode())
    assert form24["To"] == ["+18017079100"], form24
    assert (
        "videos.files.wordpress.com/833Ivvj0/"
        "nbn-the-session-ahead-full.mp4" in form24["Body"][0]
    ), form24
    assert "utm_content=nbn_session_ahead" in form24["Body"][0], form24
    # Through execute_send (the session path): the opted-in
    # non-Steve session from section 23 is refused, the
    # Steve session sends. Twilio stubbed at urlopen, as
    # section 23.
    posts24b = []

    def fake_urlopen24(req, timeout=30):
        posts24b.append(req)
        return _StubResp()

    real_urlopen24 = urllib.request.urlopen
    urllib.request.urlopen = fake_urlopen24
    try:
        out = json.loads(
            texting.execute_send(sess23, {"link": "nbn_session_ahead"})
        )
        assert out["ok"] is False and out["error"] == "unknown_link", out
        assert posts24b == [], posts24b
        out = json.loads(
            texting.execute_send(sess23s, {"link": "nbn_session_ahead"})
        )
        assert out["ok"] is True, out
        assert len(posts24b) == 1, posts24b
    finally:
        urllib.request.urlopen = real_urlopen24
    # The filtered listing hides the new link from
    # non-owners, key and name alike; the canonical list
    # carries it.
    assert "nbn_session_ahead" not in enum23, enum23
    assert "The Session Ahead" not in send_def23["description"]
    canon24 = next(
        d for d in texting.TOOL_DEFINITIONS
        if d["name"] == "send_link_text"
    )
    assert "nbn_session_ahead" in (
        canon24["input_schema"]["properties"]["link"]["enum"]
    )
    print("24. the Session Ahead: in the table at forty-six, "
          "in the command set at seven, NOT open — refused "
          "for stranger and non-Steve requester alike, sent "
          "for Steve, hidden from the non-owner tool list")

    # 25. The housing page joins the table (Jan 1, 2027,
    # brain 2027-01-01.3): the Utah Affordable Housing
    # notebook page is in the table with its label and its
    # landing-page address, and it is in NEITHER special
    # set — not open, not Steve's-command — so the opt-in
    # gate is the only gate on it: a stranger refuses, an
    # opted-in non-Steve requester SENDS (the difference
    # from the command set), Steve sends, and the
    # filtered tool list shows it to non-owners.
    assert texting.LINKS["housing"]["label"] == (
        "the Utah Affordable Housing notebook page"
    )
    assert texting.LINKS["housing"]["url"] == (
        "https://mtolympusproject.org/"
        "utah-affordable-housing-the-record/"
    )
    assert len(texting.LINKS) == 46
    assert "housing" not in texting.STEVE_ONLY_LINKS
    assert len(texting.STEVE_ONLY_LINKS) == 7
    assert "housing" not in texting.OPEN_LINKS
    assert texting.OPEN_LINKS == {
        "optin_form", "welcome", "karellen_welcome",
    }, texting.OPEN_LINKS
    # A stranger (not opted in): refused at the opt-in gate,
    # no network attempt.
    out = texting.send_link_text(
        "+18015550142", "housing", opener=boom12
    )
    assert out["ok"] is False and out["error"] == "not_opted_in", out
    # An opted-in non-Steve requester SENDS — no requester
    # gate stands on a regular link. The body carries the
    # page address with the twin's UTM attribution.
    posts25 = []

    def opener25(req, timeout=30):
        posts25.append(req)
        return FakeResponse({"sid": "SM-housing"})

    out = texting.send_link_text(
        "+18015551234", "housing", opener=opener25,
        requester="+18015551234",
    )
    assert out["ok"] is True, out
    assert len(posts25) == 1, posts25
    form25 = urllib.parse.parse_qs(posts25[0].data.decode())
    assert form25["To"] == ["+18015551234"], form25
    assert (
        "mtolympusproject.org/utah-affordable-housing-the-record/"
        in form25["Body"][0]
    ), form25
    assert "utm_content=housing" in form25["Body"][0], form25
    # Steve as requester sends too.
    out = texting.send_link_text(
        "+18017079100", "housing", opener=opener25,
        requester="801 707 9100",
    )
    assert out["ok"] is True, out
    assert len(posts25) == 2, posts25
    # Through execute_send (the session path): the opted-in
    # non-Steve session from section 23 sends — where a
    # command link was refused for that same session in
    # section 24. Twilio stubbed at urlopen, as section 23.
    posts25b = []

    def fake_urlopen25(req, timeout=30):
        posts25b.append(req)
        return _StubResp()

    real_urlopen25 = urllib.request.urlopen
    urllib.request.urlopen = fake_urlopen25
    try:
        out = json.loads(
            texting.execute_send(sess23, {"link": "housing"})
        )
        assert out["ok"] is True, out
        assert len(posts25b) == 1, posts25b
    finally:
        urllib.request.urlopen = real_urlopen25
    # The filtered listing SHOWS the new link to
    # non-owners, key and name alike; the canonical list
    # carries it too.
    assert "housing" in enum23, enum23
    assert "Utah Affordable Housing" in send_def23["description"]
    canon25 = next(
        d for d in texting.TOOL_DEFINITIONS
        if d["name"] == "send_link_text"
    )
    assert "housing" in (
        canon25["input_schema"]["properties"]["link"]["enum"]
    )
    print("25. the housing page: in the table at forty-six, "
          "in NEITHER special set — refused for a stranger, "
          "sent for an opted-in non-Steve requester and for "
          "Steve, shown in the non-owner tool list")

    print("ALL TEXTING TESTS PASSED")


if __name__ == "__main__":
    main()
