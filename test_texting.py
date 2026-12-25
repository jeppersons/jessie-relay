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
   Dec 22 and Dec 23, 2026, and Dec 25, 2026): LINKS holds
   exactly the thirty-seven approved links, and the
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
    # Dec 23, fifteen links added and episode20 retired Dec 25):
    # LINKS and the tool enum are two gates on the same list and
    # must agree exactly — thirty-seven links, no more, no fewer.
    expected_links = {
        "front_door", "bottle", "website", "meet_jessie", "briefing",
        "briefing_report", "briefing_quiz", "briefing_tracker",
        "briefing_flashcards", "dashboard", "ai_education",
        "land_use", "tax_policy", "nuclear_data", "space_futures",
        "homelessness", "ecd", "third_chair", "series", "huang",
        "debates", "twain", "twain_teaser", "twain_presentation",
        "ada", "plato", "karellen_intro", "karellen_nvidia",
        "karellen_extraction", "davos_pdf", "karellen_legacy_os",
        "karellen_abundance", "karellen_stress_test", "sms_optin",
        "notebook_briefing_room", "notebook_ai_constitution",
        "notebook_hundred_interviews",
    }
    assert set(texting.LINKS) == expected_links, sorted(texting.LINKS)
    tool = next(
        t for t in texting.TOOL_DEFINITIONS if t["name"] == "send_link_text"
    )
    enum = tool["input_schema"]["properties"]["link"]["enum"]
    assert set(enum) == expected_links and len(enum) == 37, enum
    print("7. approved link set pinned: 37 links, LINKS == tool enum OK")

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

    print("ALL TEXTING TESTS PASSED")


if __name__ == "__main__":
    main()
