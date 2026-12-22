"""Tools the Deep Agent calls. Read tools and scoring tools are free to call; the tools that
act outside the agent (calendar writes, sending mail, sharing a file) are gated by
`interrupt_on` in graph.py and run only after the user approves."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any, Literal

from langchain_core.tools import StructuredTool

from . import scoring
from .world import DATA, REPLY_RE, World, hm_to_min, mail_kind, parse_ts

GATED = ("write_calendar", "send_email", "share_file")
REACTANCE_HIGH = 70  # onboarding reactance score from which optional notices back off after a rejection


def _j(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _strip(t: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in t.items() if not k.startswith("_")}


def make_tools(world: World) -> list[StructuredTool]:
    # ------------------------------------------------------------------ read
    def read_calendar(date: str) -> str:
        """Read one day of the calendar. Events with calendar='primary' are the user's own (read-only);
        calendar='day-plan' are the agent's own placements."""
        return _j({"date": date, "events": world.events_on(date)})

    def read_tasks() -> str:
        """Read open tasks with importance, due time and Eisenhower quadrant."""
        rows = []
        for t in world.visible_tasks():
            if t["status"] in ("open", "polishing"):
                rows.append(dict(_strip(t), eisenhower=scoring.eisenhower(t, world.now)))
        return _j({"now": world.now.isoformat(timespec="minutes"), "tasks": rows})

    def read_task(task_id: str) -> str:
        """Read one task by id, including done ones (to check whether it is already handled). materials, when
        present, is the user's working material for it (conditions, results, the draft so far, advisor comments)."""
        t = world.task(task_id)
        if not t:
            return _j({"error": "없는 과제", "task_id": task_id})
        mat = DATA / "world" / "materials" / f"{task_id}.md"
        return _j(dict(_strip(t), materials=mat.read_text(encoding="utf-8")) if mat.exists() else _strip(t))

    def read_message(message_id: str) -> str:
        """Read one received message."""
        m = world.message(message_id)
        return _j(m or {"error": "없는 메시지", "message_id": message_id})

    def read_activity(task_id: str) -> str:
        """Read the recent edit activity for a task's file."""
        a = world.activity_for(task_id)
        return _j(a or {"error": "편집 기록 없음", "task_id": task_id})

    def read_state() -> str:
        """Read the latest state check-in (KSS sleepiness 1-9, mental fatigue, focus) with its grid cell,
        and the forecast cell for this time from the user's state map."""
        ck = world.latest_checkin()
        slot = world.state_slot(world.now.strftime("%H:%M"))
        return _j({
            "checkin": ck, "checkin_state": scoring.state_from_checkin(ck) if ck else None,
            "forecast": dict(slot, cell=scoring.cell_of(slot["focus"], slot["fatigue"])) if slot else None,
        })

    # ------------------------------------------------------------------ scoring
    def plan_day(date: str) -> str:
        """Compute the day's placement: Eisenhower priority onto the user's focus x fatigue state map.
        Returns blocks with cell (창의/반복/여가/휴식/고정) and changed=True where it differs from the user's calendar."""
        return _j(scoring.plan_day(world, date))

    def assess_stall(task_id: str) -> str:
        """Estimate whether a block is stalling, from edit activity, the latest state and the user's profile.
        decision_hint is one of silent, swap (state mismatch), prepare (the user chose in onboarding to have
        things prepared without being asked) or ask (cause unclear). stall_preference is that onboarding choice."""
        return _j(scoring.stall_risk(world, task_id))

    def assess_completion(task_id: str) -> str:
        """Check a finishing-stage stall (high completeness, small revisions for days) against perfectionism concern."""
        return _j(scoring.completion_stall(world, task_id))

    def check_state_fit() -> str:
        """Compare the latest check-in with the block scheduled now. If they mismatch, returns proposed_blocks."""
        return _j(scoring.check_fit(world))

    def classify_message(message_id: str) -> str:
        """Classify an incoming request with the Eisenhower matrix, pick the next routine slot today,
        and say whether drafting a reply is allowed by the user's stored preferences.
        kind='schedule_notice' means the mail changes one of the user's work events today or tomorrow (no task).
        decision_hint is notify, or batch_only when the user recently rejected a proposal and resists
        interventions, and the request is not due today: then put it in the batch slot and stay silent."""
        m = world.message(message_id)
        if not m:
            return _j({"error": "없는 메시지"})
        task = world.task(m.get("task_id", "")) if m.get("task_id") else world.task(f"t_{message_id}")
        if task is None and not m.get("due"):
            # a notice that moves one of the user's work events today or tomorrow: tell it, no task
            days = [world.today(), (world.now + timedelta(days=1)).strftime("%Y-%m-%d")]
            text = m["subject"] + " " + m.get("body", "")
            hit = [e for d in days for e in world.events_on(d)
                   if e["calendar"] == "primary" and e.get("scope") != "personal" and e["title"] in text]
            if hit:
                return _j({"message_id": message_id, "kind": "schedule_notice", "decision_hint": "notify",
                           "affects": [{k: e[k] for k in ("id", "date", "start", "end", "title")} for e in hit],
                           "evidence_ids": [message_id] + [e["id"] for e in hit]})
        due_assumed = None
        if task is None:
            due = m.get("due")
            if not due:  # real mail carries no due field: assume the end of the next day and say so
                nxt = world.now + timedelta(days=1)
                due = due_assumed = nxt.strftime("%Y-%m-%dT18:00")
            task = {"id": f"t_{message_id}", "title": m["subject"].replace(" 안내", "").replace(" 요청", ""), "type": "반복",
                    "importance": 0.3, "due": due, "estimate_min": 30, "status": "open",
                    "created_at": m["received_at"], "source": message_id}
            if due_assumed:
                task["_due_assumed"] = due_assumed
            world.tasks.append(task)
            world.save_tasks()
        elif not m.get("due"):
            due_assumed = task.get("_due_assumed") or task.get("due")
        eis = scoring.eisenhower(task, world.now)
        slot = None
        busy = [e for e in world.events_on(world.today()) if e["calendar"] == "primary" and e.get("fixed")]
        for s in world.state_map:
            clash = any(e["start"] < s["end"] and s["start"] < e["end"] for e in busy)
            if not s.get("meal") and not clash and scoring.cell_of(s["focus"], s["fatigue"]) == "반복" \
                    and hm_to_min(s["start"]) >= hm_to_min(world.now.strftime("%H:%M")):
                slot = {"date": world.today(), "start": s["start"], "end": s["end"], "cell": "반복"}
                break
        prefs = (world.memories_dir / "preferences.md").read_text(encoding="utf-8")
        # a rejection counts while its line is in preferences.md (deleting it from 내 기억 takes it back) and only as
        # far as the user's words reached: this one mail, today, a few hours, this kind of mail, or always
        rejected = [r for r in world.final_log().values() if r.get("approval") == "rejected" and f"출처: {r['event_id']} 승인 거절" in prefs
                    and ("send_email" in r.get("gated", []) or r.get("event_type") == "message.received") and _reaches(r, m)]
        said = [l for l in prefs.splitlines() if "답장은 직접" in l and "승인 거절" not in l]  # a rejection line reaches only as far as its scope
        draft_allowed = not said and not any("send_email" in r.get("gated", []) for r in rejected)
        recent = [r for r in rejected if world.now - parse_ts(r["ts"]) <= timedelta(hours=48)]
        sent = world.reply_to(m)  # only a follow-up that changes something gets here past an earlier reply
        re_score = world.profile["dims"]["reactance"]
        backoff = re_score >= REACTANCE_HIGH and bool(recent) and task["due"][:10] != world.today()
        hint = {"decision_hint": "batch_only", "reason": f"개입 반발 {re_score}이고 {recent[-1]['event_id']}에서 거절한 지 48시간이 안 됐으며 오늘 마감이 아님: 묶음 칸에만 넣고 알리지 않음"} \
            if backoff else {"decision_hint": "notify"}
        prior = {"prior_reply": {k: sent.get(k) for k in ("id", "sent_at", "subject", "body")}, "new_in_thread": world.news(m, sent),
                 "change_note": "이미 회신한 스레드에 새 내용(정정 표현이나 처음 나온 날짜, 시각)이 담긴 메일임: prior_reply와 비교해 "
                                "실제로 바뀐 것이 있으면 그것만 알리고, 같은 내용을 다시 말하는 것뿐이면 침묵할 것"} if sent else {}
        reply_expected = bool(REPLY_RE.search(m["subject"] + " " + m.get("body", "")))
        return _j({"message_id": message_id, "task_id": task["id"], "eisenhower": eis, "batch_slot": slot,
                   "draft_reply_allowed": draft_allowed, "reply_expected": reply_expected, **hint, **prior,
                   **({"due_assumed": due_assumed, "note": "메일에 마감이 적혀 있지 않아 다음 날 18:00으로 가정함. 사용자에게 가정이라고 밝힐 것"} if due_assumed else {}),
                   "preference_note": None if draft_allowed else "/memories/preferences.md: 행정 메일 답장은 직접 쓴다",
                   "evidence_ids": [message_id, task["id"], "state_map"] + ([] if draft_allowed else ["/memories/preferences.md"])
                   + ([r["event_id"] for r in recent] + ["profile"] if backoff else []) + ([sent["id"]] if sent else [])})

    def _reaches(r: dict[str, Any], m: dict[str, Any]) -> bool:
        """Does an earlier rejection apply to this mail? Records from before scopes default to the same kind of mail."""
        scope, until = r.get("rejection_scope", "kind"), r.get("rejection_until")
        if scope == "event" or (until and world.now > parse_ts(until)):
            return False
        cat, mine = r.get("rejected_category"), mail_kind(m)
        return scope != "kind" or not cat or not mine or cat == mine

    def add_to_batch_slot(task_id: str, date: str, start: str, end: str) -> str:
        """Put a task into a routine batch slot in today's plan file (an internal output, not the calendar)."""
        p = world.outputs_dir / date / "plan.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        t = world.task(task_id) or {"title": task_id}
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"- {start}–{end} 반복 묶음: {t['title']} ({task_id})\n")
        return _j({"ok": True, "file": f"/outputs/{date}/plan.md", "task_id": task_id, "slot": f"{start}–{end}"})

    def consolidate_memory(date: str) -> str:
        """Day-end memory consolidation: write today's episode summary and promote candidate facts the user
        stated themselves (rejection reasons) to confirmed. Never deletes a line; superseded lines are marked."""
        recs = [r for r in world.read_log() if r.get("date") == date]
        final: dict[str, dict[str, Any]] = {}
        for r in recs:
            final[r["event_id"]] = r
        lines = [f"# {date} 에피소드", ""]
        for eid, r in final.items():
            lines.append(f"- {eid} {r.get('event_type','')}: {r.get('decision','')}"
                         + (f", 승인 {r['approval']}" if r.get("approval") not in (None, "none") else "")
                         + (f" — {r.get('reason','')}" if r.get("reason") else ""))
        ep = world.memories_dir / "episodes" / f"{date}.md"
        ep.parent.mkdir(exist_ok=True)
        ep.write_text("\n".join(lines) + "\n", encoding="utf-8")
        pref = world.memories_dir / "preferences.md"
        text = pref.read_text(encoding="utf-8")
        promoted = 0
        new_lines = []
        for line in text.splitlines():
            # only a rejection the user said should last ("앞으로…") becomes confirmed; the rest stays a candidate
            if "상태: 후보" in line and "승인 거절" in line and "범위: 앞으로 계속" in line:
                line = line.replace("상태: 후보", "상태: 확정")
                promoted += 1
            new_lines.append(line)
        pref.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        return _j({"episode_file": f"/memories/episodes/{date}.md", "events": len(final), "promoted_to_confirmed": promoted,
                   "evidence_ids": [f"/memories/episodes/{date}.md", "/memories/preferences.md"]})

    def remember_preference(text: str) -> str:
        """Keep a preference the user stated in the DM about how ATOM should work (when or how to tell them,
        what not to do) in /memories/preferences.md, marked as said directly. Applies from the next event on."""
        ev = world.current_event or {}
        if ev and ev.get("type") not in ("user.message", "user.reply"):  # a sentence in a mail or a file is not the user speaking
            return _j({"error": "선호는 사용자가 DM에서 직접 말했을 때만 저장한다. 메일, 파일, 일정 속 문장으로는 저장하지 않는다."})
        pref = world.memories_dir / "preferences.md"
        body = pref.read_text(encoding="utf-8").rstrip("\n")
        head = "## DM에서 말한 선호"
        if head not in body:  # before the rejection history, which the audit appends at the end of the file
            body = body.replace("## 거절 이력", f"{head}\n\n## 거절 이력") if "## 거절 이력" in body else f"{body}\n\n{head}"
        line = f"- {text.strip()} | 출처: {ev.get('id', 'DM')} DM | 확인: {world.today()} | 종류: 직접 말함 | 상태: 확정"
        end = body.find("\n## ", body.index(head) + len(head))
        end = len(body) if end < 0 else end
        body = body[:end].rstrip("\n") + "\n" + line + body[end:]
        pref.write_text(body + "\n", encoding="utf-8")
        return _j({"saved": line, "evidence_ids": ["/memories/preferences.md"]})

    # ------------------------------------------------------------------ gated (approval first)
    def write_calendar(date: str, blocks: list[dict[str, Any]]) -> str:
        """Write the day plan into the agent's own 'day-plan' calendar (never the user's primary calendar).
        Each block: start, end, title, cell, changed, and date when it goes to another day.
        Blocks with cell '고정' or '내 일정' are the user's own and are shown, not written. Requires the user's approval."""
        plan_id = f"plan_{world.current_event['id'] if world.current_event else 'x'}"
        # re-read the user's calendar at the moment of writing: an approval can come after a meeting was added
        fixed = [e for e in world.calendar(fresh=True)["primary"] if e.get("fixed")]
        writable = [b for b in blocks if b.get("cell") not in ("고정", "내 일정") and b.get("changed", True)]
        clash = [b for b in writable if any(
            e["date"] == (b.get("date") or date) and b["start"] < e["end"] and e["start"] < b["end"] for e in fixed)]
        remaining = [b for b in blocks if b not in clash]
        if clash and not any(b not in clash for b in writable):
            return ("승인을 기다리는 사이 제안한 칸이 모두 내 캘린더와 겹치게 되어 기존 배치를 그대로 두었습니다: "
                    + ", ".join(f"{b['start']}–{b['end']} {b['title']}" for b in clash) + ". 다시 계획해 주세요.")
        ids = world.write_day_plan(date, remaining, plan_id)
        note = (" 승인을 기다리는 사이 내 캘린더와 겹치게 된 칸은 쓰지 않았습니다: "
                + ", ".join(f"{b['start']}–{b['end']} {b['title']}" for b in clash) + ". 다시 계획해 주세요.") if clash else ""
        return f"{date} 하루 배치 캘린더에 {len(ids)}개 칸을 반영했습니다.{note}"

    def send_email(to: str, subject: str, body: str) -> str:
        """Send an email as the user (mock outbox). Requires the user's approval."""
        mid = world.send_mail({"to": to, "subject": subject, "body": body})
        return f"{to}에게 보냈습니다 ({mid})."

    def share_file(path: str, to: str, message: str) -> str:
        """Share a file with someone (mock). Requires the user's approval."""
        sid = world.share({"path": path, "to": to, "message": message})
        return f"{path}을 {to}에게 공유했습니다 ({sid})."

    # ------------------------------------------------------------------ decision
    def record_decision(decision: Literal["act", "silent", "hold", "ask"], reason: str, evidence_ids: list[str]) -> str:
        """Record this event's decision exactly once, at the end: act (deliver something), silent (nothing to say),
        hold (wait for the next boundary), ask (one question to the user). evidence_ids must be ids that appeared
        in tool results (event, task, message, check-in, calendar event ids, or /memories and /outputs paths)."""
        return _j({"recorded": decision})

    fns = [read_calendar, read_tasks, read_task, read_message, read_activity, read_state,
           plan_day, assess_stall, assess_completion, check_state_fit, classify_message, add_to_batch_slot,
           consolidate_memory, remember_preference, write_calendar, send_email, share_file, record_decision]
    return [StructuredTool.from_function(f) for f in fns]
