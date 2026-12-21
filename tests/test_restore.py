"""Old ATOM features restored on the Slack surface: quick commands, 오늘만/자동 알림 끄기, 내 기억 (view, delete,
메모 편집, file export), 왜 이렇게 짰어?, DM context, deadline alerts and button check-ins, the Home tab and the
할 일 추가 modal. Scenario runs keep every change in the run directory, never under data/."""

import json

from proactive_agent.middleware import run_gates
from proactive_agent.tools import make_tools
from proactive_agent.world import DATA, World
from slack_app import commands, memory, views
from slack_app.bridge import Bridge
from slack_app.surface import KIND, Surface
from test_slack import FakeSlack


class Slack(FakeSlack):
    def __init__(self):
        super().__init__()
        self.files, self.homes = [], []

    def files_upload_v2(self, **kw):
        self.files.append(kw)
        return {"ok": True}

    def views_publish(self, **kw):
        self.homes.append(kw)
        return {"ok": True}


def make(tmp_path, user="seo_jiwon"):
    bridge = Bridge(World(user, tmp_path / user), "scripted")
    slack = Slack()
    return bridge, slack, Surface(bridge, slack, "D1")


def ev(id_, ts, type_, **payload):
    return {"id": id_, "ts": ts, "type": type_, "payload": payload}


def texts(slack):
    return "\n".join(p.get("text", "") for p in slack.posts)


def test_quick_commands_follow_the_old_phrases():
    assert commands.quick("오늘만 알림 꺼줘") == "quiet"
    assert commands.quick("자동 알림 켜 주세요") == "nudge on"
    assert commands.quick("왜 이렇게 짰어?") == "why"
    assert commands.quick("할 일 추가") == "task_form"
    assert commands.quick("할 일 추가: 초록 | 마감 12-22 18:00") is None  # the typed form, handled after
    assert commands.quick("지금부터 시작") == "calendar"
    assert commands.quick("현재 계획 알려줘") == "status"
    assert commands.quick("내 기억") == "memory"
    assert commands.quick("장비 현황 제출은 끝냈어요") is None  # free text goes to the agent


def test_mute_holds_or_drops_suggestions_but_not_the_users_own(tmp_path):
    w = World("seo_jiwon", tmp_path / "w")
    mail = ev("e06", "2026-12-21T11:30", "message.received", message_id="mail_0114")
    w.set_event(mail)
    w.set_mute("quiet")
    g = run_gates(w, mail)
    start = w.profile.get("work_hours", {"start": "08:30"})["start"]
    assert (g["decision"], g["gate"], g["until"]) == ("hold", "mute", f"2026-12-22T{start}")
    assert run_gates(w, ev("m1", "2026-12-21T11:30", "user.message", text="안녕")) is None
    own = ev("r1", "2026-12-21T11:30", "reminder.due", task_id="t_review", reminder_set_by="user")
    assert (run_gates(w, own) or {}).get("gate") != "mute"
    w.set_mute("off")
    assert run_gates(w, mail)["decision"] == "silent"
    w.set_mute(None)
    assert w.muted() is None and (run_gates(w, mail) or {}).get("gate") != "mute"
    w.set_mute("quiet")
    w.set_event(ev("x", "2026-12-21T23:59", "day.end", date="2026-12-21"))
    assert w.muted() is None  # 오늘만: over when the working day ends


def test_deleting_a_rejection_line_takes_the_rejection_back(tmp_path):
    w = World("jeong_woojin", tmp_path / "w")
    pref = w.memories_dir / "preferences.md"
    pref.write_text(pref.read_text(encoding="utf-8").rstrip() + "\n\n## 거절 이력\n- 회신 초안은 만들지 말 것 | 출처: e06 승인 거절"
                    " | 확인: 2026-12-21 | 종류: 직접 말함 | 상태: 후보\n", encoding="utf-8")
    w.log({"event_id": "e06", "event_type": "message.received", "ts": "2026-12-21T11:35", "decision": "act",
           "approval": "rejected", "gated": ["send_email"]})
    w.set_event(ev("e10", "2026-12-22T09:10", "message.received", message_id="mail_0201"))
    classify = {t.name: t for t in make_tools(w)}["classify_message"]
    assert json.loads(classify.invoke({"message_id": "mail_0201"}))["draft_reply_allowed"] is False
    line = next(i for i in memory.items(w) if i["text"] == "회신 초안은 만들지 말 것")
    assert memory.delete(w, line["key"])["text"] == "회신 초안은 만들지 말 것"
    assert json.loads(classify.invoke({"message_id": "mail_0201"}))["draft_reply_allowed"] is True
    onboarding = next(i for i in memory.items(w) if "출처: 온보딩" in i["meta"])
    assert not onboarding["deletable"] and memory.delete(w, onboarding["key"]) is None


