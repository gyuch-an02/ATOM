"""The KAIROS mechanisms ported into the agent: hold and re-delivery at boundaries, already-handled
checks (sent box, DM), resend and personal-mail filters, the daily cap, back-off after a rejection,
personal and work schedule separation, and delivery confirmation on the Slack surface."""

import json

import pytest

from proactive_agent.middleware import delivered_today, run_gates
from proactive_agent.tools import make_tools
from proactive_agent.world import World, content_key, parse_ts
from slack_app.bridge import Bridge
from slack_app.surface import Surface


def at(w: World, ts: str) -> World:
    w.now = parse_ts(ts)
    return w


def ev(i, ts, t, **payload):
    return {"id": i, "ts": ts, "type": t, "payload": payload}


@pytest.fixture
def seo(tmp_path):
    return World("seo_jiwon", tmp_path / "seo")


def tool(w: World, name: str):
    return next(t for t in make_tools(w) if t.name == name)


def test_mail_during_a_meeting_is_held_and_comes_back_once_when_it_ends(seo):
    e = ev("x1", "2026-12-21T13:20", "message.received", message_id="mail_0118")
    g = run_gates(at(seo, e["ts"]), e)
    assert (g["decision"], g["until"]) == ("hold", "2026-12-21T14:00")
    seo.add_hold(e, g["until"], g["reason"])
    assert seo.attach_holds(ev("b0", "2026-12-21T13:50", "calendar.ended")) ["payload"] == {}  # not yet
    b = seo.attach_holds(ev("b1", "2026-12-21T14:00", "calendar.ended", ref="pcal_mon_lab"))
    assert [h["id"] for h in b["payload"]["held"]] == ["x1"]
    assert "held" not in seo.attach_holds(ev("b2", "2026-12-21T15:00", "calendar.ended"))["payload"]  # released once
    assert run_gates(at(seo, "2026-12-21T15:00"), ev("b2", "2026-12-21T15:00", "calendar.ended"))["gate"] == "boundary"


def test_work_mail_in_personal_evening_waits_for_next_work_start(seo):
    e = ev("x2", "2026-12-21T19:30", "message.received", message_id="mail_0125")
    g = run_gates(at(seo, e["ts"]), e)
    assert (g["decision"], g["until"]) == ("hold", "2026-12-22T08:30") and "개인 일정" in g["reason"]


def test_reply_already_in_the_sent_box_is_silent_only_after_it_was_sent(seo):
    e = ev("x3", "2026-12-21T16:30", "message.received", message_id="mail_0121")
    assert run_gates(at(seo, e["ts"]), e)["gate"] == "handled"
    seo.inbox = [dict(m, received_at="2026-12-21T16:00") if m["id"] == "mail_0121" else m for m in seo.inbox]
    assert run_gates(at(seo, "2026-12-21T16:05"), e) is None  # the reply went out at 16:10


def test_reminder_the_user_said_is_done_in_the_dm_is_silent(seo):
    e = ev("x4", "2026-12-22T14:30", "reminder.due", task_id="t_admin")
    assert run_gates(at(seo, e["ts"]), e)["gate"] == "handled"
    assert run_gates(at(seo, "2026-12-21T14:30"), dict(e, ts="2026-12-21T14:30")) is None  # before the DM


def test_resend_with_a_new_id_is_silent(seo):
    at(seo, "2026-12-22T09:40")
    seo.mark_seen(content_key(seo.message("mail_0201")))
    assert run_gates(seo, ev("x5", "2026-12-22T09:40", "message.received", message_id="mail_0202"))["gate"] == "prefilter"


def test_personal_mailbox_stays_out_of_the_work_lane(seo):
    e = ev("x6", "2026-12-22T10:30", "message.received", message_id="mail_0207")
    assert run_gates(at(seo, e["ts"]), e)["gate"] == "scope"


def test_daily_cap_gates_after_the_limit(seo):
    at(seo, "2026-12-22T11:00")
    for i in range(seo.profile["daily_message_cap"]):
        seo.log({"event_id": f"m{i}", "ts": "2026-12-22T10:00", "decision": "act", "message": "알림"})
    seo.log({"event_id": "m_fail", "ts": "2026-12-22T10:00", "decision": "act", "message": "알림", "delivered": False})
    g = run_gates(seo, ev("x7", "2026-12-22T11:00", "block.upcoming", task_id="t_ch3"))
    assert g["gate"] == "cap"


def test_personal_events_show_only_as_busy_and_are_never_planned_over(seo):
    at(seo, "2026-12-22T13:00")
    dentist = next(e for e in seo.events_on("2026-12-22") if e["id"] == "pcal_tue_dentist")
    assert dentist["title"] == "개인 일정" and "치과" not in json.dumps(seo.events_on("2026-12-22"), ensure_ascii=False)
    seo.write_day_plan("2026-12-22", [{"start": "17:00", "end": "18:00", "title": "리뷰", "cell": "반복", "task_id": "t_review"},
                                      {"start": "14:00", "end": "15:00", "title": "리뷰", "cell": "반복", "task_id": "t_review"}], "t")
    assert [(b["start"], b["end"]) for b in seo.calendar()["day-plan"]] == [("14:00", "15:00")]


