"""The part of the Slack surface that does not know about Slack.

One event goes into the agent on its own thread, exactly as in `replay/run.py`. What comes back
is a list of things to show the user:

    Approval  the agent wants to run a gated tool (write_calendar, send_email, share_file)
    Say       the agent has something to tell or ask the user
    (nothing) the decision was silent or hold, or a rule gate ended the event

Approvals, rejections and replies come back through `decide` and `reply`. The decision log is
written by the same middleware as in a replay, so a Slack run leaves the same records.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from proactive_agent.graph import build_agent
from proactive_agent.middleware import drop_handled
from proactive_agent.world import World, parse_ts
from replay.run import event_message

HISTORY_LIMIT = 10      # KAIROS COMPACT_HISTORY_LIMIT, as in the old ATOM
HISTORY_BYTES = 4000


def recent_history(lines: list[dict[str, Any]], now: Any, limit: int = HISTORY_LIMIT, max_bytes: int = HISTORY_BYTES) -> str:
    """The last DM lines of this run up to `now`, oldest first (old ATOM transport.recent_history). Only this run's
    lines count, never Slack's own history, which still holds earlier runs. The newest lines fill the byte budget first."""
    rows = [f"{c['ts'][5:].replace('T', ' ')} [{'ATOM' if c.get('from') == 'atom' else '나'}] {' '.join(c['text'].split())[:400]}"
            for c in lines if c.get("text", "").strip() and parse_ts(c["ts"]) <= now]
    kept: list[str] = []
    used = 0
    for row in reversed(rows[-limit:]):
        size = len(row.encode()) + 1
        if kept and used + size > max_bytes:
            break
        kept.append(row)
        used += size
    return "\n".join(reversed(kept))


@dataclass
class Approval:
    event_id: str
    actions: list[dict[str, Any]]  # [{"name": ..., "args": {...}, "description": ...}]


@dataclass
class Say:
    event_id: str
    text: str
    decision: str = "act"  # act or ask


@dataclass
class Result:
    event_id: str
    decision: str
    approval: str
    reason: str = ""
    gate: str | None = None
    out: list[Approval | Say] = field(default_factory=list)


