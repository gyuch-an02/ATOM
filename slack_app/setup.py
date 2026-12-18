"""What a live run needs before it starts, done in Slack: the onboarding survey (a modal), then the user's own
Google Calendar (old ATOM gcal.link and transport.calendar_link, wording kept).

Linking: the user shares their calendar with ATOM's service account and ATOM only reads it. To show it is theirs,
the address Slack already verified (users:read.email) needs only the share; any other address needs a one-time
event titled ATOM-XXXXXX on that calendar, made by the calendar itself (organizer.self: an invitation can put any
title on someone else's calendar), within 15 minutes. ATOM writes its day plan to a separate calendar, made (or
reused) only when the user presses the button. Links live in private/links.json, keyed by Slack member id.
"""

from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

from proactive_agent.onboarding import STEPS, Session

ROOT = Path(__file__).resolve().parent.parent
LINKS = ROOT / "private" / "links.json"
MAIL = r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"
KST = timezone(timedelta(hours=9))
CAL = "https://www.googleapis.com/calendar/v3"
PLAN_NAME = "ATOM 하루 배치"
CONNECT = r"(?:구글|google)?캘린더(?:를)?(?:연결|연동)(?:하기|해줘|할래|할게|하고싶어)?"  # old natural.QUICK_COMMANDS["connect"]
Buttons = list[tuple[str, str, str]]


def link_request(text: str) -> bool:
    """`캘린더 연결`, or a bare address (the calendar the user was asked for; Slack sends it as <mailto:a|a>)."""
    raw = text.strip()
    compact = re.sub(r"주세요$|줘요$", "줘", "".join(raw.lower().split()).rstrip("?!.,~？！。"))
    return bool(re.fullmatch(CONNECT, compact) or re.fullmatch(r"<mailto:[^|>]+\|" + MAIL + ">|" + MAIL, raw))


# ---------------------------------------------------------------------- onboarding survey (modal pages, as old ATOM's 성향 검사)
COPY = json.loads((Path(__file__).with_name("survey_ko.json")).read_text(encoding="utf-8"))  # wording drafted with Gemini, edited by hand
STEP = {st.key: st for st in STEPS}


def _plain(text: str) -> dict[str, Any]:
    return {"type": "plain_text", "text": text}


def _input(block_id: str, label: str, element: dict[str, Any], hint: str = "", optional: bool = False) -> dict[str, Any]:
    b = {"type": "input", "block_id": block_id, "optional": optional, "label": _plain(label[:2000]), "element": element}
    return dict(b, hint=_plain(hint)) if hint else b


def _select(options: list[tuple[str, str]]) -> dict[str, Any]:
    return {"type": "static_select", "action_id": "val", "placeholder": _plain(COPY["select_placeholder"]),
            "options": [{"text": _plain(label[:75]), "value": value} for label, value in options]}


def _fields(key: str) -> list[dict[str, Any]]:
    """The input blocks for one onboarding step."""
    it = STEP[key].item
    if it is None:
        f = COPY["fields"][key]
        return [_input(key, f["label"], {"type": "plain_text_input", "action_id": "val", "max_length": 100, "placeholder": _plain(f["placeholder"])})]
    c = COPY["items"][key]
    if it.kind == "sleep":
        clock = {"type": "timepicker", "action_id": "val", "placeholder": _plain(COPY["time_placeholder"])}
        return [{"type": "section", "text": {"type": "mrkdwn", "text": f"*{c['label']}*"}},
                _input(key, c["sleep_label"], clock), _input(key + "_wake", c["wake_label"], clock)]
    if it.kind in COPY["options"]:
        options = [(s, str(i)) for i, s in enumerate(COPY["options"][it.kind], 1)]
    elif it.kind == "workdays":
        options = [(f"{n}일", str(n)) for n in range(8)]
    else:  # peak: a two-hour window, may be left empty
        options = [(f"{h:02d}:00-{h + 2:02d}:00", f"{h:02d}:00 {h + 2:02d}:00") for h in range(6, 22)]
    return [_input(key, c["label"], _select(options), c.get("hint", ""), optional=it.optional)]