def test_memory_view_pages_and_notes_round_trip(tmp_path):
    w = World("seo_jiwon", tmp_path / "w")
    memory.set_notes(w, [f"메모 {n}" for n in range(25)])
    first = views.memory_blocks(w, 0)
    labels = [e["text"]["text"] for b in first if b["type"] == "actions" for e in b["elements"]]
    assert "다음 10개" in labels and "이전 10개" not in labels and len(first) <= 50
    assert sum(1 for b in first if b.get("accessory", {}).get("action_id") == "atom_mem_del") == 10
    last = views.memory_blocks(w, 99)  # clamped to the last page
    assert "이전 10개" in [e["text"]["text"] for b in last if b["type"] == "actions" for e in b["elements"]]
    kept = memory.notes(w)[1]["line"]
    memory.set_notes(w, ["메모 1", "새로 쓴 메모"])
    rows = memory.notes(w)
    assert rows[0]["line"] == kept and "출처: 메모 편집" in rows[1]["meta"] and len(rows) == 2
    body = (w.memories_dir / "preferences.md").read_text(encoding="utf-8")
    assert "\n\n\n" not in body and body.count(memory.NOTES) == 1
    modal = views.notes_modal(w)
    values = {b["block_id"]: {"val": {"value": b["element"].get("initial_value", "")}} for b in modal["blocks"] if b["type"] == "input"}
    values["0"]["val"]["value"] = ""
    assert views.notes_from_modal(values) == ["새로 쓴 메모"]


def test_why_dm_context_and_scenario_commands(tmp_path):
    bridge, slack, surface = make(tmp_path)
    surface.on_event(ev("e01", "2026-12-21T08:30", "day.start", date="2026-12-21"))
    assert commands.why(bridge.world, KIND).startswith("아직 승인을 기다리는")
    surface.on_approve("e01")
    why = commands.why(bridge.world, KIND)
    assert "_직전 판단: 2026-12-21 08:30 하루 시작" in why and "참고한 내용" in why
    first = bridge.message("장비 현황 제출은 끝냈어요")
    second = bridge.message("그거 기억해 둬")
    recent = bridge.events[second.event_id]["payload"]["recent"]
    assert "[나] 장비 현황 제출은 끝냈어요" in recent
    if first.out:
        assert "[ATOM]" in recent
    r = commands.handle("완료 t_review", bridge.world, bridge.user_event)
    assert "끝난 일로" in r.text and bridge.world.task("t_review")["status"] == "done"
    r = commands.handle("마감 t_admin 12-24 18:00", bridge.world, bridge.user_event)
    assert r.events[0]["type"] == "deadline.changed" and r.events[0]["id"].startswith("u")
    saved = json.loads((bridge.world.run_dir / "tasks.json").read_text(encoding="utf-8"))
    assert next(t for t in saved if t["id"] == "t_review")["status"] == "done"
    assert next(t for t in json.loads((DATA / "world" / "tasks.json").read_text(encoding="utf-8")) if t["id"] == "t_review")["status"] == "open"
    assert commands.handle("오늘만 알림 꺼줘", bridge.world, bridge.user_event).text.startswith("알겠어요")


def test_what_the_user_asks_for_is_not_gated(tmp_path):
    bridge, slack, surface = make(tmp_path)
    w = bridge.world
    w.set_event(ev("e06", "2026-12-21T11:30", "message.received", message_id="mail_0114"))
    w.set_mute("quiet")
    for title in ("초록", "서론"):
        commands.handle(f"할 일 추가: {title} | 마감 12-22 18:00 | 60분", w, bridge.user_event)
        plan = commands.handle("계획", w, bridge.user_event).events[0]
        assert run_gates(w, plan) is None  # neither the mute nor the same-payload duplicate filter holds it
        w.mark_seen(f'{plan["type"]}:{json.dumps(plan["payload"], sort_keys=True, ensure_ascii=False)}')
    near = commands.handle("알림 좀 꺼줘", w, bridge.user_event)
    assert near is not None and [b[1] for b in near.buttons][:2] == ["오늘만 끄기", "자동 알림 끄기"]


