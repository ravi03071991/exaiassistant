"""Gmail + Calendar helpers.

Thin wrappers around the Google APIs that return plain dicts/strings so the
agent layer doesn't need to know about the SDKs.
"""

from __future__ import annotations

import base64
import os
import uuid
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

HERE = os.path.dirname(os.path.abspath(__file__))
TOKEN = os.path.join(HERE, "token.json")
SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/calendar",
]


def _creds() -> Credentials:
    creds = Credentials.from_authorized_user_file(TOKEN, SCOPES)
    if not creds.valid and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with open(TOKEN, "w") as f:
            f.write(creds.to_json())
    return creds


def gmail():
    return build("gmail", "v1", credentials=_creds(), cache_discovery=False)


def calendar():
    return build("calendar", "v3", credentials=_creds(), cache_discovery=False)


# ---------- Gmail ----------

def find_threads_addressed_to(my_address: str, max_results: int = 25) -> list[dict]:
    """Return unread threads where my_address is in To or Cc.

    Uses the Gmail search query `is:unread (to:me OR cc:me)` scoped to the
    inbox so the assistant ignores Drafts/Sent/Spam.
    """
    q = f"is:unread in:inbox ({_addr_query(my_address)})"
    svc = gmail()
    resp = svc.users().threads().list(userId="me", q=q, maxResults=max_results).execute()
    return resp.get("threads", [])


def _addr_query(addr: str) -> str:
    return f"to:{addr} OR cc:{addr}"


def get_thread(thread_id: str) -> dict[str, Any]:
    """Return a normalized thread: list of messages with from/to/cc/subject/body/date."""
    svc = gmail()
    t = svc.users().threads().get(userId="me", id=thread_id, format="full").execute()
    messages = []
    for m in t.get("messages", []):
        headers = {h["name"].lower(): h["value"] for h in m["payload"].get("headers", [])}
        messages.append(
            {
                "id": m["id"],
                "from": headers.get("from", ""),
                "to": headers.get("to", ""),
                "cc": headers.get("cc", ""),
                "subject": headers.get("subject", ""),
                "date": headers.get("date", ""),
                "message_id_header": headers.get("message-id", ""),
                "references": headers.get("references", ""),
                "in_reply_to": headers.get("in-reply-to", ""),
                "body": _extract_body(m["payload"]),
            }
        )
    return {"id": t["id"], "messages": messages}


def _extract_body(payload: dict) -> str:
    """Best-effort plain-text extraction."""
    if payload.get("mimeType", "").startswith("text/") and payload.get("body", {}).get("data"):
        return _decode(payload["body"]["data"])
    for part in payload.get("parts", []) or []:
        if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
            return _decode(part["body"]["data"])
    for part in payload.get("parts", []) or []:
        sub = _extract_body(part)
        if sub:
            return sub
    return ""


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data.encode("utf-8")).decode("utf-8", errors="replace")


def send_reply(
    thread_id: str,
    to: str,
    cc: str | None,
    subject: str,
    body: str,
    in_reply_to_header: str,
    references_header: str,
    from_address: str,
) -> dict:
    msg = EmailMessage()
    msg["To"] = to
    if cc:
        msg["Cc"] = cc
    msg["From"] = from_address
    msg["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    if in_reply_to_header:
        msg["In-Reply-To"] = in_reply_to_header
    refs = (references_header + " " + in_reply_to_header).strip()
    if refs:
        msg["References"] = refs
    msg.set_content(body)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
    svc = gmail()
    sent = svc.users().messages().send(
        userId="me", body={"raw": raw, "threadId": thread_id}
    ).execute()
    return sent


def mark_thread_read(thread_id: str) -> None:
    svc = gmail()
    svc.users().threads().modify(
        userId="me", id=thread_id, body={"removeLabelIds": ["UNREAD"]}
    ).execute()


def has_label(thread_id: str, label_name: str) -> bool:
    svc = gmail()
    t = svc.users().threads().get(userId="me", id=thread_id, format="metadata").execute()
    label_ids: set[str] = set()
    for m in t.get("messages", []):
        label_ids.update(m.get("labelIds", []))
    if not label_ids:
        return False
    labels = svc.users().labels().list(userId="me").execute().get("labels", [])
    name_by_id = {lbl["id"]: lbl["name"].lower() for lbl in labels}
    target = label_name.lower()
    return any(name_by_id.get(lid) == target for lid in label_ids)


# ---------- Calendar ----------

def freebusy(start_iso: str, end_iso: str, calendar_id: str = "primary") -> list[dict]:
    """Return list of busy intervals between start and end (RFC3339 with TZ)."""
    svc = calendar()
    resp = svc.freebusy().query(
        body={
            "timeMin": start_iso,
            "timeMax": end_iso,
            "items": [{"id": calendar_id}],
        }
    ).execute()
    return resp["calendars"][calendar_id].get("busy", [])


def create_event_with_meet(
    summary: str,
    start_iso: str,
    end_iso: str,
    attendees: list[str],
    description: str = "",
    calendar_id: str = "primary",
    timezone_str: str = "America/Los_Angeles",
) -> dict:
    body = {
        "summary": summary,
        "description": description,
        "start": {"dateTime": start_iso, "timeZone": timezone_str},
        "end": {"dateTime": end_iso, "timeZone": timezone_str},
        "attendees": [{"email": a} for a in attendees],
        "conferenceData": {
            "createRequest": {
                "requestId": f"meet-{uuid.uuid4()}",
                "conferenceSolutionKey": {"type": "hangoutsMeet"},
            }
        },
        "reminders": {"useDefault": True},
    }
    svc = calendar()
    return svc.events().insert(
        calendarId=calendar_id,
        body=body,
        conferenceDataVersion=1,
        sendUpdates="all",
    ).execute()


def now_iso(tz_str: str = "America/Los_Angeles") -> str:
    import pytz

    return datetime.now(pytz.timezone(tz_str)).isoformat()


def days_from_now_iso(days: int, tz_str: str = "America/Los_Angeles") -> str:
    import pytz

    return (datetime.now(pytz.timezone(tz_str)) + timedelta(days=days)).isoformat()
