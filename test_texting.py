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
   Dec 22 and Dec 23, 2026): LINKS
   holds exactly the twenty-three approved links, and the
   send_link_text tool definition's link enum matches LINKS key
   for key — the two gates on the same list can never drift
   apart silently.
"""

import json
import os
import sys
import tempfile
import urllib.parse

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
    # Dec 23): LINKS and the tool enum are two gates on the same
    # list and must agree exactly — twenty-three links, no more,
    # no fewer.
    expected_links = {
        "front_door", "bottle", "website", "briefing", "dashboard",
        "ai_education", "land_use", "tax_policy", "nuclear_data",
        "space_futures", "homelessness", "ecd", "series",
        "huang", "debates", "episode20", "twain", "twain_teaser",
        "twain_presentation", "ada", "karellen_intro",
        "karellen_nvidia", "karellen_extraction",
    }
    assert set(texting.LINKS) == expected_links, sorted(texting.LINKS)
    tool = next(
        t for t in texting.TOOL_DEFINITIONS if t["name"] == "send_link_text"
    )
    enum = tool["input_schema"]["properties"]["link"]["enum"]
    assert set(enum) == expected_links and len(enum) == 23, enum
    print("7. approved link set pinned: 23 links, LINKS == tool enum OK")

    print("ALL TEXTING TESTS PASSED")


if __name__ == "__main__":
    main()
