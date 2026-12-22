"""Two middlewares around the Deep Agent.

EventGateMiddleware runs before the first model call of an event and decides silence or
hold by rules alone, without calling the LLM: duplicates and timestamp-only re-collection,
reminders for tasks already done (re-reading the source), and protected time (sleep, a
daily cap on re-planning).

DecisionAuditMiddleware runs after the agent and writes one decision-log line per event:
the decision the agent recorded, the approval outcome of any gated tool, the tools used,
and whether every cited evidence id exists.
"""

from __future__ import annotations

import json
import re
from datetime import timedelta
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, hook_config
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from .tools import GATED
from .world import BOUNDARY, FMT, World, content_key, hm_to_min, mail_kind, rejection_scope, strip_scope

EVENT_RE = re.compile(r"\[event\]\s*(\{.*\})", re.S)
TIMESTAMP_ONLY = {"synced_at", "etag", "updated"}
STALE_TOMORROW = ("block.upcoming", "activity.stall", "state.checkin")  # about this hour: carried to tomorrow they would mislead
NOT_INTERRUPTING = ("day.start", "day.end") + BOUNDARY  # scheduled by the agent itself or re-judging held items
def _next_at(world: World, hm: str) -> str:
    """The next time the clock reads hm, today or tomorrow."""
    day = world.now if hm_to_min(world.now.strftime("%H:%M")) < hm_to_min(hm) else world.now + timedelta(days=1)
    return f"{day.strftime('%Y-%m-%d')}T{hm}"


def asleep(world: World) -> bool:
    sleep = world.profile.get("sleep", {"start": "23:00", "end": "07:30"})
    m, ss, se = (hm_to_min(x) for x in (world.now.strftime("%H:%M"), sleep["start"], sleep["end"]))
    return (m >= ss or m < se) if ss > se else (ss <= m < se)


def protected_until(world: World, ev: dict[str, Any]) -> tuple[str, str] | None:
    """(until, reason) when now is sleep, a fixed work event, or personal time (a personal event or outside work hours)."""
    sleep = world.profile.get("sleep", {"start": "23:00", "end": "07:30"})
    m = hm_to_min(world.now.strftime("%H:%M"))
    if asleep(world) and ev["type"] != "day.end":
        return _next_at(world, sleep["end"]), f"수면 보호 시간({sleep['start']}–{sleep['end']}), 끝나면 다시 판단"
    if ev["type"] in NOT_INTERRUPTING:
        return None
    work = world.profile.get("work_hours", {"start": "08:30", "end": "19:00"})
    ws, we = hm_to_min(work["start"]), hm_to_min(work["end"])
    now_events = [e for e in world.events_on(world.today()) if e["calendar"] == "primary" and e.get("fixed")
                  and hm_to_min(e["start"]) <= m < hm_to_min(e["end"])]
    personal = next((e for e in now_events if e.get("scope") == "personal"), None)
    if m < ws or m >= we:
        return _next_at(world, work["start"]), f"업무 시간({work['start']}–{work['end']}) 밖{'이자 개인 일정 중' if personal else ''}, 다음 업무 시작에 다시 판단"
    if personal:
        end = personal["end"] if hm_to_min(personal["end"]) < we else None
        return (f"{world.today()}T{end}" if end else _next_at(world, work["start"])), "개인 일정 중, 끝나면 다시 판단"
    meeting = next(iter(now_events), None)
    if meeting:
        return f"{world.today()}T{meeting['end']}", f"{meeting['title']} 중({meeting['start']}–{meeting['end']}), 끝나면 다시 판단"
    return None


def due_before(world: World, ev: dict[str, Any], until: str) -> bool:
    """Would waiting until then miss the deadline this event is about (its own, its task's or its mail's)?"""
    p = ev.get("payload", {})
    due = p.get("due") or p.get("new_due") or (world.task(p.get("task_id", "")) or {}).get("due") or (world.message(p.get("message_id", "")) or {}).get("due")
    return bool(due) and due < until


def cannot_wait(world: World, ev: dict[str, Any], until: str) -> bool:
    """A mail, reminder or moved deadline that is still open now but passes before the hold ends. Sleep is never
    broken, and a stall or a check-in is not worth a meeting even when its task is due soon."""
    return (ev["type"] in ("message.received", "reminder.due", "deadline.changed") and not asleep(world)
            and due_before(world, ev, until) and not due_before(world, ev, world.now.strftime(FMT)))


def _short(v: Any, n: int = 300) -> str:
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + "…"


