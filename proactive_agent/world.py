"""The mock world the agent reads and writes.

Everything here is local files: a shared world (calendar, tasks, inbox, edit activity,
state check-ins) plus one user's profile, state map and memories. A run works on copies
under its run directory, so the repository data never changes and every run starts from
the same state.

The calendar mirrors the Google Calendar design: the user's own calendar ("primary") is
read-only for the agent, and the agent writes only to its own calendar ("day-plan"),
tagging every event with private properties (plan id, block id, state cell).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

FMT = "%Y-%m-%dT%H:%M"


def parse_ts(ts: str) -> datetime:
    return datetime.strptime(ts[:16], FMT)


BOUNDARY = ("calendar.ended", "work.start", "sleep.end")
STOP_TERMS = {"re", "fw", "fwd", "재요청", "안내", "요청"}
# a follow-up that changes something (a correction, a new time, place or file, a cancellation) needs a new look
# even after the user replied; a plain reminder ("다시 안내드립니다") does not
CHANGE_RE = re.compile(r"정정|변경|취소|교체|연기|바뀌|바뀐|수정(?:된|본|사항|하여|했)|correct|revis|chang|cancel|reschedul|updated", re.I)
GENERIC_TAGS = {"재요청", "정정", "안내", "공지", "알림", "긴급", "중요", "회신", "re", "fw", "fwd"}
# how far a rejection reaches, read from the user's own words; first match wins, the default is the same kind of mail
SCOPE_RULES = [
    (re.compile(r"이번\s*(?:건|만|메일|한\s*번)|이\s*건|이것만"), "event", "이번 건에만"),
    (re.compile(r"오늘"), "today", "오늘만"),
    (re.compile(r"지금은|바빠|나중에"), "later", "3시간 동안"),
    (re.compile(r"앞으로|항상|모든|언제나|전부"), "always", "앞으로 계속"),
]
DONE_RE = re.compile(r"냈|했|완료|보냈|끝")
NOT_DONE_RE = re.compile(r"못|아직|안\s*(?:했|냈|보냈|끝)|(?:하|내|보내|끝내)지\s*않")


def terms(text: str) -> set[str]:
    return {w for w in re.findall(r"[0-9A-Za-z가-힣]{2,}", text) if w.lower() not in STOP_TERMS}


def shares(ts: set[str], text: str, k: int = 2) -> bool:
    return sum(t in text for t in ts) >= k


def mail_addr(s: str) -> str:
    m = re.search(r"<([^>]+)>", s)
    return (m.group(1) if m else s).strip().lower()


def subject_tags(subject: str) -> set[str]:
    """Bracketed tags that name a project or venue ([KCBS]); generic ones ([재요청], [정정]) say nothing about the thread."""
    return {t.strip().lower() for t in re.findall(r"\[([^\]]+)\]", subject)} - GENERIC_TAGS


SCOPE_LABELS = {"event": "이번 건에만", "today": "오늘만", "later": "3시간 동안", "kind": "같은 종류 메일에", "always": "앞으로 계속"}
SCOPE_TAG = re.compile(r"\s*\[범위: ([^\]]+)\]")


def strip_scope(reason: str) -> str:
    return SCOPE_TAG.sub("", reason or "").strip()


def rejection_scope(reason: str) -> tuple[str, str]:
    """(scope, label) of a rejection reason: event, today, later, always, or kind (the same kind of mail).
    A scope the user picked in the rejection window travels as "[범위: <label>]" and wins over the words."""
    m = SCOPE_TAG.search(reason or "")
    picked = next((k for k, v in SCOPE_LABELS.items() if m and v == m.group(1)), None)
    if picked:
        return picked, SCOPE_LABELS[picked]
    reason = strip_scope(reason)
    if not reason:
        return "event", "이번 건에만"  # no reason given: nothing says it should reach further
    return next(((scope, label) for pat, scope, label in SCOPE_RULES if pat.search(reason)), ("kind", "같은 종류 메일에"))


def reject_message(reason: str, scope: str | None = None) -> str:
    """What a rejection tells the agent: the user's reason and how far it reaches, so the agent says no more than that."""
    label = SCOPE_LABELS.get(scope or "") or rejection_scope(reason)[1]
    return f"{strip_scope(reason)} [범위: {label}]".strip()


