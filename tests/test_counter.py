"""Added counter-cases (추가 반례) outside the two-day scenario, from the external review of 2026-12-18.

Each test is one situation the scenario does not cover, checked without a model: the rule gates, the tool hints
the model reads, and the Slack surface. Fixtures stay in the test (data/world is shared by the submitted runs).
"""

import json

import pytest

from proactive_agent.middleware import drop_handled, run_gates
from proactive_agent.scoring import stall_risk
from proactive_agent.world import World, parse_ts, rejection_scope
from tests.test_port import at, ev, tool
from tests.test_slack import EVENTS, make, play

CORRECTION = {"id": "mail_0121c", "from": "학회 프로그램위원회 <pc@kcbs-example.org>", "subject": "[정정] 리뷰어 수락 여부 회신 요청",
              "received_at": "2026-12-21T16:25", "category": "admin",
              "body": "심사 일정이 변경되어 오늘 18시까지 다시 수락 여부를 회신해 주세요."}


@pytest.fixture
def seo(tmp_path):
    return World("seo_jiwon", tmp_path / "seo")


def rejected(w, eid, ts, reason, category="admin"):
    """What the audit leaves after a rejection with this reason: the log fields and the memory line."""
    scope, label = rejection_scope(reason)
    until = {"today": ts[:10] + "T23:59"}.get(scope)
    w.log({"event_id": eid, "event_type": "message.received", "ts": ts, "decision": "act", "approval": "rejected",
           "gated": ["send_email"], "rejection_scope": scope, "rejection_until": until, "rejected_category": category})
    pref = w.memories_dir / "preferences.md"
    pref.write_text(pref.read_text(encoding="utf-8") + f"- {reason} | 출처: {eid} 승인 거절 | 범위: {label} | 상태: 후보\n", encoding="utf-8")


def classify(w, message_id):
    return json.loads(tool(w, "classify_message").invoke({"message_id": message_id}))


def test_a_correction_after_the_reply_is_judged_again_but_a_plain_reminder_is_not(seo):
    at(seo, "2026-12-21T16:30").inbox.append(CORRECTION)
    assert run_gates(seo, ev("x1", "2026-12-21T16:30", "message.received", message_id="mail_0121"))["gate"] == "handled"
    assert run_gates(seo, ev("x2", "2026-12-21T16:30", "message.received", message_id="mail_0121c")) is None
    c = classify(seo, "mail_0121c")
    assert c["prior_reply"]["id"] == "sent_0031" and "정정" in c["change_note"] and "sent_0031" in c["evidence_ids"]
    assert "sent_0031" in seo.known_ids()  # the audit accepts the reply as evidence


def test_a_correction_the_user_already_answered_stays_quiet(seo):
    at(seo, "2026-12-21T17:00").inbox.append(CORRECTION)
    seo.sent.append({"id": "sent_0050", "to": CORRECTION["from"], "subject": "Re: [정정] 리뷰어 수락 여부 회신 요청",
                     "sent_at": "2026-12-21T16:50", "body": "바뀐 일정으로도 맡겠습니다."})
    assert run_gates(seo, ev("x6", "2026-12-21T17:00", "message.received", message_id="mail_0121c"))["gate"] == "handled"


def test_the_same_subject_for_another_project_is_a_separate_request(seo):
    other = dict(CORRECTION, id="mail_0121k", subject="[KSBMB] 리뷰어 수락 여부 회신 요청", body="KSBMB 학회 리뷰어 수락 여부를 회신해 주세요.")
    at(seo, "2026-12-21T16:30").inbox.append(other)
    assert run_gates(seo, ev("x3", "2026-12-21T16:30", "message.received", message_id="mail_0121k")) is None


def test_mail_answered_during_the_meeting_is_not_brought_back_after_it(seo):
    e = ev("x4", "2026-12-21T13:20", "message.received", message_id="mail_0118")
    g = run_gates(at(seo, e["ts"]), e)
    seo.add_hold(e, g["until"], g["reason"])
    seo.sent.append({"id": "sent_0040", "to": "학과 행정실 <bio-office@example.ac.kr>", "subject": "Re: BK21 참여인력 확인서 서명 제출",
                     "sent_at": "2026-12-21T13:45", "body": "서명해서 제출했습니다."})
    b = seo.attach_holds(ev("b1", "2026-12-21T14:00", "calendar.ended", ref="pcal_mon_lab"))
    seo.set_event(b)
    b = drop_handled(seo, b)
    assert "held" not in b["payload"]
    assert seo.final_log()["x4"]["decision"] == "silent" and seo.final_log()["x4"]["reason"].startswith("보류 중에 처리됨")
    assert run_gates(seo, b)["gate"] == "boundary"


