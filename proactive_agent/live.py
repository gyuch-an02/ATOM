"""The real world behind the same interface as the mock one, and the collector that turns it into events.

LiveWorld replaces the mock files with:
  - the user's Google Calendar (read-only) as "primary"
  - a second Google Calendar made for ATOM as "day-plan" (the only place ATOM writes, after approval)
  - Drive files linked to tasks, for the one activity signal ATOM uses: how many characters the
    draft changed since its block started (the content is read to count it and is not stored)
  - Drive sharing for share_file, after approval
  - tasks and state check-ins the user gives ATOM (kept in the run directory)
  - the real clock

With a Gmail token, mail that arrives while ATOM is running is read (read-only scope) and becomes a
message.received event; mailing-list and no-reply mail is kept silent by the rule gate without a
model call. send_email still writes to the local outbox only: ATOM cannot send mail.

Collector.poll() looks at the clock, the two calendars and the linked files and returns the events
that are due now, in the same shape as a scenario line, so the agent, the gates and the decision
log work exactly as in a replay.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from .google_api import GoogleClient, GoogleError, file_id_of
from .world import FMT, World, hm_to_min, min_to_hm, parse_ts

log = logging.getLogger("atom.live")
TASK_TAG = re.compile(r"atom:task=(\S+)")


class LiveWorld(World):
    def __init__(self, user_id: str, run_dir: Path, google: GoogleClient, primary_calendar: str, plan_calendar: str,
                 clock: Callable[[], datetime] | None = None, cache_seconds: float = 30, gmail: Any = None):
        self.google, self.primary_calendar, self.plan_calendar = google, primary_calendar, plan_calendar
        self.gmail = gmail
        self.clock = clock or (lambda: datetime.now(google.tz).replace(tzinfo=None, second=0, microsecond=0))
        self.cache_seconds = cache_seconds
        self._cal: tuple[float, dict[str, list[dict[str, Any]]]] | None = None
        super().__init__(user_id, Path(run_dir), now=self.clock())
        self.tasks_path = self.run_dir / "tasks.json"
        self.checkins_path = self.run_dir / "checkins.json"
        self.activity_path = self.run_dir / "activity.json"
        self.snapshots_path = self.run_dir / "file_snapshots.json"
        self.tasks = self._read_json(self.tasks_path, [])
        self.checkins = self._read_json(self.checkins_path, [])
        self.activity = self._read_json(self.activity_path, [])
        self.inbox_path = self.run_dir / "inbox.json"
        self.inbox = self._read_json(self.inbox_path, [])  # only mail that arrived while ATOM was watching
        # the sample world's sent box and DM lines belong to the personas, not to this user; this run's DM lines are kept
        self.sent, self.conversation = [], self._dm_lines()

    # ------------------------------------------------------------------ time
    def set_event(self, event: dict[str, Any]) -> None:
        super().set_event(event)
        with self._lock:
            self.now = self.clock()  # an approval can come long after its event; writes use the real time
            self.save_tasks()

    # ------------------------------------------------------------------ calendar (Google)
    def calendar(self, fresh: bool = False) -> dict[str, list[dict[str, Any]]]:
        with self._lock:
            if not fresh and self._cal and time.monotonic() - self._cal[0] < self.cache_seconds:
                return self._cal[1]
            today = self.clock().date()
            lo, hi = (today - timedelta(days=1)).isoformat(), (today + timedelta(days=7)).isoformat()
            by_title = {t["title"]: t["id"] for t in self.tasks}
            primary = []
            for e in self.google.list_events(self.primary_calendar, lo, hi):
                m = TASK_TAG.search(e.get("description", ""))
                tid = m.group(1) if m else by_title.get(e["title"])
                ev = {"id": e["id"], "date": e["date"], "start": e["start"], "end": e["end"], "title": e["title"], "updated": e["updated"]}
                if e.get("visibility") in ("private", "confidential") or "atom:personal" in e.get("description", ""):
                    # the user marked it (Google's 비공개, or atom:personal in the description): the title stops here
                    ev.update(title="개인 일정", fixed=True, scope="personal")
                elif tid and self.task(tid):
                    ev["task_id"] = tid  # the user's own block for one of their tasks
                else:
                    ev["fixed"] = True
                primary.append(ev)
            plan = []
            for e in self.google.list_events(self.plan_calendar, lo, hi):
                p = e.get("private", {})
                if p.get("agent") != "proactive":
                    continue  # ATOM only reads back what it wrote itself
                plan.append({"id": e["id"], "date": e["date"], "start": e["start"], "end": e["end"], "title": e["title"],
                             "task_id": p.get("task_id") or None, "private": p})
            cal = {"primary": primary, "day-plan": plan}
            self._cal = (time.monotonic(), cal)
            return cal

    def undo_day_plan(self, plan_id: str) -> int | None:
        """Same rules as the mock: drop this plan's blocks that have not ended, put back what it replaced that is still ahead."""
        with self._lock:
            undo = self._read_json(self.undo_path, {})
            if plan_id not in undo:
                return None
            now_d, now_t = self.today(), self.clock().strftime("%H:%M")

            def ahead(e: dict[str, Any]) -> bool:
                return e["date"] > now_d or (e["date"] == now_d and e["end"] > now_t)

            cal = self.calendar(fresh=True)
            mine = [e for e in cal["day-plan"] if e.get("private", {}).get("plan_id") == plan_id and ahead(e)]
            kept = [e for e in cal["day-plan"] if e not in mine]
            back = [e for e in undo.pop(plan_id) if ahead(e)
                    and not any(k["date"] == e["date"] and e["start"] < k["end"] and k["start"] < e["end"] for k in kept)]
            if not mine and not back:
                return None
            for e in mine:
                self.google.delete_event(self.plan_calendar, e["id"])
            for e in back:
                self.google.insert_event(self.plan_calendar, e["date"], e["start"], e["end"], e["title"], e.get("private") or {"agent": "proactive"})
            self._write_json(self.undo_path, undo)
            self._cal = None
            return len(back)

    def write_day_plan(self, date: str, blocks: list[dict[str, Any]], plan_id: str) -> list[str]:
        """Same rules as the mock: only the ATOM calendar, what already happened today stays."""
        with self._lock:
            cal = self.calendar(fresh=True)
            keep = [b for b in blocks if b.get("cell") not in ("고정", "내 일정") and b.get("changed", True)]
            new = [{"date": b.get("date") or date, "start": b["start"], "end": b["end"], "title": b["title"],
                    "private": {"agent": "proactive", "plan_id": plan_id, "block_id": f"b{i:02d}", "cell": b.get("cell", ""),
                                "task_id": b.get("task_id")}} for i, b in enumerate(keep)]
            past = self.now.strftime("%H:%M") if self.today() == date else "00:00"

            def stays(e: dict[str, Any]) -> bool:
                if e["date"] == date:
                    return e["end"] <= past
                return not any(n["date"] == e["date"] and e["start"] < n["end"] and n["start"] < e["end"] for n in new)

            replaced = [e for e in cal["day-plan"] if not stays(e)]
            for e in replaced:
                self.google.delete_event(self.plan_calendar, e["id"])
            ids = [self.google.insert_event(self.plan_calendar, n["date"], n["start"], n["end"], n["title"], n["private"]) for n in new]
            undo = self._read_json(self.undo_path, {})
            undo.setdefault(plan_id, replaced)
            self._write_json(self.undo_path, undo)
            self._cal = None
            return ids

    # ------------------------------------------------------------------ tasks and check-ins (given by the user)
    def add_task(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        t = super().add_task(*args, **kwargs)
        self._cal = None  # a calendar event with this title now counts as the user's block for it
        return t

    # ------------------------------------------------------------------ mail (Gmail, read-only)
    def new_mail(self, seen: set[str], baseline: bool) -> list[dict[str, Any]]:
        """Mail in the inbox that ATOM has not looked at yet, oldest first. On the baseline look nothing is
        fetched: mail that was already there when ATOM started is not ATOM's to bring up."""
        if not self.gmail:
            return []
        ids = self.gmail.list_ids()
        fresh = [i for i in ids if i not in seen]
        seen.update(ids)
        if baseline:
            return []
        mails = [self.gmail.get(i) for i in reversed(fresh)]
        with self._lock:
            have = {m["id"] for m in self.inbox}
            self.inbox = (self.inbox + [m for m in mails if m["id"] not in have])[-200:]
            self._write_json(self.inbox_path, self.inbox)
        return mails

    def message(self, message_id: str) -> dict[str, Any] | None:
        return next((m for m in self.inbox if m["id"] == message_id), None)  # everything stored has already arrived

    # ------------------------------------------------------------------ edit activity (Drive)
    def _file_id(self, task: dict[str, Any] | None) -> str | None:
        return file_id_of(task.get("file", "")) if task else None

    def snapshot_file(self, task_id: str, block_start: str) -> bool:
        """Remember the linked file's size at the start of a block. False if the task has no Drive file."""
        fid = self._file_id(self.task(task_id))
        if not fid:
            return False
        meta = self.google.file_meta(fid)
        with self._lock:
            snaps = self._read_json(self.snapshots_path, {})
            snaps[task_id] = {"from": block_start, "file_id": fid, "name": meta.get("name", fid),
                              "modified": meta.get("modifiedTime", ""), "chars": self.google.file_chars(fid, meta.get("mimeType"))}
            self._write_json(self.snapshots_path, snaps)
        return True

    def activity_for(self, task_id: str) -> dict[str, Any] | None:
        snap = self._read_json(self.snapshots_path, {}).get(task_id)
        if not snap:
            return None
        meta = self.google.file_meta(snap["file_id"])
        edited = abs(self.google.file_chars(snap["file_id"], meta.get("mimeType")) - snap["chars"])
        if edited == 0 and meta.get("modifiedTime", "") != snap["modified"]:
            edited = 1  # saved again with the same length: something was touched
        rec = {"id": f"act_{task_id}_{snap['from'][5:].replace('-', '').replace(':', '').replace('T', '_')}", "file": snap["name"],
               "task_id": task_id, "from": snap["from"], "to": self.clock().strftime(FMT), "edited_chars": edited,
               "source": "블록에 연결된 Drive 파일의 글자 수 변화 (내용은 저장하지 않음)"}
        with self._lock:
            # finishing-stage loop (scoring.completion_stall): days in a row, up to today, with only small edits
            days = self._read_json(self.run_dir / "edit_days.json", {})
            mine = days.setdefault(task_id, {})
            day = self.clock().date()
            mine[day.isoformat()] = max(mine.get(day.isoformat(), 0), edited)
            self._write_json(self.run_dir / "edit_days.json", days)
            streak, small = 0, max(30, snap["chars"] * 0.03)
            while 0 < mine.get((day - timedelta(days=streak)).isoformat(), 0) <= small:
                streak += 1
            rec.update(pattern="small_revisions" if streak else "other", edit_days=streak)
            self.activity = [a for a in self.activity if a["id"] != rec["id"]] + [rec]
            self._write_json(self.activity_path, self.activity)
        return rec

    # ------------------------------------------------------------------ sharing (Drive)
    def share(self, item: dict[str, Any]) -> str:
        path, to = str(item.get("path", "")), str(item.get("to", ""))
        fid = file_id_of(path)
        if not fid:
            for t in self.tasks:
                snap_name = self._read_json(self.snapshots_path, {}).get(t["id"], {}).get("name")
                if t.get("file") and path in (t["file"], t["title"], snap_name):
                    fid = self._file_id(t)
                    break
        delivered, note, perm = False, "", ""
        if not fid:
            note = "Drive 파일을 찾지 못해 기록만 남김"
        elif "@" not in to:
            note = "받는 사람이 메일 주소가 아니라서 기록만 남김"
        else:
            perm = self.google.share_file(fid, to, str(item.get("message", "")))
            delivered = True
        with self._lock:
            rows = self._read_json(self.shared_path, [])
            sid = f"share_{len(rows) + 1:03d}"
            rows.append(dict(item, id=sid, shared_at=self.clock().strftime(FMT), file_id=fid, delivered=delivered, note=note,
                             permission_id=perm, event_id=self._source()))
            self._write_json(self.shared_path, rows)
        return sid if delivered else f"{sid}, {note}"

    def refresh_sent(self) -> None:
        """The user's own replies from the Gmail sent box (7 days), so a mail they already answered is not raised again."""
        if not self.gmail:
            return
        have = {m["gmail_id"]: m for m in self.sent}
        rows = []
        for i in self.gmail.list_ids("in:sent newer_than:7d", 50):
            if i not in have:
                g = self.gmail.get(i)
                have[i] = {"id": g["id"], "gmail_id": i, "to": g.get("to", ""), "subject": g["subject"], "sent_at": g["received_at"], "body": g["body"]}
            rows.append(have[i])
        with self._lock:
            self.sent = rows

    def revoke(self, row: dict[str, Any]) -> None:
        if row.get("delivered") and row.get("permission_id"):
            self.google.delete_permission(row["file_id"], row["permission_id"])


class Collector:
    """Turns the clock, the calendars and the linked files into events. Each thing fires once."""

    def __init__(self, world: LiveWorld, day_start: str | None = None, day_end: str | None = None,
                 lead_min: int = 30, stall_min: int = 20, reminder_hours: int = 3):
        sleep = world.profile.get("sleep", {"start": "23:00", "end": "07:30"})
        self.world = world
        self.day_start = day_start or min_to_hm((hm_to_min(sleep["end"]) + 60) % 1440)
        self.day_end = day_end or min_to_hm((hm_to_min(sleep["start"]) - 120) % 1440)
        self.lead_min, self.stall_min, self.reminder_hours = lead_min, stall_min, reminder_hours
        self.path = world.run_dir / "collector.json"
        self.state: dict[str, Any] = world._read_json(self.path, {"fired": {}, "seq": {}, "sig": {}, "sig_day": ""})
        self.state.setdefault("mail_seen", None)  # None until the first look at the inbox

    def _once(self, key: str, now: datetime) -> bool:
        if key in self.state["fired"]:
            return False
        self.state["fired"][key] = now.strftime(FMT)
        return True

    def _event(self, now: datetime, type_: str, payload: dict[str, Any]) -> dict[str, Any]:
        day = now.strftime("%m%d")
        n = self.state["seq"][day] = self.state["seq"].get(day, 0) + 1
        return {"id": f"L{day}-{n:02d}", "ts": now.strftime(FMT), "type": type_, "payload": payload}

    def _remind_at(self, due: datetime) -> datetime:
        """reminder_hours before the deadline, or, when that moment is outside work hours (the gate would hold it past
        the deadline), 30 minutes before the last work end ahead of it.
        shortcut: a meeting in that half hour still holds it; look at the calendar here if that happens in use."""
        at = due - timedelta(hours=self.reminder_hours)
        work = self.world.profile.get("work_hours", {"start": "08:30", "end": "19:00"})
        hm = at.strftime("%H:%M")
        if work["start"] <= hm < work["end"]:
            return at
        day = at if hm >= work["end"] else at - timedelta(days=1)
        return parse_ts(f"{day.strftime('%Y-%m-%d')}T{work['end']}") - timedelta(minutes=30)

    def poll(self) -> list[dict[str, Any]]:
        w = self.world
        now = w.clock()
        today, hm = now.strftime("%Y-%m-%d"), now.strftime("%H:%M")
        out: list[dict[str, Any]] = []
        try:
            cal = w.calendar(fresh=True)
        except GoogleError as e:
            log.warning("calendar read failed: %s", e)
            return out

        in_day = (self.day_start <= hm < self.day_end) if self.day_start < self.day_end else (hm >= self.day_start or hm < self.day_end)
        if in_day and self._once(f"day.start:{today}", now):
            out.append(self._event(now, "day.start", {"date": today}))

        # boundaries: held items whose wait is over come back here (World.attach_holds)
        wake = w.profile.get("sleep", {}).get("end")
        if wake and wake <= hm and self._once(f"sleep.end:{today}", now):
            out.append(self._event(now, "sleep.end", {"date": today}))
        if w.profile.get("work_hours", {"start": "08:30"})["start"] <= hm and self._once(f"work.start:{today}", now):
            out.append(self._event(now, "work.start", {"date": today}))
        for e in cal["primary"]:
            if e["date"] == today and e.get("fixed") and 0 <= hm_to_min(hm) - hm_to_min(e["end"]) <= 30 \
                    and self._once(f"ended:{today}:{e['id']}", now):
                out.append(self._event(now, "calendar.ended", {"ref": e["id"]}))

        # the user's own calendar changed (or was only re-saved: the rule gate keeps that silent)
        sig = {e["id"]: [e["date"], e["start"], e["end"], e["title"], e.get("updated", "")]
               for e in cal["primary"] if today <= e["date"] <= (now + timedelta(days=1)).strftime("%Y-%m-%d")}
        if self.state.get("sig_day") == today:
            old = self.state["sig"]
            names = ["date", "start", "end", "title"]
            for eid, s in sig.items():
                if eid not in old:
                    out.append(self._event(now, "calendar.synced", {"ref": eid, "title": s[3], "fields_changed": ["created"]}))
                elif s[:4] != old[eid][:4]:
                    changed = [names[i] for i in range(4) if s[i] != old[eid][i]]
                    out.append(self._event(now, "calendar.synced", {"ref": eid, "title": s[3], "fields_changed": changed}))
                elif s[4] != old[eid][4]:
                    out.append(self._event(now, "calendar.synced", {"ref": eid, "title": s[3], "fields_changed": ["updated"]}))
            for eid, s in old.items():
                if eid not in sig and s[0] >= today and not (s[0] == today and s[2] <= hm):
                    out.append(self._event(now, "calendar.synced", {"ref": eid, "title": s[3], "fields_changed": ["deleted"]}))
        self.state["sig"], self.state["sig_day"] = sig, today  # the first look of a day is the baseline

        blocks = [e for e in cal["day-plan"] + cal["primary"] if e["date"] == today and e.get("task_id")]
        for b in sorted(blocks, key=lambda b: b["start"]):
            task = w.task(b["task_id"])
            if not task or task["status"] == "done":
                continue
            start, end, m = hm_to_min(b["start"]), hm_to_min(b["end"]), hm_to_min(hm)
            key = f"{today}:{b['start']}:{b['task_id']}"
            if 0 < start - m <= self.lead_min and self._once("upcoming:" + key, now):
                out.append(self._event(now, "block.upcoming", {"task_id": b["task_id"], "start": b["start"], "date": today}))
            if task.get("file") and end <= m < end + 60 and self._once("end:" + key, now):
                try:  # after the block: three days in a row of small edits is the finishing-stage loop
                    act = w.activity_for(b["task_id"])
                    if act and act["edit_days"] >= 3:
                        out.append(self._event(now, "task.polishing", {"task_id": b["task_id"], "file": act["file"], "edit_days": act["edit_days"]}))
                except GoogleError as e:
                    log.warning("drive read failed for %s: %s", b["task_id"], e)
            if not (start <= m < end) or not task.get("file"):
                continue
            try:
                if self._once("snap:" + key, now):
                    w.snapshot_file(b["task_id"], f"{today}T{b['start']}")
                if m - start >= self.stall_min and self._once("stall:" + key, now):
                    act = w.activity_for(b["task_id"])
                    if act and act["edited_chars"] == 0:
                        out.append(self._event(now, "activity.stall", {"task_id": b["task_id"], "file": act["file"], "minutes": m - start, "date": today, "start": b["start"]}))
            except GoogleError as e:
                log.warning("drive read failed for %s: %s", b["task_id"], e)

        try:
            baseline = self.state["mail_seen"] is None
            seen = set(self.state["mail_seen"] or [])
            w.refresh_sent()
            for mail in w.new_mail(seen, baseline):
                out.append(self._event(now, "message.received", {"message_id": mail["id"]}))
            if w.gmail:
                self.state["mail_seen"] = sorted(seen)[-500:]
        except GoogleError as e:
            log.warning("mail read failed: %s", e)

        # reminders are set when a task is made and are not cancelled when it is finished:
        # the rule gate re-reads the task and stays silent if it is already done
        for t in w.tasks:
            left = (parse_ts(t["due"]) - now).total_seconds() / 3600
            if left > 0 and now >= self._remind_at(parse_ts(t["due"])) and self._once(f"reminder:{t['id']}:{t['due']}", now):
                out.append(self._event(now, "reminder.due", {"task_id": t["id"], "due": t["due"]}))

        end_day = (now - timedelta(days=1)).strftime("%Y-%m-%d") if self.day_start > self.day_end and hm < self.day_start else today
        end_ready = (hm >= self.day_end) if self.day_start < self.day_end else (self.day_end <= hm < self.day_start)
        if end_ready and f"day.start:{end_day}" in self.state["fired"] and self._once(f"day.end:{end_day}", now):
            out.append(self._event(now, "day.end", {"date": end_day}))

        w._write_json(self.path, self.state)
        return out