def test_deadline_alert_and_checkins_from_templates(tmp_path):
    bridge, slack, surface = make(tmp_path)
    w = bridge.world
    surface.on_event(ev("e01", "2026-12-21T08:30", "day.start", date="2026-12-21"))
    assert "*마감 알림*" in texts(slack) and "*D-1* " in texts(slack)
    n = len(slack.posts)
    surface._after(ev("e01", "2026-12-21T08:30", "day.start"))
    assert len(slack.posts) == n  # each deadline alert key once
    w.set_event(ev("e10a", "2026-12-22T08:30", "work.start", date="2026-12-22"))
    q = commands.progress_question(w)
    if w.profile["dims"]["reactance"] < commands.REACTANCE_HIGH:
        assert "마감이 12/24 18:00인데" in q["text"]
        assert "30분으로" in commands.answer_checkin(w, q["key"] + "|50")
        assert commands.answer_checkin(w, q["key"] + "|50").startswith("이미 답하셨거나")
    w.set_event(ev("e09", "2026-12-22T22:00", "day.end", date="2026-12-22"))
    day = commands.day_question(w)
    before = len(w.checkins)
    assert "내일은 피로가" in commands.answer_checkin(w, day["key"] + "|drained")
    assert len(w.checkins) == before + 1 and w.checkins[-1]["mental_fatigue"] == 9
    w.set_mute("off")
    n = len(slack.posts)
    surface._after(ev("e14", "2026-12-23T08:30", "work.start"))
    assert len(slack.posts) == n


def test_checkin_button_updates_the_card(tmp_path):
    bridge, slack, surface = make(tmp_path)
    bridge.world.set_event(ev("e09", "2026-12-21T22:00", "day.end", date="2026-12-21"))
    surface._after(bridge.world.current_event)
    ts = slack.posts[-1]["ts"]
    surface.on_checkin("day:2026-12-21|good", ts)
    assert slack.updates[-1]["blocks"][-1]["elements"][0]["text"] == "답: 잘 풀렸어요"
    assert slack.posts[-1]["thread_ts"] == ts and "기록해 두었어요" in slack.posts[-1]["text"]


def test_home_tab_task_modal_and_memory_export(tmp_path):
    bridge, slack, surface = make(tmp_path)
    w = bridge.world
    w.set_event(ev("e01", "2026-12-21T08:30", "day.start", date="2026-12-21"))
    home = views.home_view(w)
    menus = [o["value"] for b in home["blocks"] for o in b.get("accessory", {}).get("options", [])]
    assert len(home["blocks"]) <= 100 and "done:t_review" in menus and "defer:t_review" in menus
    surface.refresh_home()
    assert slack.homes == []  # not opened yet
    surface.home_user = "U1"
    surface.refresh_home("2026-12-28")
    assert slack.homes[-1]["view"]["blocks"][0]["text"]["text"].startswith("12/28~")
    values = {"title": {"val": {"value": " 초록 다듬기 "}}, "duration": {"val": {"selected_option": {"value": "90"}}},
              "due_day": {"val": {"selected_date": "2026-12-23"}}, "due": {"val": {"selected_time": "17:00"}},
              "level": {"val": {"selected_option": {"value": "low"}}}}
    title, due, minutes, kind, importance = views.task_from_modal(values)
    assert importance == 0.6  # 보통 unless picked
    values["importance"] = {"val": {"selected_option": {"value": "0.8"}}}
    assert views.task_from_modal(values)[4] == 0.8
    t = w.add_task(title, due, minutes, kind, importance)
    assert (t["title"], t["due"], t["estimate_min"], t["type"]) == ("초록 다듬기", "2026-12-23T17:00", 90, "반복")
    assert World("seo_jiwon", w.run_dir).task(t["id"])  # kept in the run, read back by a resumed run
    surface.export_memory()
    f = slack.files[-1]
    assert f["filename"] == "atom-memory.md" and "<!-- preferences.md -->" in f["content"]