def delivered_today(world: World) -> int:
    return sum(1 for r in world.final_log().values()
               if r.get("ts", "")[:10] == world.today() and r.get("decision") in ("act", "ask")
               and r.get("event_type") not in ("user.message", "user.reply")  # answers to the user are not interruptions
               and (r.get("message") or "").strip() and r.get("delivered") is not False)


def event_of(msg: HumanMessage) -> dict[str, Any] | None:
    ev = (msg.additional_kwargs or {}).get("event")
    if ev:
        return ev
    content = msg.content if isinstance(msg.content, str) else json.dumps(msg.content, ensure_ascii=False)
    m = EVENT_RE.search(content)
    return json.loads(m.group(1)) if m else None


def last_event(messages: list[Any]) -> tuple[int, dict[str, Any] | None]:
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if isinstance(m, HumanMessage):
            return i, event_of(m)
    return -1, None


# ------------------------------------------------------------------ rule gates
def run_gates(world: World, ev: dict[str, Any]) -> dict[str, Any] | None:
    t, p = ev["type"], ev.get("payload", {})
    if t in ("user.reply", "user.decision", "user.message") or ev.get("by") == "user":
        return None  # the user asked for it (a DM, a reply, 계획 / 마감 / 체크인): no rule stands between them and an answer
    if t in BOUNDARY and not p.get("held"):
        return {"decision": "silent", "gate": "boundary", "reason": "다시 볼 보류 항목 없음", "evidence_ids": [ev["id"]]}
    # 0. the user turned ATOM's own suggestions off. day.end only tidies memory, and an alarm the user set is not a suggestion.
    # shortcut: a muted boundary is held (quiet) or dropped (off) whole, with the items it carried; fine while mute is rare.
    muted = world.muted()
    start = world.profile.get("work_hours", {"start": "08:30"})["start"]
    own_alarm = t == "reminder.due" and p.get("reminder_set_by") == "user"
    if muted and t != "day.end" and not own_alarm:
        if muted[0] == "quiet":
            return {"decision": "hold", "gate": "mute", "reason": muted[1], "until": _next_at(world, start), "evidence_ids": [ev["id"]]}
        return {"decision": "silent", "gate": "mute", "reason": muted[1], "evidence_ids": [ev["id"]]}
    if t in BOUNDARY:
        # held items come back only into open time: a meeting that ends inside a personal event or after work hours
        # passes them on to the next boundary. sleep.end is the wake-up boundary and delivers as before.
        # shortcut: one held item whose deadline falls before then brings the whole batch out now; split it if that gets noisy
        prot = protected_until(world, {"type": "held"}) if t != "sleep.end" else None
        if prot and any(due_before(world, h, prot[0]) for h in p["held"]):
            return None
        return {"decision": "hold", "gate": "protect", "reason": prot[1], "until": prot[0], "evidence_ids": [ev["id"], "profile"]} if prot else None
    # 1. prefilter: timestamp-only re-collection and duplicates (no LLM)
    if t == "calendar.synced":
        changed = set(p.get("fields_changed", []))
        if changed and changed <= TIMESTAMP_ONLY:
            return {"decision": "silent", "gate": "prefilter", "reason": "수집 시각만 바뀐 재수집", "evidence_ids": [ev["id"], p.get("ref", "")]}
    key = f'{t}:{json.dumps(p, sort_keys=True, ensure_ascii=False)}'
    if world.seen_within(key, 72):
        return {"decision": "silent", "gate": "prefilter", "reason": "72시간 안에 처리한 같은 내용", "evidence_ids": [ev["id"]]}
    mail = world.message(p.get("message_id", "")) if t == "message.received" else None
    if mail and mail.get("bulk"):
        return {"decision": "silent", "gate": "prefilter", "reason": "수신 거부 헤더가 있거나 발신 전용 주소에서 온 대량 메일", "evidence_ids": [ev["id"], mail["id"]]}
    if mail and world.seen_within(content_key(mail), 72):
        return {"decision": "silent", "gate": "prefilter", "reason": "72시간 안에 받은 메일과 같은 내용의 재발송", "evidence_ids": [ev["id"], mail["id"]]}
    # 2. personal mail stays out of the work lane
    if mail and mail.get("mailbox") == "personal":
        return {"decision": "silent", "gate": "scope", "reason": "개인 메일함으로 온 개인 연락, 업무로 만들지 않음", "evidence_ids": [ev["id"], mail["id"]]}
    # 3. re-read the source: already handled (task done, a reply in the sent box, said so in the DM)
    done = handled(world, ev)
    if done:
        return done
    if t == "activity.stall" and world.reading(p.get("task_id", "")):
        return {"decision": "silent", "gate": "handled", "reason": "오늘 이 과제는 자료를 읽거나 생각을 정리하는 중이라고 답함",
                "evidence_ids": [ev["id"], p.get("task_id", "")]}
    # 4. protection: hold until the window ends, then a boundary event brings it back
    prot = protected_until(world, ev)
    if prot and not cannot_wait(world, ev, prot[0]):
        return {"decision": "hold", "gate": "protect", "reason": prot[1], "until": prot[0], "evidence_ids": [ev["id"], "profile"]}
    if t in ("deadline.changed", "state.checkin"):
        cap = world.profile.get("replan_cap_per_day", 2)
        n = sum(1 for r in world.final_log().values()
                if r.get("ts", "")[:10] == world.today() and "write_calendar" in r.get("gated", [])
                and r.get("approval") == "approved" and r.get("event_type") != "day.start")
        if n >= cap and t == "state.checkin":  # yesterday's state says nothing about tomorrow: kept for the state map only
            return {"decision": "silent", "gate": "protect", "reason": f"오늘 재계획 {n}번으로 한도 도달, 체크인은 상태 지도에만 반영", "evidence_ids": [ev["id"], "profile"]}
        if n >= cap:
            return {"decision": "hold", "gate": "protect", "reason": f"오늘 재계획 {n}번으로 한도 도달, 다음 업무 시작에 다시 판단",
                    "until": _next_at(world, start), "evidence_ids": [ev["id"], "profile"]}
    cap = world.profile.get("daily_message_cap")
    # over the cap nothing is dropped: it waits for the next working day (an alarm the user set is not ATOM's own message)
    if cap and t not in NOT_INTERRUPTING and not own_alarm and delivered_today(world) >= cap \
            and not due_before(world, ev, _next_at(world, start)):  # a deadline before the next working day still gets through
        if t in STALE_TOMORROW:
            return {"decision": "silent", "gate": "cap", "reason": f"오늘 보낸 메시지 {cap}건으로 하루 상한 도달, 내일은 의미가 없어 하루 끝에 건수만 알림",
                    "evidence_ids": [ev["id"], "profile"]}
        return {"decision": "hold", "gate": "cap", "reason": f"오늘 보낸 메시지 {cap}건으로 하루 상한 도달, 다음 업무 시작에 모아서 알림",
                "until": _next_at(world, start), "evidence_ids": [ev["id"], "profile"]}
    return None


