"""What used to be listed as limits in the README, each checked without a model.

Corrections found by content as well as words, projects told apart by names in the body, the kind of a real mail,
a rejection scope the user picks, '5 읽는 중' to a stall question, taking back mail and shares, the block and
state check-ins, a state map corrected by check-ins, and DM lines kept across a restart.
"""

import json

import pytest

from proactive_agent.middleware import run_gates
from proactive_agent.world import World, parse_ts, reject_message, rejection_scope
from slack_app import commands, views
from tests.test_port import at, ev, tool
from tests.test_slack import EVENTS, make, play

KCBS = "학회 프로그램위원회 <pc@kcbs-example.org>"


@pytest.fixture
def seo(tmp_path):
    return World("seo_jiwon", tmp_path / "seo")


def mail(id_, subject, body, at_="2026-12-21T16:35", sender=KCBS, **kw):
    return dict({"id": id_, "from": sender, "subject": subject, "received_at": at_, "body": body}, **kw)


def classify(w, mid):
    return json.loads(tool(w, "classify_message").invoke({"message_id": mid}))


def test_a_new_date_reopens_a_replied_thread_without_any_correction_word(seo):
    at(seo, "2026-12-21T16:40").inbox += [
        mail("m_date", "리뷰어 수락 여부 회신 요청", "리뷰 마감은 12월 24일 18시입니다. 수락 여부를 다시 회신해 주세요."),
        mail("m_same", "리뷰어 수락 여부 회신 요청", "수락 여부를 회신해 주세요.", at_="2026-12-21T16:36")]
    assert run_gates(seo, ev("x1", "2026-12-21T16:40", "message.received", message_id="m_date")) is None
    assert classify(seo, "m_date")["new_in_thread"] == ["d12-24", "t18:00"]
    assert run_gates(seo, ev("x2", "2026-12-21T16:40", "message.received", message_id="m_same"))["gate"] == "handled"


def test_another_project_named_only_in_the_body_is_not_the_replied_thread(seo):
    at(seo, "2026-12-21T16:40").inbox += [
        mail("m_other", "리뷰어 수락 여부 회신 요청", "KSBMB 추계 학회 리뷰어 수락 여부를 회신해 주세요."),
        mail("m_kcbs", "리뷰어 수락 여부 회신 요청", "KCBS 리뷰어 수락 여부를 회신해 주세요.", at_="2026-12-21T16:36")]
    assert run_gates(seo, ev("x3", "2026-12-21T16:40", "message.received", message_id="m_other")) is None
    assert run_gates(seo, ev("x4", "2026-12-21T16:40", "message.received", message_id="m_kcbs"))["gate"] == "handled"  # the sender's own name


def test_a_rejection_of_real_mail_reaches_only_the_same_kind(tmp_path):
    """Real mail has no category: the kind is guessed from sender and subject, else the sender's domain."""
    w = at(World("seo_jiwon", tmp_path / "s"), "2026-12-22T09:10")
    w.inbox += [mail("g_admin", "장비 현황 제출 요청", "양식에 맞춰 제출해 주세요.", sender="행정실 <office@bio.example.ac.kr>"),
                mail("g_admin2", "안전교육 서류 제출", "서류를 제출해 주세요.", sender="행정실 <office@bio.example.ac.kr>"),
                mail("g_friend", "점심 약속", "내일 점심 괜찮은지 회신 부탁해", sender="친구 <friend@mail.example>")]
    w.log({"event_id": "e06", "event_type": "message.received", "ts": "2026-12-21T11:30", "decision": "act", "approval": "rejected",
           "gated": ["send_email"], "rejection_scope": "kind", "rejected_category": "admin"})
    pref = w.memories_dir / "preferences.md"
    pref.write_text(pref.read_text(encoding="utf-8") + "- 답장은 제가 직접 쓸게요 | 출처: e06 승인 거절 | 범위: 같은 종류 메일에 | 상태: 후보\n", encoding="utf-8")
    assert classify(w, "g_admin2")["draft_reply_allowed"] is False
    assert classify(w, "g_friend")["draft_reply_allowed"] is True


