import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from cogshield import care, engine, gcal, natural, personal, transport, wiki, workflow
from scripts import eval_bench


class V3CoreMechanisms(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.db = workflow.database(Path(tmp) / "v3.db")
        self.addCleanup(self.db.close)
        self.folder = wiki.root(self.db, "U1")
        self.now = datetime(2026, 12, 15, 10, 0, tzinfo=gcal.KST)
        self.enterContext(patch("cogshield.workflow.time.time", side_effect=lambda: self.now.timestamp()))
        self.enterContext(patch("cogshield.transport.datetime")).now.side_effect = lambda tz: self.now
        private = self.enterContext(patch("cogshield.transport.PRIVATE"))
        (private / "calendar.json").read_text.return_value = json.dumps({"slack_user_id": "U1"})

    def test_breakpoint_deferral_holds_during_focus_and_releases_at_boundary(self):
        # User is deep in T1 (09:30-10:30). At 10:00 a new meeting (14:00-15:00) collides with T2 (14:00-15:00).
        st = {
            "nudge": True,
            "tasks": {"1": ["집중 논문", 60, 720, 1], "2": ["후속 분석", 60, 1020, 1]},
            "active": {"day": "2026-12-15", "blocks": [[570, 630, "T1"], [840, 900, "T2"]]},
        }
        personal.save(self.db, "U1", st)
        self.db.commit()
        cal = dict(engine.sample(), day="2026-12-15", now=600, meeting=None, fixed=[[840, 900]], events=[[840, 900, "meeting"]])

        # At 10:00 (mid focus block T1): must DEFER silently, NOT interrupt!
        with patch("cogshield.transport.calendar_plan", return_value=cal):
            self.assertIsNone(transport.scheduled(self.db))
        saved = personal.load(self.db, "U1")
        self.assertEqual(saved["deferred"]["release_at"], 630)
        defer_trace = self.db.execute("SELECT payload FROM traces WHERE eid LIKE 'defer-%'").fetchone()
        self.assertIsNotNone(defer_trace)
        self.assertEqual(json.loads(defer_trace[0])["decision"], "DEFER")

        # At 10:30 (natural breakpoint after T1 ends): must RELEASE and deliver re-plan!
        self.now = datetime(2026, 12, 15, 10, 30, tzinfo=gcal.KST)
        cal["now"] = 630
        with patch("cogshield.transport.calendar_plan", return_value=cal), \
             patch("cogshield.workflow.decide", side_effect=lambda s, deep: engine.decide(s)):
            reply = transport.scheduled(self.db)
        self.assertIsNotNone(reply)
        self.assertIn("후속 분석", reply["text"])
        self.assertNotIn("deferred", personal.load(self.db, "U1"))

    def test_reactance_auto_backoff_after_repeated_rejections(self):
        st = {"nudge": True, "learned": ["break"], "observations": [["2026-12-14", 900, 2, 5]],
              "tasks": {"1": ["논문", 60, 1080, 1]}}
        self.assertEqual(care.effective_alert_limit(st), 2)
        for offset in (0, 1):
            wiki.record(self.folder, st, self.now - timedelta(days=offset), dict(event="reject", decision="REJECT"))
        diff = wiki.consolidate(self.folder, st, self.now.date())
        self.assertIn("개입 강도 자동 낮춤", diff)
        self.assertTrue(care.reactance_active(st))
        self.assertEqual(care.effective_alert_limit(st), 1)
        # Optional care pulse suppressed under Reactance Backoff
        self.assertIsNone(care.periodic_pulse(st, datetime(2026, 12, 15, 8, 45, tzinfo=gcal.KST)))
        # Decays cleanly after 14 days
        wiki.consolidate(self.folder, st, self.now.date() + timedelta(days=16))
        self.assertFalse(care.reactance_active(st))
        self.assertEqual(care.effective_alert_limit(st), 2)

    def test_planning_fallacy_calibration_end_to_end(self):
        # Record 2 completions taking 75m when estimated 60m (+25%)
        st = {"tasks": {"1": ["초록 작성", 60, 1080, 1], "2": ["실험 분석", 60, 1080, 1], "3": ["결론 정리", 60, 1080, 1]}}
        personal.save(self.db, "U1", st)
        self.db.commit()
        r1 = workflow.act(self.db, "U1", "d1", "settings", context="done 1 75")
        self.assertEqual(r1["duration_sample"], {"estimated": 60, "actual": 75, "hard": 1})
        self.now = self.now + timedelta(days=1)
        r2 = workflow.act(self.db, "U1", "d2", "settings", context="done 2 75")
        self.assertEqual(r2["duration_sample"], {"estimated": 60, "actual": 75, "hard": 1})
        dream = workflow.act(self.db, "U1", "dr1", "dream")
        self.assertIn("시간 오차 보정", dream["text"])
        updated = personal.load(self.db, "U1")
        self.assertEqual(updated["calibration"]["high"], 1.25)

        # Next planning call automatically calibrates T3 from 60m -> 75m and mentions it calmly
        s = personal.personalize(dict(engine.sample(), day="2026-12-16", now=510, meeting=None, fixed=[]), updated)
        self.assertEqual(s["tasks"][0][1], 75)
        prop = workflow.act(self.db, "U1", "p1", "plan", context=s)
        self.assertIn("25%", prop["text"])

        # Natural language done with actual minutes
        cmd, hint = natural.map_intent(natural.Intent(action="done", task_number=3, minutes=72), updated)
        self.assertIsNone(hint)
        self.assertEqual(cmd, "done 3 75")

    def test_ablation_study_hypotheses_hold(self):
        ab = eval_bench.run_ablation_study()
        self.assertEqual(ab["H1_breakpoint_deferral"]["cogshield_defer_to_breakpoint"]["flow_intrusions"], 0)
        self.assertEqual(ab["H1_breakpoint_deferral"]["cogshield_defer_to_breakpoint"]["critical_delivered"], 5)
        self.assertLess(
            ab["H2_reactance_backoff"]["cogshield_with_backoff_optional_intrusions"],
            ab["H2_reactance_backoff"]["without_backoff_optional_intrusions"],
        )
        self.assertLessEqual(
            ab["H3_planning_fallacy_calibration"]["cogshield_calibrated_cascade_overruns"],
            ab["H3_planning_fallacy_calibration"]["without_calibration_cascade_overruns"],
        )
        self.assertTrue(ab["H4_adaptive_persona"]["silent_overwrite_prevented"])
        self.assertTrue(ab["H4_adaptive_persona"]["aligned_after_user_approval"])
