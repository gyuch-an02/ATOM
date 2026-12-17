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

import json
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
        self.state_map = self._load(self.user_dir / "state_map.json")
        self.tasks = self._load(DATA / "world" / "tasks.json")
        self.inbox = self._load(DATA / "world" / "inbox.json")
        self.activity = self._load(DATA / "world" / "activity.json")
        self.checkins = self._load(DATA / "world" / "checkins.json")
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
    def calendar(self) -> dict[str, list[dict[str, Any]]]:
        return self._load(self.calendar_path)

    def events_on(self, date: str) -> list[dict[str, Any]]:
        cal = self.calendar()
        out = [dict(e, calendar="primary") for e in cal["primary"] if e["date"] == date]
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
            keep = [b for b in blocks if b.get("cell") not in ("고정", "내 일정") and b.get("changed", True)]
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

            cal["day-plan"] = [e for e in cal["day-plan"] if stays(e)] + new
            self._write_json(self.calendar_path, cal)
            return [n["id"] for n in new]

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

    def state_slot(self, hm: str) -> dict[str, Any] | None:
        m = hm_to_min(hm)
        for s in self.state_map:
            if hm_to_min(s["start"]) <= m < hm_to_min(s["end"]):
                return s
        return None

    # ------------------------------------------------------------------ outbox and sharing (mock)
    def send_mail(self, mail: dict[str, Any]) -> str:
        with self._lock:
            box = self._read_json(self.outbox_path, [])
            mid = f"out_{len(box) + 1:03d}"
            box.append(dict(mail, id=mid, sent_at=self.now.strftime(FMT)))
            self._write_json(self.outbox_path, box)
            return mid

    def share(self, item: dict[str, Any]) -> str:
        with self._lock:
            rows = self._read_json(self.shared_path, [])
            sid = f"share_{len(rows) + 1:03d}"
            rows.append(dict(item, id=sid, shared_at=self.now.strftime(FMT)))
            self._write_json(self.shared_path, rows)
            return sid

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
        ids = {t["id"] for t in self.tasks} | {m["id"] for m in self.inbox}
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
        ids.add("state_map")
        ids.add("profile")
        return ids
