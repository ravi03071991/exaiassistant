"""One-time OAuth bootstrap.

Run this once on your laptop:
    python oauth_setup.py

It opens a browser, asks you to sign in as the assistant Gmail account
(exaiassistant@gmail.com), and writes token.json next to this file.

Prerequisite: download OAuth client credentials for a Desktop app from
the Google Cloud Console and save them as credentials.json next to this file.
"""

from __future__ import annotations

import os
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/calendar",
]

HERE = os.path.dirname(os.path.abspath(__file__))
CREDS = os.path.join(HERE, "credentials.json")
TOKEN = os.path.join(HERE, "token.json")


def main() -> None:
    if not os.path.exists(CREDS):
        raise SystemExit(
            f"Missing {CREDS}. Download a Desktop OAuth client JSON from "
            "Google Cloud Console → APIs & Services → Credentials and save it here."
        )
    flow = InstalledAppFlow.from_client_secrets_file(CREDS, SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
    with open(TOKEN, "w") as f:
        f.write(creds.to_json())
    print(f"Wrote {TOKEN}")


if __name__ == "__main__":
    main()
