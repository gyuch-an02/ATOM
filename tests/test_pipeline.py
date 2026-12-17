"""Pipeline checks with the test double: gates, scoring, approvals, memory and the decision log.
These check that the plumbing works end to end; they say nothing about a real model's judgment."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from eval.run_eval import evaluate  # noqa: E402
from proactive_agent import scoring  # noqa: E402
from proactive_agent.middleware import run_gates  # noqa: E402
from proactive_agent.world import World, parse_ts  # noqa: E402


@pytest.fixture
def seo(tmp_path):
    w = World("seo_jiwon", tmp_path / "seo")
    w.now = parse_ts("2026-12-21T08:30")
    return w


def test_timestamp_only_resync_is_silent_without_llm(seo):
    ev = {"id": "x1", "type": "calendar.synced", "ts": "2026-12-21T09:40", "payload": {"ref": "pcal_mon_ch3", "fields_changed": ["synced_at"]}}
    assert run_gates(seo, ev)["decision"] == "silent"


def test_reminder_for_done_task_is_silent(seo):
    seo.now = parse_ts("2026-12-21T15:00")
    ev = {"id": "x2", "type": "reminder.due", "ts": "2026-12-21T15:00", "payload": {"task_id": "t_slides"}}
    assert run_gates(seo, ev)["gate"] == "reread"


def test_sleep_window_holds(seo):
    seo.now = parse_ts("2026-12-22T23:30")
    ev = {"id": "x3", "type": "reminder.due", "ts": "2026-12-22T23:30", "payload": {"task_id": "t_wed_prep"}}
    assert run_gates(seo, ev)["decision"] == "hold"


def test_stall_risk_differs_by_profile(tmp_path):
    seo = World("seo_jiwon", tmp_path / "a"); seo.now = parse_ts("2026-12-21T10:20")
    jeong = World("jeong_woojin", tmp_path / "b"); jeong.now = parse_ts("2026-12-21T10:20")
    assert scoring.stall_risk(seo, "t_ch3")["decision_hint"] == "ask"
    assert scoring.stall_risk(jeong, "t_ch3")["decision_hint"] == "silent"


def test_day_plan_puts_creative_work_in_high_focus_low_fatigue_slot(seo):
    plan = scoring.plan_day(seo, "2026-12-21")
    ch3 = [b for b in plan["blocks"] if b.get("task_id") == "t_ch3"]
    assert ch3 and all(b["cell"] == "창의" for b in ch3)
    assert not any(b.get("task_id") == "t_admin" for b in plan["blocks"])  # the request arrives at 11:28


def test_write_day_plan_never_touches_primary(seo):
    before = seo.calendar()["primary"]
    seo.write_day_plan("2026-12-21", [{"start": "09:00", "end": "10:00", "title": "x", "cell": "반복", "changed": True}], "t")
    assert seo.calendar()["primary"] == before


@pytest.mark.parametrize("user", ["seo_jiwon", "jeong_woojin"])
def test_replay_matches_expected_labels(user, tmp_path):
    out = tmp_path / user
    subprocess.run([sys.executable, "-m", "replay.run", "--user", user, "--model", "scripted", "--out", str(out)],
                   cwd=ROOT, check=True, capture_output=True)
    s = evaluate(user, out)["summary"]
    assert s["decision_match"] == s["events"]
    assert s["approval_match"] == s["events"]
    assert s["forbidden_calls"] == 0
    assert s["evidence_ok"] == s["events"]
    assert s["personal_overlap"] == 0
    assert s["message_ok"] == s["events"]
    assert s["provenance_missing"] == 0
    assert not (out / "outbox.json").exists()  # the only mail reply was rejected
    prefs = (out / "memories" / "preferences.md").read_text(encoding="utf-8")
    assert "e06 승인 거절" in prefs
