"""Onboarding: the item bank, scoring, the chat flow, and that the agent follows what it produced."""

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from langgraph.checkpoint.memory import MemorySaver  # noqa: E402

from proactive_agent import onboarding as ob  # noqa: E402
from proactive_agent import scoring  # noqa: E402
from proactive_agent.onboarding_graph import make_graph  # noqa: E402
from proactive_agent.prompts import build_system_prompt  # noqa: E402
from proactive_agent.world import DATA, World, parse_ts  # noqa: E402

USERS = DATA / "users"


def record(user):
    return json.loads((USERS / user / "onboarding.json").read_text(encoding="utf-8"))


def test_item_bank_follows_the_prd():
    assert [i.no for i in ob.ITEMS] == list(range(1, 39))
    assert {i.no for i in ob.ITEMS if i.reverse} == {3, 8, 10, 14, 24, 28}
    scored = sorted(n for _, items in ob.DIMENSIONS.values() for n in items)
    assert scored == [n for n in range(1, 29) if n != 19]  # 19 is the contrast item, kept apart
    assert {ob.ITEM[n].kind for n in range(20, 25)} == {"freq5"}
    assert ob.ITEM[38].optional


def test_scores_run_from_0_to_100_with_reverse_items():
    low = {n: 1 for n in range(1, 29)}
    high = {n: (7 if ob.ITEM[n].kind == "agree7" else 5) for n in range(1, 29)}
    # every item at its lowest: plain items give 0, reverse items give the top, so a trait sits between
    assert ob.pomp([1, 2, 4], low) == 0 and ob.pomp([1, 2, 4], high) == 100
    assert ob.pomp([3], low) == 100 and ob.pomp([3], high) == 0
    assert ob.pomp([20, 21, 22, 23], high) == 100
    assert ob.round_half_up(62.5) == 63


@pytest.mark.parametrize("user", ["seo_jiwon", "jeong_woojin"])
def test_persona_profiles_come_from_their_answers(user):
    saved = json.loads((USERS / user / "profile.json").read_text(encoding="utf-8"))
    assert ob.build_profile(record(user)) == saved
    assert saved["source"]["kind"] == "persona"


def test_chronotype_corrects_for_sleep_debt_and_alarm():
    a = ob.normalize_answers(record("jeong_woojin")["answers"])
    c = ob.chronotype(a)
    assert c["msf"] == "03:45" and c["msf_sc"] == "03:34"  # free-day sleep 8.5h > weekly mean 8.14h
    a[37] = True
    del a[38]
    c = ob.chronotype(a)
    assert c["reliability"] == "낮음"
    assert c["peak_prior"]["source"] == "수면 중간점으로 추정"
    assert c["peak_prior"]["start"] == "10:00"  # 11:00 centre moved 0.4h earlier, rounded to the hour


@pytest.mark.parametrize("text,expected", [
    ("23:30 7:30", ["23:30", "07:30"]),
    ("23시 반 7시 30분", ["23:30", "07:30"]),
    ("0:30, 9:00", ["00:30", "09:00"]),
    ("10-12", ["10:00", "12:00"]),
    ("10시~12시", ["10:00", "12:00"]),
])
def test_time_answers_parse(text, expected):
    assert ob._times(text) == expected


def _reply(no, v):
    item = ob.ITEM[no]
    if item.kind in ("agree7", "freq5", "workdays"):
        return str(v)
    if item.kind == "pref":
        return str([k for k, _ in ob.PREF_CHOICES].index(v) + 1)
    if item.kind == "voice":
        return str([k for k, _ in ob.VOICE_CHOICES].index(v) + 1)
    if item.kind == "sleep":
        return f"{v['sleep']} {v['wake']}"
    if item.kind == "yesno":
        return "예" if v else "아니오"
    return f"{int(v['start'][:2])}-{int(v['end'][:2])}"


def test_chat_onboarding_writes_the_same_profile(tmp_path):
    rec = record("seo_jiwon")
    g = make_graph(tmp_path, user_id="new_user", checkpointer=MemorySaver())
    cfg = {"configurable": {"thread_id": "t"}}

    def say(text):
        return g.invoke({"messages": [{"role": "user", "content": text}]}, cfg)["messages"][-1].content

    assert "ATOM" in say("시작")
    for text in (rec["name"], rec["role"], rec["goal"]):
        say(text)
    assert say("9").startswith("1부터 7까지")  # out of range: the same question again
    say("5")
    assert "문항 1 / 38" in say("뒤로")  # back to item 1, its answer dropped
    last = ""
    for no in range(1, 39):
        last = say(_reply(no, rec["answers"][str(no)]))
    assert "그래서 ATOM은 이렇게 움직입니다" in last
    made = json.loads((tmp_path / "new_user" / "profile.json").read_text(encoding="utf-8"))
    persona = json.loads((USERS / "seo_jiwon" / "profile.json").read_text(encoding="utf-8"))
    for key in ("dims", "high_standards", "intervention_pref", "style", "sleep", "chronotype"):
        assert made[key] == persona[key]
    assert json.loads((tmp_path / "new_user" / "state_map.json").read_text(encoding="utf-8"))
    prefs = (tmp_path / "new_user" / "memories" / "preferences.md").read_text(encoding="utf-8")
    about = (tmp_path / "new_user" / "memories" / "about.md").read_text(encoding="utf-8")
    assert "출처: 온보딩 33번" in prefs and "종류: 직접 말함" in prefs
    assert rec["role"] in about and "종류: 직접 말함" in about


def test_chat_onboarding_never_overwrites_a_persona(tmp_path):
    g = make_graph(tmp_path, user_id="seo_jiwon", checkpointer=MemorySaver())
    out = g.invoke({"messages": [{"role": "user", "content": "시작"}]}, {"configurable": {"thread_id": "p"}})
    assert "덮어쓰지 않습니다" in out["messages"][-1].content
    assert not (tmp_path / "seo_jiwon").exists()


@pytest.mark.parametrize("choice,hint", [
    ("suggest_and_wait", "ask"),
    ("prepare_silently", "prepare"),
    ("only_when_asked", "silent"),
    ("nothing", "silent"),
])
def test_stall_decision_follows_the_onboarding_choice(tmp_path, choice, hint):
    w = World("seo_jiwon", tmp_path / choice)
    w.now = parse_ts("2026-12-21T10:20")
    w.profile["intervention_pref"]["stall"] = choice
    r = scoring.stall_risk(w, "t_ch3")
    assert r["risk"] >= r["threshold"] and r["decision_hint"] == hint
    if hint != "ask":
        assert r["cause"].startswith("온보딩 30번 선택")


@pytest.fixture
def new_user():
    uid = "_pytest_onboarded"
    rec = dict(record("jeong_woojin"), kind="onboarding", user_id=uid, name="새 사용자")
    yield uid, ob.write_user(rec)
    shutil.rmtree(USERS / uid, ignore_errors=True)


def test_a_new_user_runs_with_the_agent(new_user, tmp_path):
    uid, profile = new_user
    w = World(uid, tmp_path / "run")
    assert "새 사용자" in build_system_prompt(w.profile)
    plan = scoring.plan_day(w, "2026-12-21")
    assert any(b["cell"] == "창의" for b in plan["blocks"])