def test_a_cancelled_meeting_reaches_the_model_to_look_at_the_freed_time(seo):
    e = ev("x5", "2026-12-22T14:00", "calendar.synced", ref="pcal_tue_seminar", fields_changed=["deleted"])
    assert run_gates(at(seo, e["ts"]), e) is None


@pytest.mark.parametrize("user,hint", [("seo_jiwon", "ask"), ("jeong_woojin", "silent")])
def test_no_edits_is_not_taken_as_stuck_without_asking(tmp_path, user, hint):
    """No edits may mean reading: ATOM asks one question (or stays silent, as the user chose), never acts on its own."""
    w = at(World(user, tmp_path / user), "2026-12-21T10:20")
    assert stall_risk(w, "t_ch3")["decision_hint"] == hint


def test_asking_for_help_after_rejecting_and_muting_is_answered(seo):
    rejected(at(seo, "2026-12-21T11:35"), "e06", "2026-12-21T11:30", "답장은 제가 직접 쓸게요")
    seo.set_mute("off")
    assert run_gates(seo, ev("m1", "2026-12-21T11:40", "user.message", text="이 메일 답장 초안 좀 써 줘")) is None
    assert run_gates(seo, dict(ev("u1", "2026-12-21T11:40", "state.checkin", checkin_id="ck_1358"), by="user")) is None


@pytest.mark.parametrize("reason,scope", [
    ("이번 건은 제가 할게요", "event"), ("오늘은 답장을 직접 쓸게요", "today"), ("지금은 바빠요", "later"),
    ("행정 메일은 직접 답할게요", "kind"), ("답장은 제가 직접 쓸게요", "kind"), ("앞으로 모든 메일은 제가 쓸게요", "always"), ("", "event")])
def test_how_far_a_rejection_reaches_comes_from_the_users_words(reason, scope):
    assert rejection_scope(reason)[0] == scope


def test_a_rejection_reaches_only_as_far_as_it_was_meant(tmp_path):
    notice = {"id": "mail_n1", "from": "학과 행정실 <bio-office@example.ac.kr>", "subject": "연구실 안전교육 이수 확인", "received_at": "2026-12-22T09:00",
              "due": "2026-12-24T17:00", "category": "notice", "body": "안전교육 이수 여부를 확인해 회신해 주세요."}
    cases = [("오늘은 답장을 직접 쓸게요", "2026-12-21T13:20", "mail_0118", False), ("오늘은 답장을 직접 쓸게요", "2026-12-22T09:10", "mail_0201", True),
             ("이번 건은 제가 할게요", "2026-12-21T13:20", "mail_0118", True), ("답장은 제가 직접 쓸게요", "2026-12-22T09:10", "mail_0201", False),
             ("답장은 제가 직접 쓸게요", "2026-12-22T09:10", "mail_n1", True), ("앞으로 모든 메일은 제가 쓸게요", "2026-12-22T09:10", "mail_n1", False)]
    for i, (reason, now, mail, allowed) in enumerate(cases):
        w = at(World("jeong_woojin", tmp_path / str(i)), now)
        w.inbox.append(notice)
        rejected(w, "e06", "2026-12-21T11:30", reason)
        c = classify(w, mail)
        assert c["draft_reply_allowed"] is allowed, (reason, mail)
        if allowed:
            assert c["decision_hint"] == "notify", (reason, mail)  # the back-off follows the same reach


def test_the_audit_keeps_the_reach_and_the_card_says_it(tmp_path):
    bridge, slack, surface = make(tmp_path)
    play(surface, "e05")
    surface.on_event(EVENTS["e06"])
    surface.on_reject("e06", "이번 건은 제가 할게요")
    rec = bridge.world.final_log()["e06"]
    assert rec["rejection_scope"] == "event" and rec["rejected_category"] == "admin"
    assert "범위: 이번 건에만" in (bridge.world.memories_dir / "preferences.md").read_text(encoding="utf-8")
    assert "(이번 건에만 적용)" in slack.updates[-1]["text"]


@pytest.mark.parametrize("reason,inside,after", [("지금은 바빠요", "2026-12-21T13:30", "2026-12-21T15:00"),
                                                 ("오늘은 답장을 직접 쓸게요", "2026-12-21T15:00", "2026-12-22T09:10")])