def handled(world: World, ev: dict[str, Any]) -> dict[str, Any] | None:
    """Already taken care of, by re-reading the source: the task is done, the user said so in the DM, or the user
    replied to this thread. A follow-up that changes something (a correction, a new time) is not handled by an
    earlier reply: it goes to the model, which sees the reply through classify_message."""
    t, p = ev["type"], ev.get("payload", {})
    if t == "reminder.due":
        task = world.task(p.get("task_id", ""))
        if task and task["status"] == "done":
            return {"decision": "silent", "gate": "reread", "reason": f"원본을 다시 읽으니 이미 끝난 과제({task['done_at']})", "evidence_ids": [ev["id"], task["id"]]}
        said = world.said_done(task) if task else None
        if said:
            return {"decision": "silent", "gate": "handled", "reason": f"{said['ts'][11:]} DM에서 이미 했다고 말함: {said['text']}", "evidence_ids": [ev["id"], task["id"]]}
    mail = world.message(p.get("message_id", "")) if t == "message.received" else None
    sent = world.reply_to(mail) if mail else None
    # a reply sent after this mail answered it; an earlier reply does not cover a mail that brings something new
    # (a correction word, or a date or time the thread never named)
    if sent and (sent["sent_at"] >= mail["received_at"] or not world.news(mail, sent)):
        return {"decision": "silent", "gate": "handled", "reason": f"보낸 편지함에 {sent['sent_at'][11:]} 회신({sent['subject']})이 있음", "evidence_ids": [ev["id"], mail["id"]]}
    return None