def reject(w):
    """The line the rejection leaves in preferences.md (the agent or the audit writes it); a rejection counts while it is there."""
    pref = w.memories_dir / "preferences.md"
    pref.write_text(pref.read_text(encoding="utf-8") + "\n## 거절 이력\n- 회신 초안 없이 | 출처: e06 승인 거절 | 확인: 2026-12-21"
                    " | 종류: 직접 말함 | 상태: 후보\n", encoding="utf-8")


def test_backoff_after_rejection_only_for_resistant_users_and_not_for_todays_deadline(tmp_path):
    for user, expect in (("seo_jiwon", "notify"), ("jeong_woojin", "batch_only")):
        w = at(World(user, tmp_path / user), "2026-12-22T09:10")
        reject(w)
        w.log({"event_id": "e06", "event_type": "message.received", "ts": "2026-12-21T11:30", "decision": "act",
               "approval": "rejected", "gated": ["send_email"]})
        c = json.loads(tool(w, "classify_message").invoke({"message_id": "mail_0201"}))
        assert c["decision_hint"] == expect and c["draft_reply_allowed"] is False
    w = at(World("jeong_woojin", tmp_path / "j2"), "2026-12-21T14:00")
    reject(w)
    w.log({"event_id": "e06", "ts": "2026-12-21T11:30", "decision": "act", "approval": "rejected", "gated": ["send_email"]})
    assert json.loads(tool(w, "classify_message").invoke({"message_id": "mail_0118"}))["decision_hint"] == "notify"  # due today


def test_schedule_notice_points_at_the_changed_event(seo):
    c = json.loads(tool(at(seo, "2026-12-22T08:30"), "classify_message").invoke({"message_id": "mail_0125"}))
    assert c["kind"] == "schedule_notice" and [a["id"] for a in c["affects"]] == ["pcal_tue_seminar"]


class BrokenSlack:
    def chat_postMessage(self, **kw):
        raise RuntimeError("channel_not_found")


def test_failed_slack_delivery_is_logged_as_not_delivered(tmp_path):
    bridge = Bridge(World("seo_jiwon", tmp_path / "s"), "scripted")
    surface = Surface(bridge, BrokenSlack(), "D1")
    surface.on_event({"id": "e01", "ts": "2026-12-21T08:30", "type": "day.start", "payload": {"date": "2026-12-21"}})
    assert bridge.world.final_log()["e01"]["delivered"] is False


def test_audit_reads_message_text_from_content_blocks(seo):
    """Gemini returns content as a list of blocks; the user-facing message must still be logged."""
    from langchain_core.messages import AIMessage, HumanMessage
    from proactive_agent.middleware import DecisionAuditMiddleware
    e = ev("x9", "2026-12-21T10:20", "activity.stall", task_id="t_ch3")
    msgs = [HumanMessage(content="[event] " + json.dumps(e), additional_kwargs={"event": e}),
            AIMessage(content=[{"type": "text", "text": "어디에서 막혀 있나요?"}])]
    DecisionAuditMiddleware(at(seo, e["ts"])).after_agent({"messages": msgs})
    assert seo.final_log()["x9"]["message"].startswith("어디에서 막혀 있나요?\n\n근거 확인 실패")  # no record_decision: told, not only logged


def test_saying_it_is_not_done_yet_does_not_count_as_done(seo):
    seo.conversation = [{"ts": "2026-12-22T10:30", "from": "user", "text": "장비 현황 제출은 아직 못 했어요"}]
    e = ev("x8", "2026-12-22T14:30", "reminder.due", task_id="t_admin")
    assert run_gates(at(seo, e["ts"]), e) is None


def test_every_seed_memory_fact_carries_its_provenance_kind():
    from proactive_agent.world import DATA
    lines = [l for p in DATA.glob("users/*/memories/**/*.md") for l in p.read_text(encoding="utf-8").splitlines() if "출처:" in l]
    assert lines and all("종류:" in l and "확인:" in l for l in lines)


def test_planner_leaves_out_a_task_the_user_said_is_done(seo):
    from proactive_agent import scoring
    ids = [b.get("task_id") for b in scoring.plan_day(at(seo, "2026-12-22T13:00"), "2026-12-22")["blocks"]]
    assert "t_admin" not in ids and "t_review" in ids  # the 10:30 DM says the equipment report went in


def test_free_text_in_the_dm_is_answered_and_counts_as_already_handled(tmp_path):
    from tests.test_slack import FakeSlack
    bridge = Bridge(World("seo_jiwon", tmp_path / "s"), "scripted")
    slack = FakeSlack()
    surface = Surface(bridge, slack, "D1")
    bridge.world.conversation = []  # only what is typed here counts
    surface.on_event(ev("e10", "2026-12-22T10:00", "message.received", message_id="mail_0201"))
    assert run_gates(at(bridge.world, "2026-12-22T14:30"), ev("r0", "2026-12-22T14:30", "reminder.due", task_id="t_admin")) is None
    at(bridge.world, "2026-12-22T10:00")
    surface.on_user_message("연구실 장비 현황 제출은 방금 했어요")
    assert slack.posts[-1]["text"] and bridge.world.final_log()["m1"]["decision"] == "act"
    r = surface.on_event(ev("r1", "2026-12-22T14:30", "reminder.due", task_id="t_admin"))
    assert r.gate == "handled"