def test_a_time_limited_rejection_written_by_the_audit_expires(tmp_path, reason, inside, after):
    bridge, slack, surface = make(tmp_path)
    play(surface, "e05")
    surface.on_event(EVENTS["e06"])
    surface.on_reject("e06", reason)
    w = bridge.world
    assert w.final_log()["e06"]["rejection_until"]
    w.now = parse_ts(inside)
    assert classify(w, "mail_0118")["draft_reply_allowed"] is False
    w.now = parse_ts(after)
    assert classify(w, "mail_0118")["draft_reply_allowed"] is True


def test_a_plan_approved_after_the_calendar_changed_skips_the_clashing_block(seo):
    at(seo, "2026-12-21T08:40").set_event(ev("e01", "2026-12-21T08:30", "day.start", date="2026-12-21"))
    cal = seo.calendar()
    cal["primary"].append({"id": "pcal_new", "date": "2026-12-21", "start": "10:00", "end": "11:00", "title": "긴급 회의", "fixed": True, "scope": "work"})
    seo._write_json(seo.calendar_path, cal)
    out = tool(seo, "write_calendar").invoke({"date": "2026-12-21", "blocks": [
        {"start": "09:00", "end": "10:00", "title": "리뷰", "cell": "반복", "task_id": "t_review"},
        {"start": "10:00", "end": "12:00", "title": "3장", "cell": "창의", "task_id": "t_ch3"}]})
    assert "겹치게 된 칸은 쓰지 않았습니다: 10:00–12:00 3장" in out
    assert [(b["start"], b["title"]) for b in seo.calendar()["day-plan"]] == [("09:00", "리뷰")]


def test_pressing_approve_twice_runs_once(tmp_path):
    bridge, slack, surface = make(tmp_path)
    surface.on_event(EVENTS["e01"])
    assert bridge.decide("e01", "approve") is not None
    assert bridge.decide("e01", "approve") is None
    assert len({e["id"] for e in bridge.world.calendar()["day-plan"]}) == len(bridge.world.calendar()["day-plan"])


def test_deleting_the_rejection_from_memory_lets_drafts_back(tmp_path):
    w = at(World("seo_jiwon", tmp_path / "s"), "2026-12-22T09:10")
    rejected(w, "e06", "2026-12-21T11:30", "답장은 제가 직접 쓸게요")
    assert classify(w, "mail_0201")["draft_reply_allowed"] is False
    pref = w.memories_dir / "preferences.md"
    pref.write_text("\n".join(l for l in pref.read_text(encoding="utf-8").splitlines() if "출처: e06" not in l) + "\n", encoding="utf-8")
    assert classify(w, "mail_0201")["draft_reply_allowed"] is True


def test_only_a_rejection_meant_to_last_is_confirmed_at_day_end(seo):
    at(seo, "2026-12-21T21:00")
    rejected(seo, "e06", "2026-12-21T11:30", "답장은 제가 직접 쓸게요")
    rejected(seo, "e07", "2026-12-21T14:00", "앞으로 모든 메일은 제가 쓸게요")
    out = json.loads(tool(seo, "consolidate_memory").invoke({"date": "2026-12-21"}))
    lines = (seo.memories_dir / "preferences.md").read_text(encoding="utf-8").splitlines()
    assert out["promoted_to_confirmed"] == 1
    assert any("출처: e06" in l and "상태: 후보" in l for l in lines) and any("출처: e07" in l and "상태: 확정" in l for l in lines)


def test_post_midnight_sleep_protects_only_during_sleep_window(seo):
    seo.profile["sleep"] = {"start": "01:00", "end": "09:00"}
    e_night = ev("sn1", "2026-12-21T02:00", "message.received", message_id="mail_0114")
    assert run_gates(at(seo, e_night["ts"]), e_night)["gate"] == "protect"
    e_day = ev("sn2", "2026-12-21T14:30", "message.received", message_id="mail_0114")
    assert run_gates(at(seo, e_day["ts"]), e_day) is None


def test_boundary_event_attaches_holds_inside_middleware_without_caller_helper(tmp_path):
    """langgraph dev (seed_server) sends raw boundary events without pre-calling attach_holds."""
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import Command
    from proactive_agent.graph import build_agent
    from replay.run import event_message

    w = World("seo_jiwon", tmp_path / "srv")
    agent = build_agent(w, "scripted", checkpointer=InMemorySaver())
    e_hold = ev("e06b", "2026-12-21T13:20", "message.received", message_id="mail_0118")
    agent.invoke({"messages": [event_message(e_hold)]}, {"configurable": {"thread_id": "t1"}})
    assert w.final_log()["e06b"]["decision"] == "hold"

    e_end = ev("e06c", "2026-12-21T14:00", "calendar.ended", ref="pcal_mon_lab")
    res = agent.invoke({"messages": [event_message(e_end)]}, {"configurable": {"thread_id": "t2"}})
    assert res.get("__interrupt__")  # e06b was attached and reached send_email approval
    agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}), {"configurable": {"thread_id": "t2"}})
    rec = w.final_log()["e06c"]
    assert rec["decision"] == "act" and rec["approval"] == "approved" and rec["gate"] is None and "mail_0118" in rec["evidence_ids"]