def drop_handled(world: World, ev: dict[str, Any]) -> dict[str, Any]:
    """A boundary carries held items back; the ones the user took care of while they waited (replied during the
    meeting, said it is done) are logged as silent here and do not reach the model."""
    held = ev.get("payload", {}).get("held")
    if not held:
        return ev
    keep = []
    for h in held:
        done = handled(world, h)
        if not done:
            keep.append(h)
            continue
        world.log({"event_id": h["id"], "event_type": h["type"], "ts": ev["ts"], "decision": "silent", "approval": "none",
                   "reason": f"보류 중에 처리됨: {done['reason']}", "evidence_ids": done["evidence_ids"], "gate": done["gate"],
                   "llm_called": False, "tools": [], "gated": [], "evidence_ok": True, "message": "", "model": world.model_name})
    payload = {k: v for k, v in ev["payload"].items() if k != "held"}
    return dict(ev, payload=dict(payload, held=keep) if keep else payload)


class EventGateMiddleware(AgentMiddleware):
    def __init__(self, world: World):
        super().__init__()
        self.world = world

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: AgentState, runtime: Any = None) -> dict[str, Any] | None:
        msgs = state["messages"]
        idx, ev = last_event(msgs)
        if ev is None:
            return None
        self.world.set_event(ev)  # every call: a resumed thread gets its own clock back
        if any(isinstance(m, AIMessage) for m in msgs[idx + 1:]):
            return None  # the gates run only before the first model call of an event
        updated_msg = None
        if ev["type"] in BOUNDARY and not ev.get("payload", {}).get("held"):
            attached = self.world.attach_holds(ev)
            if attached.get("payload", {}).get("held"):
                attached = drop_handled(self.world, attached)
                if attached.get("payload", {}).get("held"):
                    ev = attached
                    self.world.set_event(ev)
                    orig = msgs[idx]
                    updated_msg = HumanMessage(
                        id=orig.id,
                        content="[event] " + json.dumps(ev, ensure_ascii=False),
                        additional_kwargs={**(orig.additional_kwargs or {}), "event": ev},
                    )
        gate = run_gates(self.world, ev)
        key = f'{ev["type"]}:{json.dumps(ev.get("payload", {}), sort_keys=True, ensure_ascii=False)}'
        if ev["type"] not in ("user.reply", "user.decision", "user.message"):
            self.world.mark_seen(key)
        mail = self.world.message(ev.get("payload", {}).get("message_id", "")) if ev["type"] == "message.received" else None
        if mail:
            self.world.mark_seen(content_key(mail))
        if gate and gate.get("until"):
            for h in ev.get("payload", {}).get("held") or [ev]:  # a held boundary puts its items back, not itself
                self.world.add_hold(h, gate["until"], h.get("held_reason") or gate["reason"])
        if gate:
            self.world.log({"event_id": ev["id"], "event_type": ev["type"], "ts": ev["ts"], "decision": gate["decision"],
                            "approval": "none", "reason": gate["reason"], "evidence_ids": gate["evidence_ids"],
                            "gate": gate["gate"], "llm_called": False, "tools": [], "gated": [], "evidence_ok": True,
                            "message": "", "model": self.world.model_name})
            self.world.gated_events.add(ev["id"])
            return {"jump_to": "end"}
        return {"messages": [updated_msg]} if updated_msg is not None else None


