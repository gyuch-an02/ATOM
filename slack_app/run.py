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
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCENARIO_HELP = ("`다음`은 다음 이벤트를 진행하고, `상태`는 진행 상황을 보여 줍니다. 질문에는 그 메시지의 스레드에 답해 주세요. "
                 "그 밖에 DM에 쓴 말은 지금 시나리오 시각에 보낸 말로 적어 두고 ATOM이 답합니다(예: '장비 현황 제출은 끝냈어요').")


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def onboard_in_dm(user: str, log: logging.Logger) -> None:
    """The onboarding questions (proactive_agent.onboarding.Session) one by one in the DM, then the profile is
    written under data/users/<user>/ (ignored by git) and the live run starts. Blocks until the last answer."""
    from slack_bolt import App
    from slack_bolt.adapter.socket_mode import SocketModeHandler

    from proactive_agent.onboarding import Session, summary_text, write_user

    app = App(token=os.environ["SLACK_BOT_TOKEN"])
    owner = os.environ["SLACK_USER_ID"]
    channel = app.client.conversations_open(users=owner)["channel"]["id"]
    s, done = Session(), threading.Event()
    app.client.chat_postMessage(channel=channel, text=s.start())

    @app.event("message")
    def answer(event, say):
        if event.get("channel_type") != "im" or event.get("user") != owner or event.get("subtype") or done.is_set():
            return
        reply, finished = s.answer(event.get("text") or "")
        if not finished:
            say(text=reply)
            return
        profile = write_user(s.record(user))
        say(text=summary_text(profile) + "\n\n이제 실제 캘린더로 시작합니다. `도움말`로 할 수 있는 일을 볼 수 있어요.")
        done.set()

    handler = SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"])
    handler.connect()
    log.info("ATOM Slack: %s 온보딩을 DM에서 진행합니다", user)
    done.wait()
    handler.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", default=None, help="sample user (default: PROACTIVE_USER or seo_jiwon)")
    ap.add_argument("--scenario", default=str(ROOT / "data" / "scenarios" / "two_days.jsonl"))
    ap.add_argument("--model", default=None, help="default google_genai:gemini-4-hydrogen; or scripted")
    ap.add_argument("--pace", type=float, default=0, help="seconds between events; 0 = wait for '다음'")
    ap.add_argument("--keep", action="store_true", help="keep the previous run directory")
    ap.add_argument("--live", action="store_true", help="real clock, Google Calendar and Drive instead of the scenario")
    ap.add_argument("--poll", type=float, default=60, help="--live: seconds between looks at the calendar and files")
    args = ap.parse_args()
    load_env(ROOT / ".env")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    log = logging.getLogger("atom.slack")

    need = ["SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "SLACK_USER_ID"]
    if args.live:
        need += ["GOOGLE_SERVICE_ACCOUNT_FILE", "ATOM_PRIMARY_CALENDAR_ID", "ATOM_PLAN_CALENDAR_ID"]
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        raise SystemExit(f".env에 {', '.join(missing)} 값이 필요합니다. slack_app/README.md를 보세요.")

    from slack_bolt import App
    from slack_bolt.adapter.socket_mode import SocketModeHandler

    from proactive_agent.world import World, parse_ts

    from . import commands, memory, views
    from .bridge import Bridge
    from .surface import KIND, Surface

    user = args.user or os.environ.get("PROACTIVE_USER", "seo_jiwon")
    collector = None
    if args.live:
        from proactive_agent.onboarding import USERS
        if not (USERS / user / "profile.json").exists():
            onboard_in_dm(user, log)  # a real account needs the user's own profile first; asked in the DM, saved locally
        from proactive_agent.google_api import GoogleClient
        from proactive_agent.live import Collector, LiveWorld

        run_dir = ROOT / "outputs" / "live" / user  # kept between runs: tasks, memories and the decision log live here
        google = GoogleClient(key_file=os.environ["GOOGLE_SERVICE_ACCOUNT_FILE"], tz=os.environ.get("ATOM_TZ", "Asia/Seoul"))
        gmail = None
        if os.environ.get("GMAIL_TOKEN_FILE"):
            from proactive_agent.gmail_api import GmailClient
            gmail = GmailClient(token_file=os.environ["GMAIL_TOKEN_FILE"], tz=os.environ.get("ATOM_TZ", "Asia/Seoul"))
        world = LiveWorld(user, run_dir, google, os.environ["ATOM_PRIMARY_CALENDAR_ID"], os.environ["ATOM_PLAN_CALENDAR_ID"], gmail=gmail)
        world.calendar()  # fail now, with a clear message, if the calendars are not shared with the service account
        collector = Collector(world)
    else:
        run_dir = ROOT / "outputs" / "slack" / user
        if run_dir.exists() and not args.keep:
            shutil.rmtree(run_dir)
        world = World(user, run_dir)
    bridge = Bridge(world, args.model)

    app = App(token=os.environ["SLACK_BOT_TOKEN"])
    owner = os.environ["SLACK_USER_ID"]
    channel = app.client.conversations_open(users=owner)["channel"]["id"]
    surface = Surface(bridge, app.client, channel)

    events = [] if args.live else [json.loads(line) for line in open(args.scenario, encoding="utf-8") if line.strip()]
    queue = [e for e in events if e["type"] not in ("user.decision", "user.reply")]
    done = world.final_log()
    cursor = {"i": sum(1 for e in queue if e["id"] in done)}  # --keep resumes after the last event that ran
    feed_lock = threading.Lock()

    def run_event(ev: dict) -> bool:
        try:
            surface.on_event(ev)
            return True
        except Exception:
            log.exception("event %s failed", ev["id"])  # details stay in the log, not in the DM
            app.client.chat_postMessage(channel=channel, text=f"_{KIND.get(ev['type'], ev['type'])} 처리 중 오류가 나서 건너뛰었습니다. 자세한 내용은 실행 로그에 남겼습니다._")
            return False
        finally:
            surface.refresh_home()

    def make_event(type_: str, payload: dict) -> dict:
        return dict(collector._event(world.clock(), type_, payload), by="user") if collector else bridge.user_event(type_, payload)

    def dm_say(**kwargs) -> None:
        app.client.chat_postMessage(channel=channel, **kwargs)

    def play_next() -> bool | None:
        """None when the scenario is over, else whether the event ran without an error."""
        with feed_lock:
            if cursor["i"] >= len(queue):
                return None
            ev = queue[cursor["i"]]
            cursor["i"] += 1
        return run_event(ev)

    def explain_quiet(ev: dict, say) -> None:
        """ATOM itself says nothing on silent or hold; this line only answers a command the user typed."""
        if surface.root_ts.get(ev["id"]):
            return
        r = world.final_log().get(ev["id"], {})
        word = {"silent": "침묵", "hold": "보류"}.get(r.get("decision"), "처리함, 보낼 말 없음")  # act with no message: day.end tidies memory only
        say(text=f"_({ev['ts'].replace('T', ' ')} {KIND.get(ev['type'], ev['type'])}: {word}. {r.get('reason', '')})_")

    def status() -> str:
        waiting = [k for k, v in bridge.pending.items() if v]
        progress = f"실시간, 오늘 기록 {sum(1 for r in world.final_log().values() if r.get('date') == world.today())}건" if args.live else f"이벤트 {cursor['i']}/{len(queue)} 진행"
        return (f"사용자 {user}, 모델 {world.model_name}, {progress}"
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

    @app.action("atom_undo")
    def undo(ack, body):
        ack()
        if body["user"]["id"] == owner:
            surface.on_undo(body["actions"][0]["value"])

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
        surface.handle_dm(event["ts"], lambda: handle_message(event, say, text))

    def handle_message(event: dict, say, text: str) -> bool:
        """False when it failed and already said so in the DM."""
        if event.get("thread_ts"):
            if not surface.on_thread_reply(event["thread_ts"], text):
                say(text="지금 이 스레드에는 열린 질문이 없어요.", thread_ts=event["thread_ts"])
            return
        return respond(text, say)

    def respond(text: str, say) -> bool:
        """A scenario control word, a command (old ATOM quick commands included), or free text for the agent.
        False when it failed and already said so in the DM."""
        try:
            if text in ("상태", "status"):
                say(text=status())
                return True
            if not args.live and text in ("다음", "next"):
                ok = play_next()
                if ok is None:
                    say(text="시나리오의 이벤트를 모두 지나왔습니다.")
                    return True
                explain_quiet(queue[cursor["i"] - 1], say)
                return ok
            r = commands.handle(text, world, make_event, collector.poll if collector else None, KIND)
            if r is None:
                try:
                    surface.on_user_message(text)
                except Exception:
                    log.exception("DM message failed")
                    say(text="_처리 중 오류가 났습니다. 자세한 내용은 실행 로그에 남겼습니다._")
                    return False
                return True
            if commands.quick(text) == "help" and not args.live:
                say(text=SCENARIO_HELP)
            if r.view == "memory":
                surface.show_memory(0)
            elif r.text:
                surface.post_card(r.text, r.buttons)
            ok = True
            with feed_lock:
                for ev in r.events:
                    ok = run_event(ev) and ok
                    explain_quiet(ev, say)
            if text == "지금" and not r.events:
                say(text="_지금은 새로 알릴 일이 없어요._")
            return ok
        finally:
            surface.refresh_home()

    # ------------------------------------------------------------------ restored old-ATOM buttons, modals, Home tab, /atom
    def as_command(text: str):
        def handler(ack, body):
            ack()
            if body["user"]["id"] == owner:
                surface.handle_dm(None, lambda: respond(text, dm_say))
        return handler

    for action_id, text in (("atom_briefing", "오늘 브리핑"), ("atom_plan_now", "계획"), ("atom_memory", "내 기억"),
                            ("atom_quiet", "오늘만 알림 꺼줘")):
        app.action(action_id)(as_command(text))

    @app.action("atom_nudge")
    def nudge(ack, body):
        ack()
        if body["user"]["id"] == owner:
            on = body["actions"][0]["value"] == "on"
            surface.handle_dm(None, lambda: respond("자동 알림 켜줘" if on else "자동 알림 꺼줘", dm_say))

    @app.action("atom_task_open")
    def task_open(ack, body):
        ack()
        if body["user"]["id"] == owner:
            app.client.views_open(trigger_id=body["trigger_id"], view=views.task_modal(world))

    @app.action("atom_notes_open")
    def notes_open(ack, body):
        ack()
        if body["user"]["id"] == owner:
            app.client.views_open(trigger_id=body["trigger_id"], view=views.notes_modal(world))

    @app.action("atom_mem_page")
    def mem_page(ack, body):
        ack()
        if body["user"]["id"] == owner:
            surface.show_memory(int(body["actions"][0]["value"]), body["message"]["ts"])

    @app.action("atom_mem_del")
    def mem_del(ack, body):
        ack()
        if body["user"]["id"] == owner:
            surface.on_memory_delete(body["actions"][0]["value"], body["message"]["ts"])
            surface.refresh_home()

    @app.action("atom_mem_file")
    def mem_file(ack, body):
        ack()
        if body["user"]["id"] == owner:
            surface.export_memory()

    @app.action("atom_checkin")
    def checkin(ack, body):
        ack()
        if body["user"]["id"] == owner:
            surface.on_checkin(body["actions"][0]["value"], body["message"]["ts"])

    for nav, _ in views.HOME_NAV:
        @app.action("atom_home_" + nav)
        def home_nav(ack, body):
            ack()
            if body["user"]["id"] == owner:
                surface.refresh_home(body["actions"][0]["value"])

    @app.action("atom_task_menu")
    def task_menu(ack, body):
        ack()
        if body["user"]["id"] != owner:
            return
        what, _, tid = body["actions"][0]["selected_option"]["value"].partition(":")
        t = world.task(tid)
        if not t:
            return
        text = f"완료 {tid}" if what == "done" else f"마감 {tid} {(parse_ts(t['due']) + timedelta(days=1)):%Y-%m-%d %H:%M}"
        surface.handle_dm(None, lambda: respond(text, dm_say))

    @app.view("atom_task_submit")
    def task_submit(ack, body, view):
        if body["user"]["id"] != owner:
            ack()
            return
        title, due, minutes, kind = views.task_from_modal(view["state"]["values"])
        if parse_ts(due) <= world.clock():
            ack(response_action="errors", errors={"due": f"지금({world.clock():%m/%d %H:%M})보다 뒤로 골라 주세요."})
            return
        ack()
        t = world.add_task(title, due, minutes, kind)
        surface.post_card(commands.add_task_reply(t), [("atom_plan_now", "계획 짜기", "plan"), ("atom_task_open", "할 일 추가", "task")])
        surface.refresh_home()

    @app.view("atom_notes_submit")
    def notes_submit(ack, body, view):
        ack()
        if body["user"]["id"] != owner:
            return
        if view.get("private_metadata") != memory.notes_version(world):
            dm_say(text="메모가 그사이 바뀌어 저장하지 않았어요. 메모 편집을 다시 열어 주세요.")
            return
        texts = views.notes_from_modal(view["state"]["values"])
        memory.set_notes(world, texts)
        surface.post_card(f"메모를 저장했어요. 지금 기억하는 메모는 {len(texts)}개예요.",
                          [("atom_notes_open", "메모 편집", "notes"), ("atom_memory", "내 기억", "0")])

    @app.event("app_home_opened")
    def home_opened(event):
        if event.get("user") == owner and event.get("tab") == "home":
            surface.home_user = owner
            surface.refresh_home()

    @app.command("/atom")
    def slash(ack, body):
        ack()
        if body.get("user_id") != owner:
            return
        text = (body.get("text") or "").strip() or "도움말"
        form = {"task_form": views.task_modal, "notes_form": views.notes_modal}.get(commands.quick(text) or "")
        if form:
            app.client.views_open(trigger_id=body["trigger_id"], view=form(world))
        else:
            surface.handle_dm(None, lambda: respond(text, dm_say))

    if args.live:
        def watch() -> None:
            stop = threading.Event()
            while True:
                try:
                    with feed_lock:
                        for ev in collector.poll():
                            run_event(ev)
                except Exception:
                    log.exception("poll failed")
                if stop.wait(args.poll):
                    return
        threading.Thread(target=watch, daemon=True).start()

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
