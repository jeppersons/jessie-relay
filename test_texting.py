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

    print("ALL TEXTING TESTS PASSED")


if __name__ == "__main__":
    main()
