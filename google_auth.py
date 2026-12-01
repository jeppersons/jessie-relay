"""One-time Google authorization for Jessie's phone relay tools.

Run this ONCE, on your own computer, with Steve present and signing in
himself. It mints a refresh token for Steve's Google account with
READ-ONLY scopes only:

    https://www.googleapis.com/auth/calendar.readonly
    https://www.googleapis.com/auth/gmail.readonly

The token can read the calendar and mail. It cannot send, create,
edit, or delete anything — those powers are never requested.

BEFORE RUNNING (one-time setup in Google Cloud, ~5 minutes):
1. Go to https://console.cloud.google.com/ and create a project
   (any name, e.g. "jessie-relay").
2. In "APIs & Services" -> "Library", enable BOTH:
   - Google Calendar API
   - Gmail API
3. In "APIs & Services" -> "Credentials", create an OAuth client ID
   of type "Desktop app". Download its JSON file.
   (If Google asks you to configure a consent screen first, choose
   "External", name it anything, and add Steve's own Google account
   under "Test users".)
4. Save the downloaded file next to this script as
   "google_client.json" (or pass its path as the first argument).

RUN:
    python3 google_auth.py [path-to-client-json]

It opens Steve's browser to Google's consent page. Steve signs in and
approves the read-only access. The script then prints the three Fly
secret values to store — the refresh token is shown ONLY in this
terminal, on Steve's machine. Whoever runs the relay then sets them:

    flyctl secrets set GOOGLE_CLIENT_ID=... GOOGLE_CLIENT_SECRET=... \
        GOOGLE_REFRESH_TOKEN=... -a jessie-relay

Never paste the refresh token into chat, email, or a file that gets
committed. This script never writes it to disk.
"""

import json
import os
import sys
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

SCOPES = [
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/gmail.readonly",
]
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
PORT = 8765
REDIRECT_URI = f"http://localhost:{PORT}/"


class _CaptureHandler(BaseHTTPRequestHandler):
    code = None

    def do_GET(self):  # noqa: N802 - stdlib handler API
        params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        _CaptureHandler.code = (params.get("code") or [None])[0]
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(
            b"<html><body><h2>Done - you can close this tab and "
            b"return to the terminal.</h2></body></html>"
        )

    def log_message(self, *args):  # keep the terminal clean
        pass


def _post_token(params):
    body = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(TOKEN_URL, data=body, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.environ.get(
        "GOOGLE_CLIENT_JSON", "google_client.json"
    )
    try:
        with open(path, encoding="utf-8") as fh:
            client = json.load(fh)["installed"]
    except Exception as exc:  # noqa: BLE001
        print(f"Could not read the OAuth client file at {path}: {exc}")
        print("See the instructions at the top of this script.")
        return 1
    client_id = client["client_id"]
    client_secret = client["client_secret"]

    auth_params = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            "access_type": "offline",
            "prompt": "consent",
        }
    )
    print("Opening Google's sign-in page in your browser...")
    print("Sign in as Steve and approve the READ-ONLY access.")
    webbrowser.open(AUTH_URL + "?" + auth_params)

    server = HTTPServer(("localhost", PORT), _CaptureHandler)
    while _CaptureHandler.code is None:
        server.handle_request()
    server.server_close()

    tokens = _post_token(
        {
            "code": _CaptureHandler.code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": REDIRECT_URI,
            "grant_type": "authorization_code",
        }
    )
    refresh_token = tokens.get("refresh_token")
    if not refresh_token:
        print("Google did not return a refresh token. Re-run the script;")
        print("the consent prompt is forced, so a token should be issued.")
        return 1

    print()
    print("Success. Store these three values as Fly secrets for jessie-relay")
    print("(the refresh token below is shown only here, only now):")
    print()
    print(f"GOOGLE_CLIENT_ID={client_id}")
    print(f"GOOGLE_CLIENT_SECRET={client_secret}")
    print(f"GOOGLE_REFRESH_TOKEN={refresh_token}")
    print()
    print("Then run:")
    print("  flyctl secrets set GOOGLE_CLIENT_ID=... GOOGLE_CLIENT_SECRET=... \\")
    print("      GOOGLE_REFRESH_TOKEN=... -a jessie-relay")
    print("After the app restarts, GET /health should report tools: enabled.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
