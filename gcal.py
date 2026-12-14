"""Google Calendar busy intervals for one Slack user, in KST."""
from datetime import datetime, timedelta, timezone
import json
import os
from math import ceil, floor
from pathlib import Path

from engine import sample

PRIVATE = Path(__file__).resolve().parent / "private"
KST = timezone(timedelta(hours=9))


def busy_minutes(data, calendar_id, start):
    calendar = data["calendars"][calendar_id]
    if calendar.get("errors"):
        raise ValueError("Calendar unavailable")
    busy = []
    for item in calendar["busy"]:
        a, b = (datetime.fromisoformat(item[k]) for k in ("start", "end"))
        if b <= a:
            raise ValueError("Invalid Calendar interval")
        lo = max(0, floor((a - start).total_seconds() / 60))
        hi = min(1440, ceil((b - start).total_seconds() / 60))
        if lo < hi:
            busy.append([lo, hi])
    return sorted(busy)


def calendar_plan(user):
    config = json.loads((PRIVATE / "calendar.json").read_text())
    if not user or user != config["slack_user_id"]:
        raise PermissionError
    cid = config["calendar_id"]
    if not cid or cid != os.getenv("COG_ALLOWED_CALENDAR"):
        raise PermissionError("Calendar not allowed")
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials
    credentials = Credentials.from_service_account_file(
        PRIVATE / "google.json",
        scopes=["https://www.googleapis.com/auth/calendar.events.freebusy"])
    now = datetime.now(KST)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if now.hour >= 18:
        start += timedelta(days=1)
    with AuthorizedSession(credentials) as session:
        response = session.post("https://www.googleapis.com/calendar/v3/freeBusy",
            json={"timeMin": start.isoformat(), "timeMax": (start+timedelta(days=1)).isoformat(),
                  "items": [{"id": cid}]}, timeout=10, allow_redirects=False)
        response.raise_for_status()
        busy = busy_minutes(response.json(), cid, start)
    context = sample()
    context.update(day=start.date().isoformat(), meeting=None, fixed=busy,
                   now=max(510, ceil((now-start).total_seconds()/300)*5))
    return context
