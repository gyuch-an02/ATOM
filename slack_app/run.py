"""ATOM in a Slack DM (Socket Mode, no public URL needed).

    python -m slack_app.run --user seo_jiwon                 # DM "다음" to play the next event
    python -m slack_app.run --user seo_jiwon --pace 20       # or one event every 20 seconds

Needs SLACK_BOT_TOKEN (xoxb-), SLACK_APP_TOKEN (xapp-, connections:write) and SLACK_USER_ID
(the member id of the person ATOM talks to) in .env. See slack_app/README.md for the app setup.

Events come from the scenario file, the same one the replay uses; the scenario's own
user.decision and user.reply lines are skipped because the person presses 승인 / 거절 and answers
in Slack. The calendar, inbox and edit activity are still the mock world under data/, and each
event carries its own (scenario) time. Records go to outputs/slack/<user>/, in the same form as
a replay.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", default=None, help="sample user (default: PROACTIVE_USER or seo_jiwon)")
    ap.add_argument("--scenario", default=str(ROOT / "data" / "scenarios" / "two_days.jsonl"))
    ap.add_argument("--model", default=None, help="e.g. anthropic:claude-sonnet-5-5, or scripted")
    ap.add_argument("--pace", type=float, default=0, help="seconds between events; 0 = wait for '다음'")
    ap.add_argument("--keep", action="store_true", help="keep the previous run directory")
    args = ap.parse_args()
    load_env(ROOT / ".env")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    log = logging.getLogger("atom.slack")

    missing = [k for k in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "SLACK_USER_ID") if not os.environ.get(k)]
    if missing:
        raise SystemExit(f".env에 {', '.join(missing)} 값이 필요합니다. slack_app/README.md를 보세요.")

    from slack_bolt import App
    from slack_bolt.adapter.socket_mode import SocketModeHandler

    from proactive_agent.world import World

    from .bridge import Bridge
    from .surface import Surface

    user = args.user or os.environ.get("PROACTIVE_USER", "seo_jiwon")
    run_dir = ROOT / "outputs" / "slack" / user
    if run_dir.exists() and not args.keep:
        shutil.rmtree(run_dir)
    world = World(user, run_dir)
    bridge = Bridge(world, args.model)

    app = App(token=os.environ["SLACK_BOT_TOKEN"])
    owner = os.environ["SLACK_USER_ID"]
    channel = app.client.conversations_open(users=owner)["channel"]["id"]
    surface = Surface(bridge, app.client, channel)

    events = [json.loads(line) for line in open(args.scenario, encoding="utf-8") if line.strip()]
    queue = [e for e in events if e["type"] not in ("user.decision", "user.reply")]
    cursor = {"i": 0}
    feed_lock = threading.Lock()

    def play_next() -> bool:
        with feed_lock:
            if cursor["i"] >= len(queue):
                return False
            ev = queue[cursor["i"]]
            cursor["i"] += 1
        try:
            surface.on_event(ev)
        except Exception:
            log.exception("event %s failed", ev["id"])
            app.client.chat_postMessage(channel=channel, text=f"이벤트 {ev['id']} 처리 중 오류가 났습니다. 서버 로그를 확인해 주세요.")
        return True

    def status() -> str:
        waiting = [k for k, v in bridge.pending.items() if v]
        return (f"사용자 {user}, 모델 {world.model_name}, 이벤트 {cursor['i']}/{len(queue)} 진행"
                + (f", 승인 대기 {', '.join(waiting)}" if waiting else ""))

    @app.action("atom_approve")
    def approve(ack, body):
        ack()
        if body["user"]["id"] == owner:
            surface.on_approve(body["actions"][0]["value"])

    @app.action("atom_reject")
    def reject(ack, body):
        ack()
        if body["user"]["id"] == owner:
            surface.on_reject_click(body["actions"][0]["value"], body["trigger_id"],
                                    body["channel"]["id"], body["message"]["ts"])

    @app.view("atom_reject_reason")
    def reject_reason(ack, body, view):
        ack()
        if body["user"]["id"] != owner:
            return
        event_id = view["private_metadata"].split("|")[0]
        reason = (view["state"]["values"]["reason"]["text"].get("value") or "").strip()
        surface.on_reject(event_id, reason)

    @app.event("message")
    def on_message(event, say):
        if event.get("channel_type") != "im" or event.get("user") != owner or event.get("subtype"):
            return
        text = (event.get("text") or "").strip()
        if event.get("thread_ts"):
            if not surface.on_thread_reply(event["thread_ts"], text):
                say(text="지금 이 스레드에는 열린 질문이 없어요.", thread_ts=event["thread_ts"])
            return
        if text in ("다음", "next"):
            if not play_next():
                say(text="시나리오의 이벤트를 모두 지나왔습니다.")
            else:
                ev = queue[cursor["i"] - 1]
                if not surface.root_ts.get(ev["id"]):  # silent or hold: ATOM itself says nothing, this line answers the command
                    r = world.final_log().get(ev["id"], {})
                    word = {"silent": "침묵", "hold": "보류"}.get(r.get("decision"), r.get("decision", "?"))
                    say(text=f"_({ev['ts'].replace('T', ' ')} {ev['type']}: {word}. {r.get('reason', '')})_")
        elif text in ("상태", "status"):
            say(text=status())
        else:
            say(text="`다음`은 다음 이벤트를 진행하고, `상태`는 진행 상황을 보여 줍니다. 질문에는 그 메시지의 스레드에 답해 주세요.")

    if args.pace > 0:
        def loop() -> None:
            stop = threading.Event()
            while not stop.wait(args.pace):
                if any(bridge.pending.values()):
                    continue  # wait for the person to approve or reject
                if not play_next():
                    return
        threading.Thread(target=loop, daemon=True).start()

    log.info("ATOM Slack: %s", status())
    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()


if __name__ == "__main__":
    main()