def test_the_scope_picked_in_the_window_wins_and_the_agent_is_told_it(tmp_path):
    bridge, slack, surface = make(tmp_path)
    play(surface, "e05")
    surface.on_event(EVENTS["e06"])
    surface.on_reject("e06", "앞으로 모든 메일은 제가 쓸게요", "event")
    rec = bridge.world.final_log()["e06"]
    assert rec["rejection_scope"] == "event" and "(이번 건에만 적용)" in slack.updates[-1]["text"]
    line = next(l for l in (bridge.world.memories_dir / "preferences.md").read_text(encoding="utf-8").splitlines() if "출처: e06" in l)
    assert "범위: 이번 건에만" in line and "[범위" not in line
    assert reject_message("답장은 제가 직접 쓸게요") == "답장은 제가 직접 쓸게요 [범위: 같은 종류 메일에]"
    assert rejection_scope("앞으로 모든 메일은 [범위: 오늘만]") == ("today", "오늘만")
    modal = views_reject = __import__("slack_app.render", fromlist=["reject_modal"]).reject_modal("e06", "D1", "1.0")
    assert [b["block_id"] for b in modal["blocks"]] == ["reason", "scope"] and len(modal["blocks"][1]["element"]["options"]) == 5
    del views_reject


def test_saying_you_are_reading_stops_stall_questions_for_that_task_today(tmp_path):
    bridge, slack, surface = make(tmp_path)
    play(surface, "e03")
    surface.on_event(EVENTS["e04"])
    surface.on_thread_reply(surface.root_ts["e04"], "5번이요, 자료 읽는 중이에요")
    w = bridge.world
    assert w.reading("t_ch3")
    again = ev("e04x", "2026-12-21T10:50", "activity.stall", task_id="t_ch3", file="thesis/ch3.md", minutes=50)
    assert run_gates(at(w, again["ts"]), again)["gate"] == "handled"
    w.now = parse_ts("2026-12-22T10:20")
    assert not w.reading("t_ch3")  # only for that day


def test_an_approved_mail_can_be_taken_back_inside_its_send_window(tmp_path):
    bridge, slack, surface = make(tmp_path)
    play(surface, "e05")
    surface.on_event(EVENTS["e06"])
    surface.on_approve("e06")
    w = bridge.world
    box = json.loads(w.outbox_path.read_text(encoding="utf-8"))
    assert box[-1]["event_id"] == "e06" and box[-1]["sent_at"] == "2026-12-21T11:40"
    assert "atom_undo" in str(slack.updates[-1]["blocks"])
    surface.on_undo("e06")
    assert "메일 보내기를 취소했습니다" in slack.updates[-1]["text"]
    assert json.loads(w.outbox_path.read_text(encoding="utf-8"))[-1]["cancelled_at"] and not any(m["id"] == box[-1]["id"] for m in w.sent_mail())


def test_mail_past_its_send_window_is_reported_not_silently_kept(tmp_path):
    bridge, slack, surface = make(tmp_path)
    play(surface, "e05")
    surface.on_event(EVENTS["e06"])
    surface.on_approve("e06")
    bridge.world.now = parse_ts("2026-12-21T11:45")
    surface.on_undo("e06")
    assert "이미 보냈으므로 되돌리지 못했습니다" in slack.updates[-1]["text"]


def test_an_approved_share_can_be_taken_back(tmp_path):
    bridge, slack, surface = make(tmp_path)
    play(surface, "e11b")
    r = surface.on_event(EVENTS["e12"])
    assert r.out[0].actions[0]["name"] == "share_file"
    surface.on_approve("e12")
    surface.on_undo("e12")
    rows = json.loads(bridge.world.shared_path.read_text(encoding="utf-8"))
    assert rows[-1]["revoked_at"] and "파일 공유를 거뒀습니다" in slack.updates[-1]["text"]


