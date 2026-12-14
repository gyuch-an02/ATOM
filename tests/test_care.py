import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from cogshield import care, engine, gcal, natural, personal, transport, wiki, workflow
from scripts import eval_bench


class PsychologyCareAndCalmUX(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.db = workflow.database(Path(tmp) / "care.db")
        self.addCleanup(self.db.close)
        self.folder = wiki.root(self.db, "U1")
        self.now = datetime(2026, 12, 15, 14, 2, tzinfo=gcal.KST)
        self.enterContext(patch("cogshield.workflow.time.time", side_effect=lambda: self.now.timestamp()))
        self.enterContext(patch("cogshield.transport.datetime")).now.side_effect = lambda tz: self.now
        private = self.enterContext(patch("cogshield.transport.PRIVATE"))
        (private / "calendar.json").read_text.return_value = json.dumps({"slack_user_id": "U1"})

    def test_care_strategies_cover_core_theories(self):
        self.assertEqual(care.assess(engine.sample("focus"))["key"], "flow_protection")
        self.assertEqual(care.assess(engine.sample("demo"))["key"], "attention_restoration")
        tight = engine.sample("tight")
        plan = engine.options(tight)[0]
        self.assertEqual(care.assess(tight, {}, plan)["key"], "demand_control_buffer")
        low_friction = dict(engine.sample("delay"), report=[2, 2, 880])
        self.assertEqual(care.assess(low_friction, {"traits": {"initiation": "high"}})["key"], "implementation_intention")
        calm = dict(engine.sample("delay"), report=None)
        self.assertEqual(care.assess(calm, {"traits": {"initiation": "low", "autonomy": "high"}})["key"], "autonomy_support")

    def test_tight_deadline_preemptive_alternatives(self):
        s = dict(
            engine.sample(), day="2026-12-15", now=840, meeting=None,
            fixed=[[840, 885]],
            tasks=[["T1", 60, 960, 1], ["T2", 30, 990, 0]],
            labels={"T1": "논문 초록 수정", "T2": "증빙 정리"},
        )
        # Force a tighter window where T1(60m) is missing because T2(30m) + busy(840..915) blocks it
        s["fixed"] = [[840, 900]]
        s["tasks"] = [["T2", 30, 930, 0], ["T1", 60, 960, 1]]
        plan = {"blocks": [[900, 930, "T2"]], "missing": [["T1", 60, 960, 1]]}
        alts = care.alternatives(s, plan)
        self.assertTrue(any("내일로 미루면" in a and "논문 초록 수정" in a for a in alts))
        self.assertTrue(any("초안" in a for a in alts))
        self.assertTrue(any("조율 초안" in a for a in alts))

    def test_handoff_memo_pause_wiki_and_done_cleanup(self):
        st = {}
        personal.settings(st, "task 45 16:00 high 논문 수정", self.now)
        msg = personal.settings(st, "pause 1 Fig 3 축 라벨 수정 중", self.now)
        self.assertIn("중단 메모", msg)
        rendered = wiki.pages(st, self.folder, self.now.date())
        self.assertIn("paused at: Fig 3 축 라벨 수정 중", rendered["/wiki/tasks.md"])
        personal.settings(st, "done 1", self.now)
        self.assertNotIn("1", st.get("handoffs", {}))
        cmd, hint = natural.map_intent(natural.Intent(action="pause", note_text="표 2 검산 중"), {"tasks": {"3": ["분석", 60, 1020, 1]}})
        self.assertIsNone(hint)
        self.assertEqual(cmd, "pause 3 표 2 검산 중")

    def test_calm_ux_and_why_audit_transparency(self):
        st = {"tasks": {"1": ["논문 초록 수정", 45, 960, 1]}}
        personal.save(self.db, "U1", st)
        self.db.commit()
        s = personal.personalize(dict(engine.sample(), day="2026-12-15", now=510, meeting=None, fixed=[]), st)
        r = workflow.act(self.db, "U1", "p1", "plan", context=s)
        self.assertNotIn("관측 부족", r["text"])
        self.assertNotIn("근거 · /wiki/", r["text"])
        why = workflow.act(self.db, "U1", "w1", "why")
        self.assertEqual(why["decision"], "WHY")
        self.assertIn("심리 케어", why["text"])
        self.assertIn("직전 판단 · PROPOSE", why["text"])

    def test_qualitative_fatigue_and_periodic_pulse_in_scheduler(self):
        r = workflow.act(self.db, "U1", "f1", "feeling", raw="오늘 너무 지치고 머리가 안 돌아가")
        self.assertEqual(r["signal"], "tired")
        self.assertIn("지치셨네요", r["text"])

        # Scheduled midday gentle pulse after 60m meeting when no check-in today
        st = {"nudge": True, "tasks": {"1": ["논문", 60, 1080, 1]}}
        personal.save(self.db, "U1", st)
        self.db.commit()
        cal = dict(engine.sample(), day="2026-12-15", now=842, meeting=None, fixed=[], events=[[780, 840, "meeting"]])
        with patch("cogshield.transport.calendar_plan", return_value=cal):
            msg = transport.scheduled(self.db)
        self.assertIsNotNone(msg)
        self.assertIn("회의 수고하셨어요", msg["text"])
        # Same pulse does not fire twice
        with patch("cogshield.transport.calendar_plan", return_value=cal):
            self.assertIsNone(transport.scheduled(self.db))

    def test_eval_bench_all_pass(self):
        inv = eval_bench.run_intervention_suite()
        self.assertEqual(inv["cogshield"]["precision"], 1.0)
        self.assertEqual(inv["cogshield"]["recall"], 1.0)
        self.assertEqual(inv["unnecessary_dm_reduction"], 1.0)
        ab = eval_bench.run_personalization_matrix()
        self.assertTrue(all(row["changed"] for row in ab))
