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


def slack_email(client, uid: str) -> str | None:
    """The address Slack verified for this member (needs users:read and users:read.email); None without them."""
    try:
        return client.users_info(user=uid)["user"]["profile"].get("email")
    except Exception as e:  # no scope, no network: fall back to asking for the address
        logging.getLogger("atom.slack").info("Slack email unavailable: %s", str(e)[:60])
        return None


def link_actions(app, owner: str, linker, email: str | None, post, ready):
    """The 캘린더 연결 buttons (old cs_link_start / cs_link_verify, plus ATOM's plan calendar). `ready(link)` runs
    whenever the user's calendar and the plan calendar are both in place. Returns the handler for typed text."""
    def show(text: str, buttons) -> None:
        post(text, buttons)
        link = linker.linked(owner)
        if link and link.get("plan"):
            ready(link)

    for action_id, step in (("atom_link_start", lambda: linker.connect(owner, "", email)),
                            ("atom_link_verify", lambda: linker.verify(owner)),
                            ("atom_plan_create", lambda: linker.plan_reply(owner))):
        def handler(ack, body, step=step):
            ack()
            if body["user"]["id"] == owner:
                show(*step())
        app.action(action_id)(handler)
    return lambda text: show(*linker.connect(owner, text, email))


def setup_in_dm(user: str, owner: str, linker, log: logging.Logger) -> dict:
    """What a live run needs first: the onboarding survey (a modal opened from the DM), then the user's own Google
    Calendar and ATOM's plan calendar, linked in the DM. Blocks until both are done."""
    from slack_bolt import App
    from slack_bolt.adapter.socket_mode import SocketModeHandler

    from proactive_agent.onboarding import USERS, summary_text, write_user

    from . import setup, views

    app = App(token=os.environ["SLACK_BOT_TOKEN"])
    channel = app.client.conversations_open(users=owner)["channel"]["id"]
    done, result = threading.Event(), {}

    def post(text: str, buttons=()) -> None:
        app.client.chat_postMessage(channel=channel, text=text, blocks=views.card(text, list(buttons)))

    def ready(link: dict) -> None:
        if not done.is_set():
            result.update(link)
            post("이제 실제 캘린더로 시작합니다. `도움말`로 할 수 있는 일을 볼 수 있어요.")
            done.set()

    typed = link_actions(app, owner, linker, slack_email(app.client, owner), post, ready)

    def profiled() -> bool:
        return (USERS / user / "profile.json").exists()

    def ask_survey() -> None:
        post(setup.COPY["dm_intro"], [("atom_survey_open", setup.COPY["dm_button"], "survey")])

    @app.action("atom_survey_open")
    def survey_open(ack, body):
        ack()
        if body["user"]["id"] == owner and not profiled():
            app.client.views_open(trigger_id=body["trigger_id"], view=setup.survey_view())

    @app.view("atom_survey_submit")
    def survey_submit(ack, body, view):
        if body["user"]["id"] != owner:
            ack()
            return
        kind, out = setup.survey_step(view["state"]["values"], view["private_metadata"])
        if kind == "errors":
            ack(response_action="errors", errors=out)
        elif kind == "next":
            ack(response_action="update", view=out)
        else:
            ack()
            post(setup.COPY["done"] + "\n\n" + summary_text(write_user(out.record(user))))
            typed("")

    app.event("app_home_opened")(lambda: None)  # the Home tab fills in once the run starts

    @app.event("message")
    def answer(event, say):
        if event.get("channel_type") != "im" or event.get("user") != owner or event.get("subtype") or done.is_set():
            return
        if profiled():
            typed(event.get("text") or "")  # without an address this shows the linking guide again
        else:
            ask_survey()

    handler = SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"])
    handler.connect()
    log.info("ATOM Slack: %s 준비(설문, 캘린더 연결)를 DM에서 진행합니다", user)
    if profiled():
        typed("")
    else:
        ask_survey()
    done.wait()
    handler.close()
    return result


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
        need += ["GOOGLE_SERVICE_ACCOUNT_FILE"]
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        raise SystemExit(f".env에 {', '.join(missing)} 값이 필요합니다. slack_app/README.md를 보세요.")

    from slack_bolt import App
    from slack_bolt.adapter.socket_mode import SocketModeHandler

    from proactive_agent.world import World, parse_ts

    from . import commands, memory, views
    from .bridge import Bridge
    from .setup import link_request
    from .surface import KIND, Surface

    user = args.user or os.environ.get("PROACTIVE_USER", "seo_jiwon")
    owner = os.environ["SLACK_USER_ID"]
    collector = linker = None
    if args.live:
        from proactive_agent.google_api import GoogleClient
        from proactive_agent.live import Collector, LiveWorld
        from proactive_agent.onboarding import USERS

        from .setup import Linker

        run_dir = ROOT / "outputs" / "live" / user  # kept between runs: tasks, memories and the decision log live here
        key = os.environ["GOOGLE_SERVICE_ACCOUNT_FILE"]
        google = GoogleClient(key_file=key, tz=os.environ.get("ATOM_TZ", "Asia/Seoul"))
        linker = Linker(google.session, json.loads(Path(key).read_text(encoding="utf-8"))["client_email"])
        link = linker.linked(owner)
        if not (USERS / user / "profile.json").exists() or not (link and link.get("plan")):
            link = setup_in_dm(user, owner, linker, log)  # the user's own profile and calendar, both asked in the DM
        gmail = None
        if os.environ.get("GMAIL_TOKEN_FILE"):
            from proactive_agent.gmail_api import GmailClient
            gmail = GmailClient(token_file=os.environ["GMAIL_TOKEN_FILE"], tz=os.environ.get("ATOM_TZ", "Asia/Seoul"))
        world = LiveWorld(user, run_dir, google, link["calendar"], link["plan"], gmail=gmail)
        world.calendar()  # fail now, with a clear message, if the calendar is no longer shared with the service account
        collector = Collector(world)
    else:
        run_dir = ROOT / "outputs" / "slack" / user
        if run_dir.exists() and not args.keep:
            shutil.rmtree(run_dir)
        world = World(user, run_dir)
    bridge = Bridge(world, args.model, persist=True)  # approvals still waiting survive a restart

    app = App(token=os.environ["SLACK_BOT_TOKEN"])
    channel = app.client.conversations_open(users=owner)["channel"]["id"]
    surface = Surface(bridge, app.client, channel)

    typed_link = None
    if linker:
        def relinked(link: dict) -> None:
            world.primary_calendar, world.plan_calendar, world._cal = link["calendar"], link["plan"], None
        typed_link = link_actions(app, owner, linker, slack_email(app.client, owner), surface.post_card, relinked)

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

    def safe_action(what: str, work) -> None:
        try:
            work()
        except Exception:
            log.exception("%s failed", what)
            dm_say(text=f"_{what} 처리 중 오류가 나서 끝내지 못했습니다. 잠시 뒤 다시 시도해 주세요. 자세한 내용은 실행 로그에 남겼습니다._")
        finally:
            surface.refresh_home()

    @app.action("atom_approve")
    def approve(ack, body):
        ack()
        if body["user"]["id"] == owner:
            safe_action("승인", lambda: surface.on_approve(body["actions"][0]["value"]))

    @app.action("atom_reject")
    def reject(ack, body):
        ack()
        if body["user"]["id"] == owner:
            safe_action("거절 창 열기", lambda: surface.on_reject_click(body["actions"][0]["value"], body["trigger_id"],
                                                                      body["channel"]["id"], body["message"]["ts"]))

    @app.action("atom_undo")
    def undo(ack, body):
        ack()
        if body["user"]["id"] == owner:
            safe_action("되돌리기", lambda: surface.on_undo(body["actions"][0]["value"]))

    @app.view("atom_reject_reason")
    def reject_reason(ack, body, view):
        ack()
        if body["user"]["id"] != owner:
            return
        event_id = view["private_metadata"].split("|")[0]
        values = view["state"]["values"]
        reason = (values["reason"]["text"].get("value") or "").strip()
        scope = ((values.get("scope", {}).get("pick") or {}).get("selected_option") or {}).get("value")
        safe_action("거절", lambda: surface.on_reject(event_id, reason, scope))

    @app.action("atom_edit")
    def edit_click(ack, body):
        ack()
        if body["user"]["id"] == owner:
            safe_action("고쳐서 승인 창 열기", lambda: surface.on_edit_click(body["actions"][0]["value"], body["trigger_id"],
                                                                        body["channel"]["id"], body["message"]["ts"]))

    @app.view("atom_edit_submit")
    def edit_submit(ack, body, view):
        ack()
        if body["user"]["id"] != owner:
            return
        event_id = view["private_metadata"].split("|")[0]
        args = {k: (v["text"].get("value") or "").strip() for k, v in view["state"]["values"].items()}
        safe_action("고쳐서 승인", lambda: surface.on_edit(event_id, args))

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
            if typed_link and link_request(text):
                typed_link(text)
                return True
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

    @app.action("atom_state_open")
    def state_open(ack, body):
        ack()
        if body["user"]["id"] == owner:
            app.client.views_open(trigger_id=body["trigger_id"], view=views.state_modal())

    @app.view("atom_state_submit")
    def state_submit(ack, body, view):
        ack()
        if body["user"]["id"] == owner:
            text = views.state_from_modal(view["state"]["values"])
            surface.handle_dm(None, lambda: respond(text, dm_say))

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
        title, due, minutes, kind, importance = views.task_from_modal(view["state"]["values"])
        if parse_ts(due) <= world.clock():
            ack(response_action="errors", errors={"due": f"지금({world.clock():%m/%d %H:%M})보다 뒤로 골라 주세요."})
            return
        ack()
        t = world.add_task(title, due, minutes, kind, importance)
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
                if any(bridge.pending.values()) or bridge.open_questions:
                    continue  # wait for the person to approve, reject or answer
                if play_next() is None:
                    return
        threading.Thread(target=loop, daemon=True).start()

    log.info("ATOM Slack: %s", status())
    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()


if __name__ == "__main__":
    main()