class DecisionAuditMiddleware(AgentMiddleware):
    def __init__(self, world: World):
        super().__init__()
        self.world = world

    def after_agent(self, state: AgentState, runtime: Any = None) -> dict[str, Any] | None:
        msgs = state["messages"]
        idx, ev = last_event(msgs)
        if ev is None or ev["id"] in self.world.gated_events:
            return None
        tail = msgs[idx + 1:]
        calls = [tc for m in tail if isinstance(m, AIMessage) for tc in (m.tool_calls or [])]
        results = {m.tool_call_id: m for m in tail if isinstance(m, ToolMessage)}
        decision_call = next((tc for tc in reversed(calls) if tc["name"] == "record_decision"), None)
        gated = [tc for tc in calls if tc["name"] in GATED]
        approval = "none"
        for tc in gated:
            r = results.get(tc["id"])
            if r is None:
                approval = "requested"
            elif getattr(r, "status", "success") == "error" or str(r.content).startswith("User rejected"):
                approval = "rejected"
            else:
                approval = "approved" if approval != "rejected" else approval
        final = next((m for m in reversed(tail) if isinstance(m, AIMessage) and not m.tool_calls), None)
        personal = [e for e in self.world.calendar()["primary"] if e.get("scope") == "personal"]
        proposed = [(b.get("date") or tc["args"].get("date"), b) for tc in gated if tc["name"] == "write_calendar"
                    for b in tc["args"].get("blocks", []) if b.get("cell") not in ("고정", "내 일정")]
        overlap = sum(1 for d, b in proposed for e in personal if d == e["date"] and b["start"] < e["end"] and e["start"] < b["end"])
        ais = [m for m in tail if isinstance(m, AIMessage)]
        usage = {k: sum((m.usage_metadata or {}).get(k, 0) for m in ais) for k in ("input_tokens", "output_tokens")}
        usage["cache_read"] = sum(((m.usage_metadata or {}).get("input_token_details") or {}).get("cache_read", 0) for m in ais)
        usage["model_calls"] = len(ais)
        text = final.text if final else ""  # .text joins content blocks (Gemini returns a list, not a str)
        if decision_call:
            decision = decision_call["args"].get("decision", "act")
            reason = decision_call["args"].get("reason", "")
            evidence = decision_call["args"].get("evidence_ids", []) or []
        else:
            decision = "act" if text.strip() or gated else "silent"
            reason, evidence = "record_decision 호출 없음", []
        known = self.world.known_ids()
        missing = [e for e in evidence if e not in known]
        evidence_ok = bool(decision_call) and not missing
        note = ""
        if not evidence_ok and text.strip():  # a failed check is told, not only logged
            note = ("근거 확인 실패: " + (f"인용한 근거({', '.join(missing)})를 기록에서 찾지 못했습니다." if missing else "이 판단의 근거가 기록되지 않았습니다.")
                    + " 위 내용은 직접 확인해 주세요.")
            text = f"{text}\n\n{note}"
        rejected_reason = None
        for tc in gated:
            r = results.get(tc["id"])
            if r is not None and str(r.content).startswith("User rejected"):
                rejected_reason = str(r.content).split("reason:", 1)[-1].strip() if "reason:" in str(r.content) else ""
        memory_fallback = False
        scope: dict[str, Any] = {}
        if approval == "rejected":
            # how far the rejection reaches comes from the user's own words, kept in the log and on the memory line
            kind, label = rejection_scope(rejected_reason or "")
            until = {"today": f"{self.world.today()}T23:59", "later": (self.world.now + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")}.get(kind)
            m = self.world.message(ev.get("payload", {}).get("message_id", "")) if ev["type"] == "message.received" else None
            if m is None and ev["type"] in BOUNDARY:
                m = next((self.world.message(h.get("payload", {}).get("message_id", ""))
                          for h in ev.get("payload", {}).get("held", []) if h.get("type") == "message.received"), None)
            scope = {"rejection_scope": kind, "rejection_until": until, "rejected_category": mail_kind(m) if m else None}
            rejected_reason = strip_scope(rejected_reason or "")
            pref = self.world.memories_dir / "preferences.md"
            tag = f"출처: {ev['id']} 승인 거절"
            edited = any(tc["name"] in ("edit_file", "write_file") and "preferences" in json.dumps(tc["args"], ensure_ascii=False) for tc in calls)
            body = pref.read_text(encoding="utf-8")
            if not edited or tag not in body:
                line = f"- {rejected_reason or '거절된 행동은 다시 제안하지 않는다'} | {tag} | 확인: {self.world.today()} | 종류: 직접 말함 | 상태: 후보"
                body = body.rstrip("\n") + "\n" + line + "\n"
                memory_fallback = True
            body = re.sub(rf"^(- [^\n]*{re.escape(tag)}[^\n]*?)( \| 범위: [^|\n]*)?( \| 상태: [^\n]*)?$",
                          lambda mm: f"{mm.group(1)} | 범위: {label}{(' ~' + until[5:].replace('T', ' ')) if until else ''}{mm.group(3) or ''}",
                          body, count=1, flags=re.M)
            pref.write_text(body, encoding="utf-8")
        self.world.log({
            "event_id": ev["id"], "event_type": ev["type"], "ts": ev["ts"], "decision": decision, "approval": approval,
            "reason": reason, "evidence_ids": evidence, "evidence_ok": evidence_ok, "missing_evidence": missing,
            "gate": None, "llm_called": True, "tools": [tc["name"] for tc in calls], "gated": [tc["name"] for tc in gated],
            "message": text, "model": self.world.model_name, "memory_fallback": memory_fallback, "usage": usage,
            "personal_overlap": overlap, **scope,
            "calls": [{"name": tc["name"], "args": _short(tc["args"]),
                       "result": _short(results[tc["id"]].content) if tc["id"] in results else None} for tc in calls],
        })
        return {"messages": [AIMessage(content=note)]} if note else None
