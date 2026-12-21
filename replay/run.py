"""Replay a scenario's events through the agent, one thread per event.

    python -m replay.run --user seo_jiwon --scenario data/scenarios/two_days.jsonl
    python -m replay.run --user seo_jiwon --model scripted        # pipeline check without an API key

Approvals and rejections are events too (type user.decision, reply_to = the event that asked),
so a judge can reproduce a run without pressing any button. A user.reply goes into the thread
of the event it answers. Output goes to outputs/<user>/ (decision_log.jsonl, calendar.json,
memories/, outputs/, outbox.json, shared.json).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from proactive_agent.graph import build_agent  # noqa: E402
from proactive_agent.middleware import drop_handled  # noqa: E402
from proactive_agent.world import World, parse_ts, reject_message  # noqa: E402


def event_message(ev: dict) -> HumanMessage:
    """The hidden event message. Agent Chat UI does not render ids starting with do-not-render-."""
    return HumanMessage(id=f"do-not-render-{ev['id']}", content="[event] " + json.dumps(ev, ensure_ascii=False),
                        additional_kwargs={"event": ev})


def reply_message(ev: dict) -> HumanMessage:
    return HumanMessage(id=f"reply-{ev['id']}", content=ev["payload"]["text"], additional_kwargs={"event": ev})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", default="seo_jiwon")
    ap.add_argument("--scenario", default=str(ROOT / "data" / "scenarios" / "two_days.jsonl"))
    ap.add_argument("--model", default=None, help="default google_genai:gemini-4-hydrogen; e.g. anthropic:claude-sonnet-5-5, or scripted")
    ap.add_argument("--out", default=None)
    ap.add_argument("--keep", action="store_true", help="keep an existing run directory instead of starting fresh")
    args = ap.parse_args()

    run_dir = Path(args.out or ROOT / "outputs" / args.user)
    if run_dir.exists() and not args.keep:
        shutil.rmtree(run_dir)
    world = World(args.user, run_dir)
    agent = build_agent(world, args.model, checkpointer=InMemorySaver())
    events = [json.loads(line) for line in open(args.scenario, encoding="utf-8") if line.strip()]

    threads: dict[str, str] = {}
    pending: dict[str, bool] = {}
    by_id = {e["id"]: e for e in events}
    print(f"user={args.user} model={world.model_name} events={len(events)} out={run_dir}")
    for ev in events:
        t0 = time.time()
        if ev["type"] == "user.decision":
            target = ev["reply_to"]
            if not pending.get(target):
                print(f"  {ev['id']:5s} skip   (no pending approval on {target})")
                continue
            world.now = parse_ts(ev["ts"])
            world.current_event = by_id[target]
            d = ev["payload"]
            decision = {"type": d["decision"]}
            if d["decision"] == "reject":
                decision["message"] = reject_message(d.get("message", ""), d.get("scope"))
            cfg = {"configurable": {"thread_id": threads[target]}}
            res = agent.invoke(Command(resume={"decisions": [decision]}), cfg)
            pending[target] = bool(res.get("__interrupt__"))
            rec = world.final_log().get(target, {})
            print(f"  {ev['id']:5s} {d['decision']:7s}-> {target}: {rec.get('decision')} / {rec.get('approval')}  ({time.time()-t0:.1f}s)")
            continue
        if ev["type"] == "user.reply":
            target = ev["reply_to"]
            prev = world.final_log().get(target, {})
            if prev.get("decision") != "ask":
                world.log({"event_id": ev["id"], "event_type": ev["type"], "ts": ev["ts"], "decision": "skip", "approval": "none",
                           "reason": f"{target}에 열린 질문이 없음", "evidence_ids": [target], "llm_called": False, "tools": [], "gated": [],
                           "evidence_ok": True, "message": "", "model": world.model_name})
                print(f"  {ev['id']:5s} skip   (no open question on {target})")
                continue
            world.note_reply(by_id[target], ev["payload"].get("text", ""))
            thread = threads[target]
            threads[ev["id"]] = thread
            msg = reply_message(ev)
        else:
            ev = world.attach_holds(ev)  # a boundary event brings back what was held until now
            world.set_event(ev)
            ev = drop_handled(world, ev)  # minus what the user took care of while it waited
            thread = f"{args.user}-{ev['id']}"
            threads[ev["id"]] = thread
            msg = event_message(ev)
        world.set_event(ev)
        cfg = {"configurable": {"thread_id": thread}}
        res = agent.invoke({"messages": [msg]}, cfg)
        interrupted = bool(res.get("__interrupt__"))
        pending[ev["id"]] = interrupted
        if interrupted:
            names = [a["name"] for i in res["__interrupt__"] for a in i.value.get("action_requests", [])]
            world.log({"event_id": ev["id"], "event_type": ev["type"], "ts": ev["ts"], "decision": "act", "approval": "requested",
                       "reason": "승인 대기", "evidence_ids": [ev["id"]], "llm_called": True, "tools": names, "gated": names,
                       "evidence_ok": True, "message": "", "model": world.model_name})
        rec = world.final_log().get(ev["id"], {})
        print(f"  {ev['id']:5s} {ev['type']:18s} {rec.get('decision','?'):6s} approval={rec.get('approval','?'):9s} "
              f"{'gate=' + rec['gate'] if rec.get('gate') else ''} ({time.time()-t0:.1f}s)")
    print(f"decision log: {world.log_path}")


if __name__ == "__main__":
    main()
