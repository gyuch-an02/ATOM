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
import json
import os

from langgraph.checkpoint.memory import InMemorySaver, PersistentDict
from langgraph.types import Command

from proactive_agent.graph import build_agent
from proactive_agent.middleware import drop_handled
from proactive_agent.world import World, parse_ts, reject_message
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


def disk_saver(run_dir: Any) -> InMemorySaver:
    """InMemorySaver whose five dicts are pickled in run_dir after each run, so approvals still waiting survive a restart.
    The names follow the order InMemorySaver.__init__ makes them (langgraph-checkpoint 4.4)."""
    names = iter(("storage", "writes", "blobs", "transcripts", "transcript_entries"))

    def factory(*args: Any) -> PersistentDict:
        d = PersistentDict(*args, filename=str(run_dir / f"checkpoint-{next(names)}.pkl"))
        if os.path.exists(d.filename):
            d.load()
        return d
    return InMemorySaver(factory=factory)  # type: ignore[arg-type]


KEPT = ("events", "pending", "actions", "open_questions", "_replies", "_said", "_approved", "_last_run")


class Bridge:
    def __init__(self, world: World, model: str | None = None, agent: Any = None, persist: bool = False):
        """persist: keep the agent's checkpoints and this bridge's maps in the run directory (Slack runs)."""
        self.world = world
        self.saver = disk_saver(world.run_dir) if persist else InMemorySaver()
        self.agent = agent or build_agent(world, model, checkpointer=self.saver)
        self.events: dict[str, dict[str, Any]] = {}
        self.pending: dict[str, bool] = {}
        self.open_questions: dict[str, str] = {}  # event id -> the question the agent asked there
        self._replies: dict[str, int] = {}
        self._said = 0  # free-text DM messages, named m1, m2, ...
        self._approved: dict[str, str] = {}  # event id of an approved card -> id of the event that ran the action
        self._last_run: dict[str, dict[str, Any]] = {}  # event id -> the last event that ran on its thread
        self.actions: dict[str, list[dict[str, Any]]] = {}  # event id -> the gated actions waiting there
        self._lock = threading.Lock()  # the world holds one current event, so one run at a time
        self.state_path = world.run_dir / "bridge.json" if persist else None
        if self.state_path and self.state_path.exists():
            self.__dict__.update(json.loads(self.state_path.read_text(encoding="utf-8")))

    def _save(self) -> None:
        if not self.state_path:
            return
        for d in (self.saver.storage, self.saver.writes, self.saver.blobs, self.saver.transcripts, self.saver.transcript_entries):
            d.sync()
        self.state_path.write_text(json.dumps({k: getattr(self, k) for k in KEPT}, ensure_ascii=False), encoding="utf-8")

    # ------------------------------------------------------------------ helpers
    def _cfg(self, event_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": f"{self.world.user_id}-{event_id}"}}

    def _result(self, event_id: str, res: dict[str, Any], said_before: str = "", shown_on: str | None = None) -> Result:
        r = self._outcome(event_id, res, said_before, shown_on)
        self._save()
        return r

    def _outcome(self, event_id: str, res: dict[str, Any], said_before: str = "", shown_on: str | None = None) -> Result:
        """`event_id` is the event that ran; `shown_on` is the event whose Slack thread shows the output."""
        shown_on = shown_on or event_id
        interrupts = res.get("__interrupt__") or []
        self.pending[shown_on] = bool(interrupts)
        ev = self.events[event_id]
        if interrupts:
            actions = [dict(a) for i in interrupts for a in i.value.get("action_requests", [])]
            self.actions[shown_on] = actions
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

    def decide(self, event_id: str, decision: str, message: str = "", scope: str | None = None,
               edited: dict[str, Any] | None = None) -> Result | None:
        """Approve or reject the gated action waiting on `event_id`. None if nothing is waiting. A rejection carries
        how far it reaches: the scope the user picked, or the one their words say (world.rejection_scope)."""
        with self._lock:
            if not self.pending.get(event_id):
                return None
            ran = self._last_run[event_id]
            self.world.set_event(ran)
            d: dict[str, Any] = {"type": decision}
            if decision == "reject":
                d["message"] = reject_message(message, scope)
            if decision == "edit":  # approve with the user's changes to the action's arguments
                a = self.actions[event_id][0]
                d["edited_action"] = {"name": a["name"], "args": {**a["args"], **(edited or {})}}
            res = self.agent.invoke(Command(resume={"decisions": [d]}), self._cfg(event_id))
            if decision in ("approve", "edit"):
                self._approved[event_id] = ran["id"]
            return self._result(ran["id"], res, shown_on=event_id)

    def undo(self, event_id: str) -> dict[str, Any] | None:
        """Take back what the approval on `event_id` did: the day plan it wrote ('plan': earlier blocks restored), mail
        still in its send window ('mail'), shares ('share'). 'late' counts mail already sent. None if nothing is left."""
        with self._lock:
            ran = self._approved.get(event_id)
            if not ran:
                return None
            got: dict[str, Any] = dict(self.world.undo_sent(ran), plan=self.world.undo_day_plan(f"plan_{ran}"))
            if got["plan"] is None and not got["mail"] and not got["share"]:
                if not got["late"]:
                    return None
                del self._approved[event_id]
                return got
            del self._approved[event_id]
            self._save()
            rec = self.world.final_log().get(ran)
            if rec:
                self.world.log(dict(rec, undone=True, undone_at=self.world.now.strftime("%Y-%m-%dT%H:%M")))
            return got

    def reply(self, event_id: str, text: str) -> Result | None:
        """The user's answer to a question the agent asked on `event_id`. None if no question is open."""
        with self._lock:
            ev = self.events.get(event_id)
            question = self.open_questions.get(event_id)
            if ev is None or question is None or self.pending.get(event_id):
                return None
            self.world.note_reply(ev, text)
            n = self._replies[event_id] = self._replies.get(event_id, 0) + 1
            rev = {"id": f"{event_id}r{n}", "ts": ev["ts"], "type": "user.reply", "reply_to": event_id,
                   "payload": {"text": text}}
            self.events[rev["id"]] = self._last_run[event_id] = rev
            self.world.set_event(rev)
            msg = HumanMessage(id=f"reply-{rev['id']}", content=text, additional_kwargs={"event": rev})
            res = self.agent.invoke({"messages": [msg]}, self._cfg(event_id))
            return self._result(rev["id"], res, said_before=question, shown_on=event_id)