def test_slack_text_is_mrkdwn_and_long_text_is_not_cut():
    from slack_app.render import sections, to_mrkdwn
    assert "*학위논문*" in to_mrkdwn("**학위논문**을 두었어요") and "**" not in to_mrkdwn("**학위논문**을")
    blocks = sections("가" * 2000 + "\n\n" + "나" * 2000)
    assert len(blocks) == 2 and sum(len(b["text"]["text"]) for b in blocks) == 4000


def test_a_draft_named_in_a_message_is_posted_in_its_thread(tmp_path):
    from tests.test_slack import EVENTS, make, play
    bridge, slack, surface = make(tmp_path)
    play(surface, "e02")
    root = surface.root_ts["e02"]
    attached = [p for p in slack.posts if p.get("thread_ts") == root and p["text"].startswith("/outputs/")]
    assert attached and "blocks" in attached[0]


def test_an_approved_plan_can_be_taken_back(tmp_path):
    from tests.test_slack import EVENTS, make
    bridge, slack, surface = make(tmp_path)
    surface.on_event(EVENTS["e01"])
    surface.on_approve("e01")
    assert any(e["private"]["plan_id"] == "plan_e01" for e in bridge.world.calendar()["day-plan"])
    assert slack.updates[-1]["blocks"][-1]["elements"][0]["action_id"] == "atom_undo"
    surface.on_undo("e01")
    assert not any(e["private"]["plan_id"] == "plan_e01" for e in bridge.world.calendar()["day-plan"])
    assert bridge.world.final_log()["e01"]["undone"] is True
    assert "atom_undo" not in str(slack.updates[-1]["blocks"])
    surface.on_undo("e01")  # a second press changes nothing
    assert slack.posts[-1]["text"].startswith("_되돌릴")


def test_a_preference_said_in_the_dm_is_kept_as_said_directly(tmp_path):
    from tests.test_slack import make
    bridge, slack, surface = make(tmp_path)
    surface.on_user_message("앞으로 행정 메일은 오후 네 시에 몰아서 알려 주세요")
    text = (bridge.world.memories_dir / "preferences.md").read_text(encoding="utf-8")
    head, rest = text.split("## DM에서 말한 선호", 1)
    assert "오후 네 시에 몰아서" in rest.split("## 거절 이력")[0] and "종류: 직접 말함 | 상태: 확정" in rest


def test_answers_to_the_user_do_not_count_toward_the_daily_cap(tmp_path):
    w = at(World("jeong_woojin", tmp_path / "j"), "2026-12-21T09:00")
    for i in range(8):
        w.log({"event_id": f"m{i}", "event_type": "user.message", "ts": "2026-12-21T09:00", "decision": "act", "message": "네"})
    assert delivered_today(w) == 0


def test_undo_after_a_later_replan_reports_nothing_to_take_back(tmp_path):
    w = at(World("seo_jiwon", tmp_path / "u"), "2026-12-21T09:00")
    w.write_day_plan("2026-12-21", [{"start": "10:00", "end": "11:00", "title": "A"}], "plan_a")
    w.write_day_plan("2026-12-21", [{"start": "10:00", "end": "12:00", "title": "B"}], "plan_b")
    assert w.undo_day_plan("plan_a") is None
    assert w.undo_day_plan("plan_b") == 1  # back to the state before B, which is A
    assert [e["title"] for e in w.calendar()["day-plan"] if e["private"].get("plan_id") in ("plan_a", "plan_b")] == ["A"]


def test_a_dm_gets_eyes_then_hourglass_then_check_or_warning(tmp_path):
    """The reaction states of the earlier ATOM: seen, working, answered, failed (and said so)."""
    from tests.test_slack import FakeSlack, make
    bridge, slack, surface = make(tmp_path)
    assert surface.handle_dm("1.0", lambda: None) is True
    assert slack.reactions == ["eyes", "hourglass_flowing_sand", "-hourglass_flowing_sand", "white_check_mark"]

    slack.reactions = []
    def boom():
        raise RuntimeError("model down")
    assert surface.handle_dm("2.0", boom) is False
    assert slack.reactions == ["eyes", "hourglass_flowing_sand", "-hourglass_flowing_sand", "warning"]
    assert "문제가 생겨" in slack.posts[-1]["text"] and "model down" not in slack.posts[-1]["text"]

    class NoScope(FakeSlack):
        def reactions_add(self, **kw):
            raise Exception("missing_scope")
    surface.client = NoScope()
    assert surface.handle_dm("3.0", lambda: None) is True  # works on without reactions
    assert "reactions_add" in surface._reactions_off