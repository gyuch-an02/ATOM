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
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, hook_config
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from .tools import GATED
from .world import World, hm_to_min, parse_ts

EVENT_RE = re.compile(r"\[event\]\s*(\{.*\})", re.S)
TIMESTAMP_ONLY = {"synced_at", "etag", "updated"}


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
    if t in ("user.reply", "user.decision"):
        return None
    # 1. prefilter: timestamp-only re-collection and duplicates (no LLM)
    if t == "calendar.synced":
        changed = set(p.get("fields_changed", []))
        if changed and changed <= TIMESTAMP_ONLY:
            return {"decision": "silent", "gate": "prefilter", "reason": "수집 시각만 바뀐 재수집", "evidence_ids": [ev["id"], p.get("ref", "")]}
    key = f'{t}:{json.dumps(p, sort_keys=True, ensure_ascii=False)}'
    if world.seen_within(key, 72):
        return {"decision": "silent", "gate": "prefilter", "reason": "72시간 안에 처리한 같은 내용", "evidence_ids": [ev["id"]]}
    if t == "message.received":
        mail = world.message(p.get("message_id", ""))
        if mail and mail.get("bulk"):
            return {"decision": "silent", "gate": "prefilter", "reason": "수신 거부 헤더가 있거나 발신 전용 주소에서 온 대량 메일", "evidence_ids": [ev["id"], mail["id"]]}
    # 2. re-read the source: already handled
    if t == "reminder.due":
        task = world.task(p.get("task_id", ""))
        if task and task["status"] == "done":
            return {"decision": "silent", "gate": "reread", "reason": f"원본을 다시 읽으니 이미 끝난 과제({task['done_at']})", "evidence_ids": [ev["id"], task["id"]]}
    # 3. protection rules
    sleep = world.profile.get("sleep", {"start": "23:00", "end": "07:30"})
    m = hm_to_min(world.now.strftime("%H:%M"))
    s0, s1 = hm_to_min(sleep["start"]), hm_to_min(sleep["end"])
    asleep = m >= s0 or m < s1
    if asleep and t not in ("day.end",):
        return {"decision": "hold", "gate": "protect", "reason": f"수면 보호 시간({sleep['start']}–{sleep['end']}), 다음 하루 시작에 다시 판단", "evidence_ids": [ev["id"], "profile"]}
    if t in ("deadline.changed", "state.checkin"):
        cap = world.profile.get("replan_cap_per_day", 2)
        n = sum(1 for r in world.final_log().values()
                if r.get("ts", "")[:10] == world.today() and "write_calendar" in r.get("gated", [])
                and r.get("approval") == "approved" and r.get("event_type") != "day.start")
        if n >= cap:
            return {"decision": "hold", "gate": "protect", "reason": f"오늘 재계획 {n}번으로 한도 도달", "evidence_ids": [ev["id"], "profile"]}
    return None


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
        gate = run_gates(self.world, ev)
        key = f'{ev["type"]}:{json.dumps(ev.get("payload", {}), sort_keys=True, ensure_ascii=False)}'
        if ev["type"] not in ("user.reply", "user.decision"):
            self.world.mark_seen(key)
        if gate:
            self.world.log({"event_id": ev["id"], "event_type": ev["type"], "ts": ev["ts"], "decision": gate["decision"],
                            "approval": "none", "reason": gate["reason"], "evidence_ids": gate["evidence_ids"],
                            "gate": gate["gate"], "llm_called": False, "tools": [], "gated": [], "evidence_ok": True,
                            "message": "", "model": self.world.model_name})
            self.world.gated_events.add(ev["id"])
            return {"jump_to": "end"}
        return None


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
        text = final.content if final and isinstance(final.content, str) else ""
        if decision_call:
            decision = decision_call["args"].get("decision", "act")
            reason = decision_call["args"].get("reason", "")
            evidence = decision_call["args"].get("evidence_ids", []) or []
        else:
            decision = "act" if text.strip() or gated else "silent"
            reason, evidence = "record_decision 호출 없음", []
        known = self.world.known_ids()
        missing = [e for e in evidence if e not in known]
        rejected_reason = None
        for tc in gated:
            r = results.get(tc["id"])
            if r is not None and str(r.content).startswith("User rejected"):
                rejected_reason = str(r.content).split("reason:", 1)[-1].strip() if "reason:" in str(r.content) else ""
        memory_fallback = False
        if approval == "rejected":
            edited = any(tc["name"] in ("edit_file", "write_file") and "preferences" in json.dumps(tc["args"], ensure_ascii=False) for tc in calls)
            if not edited:
                pref = self.world.memories_dir / "preferences.md"
                line = f"- {rejected_reason or '거절된 행동은 다시 제안하지 않는다'} | 출처: {ev['id']} 승인 거절 | 확인: {self.world.today()} | 상태: 후보\n"
                pref.write_text(pref.read_text(encoding="utf-8").rstrip("\n") + "\n" + line, encoding="utf-8")
                memory_fallback = True
        self.world.log({
            "event_id": ev["id"], "event_type": ev["type"], "ts": ev["ts"], "decision": decision, "approval": approval,
            "reason": reason, "evidence_ids": evidence, "evidence_ok": not missing, "missing_evidence": missing,
            "gate": None, "llm_called": True, "tools": [tc["name"] for tc in calls], "gated": [tc["name"] for tc in gated],
            "message": text, "model": self.world.model_name, "memory_fallback": memory_fallback,
        })
        return None