class Bridge:
    def __init__(self, world: World, model: str | None = None, agent: Any = None):
        self.world = world
        self.agent = agent or build_agent(world, model, checkpointer=InMemorySaver())
        self.events: dict[str, dict[str, Any]] = {}
        self.pending: dict[str, bool] = {}
        self.open_questions: dict[str, str] = {}  # event id -> the question the agent asked there
        self._replies: dict[str, int] = {}
        self._said = 0  # free-text DM messages, named m1, m2, ...
        self._approved: dict[str, str] = {}  # event id of an approved card -> id of the event that ran the action
        self._last_run: dict[str, dict[str, Any]] = {}  # event id -> the last event that ran on its thread
        self._lock = threading.Lock()  # the world holds one current event, so one run at a time

    # ------------------------------------------------------------------ helpers
    def _cfg(self, event_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": f"{self.world.user_id}-{event_id}"}}

    def _result(self, event_id: str, res: dict[str, Any], said_before: str = "", shown_on: str | None = None) -> Result:
        """`event_id` is the event that ran; `shown_on` is the event whose Slack thread shows the output."""
        shown_on = shown_on or event_id
        interrupts = res.get("__interrupt__") or []
        self.pending[shown_on] = bool(interrupts)
        ev = self.events[event_id]
        if interrupts:
            actions = [dict(a) for i in interrupts for a in i.value.get("action_requests", [])]
            names = [a["name"] for a in actions]
            self.world.log({"event_id": event_id, "event_type": ev["type"], "ts": ev["ts"], "decision": "act",
                            "approval": "requested", "reason": "승인 대기", "evidence_ids": [event_id], "llm_called": True,
                            "tools": names, "gated": names, "evidence_ok": True, "message": "",
                            "model": self.world.model_name})
            return Result(event_id, "act", "requested", "승인 대기", None, [Approval(shown_on, actions)])
        rec = self.world.final_log().get(event_id, {})
        decision = rec.get("decision", "silent")
        text = (rec.get("message") or "").strip()
        out: list[Approval | Say] = []
        if decision in ("act", "ask") and text and text != said_before:
            out.append(Say(shown_on, text, decision))
            self.world.add_dm(text, "atom")  # the next DM message sees what ATOM said
        if decision == "ask" and text:
            self.open_questions[shown_on] = text
        else:
            self.open_questions.pop(shown_on, None)
        return Result(event_id, decision, rec.get("approval", "none"), rec.get("reason", ""), rec.get("gate"), out)

    # ------------------------------------------------------------------ in
    def handle_event(self, ev: dict[str, Any]) -> Result:
        """Run one event (not user.decision or user.reply) through the agent."""
        with self._lock:
            ev = self.world.attach_holds(ev)
            self.world.set_event(ev)  # the clock first: what was handled while waiting is judged at the boundary's time
            ev = drop_handled(self.world, ev)
            self.events[ev["id"]] = self._last_run[ev["id"]] = ev
            self.world.set_event(ev)
            res = self.agent.invoke({"messages": [event_message(ev)]}, self._cfg(ev["id"]))
            return self._result(ev["id"], res)

    def message(self, text: str) -> Result:
        """Something the user typed in the DM outside a thread: kept as DM history (the already-handled
        check reads it) and answered as a user.message event at the world's current time."""
        with self._lock:
            recent = recent_history(self.world.conversation, self.world.now)
            line = self.world.add_dm(text)
            self._said += 1
            ev = {"id": f"m{self._said}", "ts": line["ts"], "type": "user.message",
                  "payload": {"text": text, **({"recent": recent} if recent else {})}}
        return self.handle_event(ev)

    def user_event(self, type_: str, payload: dict[str, Any]) -> dict[str, Any]:
        """An event the user started from a command or button (마감 바꾸기, 체크인, 계획), at the world's time."""
        with self._lock:
            self._said += 1
            return {"id": f"u{self._said}", "ts": self.world.now.strftime("%Y-%m-%dT%H:%M"), "type": type_, "payload": payload, "by": "user"}

    def decide(self, event_id: str, decision: str, message: str = "") -> Result | None:
        """Approve or reject the gated action waiting on `event_id`. None if nothing is waiting."""
        with self._lock:
            if not self.pending.get(event_id):
                return None
            ran = self._last_run[event_id]
            self.world.set_event(ran)
            d: dict[str, Any] = {"type": decision}
            if decision == "reject":
                d["message"] = message
            res = self.agent.invoke(Command(resume={"decisions": [d]}), self._cfg(event_id))
            if decision == "approve":
                self._approved[event_id] = ran["id"]
            return self._result(ran["id"], res, shown_on=event_id)

    def undo(self, event_id: str) -> int | None:
        """Take back the day plan approved on `event_id`. None if it wrote no plan or was already taken back."""
        with self._lock:
            ran = self._approved.get(event_id)
            n = self.world.undo_day_plan(f"plan_{ran}") if ran else None
            if n is None:
                return None
            del self._approved[event_id]
            rec = self.world.final_log().get(ran)
            if rec:
                self.world.log(dict(rec, undone=True, undone_at=self.world.now.strftime("%Y-%m-%dT%H:%M")))
            return n

    def reply(self, event_id: str, text: str) -> Result | None:
        """The user's answer to a question the agent asked on `event_id`. None if no question is open."""
        with self._lock:
            ev = self.events.get(event_id)
            question = self.open_questions.get(event_id)
            if ev is None or question is None or self.pending.get(event_id):
                return None
            n = self._replies[event_id] = self._replies.get(event_id, 0) + 1
            rev = {"id": f"{event_id}r{n}", "ts": ev["ts"], "type": "user.reply", "reply_to": event_id,
                   "payload": {"text": text}}
            self.events[rev["id"]] = self._last_run[event_id] = rev
            self.world.set_event(rev)
            msg = HumanMessage(id=f"reply-{rev['id']}", content=text, additional_kwargs={"event": rev})
            res = self.agent.invoke({"messages": [msg]}, self._cfg(event_id))
            return self._result(rev["id"], res, said_before=question, shown_on=event_id)