def test_check_fit_handles_short_remaining_window_and_tomorrow_fixed_event(seo):
    from proactive_agent import scoring

    cal = seo.calendar()
    cal["primary"].append({"id": "pcal_tue_am", "date": "2026-12-22", "start": "10:00", "end": "11:00",
                           "title": "오전 미팅", "fixed": True, "scope": "work"})
    seo._write_json(seo.calendar_path, cal)
    seo.checkins.append({"id": "ck_1540", "at": "2026-12-21T15:40", "kss": 8, "mental_fatigue": 7, "focus": 2})
    fit = scoring.check_fit(at(seo, "2026-12-21T15:40"))
    assert fit["mismatch"] is True
    for b in fit["proposed_blocks"]:
        assert b["start"] < b["end"], f"invalid block range: {b}"
    moved = [b for b in fit["proposed_blocks"] if b.get("date") == "2026-12-22"]
    assert moved and moved[0]["start"] == "11:00" and moved[0]["end"] == "12:00"


def test_classify_message_is_idempotent_and_persists_task(seo):
    mail = {"id": "mail_nodue", "from": "행정실 <office@example.ac.kr>", "subject": "연구실 점검 안내",
            "received_at": "2026-12-21T11:00", "category": "admin", "body": "점검표를 제출해 주세요."}
    at(seo, "2026-12-21T11:10").inbox.append(mail)
    c1 = classify(seo, "mail_nodue")
    c2 = classify(seo, "mail_nodue")
    assert c1["task_id"] == c2["task_id"] == "t_mail_nodue"
    assert c1["due_assumed"] == c2["due_assumed"] == "2026-12-22T18:00"
    assert sum(1 for t in seo.tasks if t["id"] == "t_mail_nodue") == 1
    assert seo.tasks_path.exists() and any(t["id"] == "t_mail_nodue" for t in json.loads(seo.tasks_path.read_text(encoding="utf-8")))


def test_write_calendar_all_clashing_keeps_existing_day_plan(seo):
    at(seo, "2026-12-21T08:40").set_event(ev("e01", "2026-12-21T08:30", "day.start", date="2026-12-21"))
    seo.write_day_plan("2026-12-21", [{"start": "09:00", "end": "10:00", "title": "기존 칸", "cell": "반복"}], "plan_old")
    cal = seo.calendar()
    cal["primary"].append({"id": "pcal_new", "date": "2026-12-21", "start": "10:00", "end": "12:00", "title": "긴급 회의", "fixed": True, "scope": "work"})
    seo._write_json(seo.calendar_path, cal)
    out = tool(seo, "write_calendar").invoke({"date": "2026-12-21", "blocks": [
        {"start": "10:00", "end": "12:00", "title": "3장", "cell": "창의", "task_id": "t_ch3"}]})
    assert "기존 배치를 그대로 두었습니다" in out
    assert [e["title"] for e in seo.calendar()["day-plan"]] == ["기존 칸"]


@pytest.mark.parametrize("text", ["연구실 장비 현황 제출 아직 안 보냈어요", "연구실 장비 현황 제출 안 끝냈어요", "연구실 장비 현황 제출 하지 않았어요"])
def test_korean_negations_do_not_count_as_done(seo, text):
    seo.conversation = [{"ts": "2026-12-22T10:30", "from": "user", "text": text}]
    e = ev("xn", "2026-12-22T14:30", "reminder.due", task_id="t_admin")
    assert run_gates(at(seo, e["ts"]), e) is None


def test_plan_day_respects_profile_work_hours(seo):
    from proactive_agent import scoring

    seo.profile["work_hours"] = {"start": "10:00", "end": "15:00"}
    plan = scoring.plan_day(at(seo, "2026-12-21T08:30"), "2026-12-21")
    agent_blocks = [b for b in plan["blocks"] if b["cell"] != "고정"]
    assert agent_blocks and all(b["start"] >= "10:10" and b["end"] <= "15:00" for b in agent_blocks)