KIND_RULES = [
    (re.compile(r"행정|제출|서명|신청서|서류|양식|증명|office|admin", re.I), "admin"),
    (re.compile(r"리뷰|심사|학회|투고|review|conference|journal", re.I), "review"),
    (re.compile(r"세미나|공지|안내|소식|notice|seminar|newsletter", re.I), "notice"),
]
REPLY_RE = re.compile(r"회신|답장|답변|제출|알려\s*주|확인해\s*주|참석 여부|reply|respond|let us know", re.I)


def mail_kind(m: dict[str, Any]) -> str:
    """The kind of a mail a rejection can reach: the mock's category, or for real mail a guess from the sender and
    subject, and failing that the sender's domain (never 'every mail')."""
    if m.get("category"):
        return m["category"]
    text = m.get("from", "") + " " + m.get("subject", "")
    return next((k for pat, k in KIND_RULES if pat.search(text)), "from:" + mail_addr(m.get("from", "")).split("@")[-1])


def facts(text: str) -> set[str]:
    """Dates and times a text names, normalized: 12월 24일 and 12/24 are one day, 오후 5시 and 17:00 one time."""
    out = {f"d{int(a)}-{int(b)}" for a, b in re.findall(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일", text)}
    out |= {f"d{int(a)}-{int(b)}" for a, b in re.findall(r"(?<![\d:/])(\d{1,2})/(\d{1,2})(?![\d/])", text)}
    for pm, h, mi in re.findall(r"(오후\s*)?(\d{1,2})\s*시(?:\s*(\d{1,2})\s*분)?", text):
        out.add(f"t{int(h) + (12 if pm and int(h) < 12 else 0)}:{int(mi or 0):02d}")
    out |= {f"t{int(h)}:{mi}" for h, mi in re.findall(r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)", text)}
    return out


def markers(text: str) -> set[str]:
    """Names that tell projects apart: bracket tags that are not generic, and Latin acronyms (KSBMB, BK21)."""
    found = {t.strip().lower() for t in re.findall(r"\[([^\]]+)\]", text)}
    found |= {a.lower() for a in re.findall(r"(?<![A-Za-z0-9])[A-Z]{2,}[A-Z0-9]*(?![A-Za-z0-9])", text)}
    return found - GENERIC_TAGS


READING_RE = re.compile(r"^\s*5(?!\d)|읽|정리하는 중|생각(?:하는|을 정리하는) 중")


def checkin_levels(c: dict[str, Any]) -> tuple[str, str]:
    """(focus, fatigue) levels of a state check-in (PRD 9.5)."""
    fatigue = "high" if c["kss"] >= 7 or c["mental_fatigue"] >= 6 else "low" if c["kss"] <= 4 and c["mental_fatigue"] <= 3 else "mid"
    focus = "high" if c["focus"] >= 5 else "low" if c["focus"] <= 3 else "mid"
    return focus, fatigue


def content_key(mail: dict[str, Any]) -> str:
    """Same sender, subject and body: a resend under a new message id."""
    raw = "\n".join(str(mail.get(k, "")) for k in ("from", "subject", "body"))
    return "mail:" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def hm_to_min(hm: str) -> int:
    h, m = hm.split(":")
    return int(h) * 60 + int(m)


def min_to_hm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


@dataclass
class World:
    user_id: str
    run_dir: Path
    now: datetime = field(default_factory=lambda: datetime(2026, 12, 21, 8, 0))
    current_event: dict[str, Any] | None = None
    model_name: str = "unknown"

    def __post_init__(self) -> None:
        self._lock = threading.RLock()
        self.gated_events: set[str] = set()
        self.user_dir = DATA / "users" / self.user_id
        self.run_dir = Path(self.run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.profile = self._load(self.user_dir / "profile.json")
        self.prior_map = self._load(self.user_dir / "state_map.json")  # onboarding or persona sample; check-ins correct it (state_map)
        self.tasks_path = self.run_dir / "tasks.json"  # tasks and check-ins the user changes from Slack live in the run
        self.checkins_path = self.run_dir / "checkins.json"
        self.tasks = self._read_json(self.tasks_path, None) or self._load(DATA / "world" / "tasks.json")
        self.inbox = self._load(DATA / "world" / "inbox.json")
        self.activity = self._load(DATA / "world" / "activity.json")
        self.checkins = self._read_json(self.checkins_path, None) or self._load(DATA / "world" / "checkins.json")
        self.sent = self._read_json(DATA / "world" / "sent.json", [])
        conv = DATA / "world" / "conversation.jsonl"
        self.conversation = [json.loads(line) for line in conv.read_text(encoding="utf-8").splitlines() if line.strip()] if conv.exists() else []
        self.dm_path = self.run_dir / "dm.jsonl"  # this run's DM lines, kept so a restart remembers them
        self.conversation += self._dm_lines()
        cal_path = self.run_dir / "calendar.json"
        if not cal_path.exists():
            shutil.copy(DATA / "world" / "calendar.json", cal_path)
        self.calendar_path = cal_path
        self.memories_dir = self.run_dir / "memories"
        if not self.memories_dir.exists():
            shutil.copytree(self.user_dir / "memories", self.memories_dir)
        self.outputs_dir = self.run_dir / "outputs"
        self.outputs_dir.mkdir(exist_ok=True)
        self.log_path = self.run_dir / "decision_log.jsonl"
        self.seen_path = self.run_dir / "seen.json"
        self.outbox_path = self.run_dir / "outbox.json"
        self.shared_path = self.run_dir / "shared.json"
        self.holds_path = self.run_dir / "holds.json"
        self.undo_path = self.run_dir / "plan_undo.json"  # plan id -> the agent blocks that plan replaced
        self.mute_path = self.run_dir / "mute.json"  # 오늘만 알림 꺼줘 / 자동 알림 꺼줘
        self.alerts_path = self.run_dir / "alerts.json"  # deadline alerts and check-in questions already sent or answered

    # ------------------------------------------------------------------ io
    @staticmethod
    def _load(p: Path) -> Any:
        with open(p, encoding="utf-8") as f:
            return json.load(f)

    def _read_json(self, p: Path, default: Any) -> Any:
        if not p.exists():
            return default
        return self._load(p)

    def _write_json(self, p: Path, obj: Any) -> None:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)

    # ------------------------------------------------------------------ time and events
    def set_event(self, event: dict[str, Any]) -> None:
        with self._lock:
            self.current_event = event
            self.now = parse_ts(event["ts"])
            # world facts that an event carries with it
            if event["type"] == "deadline.changed":
                for t in self.tasks:
                    if t["id"] == event["payload"]["task_id"]:
                        t["due"] = event["payload"]["new_due"]

    def today(self) -> str:
        return self.now.strftime("%Y-%m-%d")

    # ------------------------------------------------------------------ calendar (mock)
    def calendar(self, fresh: bool = False) -> dict[str, list[dict[str, Any]]]:
        return self._load(self.calendar_path)  # always read from the file; fresh matters for LiveWorld's cache

    def events_on(self, date: str) -> list[dict[str, Any]]:
        """Personal events come back as a bare busy block: every reader (planner, tools, the model) sees only the time."""
        cal = self.calendar()
        out = [dict(e, calendar="primary") if e.get("scope") != "personal" else
               {"id": e["id"], "date": e["date"], "start": e["start"], "end": e["end"], "title": "개인 일정",
                "fixed": True, "scope": "personal", "calendar": "primary"}
               for e in cal["primary"] if e["date"] == date]
        out += [dict(e, calendar="day-plan") for e in cal["day-plan"] if e["date"] == date]
        return sorted(out, key=lambda e: e["start"])

    def write_day_plan(self, date: str, blocks: list[dict[str, Any]], plan_id: str) -> list[str]:
        """Write agent placements into the 'day-plan' calendar. Never touches primary.

        Blocks for `date` replace the agent's events on that day. A block carrying another date
        (a task moved to tomorrow) replaces only the agent events it overlaps on that day.
        Fixed events, the user's own events shown for context (cell '내 일정') and blocks identical
        to the user's own event are skipped: they already live in the user's calendar.
        """
        with self._lock:
            cal = self.calendar()
            personal = [e for e in cal["primary"] if e.get("scope") == "personal"]
            keep = [b for b in blocks if b.get("cell") not in ("고정", "내 일정") and b.get("changed", True)
                    and not any(p["date"] == (b.get("date") or date) and b["start"] < p["end"] and p["start"] < b["end"] for p in personal)]
            new = []
            for i, b in enumerate(keep):
                d = b.get("date") or date
                new.append({
                    "id": f"dp_{d.replace('-', '')}_{plan_id}_{i:02d}", "date": d, "start": b["start"], "end": b["end"],
                    "title": b["title"], "task_id": b.get("task_id"),
                    "private": {"agent": "proactive", "plan_id": plan_id, "block_id": f"b{i:02d}", "cell": b.get("cell", "")},
                })

            past = self.now.strftime("%H:%M") if self.today() == date else "00:00"

            def stays(e: dict[str, Any]) -> bool:
                if e["date"] == date:
                    return e["end"] <= past  # what already happened today stays on the record
                return not any(n["date"] == e["date"] and e["start"] < n["end"] and n["start"] < e["end"] for n in new)

            replaced = [e for e in cal["day-plan"] if not stays(e)]
            cal["day-plan"] = [e for e in cal["day-plan"] if stays(e)] + new
            self._write_json(self.calendar_path, cal)
            undo = self._read_json(self.undo_path, {})
            undo.setdefault(plan_id, replaced)  # a second write in the same event keeps the state before the first
            self._write_json(self.undo_path, undo)
            return [n["id"] for n in new]

    def undo_day_plan(self, plan_id: str) -> int | None:
        """Take back an approved plan: drop its blocks that have not ended and put back the blocks it replaced
        that are still ahead. What already happened stays on the record. None if there is nothing to take back."""
        with self._lock:
            undo = self._read_json(self.undo_path, {})
            if plan_id not in undo:
                return None
            now_d, now_t = self.today(), self.now.strftime("%H:%M")

            def ahead(e: dict[str, Any]) -> bool:
                return e["date"] > now_d or (e["date"] == now_d and e["end"] > now_t)

            cal = self.calendar()
            kept = [e for e in cal["day-plan"] if not (e.get("private", {}).get("plan_id") == plan_id and ahead(e))]
            back = [e for e in undo.pop(plan_id) if ahead(e)
                    and not any(k["date"] == e["date"] and e["start"] < k["end"] and k["start"] < e["end"] for k in kept)]
            if len(kept) == len(cal["day-plan"]) and not back:
                return None  # a later plan already replaced this one: nothing of it is left to take back
            cal["day-plan"] = kept + back
            self._write_json(self.calendar_path, cal)
            self._write_json(self.undo_path, undo)
            return len(back)

    # ------------------------------------------------------------------ tasks, inbox, activity, state
    def visible_tasks(self) -> list[dict[str, Any]]:
        return [t for t in self.tasks if parse_ts(t.get("created_at", "2000-01-01T00:00")) <= self.now]

    def task(self, task_id: str) -> dict[str, Any] | None:
        return next((t for t in self.tasks if t["id"] == task_id), None)

    def message(self, message_id: str) -> dict[str, Any] | None:
        m = next((m for m in self.inbox if m["id"] == message_id), None)
        if m and parse_ts(m["received_at"]) <= self.now:
            return m
        return None

    def activity_for(self, task_id: str) -> dict[str, Any] | None:
        rows = [a for a in self.activity if a["task_id"] == task_id and parse_ts(a["from"]) <= self.now]
        return rows[-1] if rows else None

    def latest_checkin(self) -> dict[str, Any] | None:
        rows = [c for c in self.checkins if parse_ts(c["at"]) <= self.now]
        return rows[-1] if rows else None

    CALIBRATE_MIN = 3  # check-ins a slot needs before they outvote the prior (PRD 9.5: two weeks of check-ins)

    @property
    def state_map(self) -> list[dict[str, Any]]:
        """The focus x fatigue map: the prior, with each slot corrected by the user's own check-ins up to now once it
        has CALIBRATE_MIN of them (majority of the check-ins and the prior counted twice; a tie keeps the prior)."""
        out = []
        for s in self.prior_map:
            a, b = hm_to_min(s["start"]), hm_to_min(s["end"])
            obs = [checkin_levels(c) for c in self.checkins if parse_ts(c["at"]) <= self.now and a <= hm_to_min(c["at"][11:16]) < b]
            if len(obs) < self.CALIBRATE_MIN:
                out.append(s)
                continue
            pick = {}
            for i, k in enumerate(("focus", "fatigue")):
                votes = [o[i] for o in obs] + [s[k], s[k]]
                best = max(set(votes), key=votes.count)
                pick[k] = s[k] if votes.count(best) == votes.count(s[k]) else best
            out.append(dict(s, **pick, calibrated_from=len(obs)))
        return out

    def state_slot(self, hm: str) -> dict[str, Any] | None:
        m = hm_to_min(hm)
        for s in self.state_map:
            if hm_to_min(s["start"]) <= m < hm_to_min(s["end"]):
                return s
        return None

    # ------------------------------------------------------------------ outbox and sharing (mock)
    SEND_DELAY_MIN = 10  # an approved mail waits this long before it counts as sent, so it can still be taken back

    def _source(self) -> str:
        ev = getattr(self, "current_event", None)
        return ev["id"] if ev else ""

    def send_mail(self, mail: dict[str, Any]) -> str:
        with self._lock:
            box = self._read_json(self.outbox_path, [])
            mid = f"out_{len(box) + 1:03d}"
            box.append(dict(mail, id=mid, approved_at=self.now.strftime(FMT), event_id=self._source(),
                            sent_at=(self.now + timedelta(minutes=self.SEND_DELAY_MIN)).strftime(FMT)))
            self._write_json(self.outbox_path, box)
            return mid

    def share(self, item: dict[str, Any]) -> str:
        with self._lock:
            rows = self._read_json(self.shared_path, [])
            sid = f"share_{len(rows) + 1:03d}"
            rows.append(dict(item, id=sid, shared_at=self.now.strftime(FMT), event_id=self._source()))
            self._write_json(self.shared_path, rows)
            return sid

    def revoke(self, row: dict[str, Any]) -> None:
        """Take a share back where it was made (the mock keeps only the record)."""

    def undo_sent(self, event_id: str) -> dict[str, int]:
        """Take back what the approval on this event sent: mail still in its send window is cancelled, shares are
        revoked. 'late' counts mail that already went out and cannot be taken back."""
        got = {"mail": 0, "share": 0, "late": 0}
        stamp = self.now.strftime(FMT)
        with self._lock:
            box = self._read_json(self.outbox_path, [])
            for m in box:
                if m.get("event_id") == event_id and not m.get("cancelled_at"):
                    if self.now < parse_ts(m["sent_at"]):
                        m["cancelled_at"] = stamp
                        got["mail"] += 1
                    else:
                        got["late"] += 1
            rows = self._read_json(self.shared_path, [])
            for r in rows:
                if r.get("event_id") == event_id and not r.get("revoked_at"):
                    self.revoke(r)
                    r["revoked_at"] = stamp
                    got["share"] += 1
            if got["mail"]:
                self._write_json(self.outbox_path, box)
            if got["share"]:
                self._write_json(self.shared_path, rows)
        return got

    def sent_mail(self) -> list[dict[str, Any]]:
        """Mail the user sent: their sent box plus what the agent sent with approval, up to now."""
        rows = self.sent + self._read_json(self.outbox_path, [])
        return [m for m in rows if parse_ts(m["sent_at"]) <= self.now and not m.get("cancelled_at")]

    def add_dm(self, text: str, who: str = "user") -> dict[str, Any]:
        """A DM line at the world's clock (the scenario time in a replay): the user's, or ATOM's when who="atom"."""
        line = {"ts": self.now.strftime(FMT), "from": who, "text": text}
        with self._lock:
            self.conversation.append(line)
            with open(self.dm_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
        return line

    def _dm_lines(self) -> list[dict[str, Any]]:
        if not self.dm_path.exists():
            return []
        return [json.loads(x) for x in self.dm_path.read_text(encoding="utf-8").splitlines() if x.strip()]

    def dm_history(self, hours: int = 24) -> list[dict[str, Any]]:
        """What the user said in the DM within the last `hours`."""
        return [c for c in self.conversation if timedelta(0) <= self.now - parse_ts(c["ts"]) <= timedelta(hours=hours)]

    def thread_of(self, mail: dict[str, Any]) -> list[dict[str, Any]]:
        """Earlier mail on this mail's thread: the same sender, sharing the subject's terms, received before it."""
        ts = terms(mail["subject"])
        return [m for m in self.inbox if m["id"] != mail["id"] and mail_addr(m["from"]) == mail_addr(mail["from"])
                and m["received_at"] < mail["received_at"] and shares(ts, m["subject"])]

    def _thread_text(self, mail: dict[str, Any], reply: dict[str, Any]) -> str:
        return " ".join([reply["subject"], reply.get("body", "")] + [m["subject"] + " " + m.get("body", "") for m in self.thread_of(mail)])

    def reply_to(self, mail: dict[str, Any]) -> dict[str, Any] | None:
        """The user's reply on this mail's thread within 7 days, sent by now: to the same sender, sharing the subject's
        terms, and not about another project (a name such as [KSBMB] or BK21 the thread never mentioned; the sender's
        domain counts as mentioned, so KCBS from pc@kcbs-example.org is the same thread)."""
        new = markers(mail["subject"] + " " + mail.get("body", ""))
        for s in reversed(self.sent_mail()):
            if mail_addr(s["to"]) != mail_addr(mail["from"]) or self.now - parse_ts(s["sent_at"]) > timedelta(days=7) \
                    or not shares(terms(mail["subject"]), s["subject"]):
                continue
            if new <= markers(self._thread_text(mail, s) + " " + mail_addr(mail["from"]).upper()):
                return s
        return None

    def news(self, mail: dict[str, Any], reply: dict[str, Any]) -> list[str]:
        """What this mail says that its thread had not: a correction word, or a date or time not named before."""
        text = mail["subject"] + " " + mail.get("body", "")
        word = CHANGE_RE.search(text)
        return ([word.group(0)] if word else []) + sorted(facts(text) - facts(self._thread_text(mail, reply)))

    # ------------------------------------------------------------------ the user's answer to a stall question
    def note_reply(self, asked: dict[str, Any] | None, text: str) -> None:
        """'5 자료를 읽는 중' (or saying so) to a stall question: that task is not asked about again today."""
        if asked and asked.get("type") == "activity.stall" and READING_RE.search(text or ""):
            p = self.run_dir / "reading.json"
            rows = self._read_json(p, {})
            rows[asked["payload"].get("task_id", "")] = self.today()
            self._write_json(p, rows)

    def reading(self, task_id: str) -> bool:
        return self._read_json(self.run_dir / "reading.json", {}).get(task_id) == self.today()

    def said_done(self, task: dict[str, Any]) -> dict[str, Any] | None:
        """The user's latest DM line in 24 hours that names the task and says it is done."""
        return next((c for c in reversed(self.dm_history(24)) if c.get("from") == "user" and DONE_RE.search(c["text"])
                     and not NOT_DONE_RE.search(c["text"]) and shares(terms(task["title"]), c["text"])), None)

    # ------------------------------------------------------------------ what the user changes from Slack
    def clock(self) -> datetime:
        return self.now

    def save_tasks(self) -> None:
        self._write_json(self.tasks_path, [{k: v for k, v in t.items() if not k.startswith("_")} for t in self.tasks])

    def add_task(self, title: str, due: str, estimate_min: int = 60, type: str = "창의", importance: float = 0.6,
                 file: str | None = None) -> dict[str, Any]:
        with self._lock:
            n = 1 + max([int(t["id"][2:]) for t in self.tasks if re.fullmatch(r"t_\d+", t["id"])] or [0])
            t = {"id": f"t_{n}", "title": title, "type": type, "importance": importance, "due": due,
                 "estimate_min": estimate_min, "status": "open", "created_at": self.clock().strftime(FMT)}
            if file:
                t["file"] = file
            self.tasks.append(t)
            self.save_tasks()
            return t

    def complete_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            t = self.task(task_id)
            if t:
                t["status"], t["done_at"] = "done", self.clock().strftime(FMT)
                self.save_tasks()
            return t

    def change_due(self, task_id: str, new_due: str) -> tuple[str, str] | None:
        with self._lock:
            t = self.task(task_id)
            if not t:
                return None
            old, t["due"] = t["due"], new_due
            self.save_tasks()
            return old, new_due

    def add_checkin(self, kss: int, mental_fatigue: int, focus: int) -> dict[str, Any]:
        with self._lock:
            now = self.clock()
            c = {"id": f"ck_{now.strftime('%m%d_%H%M')}", "at": now.strftime(FMT), "kss": kss, "mental_fatigue": mental_fatigue, "focus": focus}
            self.checkins = [x for x in self.checkins if x["id"] != c["id"]] + [c]
            self._write_json(self.checkins_path, self.checkins)
            return c

    def set_mute(self, kind: str | None) -> str | None:
        """'quiet' mutes ATOM's own suggestions until today's work hours end, 'off' until they are turned back on,
        None turns them back on. Returns the time a 'quiet' mute ends."""
        with self._lock:
            if kind is None:
                self.mute_path.unlink(missing_ok=True)
                return None
            if kind == "off":
                self._write_json(self.mute_path, {"off": True})
                return None
            end = self.profile.get("work_hours", {"end": "19:00"})["end"]
            until = f"{self.today()}T{end}" if self.now.strftime("%H:%M") < end else f"{self.today()}T23:59"
            self._write_json(self.mute_path, {"until": until})
            return until

    def muted(self) -> tuple[str, str] | None:
        m = self._read_json(self.mute_path, {})
        if m.get("off"):
            return "off", "자동 알림을 꺼 둠, 다시 켜기 전까지 먼저 말하지 않음"
        if m.get("until") and self.now < parse_ts(m["until"]):
            return "quiet", f"오늘 알림을 꺼 둠({m['until'][11:]}까지)"
        return None

    # ------------------------------------------------------------------ hold queue (re-delivered at the next boundary)
    def add_hold(self, event: dict[str, Any], until: str, reason: str) -> None:
        with self._lock:
            rows = self._read_json(self.holds_path, [])
            rows.append({"event": event, "until": until, "reason": reason, "released_at": None})
            self._write_json(self.holds_path, rows)

    def attach_holds(self, event: dict[str, Any]) -> dict[str, Any]:
        """A boundary event (a fixed event ended, work started, sleep ended) carries the held events whose
        wait is over, each released once. shortcut: released before the run, so a crash loses them; persist
        the outcome per item if live mode ever needs it."""
        if event["type"] not in BOUNDARY:
            return event
        with self._lock:
            now = parse_ts(event["ts"])
            rows = self._read_json(self.holds_path, [])
            due = [r for r in rows if r["released_at"] is None and parse_ts(r["until"]) <= now]
            for r in due:
                r["released_at"] = event["ts"]
            self._write_json(self.holds_path, rows)
        if not due:
            return event
        return dict(event, payload=dict(event.get("payload", {}), held=[dict(r["event"], held_reason=r["reason"]) for r in due]))

    # ------------------------------------------------------------------ seen registry for duplicate filtering
    def seen(self) -> dict[str, str]:
        return self._read_json(self.seen_path, {})

    def mark_seen(self, key: str) -> None:
        with self._lock:
            s = self.seen()
            s[key] = self.now.strftime(FMT)
            self._write_json(self.seen_path, s)

    def seen_within(self, key: str, hours: int = 72) -> bool:
        ts = self.seen().get(key)
        return bool(ts) and self.now - parse_ts(ts) <= timedelta(hours=hours)

    # ------------------------------------------------------------------ decision log
    def log(self, record: dict[str, Any]) -> None:
        with self._lock:
            record = dict(record)
            record.setdefault("date", self.today())
            record.setdefault("logged_at", self.now.strftime(FMT))
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def read_log(self) -> list[dict[str, Any]]:
        if not self.log_path.exists():
            return []
        with open(self.log_path, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def final_log(self) -> dict[str, dict[str, Any]]:
        """Last record per event id."""
        out: dict[str, dict[str, Any]] = {}
        for r in self.read_log():
            out[r["event_id"]] = r
        return out

    # ------------------------------------------------------------------ evidence ids
    def known_ids(self) -> set[str]:
        ids = {t["id"] for t in self.tasks} | {m["id"] for m in self.inbox} | {s["id"] for s in self.sent_mail() if s.get("id")}
        ids |= {a["id"] for a in self.activity} | {c["id"] for c in self.checkins}
        cal = self.calendar()
        ids |= {e["id"] for e in cal["primary"]} | {e["id"] for e in cal["day-plan"]}
        if self.current_event:
            ids.add(self.current_event["id"])
        ids |= {r["event_id"] for r in self.read_log()}
        for p in self.memories_dir.rglob("*.md"):
            ids.add("/memories/" + str(p.relative_to(self.memories_dir)))
        for p in self.outputs_dir.rglob("*"):
            if p.is_file():
                ids.add("/outputs/" + str(p.relative_to(self.outputs_dir)))
        ids |= {r["id"] for p in (self.outbox_path, self.shared_path) for r in self._read_json(p, [])}
        ids.add("state_map")
        ids.add("profile")
        return ids