def _keys(page: int) -> list[str]:
    return [str(k) for g in COPY["pages"][page]["groups"] for k in g["items"]]


def survey_view(page: int = 0, raw: dict[str, str] | None = None) -> dict[str, Any]:
    """One page of the onboarding survey. Answers from earlier pages ride along in private_metadata."""
    p = COPY["pages"][page]
    blocks: list[dict[str, Any]] = [{"type": "section", "text": {"type": "mrkdwn", "text": p["intro"]}}]
    for g in p["groups"]:
        blocks += [{"type": "header", "text": _plain(g["header"])}, {"type": "context", "elements": [{"type": "mrkdwn", "text": g["note"]}]}]
        for key in map(str, g["items"]):
            blocks += _fields(key)
    return {"type": "modal", "callback_id": "atom_survey_submit", "title": _plain(p["title"]), "submit": _plain(p["submit"]),
            "close": _plain(COPY["close"]), "private_metadata": json.dumps({"page": page, "raw": raw or {}}, ensure_ascii=False),
            "blocks": blocks}


def survey_take(raw: dict[str, str]) -> tuple[Session, dict[str, str]]:
    """Answers as the chat would have typed them -> a finished Session, or the errors by block id.
    Each answer goes through the same parser as the chat onboarding, so both make the same record."""
    s, errors = Session(step=len(STEPS)), {}
    for st in STEPS:
        kind = st.item.kind if st.item else ""
        text = f"{raw.get(st.key, '')} {raw.get(st.key + '_wake', '')}" if kind == "sleep" else raw.get(st.key) or ("건너뛰기" if kind == "peak" else "")
        ok, v = st.parse(text)
        if ok:
            s.values[st.key] = v
        else:
            errors[st.key] = v
    return s, errors


def survey_step(values: dict[str, Any], metadata: str) -> tuple[str, Any]:
    """A page was submitted: ("errors", {block: message}), ("next", the next page) or ("done", the finished Session)."""
    def got(v: dict[str, Any]) -> str:
        v = v.get("val") or {}
        return v.get("value") or (v.get("selected_option") or {}).get("value") or v.get("selected_time") or ""

    meta = json.loads(metadata)
    page, raw = meta["page"], {**meta["raw"], **{b: got(v) for b, v in values.items()}}
    s, errors = survey_take(raw)
    errors = {k: v for k, v in errors.items() if k in _keys(page)}
    if errors:
        return "errors", errors
    if page + 1 < len(COPY["pages"]):
        return "next", survey_view(page + 1, raw)
    return "done", s


