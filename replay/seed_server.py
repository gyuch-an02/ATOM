"""Feed a scenario into a running `langgraph dev` server so the threads show up in Agent Chat UI.

    PROACTIVE_USER=seo_jiwon langgraph dev            # terminal 1
    python -m replay.seed_server --url http://127.0.0.1:2024 --until e07          # terminal 2

Each event gets its own thread. By default the scenario's own approvals and rejections
(user.decision) are applied, so every thread ends in its final state. With --leave-pending,
approval requests stay open so a person can press 승인 / 거절 in the Chat UI instead.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from langgraph_sdk import get_sync_client

ROOT = Path(__file__).resolve().parent.parent


def human(ev: dict, msg_id: str, content: str) -> dict:
    return {"type": "human", "id": msg_id, "content": content, "additional_kwargs": {"event": ev}}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:2024", help="the API address langgraph dev prints")
    ap.add_argument("--assistant", default="agent")
    ap.add_argument("--scenario", default=str(ROOT / "data" / "scenarios" / "two_days.jsonl"))
    ap.add_argument("--from", dest="start", default=None, help="start at this event id (earlier ones are skipped)")
    ap.add_argument("--until", default=None, help="stop after this event id")
    ap.add_argument("--leave-pending", action="store_true", help="do not apply user.decision events")
    args = ap.parse_args()

    client = get_sync_client(url=args.url)
    events = [json.loads(line) for line in open(args.scenario, encoding="utf-8") if line.strip()]
    threads: dict[str, str] = {}
    if args.start:
        events = events[next(i for i, e in enumerate(events) if e["id"] == args.start):]
    for ev in events:
        if ev["type"] == "user.decision":
            if args.leave_pending or ev["reply_to"] not in threads:
                continue
            tid = threads[ev["reply_to"]]
            state = client.threads.get_state(tid)
            if not state.get("interrupts"):
                print(f"{ev['id']}: nothing pending on {ev['reply_to']}")
                continue
            d = {"type": ev["payload"]["decision"]}
            if d["type"] == "reject":
                d["message"] = ev["payload"].get("message", "")
            client.runs.wait(tid, args.assistant, command={"resume": {"decisions": [d]}})
            print(f"{ev['id']}: {d['type']} -> {ev['reply_to']}")
        elif ev["type"] == "user.reply":
            tid = threads.get(ev["reply_to"])
            if tid is None:
                continue
            values = client.threads.get_state(tid)["values"]
            last_ai = next((m for m in reversed(values.get("messages", [])) if m["type"] == "ai" and not m.get("tool_calls")), None)
            if not last_ai or not str(last_ai.get("content", "")).strip():
                print(f"{ev['id']}: no open question on {ev['reply_to']}")
                continue
            client.runs.wait(tid, args.assistant, input={"messages": [human(ev, f"reply-{ev['id']}", ev["payload"]["text"])]})
            threads[ev["id"]] = tid
            print(f"{ev['id']}: reply -> {ev['reply_to']}")
        else:
            thread = client.threads.create(metadata={"event_id": ev["id"], "event_type": ev["type"], "ts": ev["ts"]})
            tid = thread["thread_id"]
            threads[ev["id"]] = tid
            content = "[event] " + json.dumps(ev, ensure_ascii=False)
            client.runs.wait(tid, args.assistant, input={"messages": [human(ev, f"do-not-render-{ev['id']}", content)]})
            pending = bool(client.threads.get_state(tid).get("interrupts"))
            print(f"{ev['id']}: {ev['type']} thread={tid}{' (승인 대기)' if pending else ''}")
        if args.until and ev["id"] == args.until:
            break


if __name__ == "__main__":
    main()
