"""Google Calendar and Drive over REST, with a service account.

The user shares three things with the service account's address:
  - their own calendar, read-only ("일정의 세부정보 보기")
  - a second calendar made for ATOM (for example "ATOM 하루 배치"), with permission to change events
  - the draft files (or their folder) in Drive: viewer to watch for edits, editor if ATOM should share them

ATOM never writes to the user's own calendar: every write here goes to the calendar id passed
by the caller, and `LiveWorld` only ever passes the ATOM calendar.

`session` can be any object with get/post/delete returning responses with .status_code, .json()
and .text, which is how the tests run this without a network.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

CAL = "https://www.googleapis.com/calendar/v3"
DRIVE = "https://www.googleapis.com/drive/v3"
SCOPES = ["https://www.googleapis.com/auth/calendar", "https://www.googleapis.com/auth/drive"]
GOOGLE_DOC = "application/vnd.google-apps.document"
FILE_ID_RE = re.compile(r"(?:/d/|[?&]id=|/folders/)([A-Za-z0-9_-]{20,})")


class GoogleError(RuntimeError):
    pass


def file_id_of(ref: str) -> str | None:
    """A Drive file id from a link, or the id itself."""
    m = FILE_ID_RE.search(ref or "")
    if m:
        return m.group(1)
    return ref if re.fullmatch(r"[A-Za-z0-9_-]{20,}", ref or "") else None


class GoogleClient:
    def __init__(self, session: Any = None, key_file: str | None = None, tz: str = "Asia/Seoul"):
        self._session, self.key_file, self.tz = session, key_file, ZoneInfo(tz)
        self.tz_name = tz

    @property
    def session(self) -> Any:
        if self._session is None:
            from google.auth.transport.requests import AuthorizedSession
            from google.oauth2.service_account import Credentials
            if not self.key_file:
                raise GoogleError("GOOGLE_SERVICE_ACCOUNT_FILE이 설정되지 않았습니다.")
            self._session = AuthorizedSession(Credentials.from_service_account_file(self.key_file, scopes=SCOPES))
        return self._session

    def _check(self, res: Any, what: str) -> Any:
        if res.status_code >= 300:
            raise GoogleError(f"{what} 실패 (HTTP {res.status_code}): {str(getattr(res, 'text', ''))[:300]}")
        return res

    # ------------------------------------------------------------------ calendar
    def list_events(self, calendar_id: str, date_from: str, date_to: str) -> list[dict[str, Any]]:
        """Timed events from date_from to date_to (both YYYY-MM-DD, inclusive), in the local time zone.

        Each: id, date, start, end (HH:MM), title, updated, private (extendedProperties.private), description.
        All-day and cancelled events are left out. An event running past midnight ends at 23:59 on its first day.
        """
        lo = datetime.fromisoformat(date_from).replace(tzinfo=self.tz)
        hi = datetime.fromisoformat(date_to).replace(tzinfo=self.tz) + timedelta(days=1)
        params = {"timeMin": lo.isoformat(), "timeMax": hi.isoformat(), "singleEvents": "true",
                  "orderBy": "startTime", "maxResults": "250"}
        out: list[dict[str, Any]] = []
        while True:
            res = self._check(self.session.get(f"{CAL}/calendars/{quote(calendar_id, safe='')}/events", params=params, timeout=20),
                              "캘린더 읽기").json()
            for it in res.get("items", []):
                if it.get("status") == "cancelled" or "dateTime" not in it.get("start", {}):
                    continue
                s = datetime.fromisoformat(it["start"]["dateTime"]).astimezone(self.tz)
                e = datetime.fromisoformat(it["end"]["dateTime"]).astimezone(self.tz)
                out.append({
                    "id": it["id"], "date": s.strftime("%Y-%m-%d"), "start": s.strftime("%H:%M"),
                    "end": e.strftime("%H:%M") if e.date() == s.date() else "23:59",
                    "title": it.get("summary", "(제목 없음)"), "updated": it.get("updated", ""),
                    "private": (it.get("extendedProperties") or {}).get("private") or {},
                    "description": it.get("description", ""), "visibility": it.get("visibility", "default"),
                })
            token = res.get("nextPageToken")
            if not token:
                return out
            params["pageToken"] = token

    def insert_event(self, calendar_id: str, date: str, start: str, end: str, title: str, private: dict[str, str]) -> str:
        body = {
            "summary": title,
            "start": {"dateTime": f"{date}T{start}:00", "timeZone": self.tz_name},
            "end": {"dateTime": f"{date}T{end}:00", "timeZone": self.tz_name},
            "extendedProperties": {"private": {k: str(v) for k, v in private.items() if v is not None}},
        }
        res = self._check(self.session.post(f"{CAL}/calendars/{quote(calendar_id, safe='')}/events", json=body, timeout=20), "캘린더 쓰기")
        return res.json()["id"]

    def delete_event(self, calendar_id: str, event_id: str) -> None:
        res = self.session.delete(f"{CAL}/calendars/{quote(calendar_id, safe='')}/events/{quote(event_id, safe='')}", timeout=20)
        if res.status_code not in (200, 204, 404, 410):  # already gone is fine
            self._check(res, "캘린더 일정 지우기")

    # ------------------------------------------------------------------ drive
    def file_meta(self, file_id: str) -> dict[str, Any]:
        res = self._check(self.session.get(f"{DRIVE}/files/{quote(file_id, safe='')}", timeout=20, params={
            "fields": "id,name,mimeType,modifiedTime,size,webViewLink", "supportsAllDrives": "true"}), "Drive 파일 읽기")
        return res.json()

    def file_chars(self, file_id: str, mime: str | None = None) -> int:
        """How many characters the file holds now: Google Docs as plain text, other files as they are."""
        mime = mime or self.file_meta(file_id).get("mimeType", "")
        fid = quote(file_id, safe="")
        if mime == GOOGLE_DOC:
            res = self.session.get(f"{DRIVE}/files/{fid}/export", params={"mimeType": "text/plain"}, timeout=30)
        else:
            res = self.session.get(f"{DRIVE}/files/{fid}", params={"alt": "media", "supportsAllDrives": "true"}, timeout=30)
        return len(self._check(res, "Drive 파일 내용 읽기").text)

    def share_file(self, file_id: str, email: str, message: str = "", role: str = "reader") -> str:
        params = {"sendNotificationEmail": "true", "supportsAllDrives": "true"}
        if message:
            params["emailMessage"] = message
        res = self._check(self.session.post(f"{DRIVE}/files/{quote(file_id, safe='')}/permissions", params=params, timeout=20,
                                            json={"type": "user", "role": role, "emailAddress": email}), "Drive 공유")
        return res.json().get("id", "")

    def delete_permission(self, file_id: str, permission_id: str) -> None:
        res = self.session.delete(f"{DRIVE}/files/{quote(file_id, safe='')}/permissions/{quote(permission_id, safe='')}",
                                  params={"supportsAllDrives": "true"}, timeout=20)
        if res.status_code not in (200, 204, 404):  # already gone is fine
            self._check(res, "Drive 공유 거두기")