# ---------------------------------------------------------------------- calendar linking
class Linker:
    def __init__(self, session: Any, account: str, path: Path = LINKS, clock: Callable[[], datetime] = lambda: datetime.now(KST)):
        self.session, self.account, self.path, self.clock = session, account, Path(path), clock

    def _all(self) -> dict[str, Any]:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            d = {}
        return {"users": d.get("users", {}), "pending": d.get("pending", {})}

    def _save(self, d: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        self.path.chmod(0o600)

    def linked(self, user: str) -> dict[str, Any] | None:
        return self._all()["users"].get(user)

    def claimed(self, cid: str, user: str) -> bool:
        """One Slack member per calendar."""
        return any(v["calendar"].lower() == cid.lower() and u != user for u, v in self._all()["users"].items())

    def prove(self, cid: str, code: str, lo: datetime, hi: datetime) -> bool:
        """Did whoever controls this calendar create an event titled `code` on it? Raises when it cannot be read."""
        res = self.session.get(f"{CAL}/calendars/{quote(cid, safe='')}/events", timeout=10,
                               params={"timeMin": lo.isoformat(), "timeMax": hi.isoformat(), "singleEvents": "true",
                                       "maxResults": 250, "fields": "items(summary,organizer(self))"})
        res.raise_for_status()
        return any((i.get("summary") or "").strip() == code and (i.get("organizer") or {}).get("self") is True
                   for i in res.json().get("items", []))

    def readable(self, cid: str) -> bool:
        now = self.clock()
        try:
            self.prove(cid, "", now, now + timedelta(days=1))
            return True
        except Exception:
            return False

    def _share(self) -> str:
        return ("Google 캘린더의 ‘설정 및 공유’에서 ‘특정 사용자와 공유’에 아래 주소를 추가하고, 권한은 ‘모든 일정 세부정보 보기’로 골라 주세요.\n"
                f"`{self.account}`\n")

    KEEP = "ATOM은 이 캘린더를 읽기만 해요. 하루 배치는 승인을 받은 뒤 따로 만드는 ATOM 캘린더에만 써요."

    def _unreadable(self, cid: str) -> str:
        return (f"아직 {cid} 캘린더를 읽을 수 없어요. 공유 대상에 `{self.account}`가 있고 권한이 ‘모든 일정 세부정보 보기’인지 확인한 뒤 "
                "아래 버튼을 눌러 주세요. 학교나 회사 계정은 관리자 설정 때문에 바깥 공유가 ‘바쁨 여부만’으로 제한될 수 있어요.")

    def _join(self, user: str, cid: str) -> tuple[str, Buttons]:
        d = self._all()
        if self.claimed(cid, user):
            return "이 캘린더는 방금 다른 분이 먼저 연결했어요.", []
        d["users"][user] = {"calendar": cid, "linked_at": self.clock().strftime("%Y-%m-%dT%H:%M")}
        d["pending"].pop(user, None)
        self._save(d)
        now = self.clock()
        try:
            res = self.session.get(f"{CAL}/calendars/{quote(cid, safe='')}/events", timeout=10, params={
                "timeMin": now.isoformat(), "timeMax": (now + timedelta(days=7)).isoformat(), "singleEvents": "true", "maxResults": 250})
            res.raise_for_status()
            seen = f" 앞으로 7일 일정 {len(res.json().get('items', []))}개를 읽었어요. 계획을 짤 때 이 일정을 피해서 배치해요."
        except Exception:
            seen = ""
        return (f"*{cid} 캘린더를 연결했어요.*{seen}\n\nATOM이 하루 배치를 쓸 캘린더가 따로 필요해요. 아래 버튼을 누르면 "
                f"‘{PLAN_NAME}’ 캘린더를 만들어 {cid}에 공유해요(초대 메일이 갑니다). 내 캘린더는 읽기만 해요.",
                [("atom_plan_create", "배치 캘린더 만들기", "plan")])

    def connect(self, user: str, raw: str, slack_email: str | None) -> tuple[str, Buttons]:
        """`캘린더 연결`, an address the user sent, or the 공유했어요 button."""
        mail = re.search(MAIL, raw or "")
        mine = (slack_email or "").lower() or None
        if not mail:
            if self.linked(user):  # already linked: read it again; another address relinks
                return self._join(user, self.linked(user)["calendar"])
            if mine and not self.claimed(mine, user):
                # The Slack address is already verified by Slack, so the calendar under it needs no code: sharing it is the whole procedure.
                if self.readable(mine):
                    return self._join(user, mine)
                return (f"*Google 캘린더 연결*\n{mine} 캘린더를 연결할게요. " + self._share()
                        + "공유한 뒤 아래 버튼을 눌러 주세요. 다른 캘린더를 쓰신다면 그 주소를 보내 주세요.\n" + self.KEEP,
                        [("atom_link_start", "공유했어요", "start")])
            return "*Google 캘린더 연결*\n1. " + self._share() + "2. 그다음 캘린더 주소(보통 Gmail 주소)를 여기에 보내 주세요.\n" + self.KEEP, []
        cid = mail[0].lower()
        if self.claimed(cid, user):
            return "이 캘린더는 이미 다른 분이 연결했어요. 본인 캘린더가 맞다면 관리자에게 알려 주세요.", []
        if cid == mine:
            if self.readable(cid):
                return self._join(user, cid)
            return self._unreadable(cid), [("atom_link_start", "공유했어요", "start")]
        code = "ATOM-" + secrets.token_hex(3).upper()
        d = self._all()
        d["pending"][user] = {"calendar": cid, "code": code, "until": (self.clock() + timedelta(minutes=15)).isoformat()}
        self._save(d)
        return (f"본인 캘린더가 맞는지 확인할게요. {cid} 캘린더의 오늘 날짜에 제목이 `{code}`인 일정을 하나 만들고 아래 버튼을 눌러 주세요.\n"
                "다른 사람의 캘린더를 연결하는 일을 막기 위한 절차예요. 15분 안에 확인해 주시고, 확인이 끝나면 그 일정은 지우셔도 돼요.\n"
                "그 전에 위와 같이 캘린더를 공유해 두어야 해요: " + self._share(),
                [("atom_link_verify", "일정을 만들었어요", "verify")])

    def verify(self, user: str) -> tuple[str, Buttons]:
        d = self._all()
        pending = d["pending"].get(user) or {}
        if not pending.get("code") or datetime.fromisoformat(pending["until"]) < self.clock():
            d["pending"].pop(user, None)
            self._save(d)
            return "확인 시간이 지났어요. “캘린더 연결”이라고 말씀해 주시면 처음부터 다시 안내할게요.", []
        day = self.clock().replace(hour=0, minute=0, second=0, microsecond=0)
        again = [("atom_link_verify", "다시 확인", "verify")]
        try:
            found = self.prove(pending["calendar"], pending["code"], day - timedelta(days=1), day + timedelta(days=2))
        except Exception:
            return self._unreadable(pending["calendar"]).replace("아래 버튼을 눌러", "다시 눌러"), again
        if not found:
            return f"제목이 `{pending['code']}`인 일정을 아직 찾지 못했어요. 일정을 {pending['calendar']} 캘린더에 만들었는지 확인하고 다시 눌러 주세요.", again
        return self._join(user, pending["calendar"])

    def plan_reply(self, user: str) -> tuple[str, Buttons]:
        """The 배치 캘린더 만들기 button."""
        try:
            plan = self.make_plan(user)
        except Exception:
            return "배치 캘린더를 만들지 못했어요. 잠시 뒤 다시 눌러 주세요.", [("atom_plan_create", "다시 만들기", "plan")]
        if not plan:
            return "먼저 내 캘린더를 연결해 주세요. “캘린더 연결”이라고 말씀해 주시면 안내할게요.", []
        return (f"‘{PLAN_NAME}’ 캘린더를 준비해 {self.linked(user)['calendar']}에 공유했어요. 초대 메일의 링크로 추가하면 "
                "ATOM이 승인받아 넣은 배치가 내 Google 캘린더에도 보여요.", [])

    def make_plan(self, user: str) -> str | None:
        """The calendar ATOM writes the day plan to: one already shared with this calendar's owner, or a new one."""
        d = self._all()
        link = d["users"].get(user)
        if not link:
            return None
        cid = link["calendar"]
        plan = link.get("plan")
        if not plan:
            items = self.session.get(f"{CAL}/users/me/calendarList", timeout=10).json().get("items", [])
            for c in (c for c in items if c.get("summary") == PLAN_NAME):
                acl = self.session.get(f"{CAL}/calendars/{quote(c['id'], safe='')}/acl", timeout=10).json().get("items", [])
                if any((a.get("scope") or {}).get("value", "").lower() == cid for a in acl):
                    plan = c["id"]
                    break
        if not plan:
            res = self.session.post(f"{CAL}/calendars", timeout=10, json={"summary": PLAN_NAME, "timeZone": "Asia/Seoul",
                                    "description": "ATOM이 승인을 받은 뒤에만 쓰는 하루 배치 캘린더. 내 캘린더는 읽기만 합니다."})
            res.raise_for_status()
            plan = res.json()["id"]
            acl = self.session.post(f"{CAL}/calendars/{quote(plan, safe='')}/acl", timeout=10, params={"sendNotifications": "true"},
                                    json={"role": "owner", "scope": {"type": "user", "value": cid}})
            acl.raise_for_status()
        link["plan"] = plan
        self._save(d)
        return plan