def test_the_planned_block_check_in(seo):
    at(seo, "2026-12-21T08:40").write_day_plan("2026-12-21", [{"start": "10:00", "end": "12:00", "title": "3장", "cell": "창의", "task_id": "t_ch3"}], "plan_x")
    seo.now = parse_ts("2026-12-21T11:30")
    assert commands.block_question(seo) is None  # not over yet
    seo.now = parse_ts("2026-12-21T12:30")
    q = commands.block_question(seo)
    assert q["text"] == "*10:00–12:00에 계획한 ‘학위논문 3장 초안’, 하셨나요?*" and commands.block_question(seo) is None
    reply = commands.answer_checkin(seo, q["key"] + "|done")
    assert seo.task("t_ch3")["estimate_min"] == 120 and "남은 시간을 120분" in reply  # a 2-hour share of 4 hours


def test_the_morning_state_check_in(tmp_path):
    seo = at(World("seo_jiwon", tmp_path / "s"), "2026-12-21T08:30")
    jeong = at(World("jeong_woojin", tmp_path / "j"), "2026-12-21T08:30")
    assert commands.state_card(seo) and commands.state_card(seo) is None and commands.state_card(jeong) is None
    values = {k: {"val": {"selected_option": {"value": v}}} for k, v in (("kss", "3"), ("fatigue", "2"), ("focus", "7"))}
    assert views.state_from_modal(values) == "체크인 졸림 3 피로 2 집중 7"
    assert [b["block_id"] for b in views.state_modal()["blocks"]] == ["kss", "fatigue", "focus"]


def test_check_ins_correct_the_state_map_after_three_in_a_slot(seo):
    slot = lambda: next(s for s in seo.state_map if s["start"] == "10:00")
    assert (slot()["focus"], slot()["fatigue"]) == ("high", "low")
    tired = {"kss": 8, "mental_fatigue": 7, "focus": 2}
    seo.checkins += [dict(tired, id="c1", at="2026-12-14T10:30"), dict(tired, id="c2", at="2026-12-15T11:00")]
    at(seo, "2026-12-21T09:00")
    assert (slot()["focus"], slot()["fatigue"]) == ("high", "low")  # two are not enough
    seo.checkins.append(dict(tired, id="c3", at="2026-12-16T11:30"))
    assert (slot()["focus"], slot()["fatigue"], slot()["calibrated_from"]) == ("low", "high", 3)


def test_dm_lines_survive_a_restart(tmp_path):
    w = at(World("seo_jiwon", tmp_path / "s"), "2026-12-22T10:30")
    w.add_dm("휴가 계획서 냈어요")
    again = World("seo_jiwon", tmp_path / "s")
    assert again.conversation[-1]["text"] == "휴가 계획서 냈어요"


def test_approve_with_changes(tmp_path):
    from slack_app.render import approval_blocks, edit_modal
    bridge, slack, surface = make(tmp_path)
    play(surface, "e05")
    r = surface.on_event(EVENTS["e06"])
    assert "atom_edit" in str(approval_blocks(r.out[0]))
    modal = edit_modal("e06", bridge.actions["e06"][0], "D1", "1.0")
    assert [b["block_id"] for b in modal["blocks"]] == ["to", "subject", "body"]
    surface.on_edit("e06", {"body": "내일 오전까지 제출하겠습니다."})
    sent = json.loads(bridge.world.outbox_path.read_text(encoding="utf-8"))[-1]
    assert sent["body"] == "내일 오전까지 제출하겠습니다." and sent["to"] == bridge.actions["e06"][0]["args"]["to"]
    assert "atom_undo" in str(slack.updates[-1]["blocks"])


def test_an_approval_still_waiting_survives_a_restart(tmp_path):
    from slack_app.bridge import Bridge
    from tests.test_slack import EVENTS as EV
    first = Bridge(World("seo_jiwon", tmp_path / "s"), "scripted", persist=True)
    for e in ("e05", "e06"):
        r = first.handle_event(EV[e])
    assert r.approval == "requested"
    again = Bridge(World("seo_jiwon", tmp_path / "s"), "scripted", persist=True)  # a new process on the same run
    assert again.pending["e06"] and again.decide("e06", "approve").approval == "approved"
    assert json.loads(again.world.outbox_path.read_text(encoding="utf-8"))[-1]["event_id"] == "e06"


def test_a_mail_that_asks_for_an_answer_is_marked_for_a_draft(seo):
    at(seo, "2026-12-21T11:30")
    assert classify(seo, "mail_0114")["reply_expected"] is True
