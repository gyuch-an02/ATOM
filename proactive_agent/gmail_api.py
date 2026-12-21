"""Read-only Gmail for the user's own account.

A service account cannot read a personal Gmail inbox, so this uses the user's own consent, once:

    python -m proactive_agent.gmail_api --client private/gmail_client.json --token private/gmail_token.json

That opens the Google consent page for the scope gmail.readonly and saves a token file. ATOM can
read mail with it and cannot send, change or delete anything. Both files stay under private/
(ignored by git).

`session` can be any object with get() returning .status_code, .json() and .text (tests).
"""

from __future__ import annotations

import argparse
import base64
import re
from datetime import datetime
from email.utils import parseaddr
from typing import Any
from zoneinfo import ZoneInfo

from .google_api import GoogleError

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
NOREPLY = re.compile(r"(no[-_.]?reply|do[-_.]?not[-_.]?reply|notification|newsletter|mailer-daemon)", re.I)
BODY_LIMIT = 4000


def _b64(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def _plain(payload: dict[str, Any]) -> str:
    """The first text/plain part; if there is none, text/html with the tags taken out."""
    html = ""
    stack = [payload]
    while stack:
        p = stack.pop(0)
        data = (p.get("body") or {}).get("data")
        if data and p.get("mimeType") == "text/plain":
            return _b64(data)
        if data and p.get("mimeType") == "text/html" and not html:
            html = _b64(data)
        stack.extend(p.get("parts") or [])
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    return re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>", " ", text)).strip()


class GmailClient:
    def __init__(self, session: Any = None, token_file: str | None = None, tz: str = "Asia/Seoul"):
        self._session, self.token_file, self.tz = session, token_file, ZoneInfo(tz)

    @property
    def session(self) -> Any:
        if self._session is None:
            from google.auth.transport.requests import AuthorizedSession
            from google.oauth2.credentials import Credentials
            if not self.token_file:
                raise GoogleError("GMAIL_TOKEN_FILE이 설정되지 않았습니다.")
            self._session = AuthorizedSession(Credentials.from_authorized_user_file(self.token_file, SCOPES))
        return self._session

    def _get(self, path: str, params: dict[str, Any], what: str) -> dict[str, Any]:
        res = self.session.get(f"{GMAIL}/{path}", params=params, timeout=20)
        if res.status_code >= 300:
            raise GoogleError(f"{what} 실패 (HTTP {res.status_code}): {str(getattr(res, 'text', ''))[:300]}")
        return res.json()

    def list_ids(self, query: str = "in:inbox newer_than:2d", limit: int = 30) -> list[str]:
        """Newest first."""
        res = self._get("messages", {"q": query, "maxResults": str(limit)}, "메일 목록 읽기")
        return [m["id"] for m in res.get("messages", [])]

    def get(self, message_id: str) -> dict[str, Any]:
        """One mail in the shape the agent's tools read: id, from, subject, received_at, body (cut at 4,000
        characters), and bulk=True for mailing-list or no-reply mail."""
        m = self._get(f"messages/{message_id}", {"format": "full"}, "메일 읽기")
        payload = m.get("payload", {})
        h = {x["name"].lower(): x["value"] for x in payload.get("headers", [])}
        when = datetime.fromtimestamp(int(m.get("internalDate", "0")) / 1000, self.tz)
        body = _plain(payload) or m.get("snippet", "")
        labels = m.get("labelIds", [])
        sender = h.get("from", "")
        bulk = ("list-unsubscribe" in h or h.get("precedence", "").lower() in ("bulk", "list", "junk")
                or bool(NOREPLY.search(parseaddr(sender)[1])) or any(l in labels for l in ("CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_FORUMS")))
        return {"id": f"mail_{m['id']}", "gmail_id": m["id"], "thread_id": m.get("threadId", ""), "from": sender, "to": h.get("to", ""),
                "subject": h.get("subject", "(제목 없음)"), "received_at": when.strftime("%Y-%m-%dT%H:%M"),
                "body": body[:BODY_LIMIT] + (" …(이하 생략)" if len(body) > BODY_LIMIT else ""), "bulk": bulk, "source": "gmail"}


def main() -> None:
    ap = argparse.ArgumentParser(description="Gmail 읽기 전용 동의를 받고 토큰 파일을 저장합니다.")
    ap.add_argument("--client", default="private/gmail_client.json", help="Google Cloud에서 받은 OAuth 클라이언트(데스크톱 앱) JSON")
    ap.add_argument("--token", default="private/gmail_token.json")
    ap.add_argument("--no-browser", action="store_true", help="브라우저를 열지 않고 주소만 출력 (서버에서 실행할 때)")
    args = ap.parse_args()
    from google_auth_oauthlib.flow import InstalledAppFlow
    flow = InstalledAppFlow.from_client_secrets_file(args.client, SCOPES)
    creds = flow.run_local_server(port=0, open_browser=not args.no_browser)
    with open(args.token, "w", encoding="utf-8") as f:
        f.write(creds.to_json())
    print(f"저장했습니다: {args.token} (읽기 전용 권한)")


if __name__ == "__main__":
    main()
