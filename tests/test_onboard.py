import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from cogshield import engine, gcal, natural, onboard, personal, reasoning, transport, wiki, workflow


class OnboardingAndAdaptivePersona(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.db = workflow.database(Path(tmp) / "onboard.db")
        self.addCleanup(self.db.close)
        self.folder = wiki.root(self.db, "U1")
        self.now = datetime(2026, 12, 15, 14, 10, tzinfo=gcal.KST)
        self.enterContext(patch("cogshield.workflow.time.time", side_effect=lambda: self.now.timestamp()))
        self.enterContext(patch("cogshield.transport.datetime")).now.side_effect = lambda tz: self.now
        private = self.enterContext(patch("cogshield.transport.PRIVATE"))
        (private / "calendar.json").read_text.return_value = json.dumps({"slack_user_id": "U1"})

    def test_modal_uses_response_appropriate_controls(self):
        view = onboard.modal_view({})
        self.assertEqual(view["type"], "modal")
        self.assertEqual(view["callback_id"], "cs_onboard_submit")
        self.assertLessEqual(len(view["title"]["text"]), 24)
        self.assertLessEqual(len(view["submit"]["text"]), 24)
        self.assertLessEqual(len(view["close"]["text"]), 24)
        by_block = {b["block_id"]: b["element"]["type"] for b in view["blocks"] if b["type"] == "input"}
        self.assertEqual(by_block, {
            "preferred": "timepicker",
            "pressure": "radio_buttons",
            "initiation": "radio_buttons",
            "autonomy": "static_select",
            "recovery_style": "static_select",
            "note": "plain_text_input",
        })

    def test_slash_and_button_open_modal_and_submission_saves_wiki(self):
        slash = dict(type="slash_commands", payload=dict(
            api_app_id=transport.APP, team_id=transport.TEAM,
            command="/cogshield", user_id="U1", text="onboard", trigger_id="trig-1",
        ))
        res = transport.handle(self.db, slash)
        self.assertIn("_modal", res)
        self.assertEqual(res["trigger_id"], "trig-1")

        dm = dict(type="events_api", payload=dict(
            api_app_id=transport.APP, team_id=transport.TEAM, event_id="ev-1",
            event=dict(type="message", channel_type="im", user="U1", text="onboard"),
        ))
        card = transport.handle(self.db, dm)
        self.assertIn("가벼운 출발점", card["text"])
        btn = next(e for b in card["blocks"] for e in b.get("elements", []) if e["action_id"] == "cs_onboard_open")
        click = dict(type="interactive", payload=dict(
            api_app_id=transport.APP, team_id=transport.TEAM, type="block_actions",
            user={"id": "U1"}, trigger_id="trig-2", actions=[btn],
        ))
        opened = transport.handle(self.db, click)
        self.assertIn("_modal", opened)
        self.assertEqual(opened["trigger_id"], "trig-2")

        submit = dict(type="interactive", envelope_id="env-sub-1", payload=dict(
            api_app_id=transport.APP, team_id=transport.TEAM, type="view_submission",
            user={"id": "U1"},
            view=dict(id="V1", callback_id="cs_onboard_submit", state=dict(values={
                "preferred": {"val": {"selected_time": "10:30"}},
                "pressure": {"val": {"selected_option": {"value": "high"}}},
                "initiation": {"val": {"selected_option": {"value": "low"}}},
                "autonomy": {"val": {"selected_option": {"value": "high"}}},
                "recovery_style": {"val": {"selected_option": {"value": "immediate"}}},
                "note": {"val": {"value": "목요일 오후엔 세미나 뒤 행정만"}},
            })),
        ))
        saved = transport.handle(self.db, submit)
        self.assertIn("성향 온보딩을 저장했습니다", saved["text"])
        self.assertIn("10:30", saved["text"])
        state = personal.load(self.db, "U1")
        self.assertEqual(state["preferred"], 630)
        self.assertEqual(state["profile"], "autonomous")
        self.assertEqual(state["traits"]["pressure"], "high")
        self.assertEqual(state["traits"]["autonomy"], "high")
        self.assertEqual(state["traits"]["recovery_style"], "immediate")
        profile_md = (self.folder / "profile.md").read_text()
        self.assertIn("Psychological & work traits", profile_md)
        self.assertIn("목요일 오후엔 세미나 뒤 행정만", profile_md)
        self.assertTrue(reasoning._needs_profile({"/wiki/profile.md": profile_md}))

    def test_single_variable_traits_change_real_behavior(self):
        # 1. Pressure buffer: high (30m) pulls task earlier away from 16:00 deadline even when 15:00-16:00 is peak
        base_state = {"tasks": {"1": ["논문 결론", 60, 960, 1]}, "preferred": 900}
        low_state = {**base_state, "traits": {"pressure": "low"}}
        high_state = {**base_state, "traits": {"pressure": "high"}}

        def schedule_start(st):
            s = dict(engine.sample(), day="2026-12-15", now=810, meeting=None, fixed=[])
            personal.personalize(s, st)
            return engine.options(s)[0]["blocks"][0][0]

        self.assertEqual(schedule_start(low_state), 900)   # 15:00-16:00 right on deadline
        self.assertEqual(schedule_start(high_state), 870)  # 14:30-15:30 leaves 30m margin before 16:00

        # 2. Recovery style immediate reserves 15m post-meeting buffer on Day 1 (without waiting for Dream)
        imm_state = {"tasks": {"1": ["분석", 60, 1020, 1]}, "traits": {"recovery_style": "immediate"}}
        s = dict(engine.sample(), day="2026-12-15", now=830, meeting=None, fixed=[[780, 840]], events=[[780, 840, "meeting"]])
        personal.personalize(s, imm_state)
        self.assertEqual(engine.options(s)[0]["blocks"][0][0], 855)

        # 3. High autonomy caps daily alerts to 1 and suppresses optional recovery nudge
        auto_state = {
            "nudge": True, "learned": ["break"], "traits": {"autonomy": "high"},
            "tasks": {"1": ["분석", 60, 1020, 1]},
            "active": {"day": "2026-12-15", "blocks": [[845, 905, "T1"]]},
        }
        self.assertEqual(onboard.alert_limit(auto_state), 1)
        at_meeting_end = datetime(2026, 12, 15, 14, 2, tzinfo=gcal.KST)
        self.assertIsNone(personal.trigger(auto_state, at_meeting_end, [[780, 840]], [[780, 840, "meeting"]]))
        auto_state["traits"]["autonomy"] = "low"
        self.assertEqual(
            personal.trigger(auto_state, at_meeting_end, [[780, 840]], [[780, 840, "meeting"]]),
            "recovery-2026-12-15-840",
        )

    def test_adaptive_persona_zero_onboarding_auto_adapts(self):
        # User never did onboarding (no explicit preferred). Works/focuses in afternoon 14:30-16:30 across 2 days.
        state = {"tasks": {"1": ["논문 실험", 60, 1080, 1]}}
        for offset in (0, 1):
            d = self.now - timedelta(days=offset)
            wiki.record(self.folder, state, d, dict(event="accept", decision="APPLIED", activity_minutes=[870, 930]))
            wiki.record(self.folder, state, d, dict(event="settings", decision="SAVED", activity_minutes=[900]))
        diff = wiki.consolidate(self.folder, state, self.now.date())
        self.assertIn("적응 리듬 발견", diff)
        self.assertEqual(state["observed_window"], "afternoon")
        self.assertGreaterEqual(state["observed_peak"], 840)
        # Because preferred was never explicitly pinned, personalize() automatically uses observed afternoon peak!
        s = dict(engine.sample(), day="2026-12-16", now=510, meeting=None, fixed=[])
        personal.personalize(s, state)
        self.assertEqual(s["preferred"], state["observed_peak"])
        work_start = next(a for a, b, n in engine.options(s)[0]["blocks"] if n == "T1")
        self.assertGreaterEqual(work_start, 840)

    def test_adaptive_persona_drift_suggests_and_respects_user_control(self):
        # User explicitly set morning 09:30 during onboarding, but actually works in afternoon across 2 days.
        state = {"preferred": 570, "onboarded": "2026-12-13", "tasks": {"1": ["논문 실험", 60, 1080, 1]}}
        personal.save(self.db, "U1", state)
        self.db.commit()
        for offset in (0, 1):
            d = self.now - timedelta(days=offset)
            wiki.record(self.folder, state, d, dict(event="accept", decision="APPLIED", activity_minutes=[870, 930]))
        personal.save(self.db, "U1", state)
        self.db.commit()

        # Run dream: should NOT silently overwrite explicit 09:30, should attach adaptation suggestion buttons!
        dream_dm = dict(type="events_api", payload=dict(
            api_app_id=transport.APP, team_id=transport.TEAM, event_id="dr-1",
            event=dict(type="message", channel_type="im", user="U1", text="dream"),
        ))
        card = transport.handle(self.db, dream_dm)
        self.assertIn("적응 제안", card["text"])
        self.assertEqual(personal.load(self.db, "U1")["preferred"], 570)
        apply_btn = next(e for b in card["blocks"] for e in b.get("elements", []) if e["action_id"] == "cs_adapt_apply")

        # User clicks Apply -> updates explicit preferred to observed afternoon peak!
        click = dict(type="interactive", payload=dict(
            api_app_id=transport.APP, team_id=transport.TEAM, type="block_actions",
            user={"id": "U1"}, trigger_id="tr-adapt", actions=[apply_btn],
        ))
        applied = transport.handle(self.db, click)
        self.assertIn("관찰된 집중 리듬", applied["text"])
        updated = personal.load(self.db, "U1")
        self.assertGreaterEqual(updated["preferred"], 840)
        self.assertNotIn("adapt_suggestion", updated)

    def test_conversational_natural_onboarding(self):
        intent = natural.Intent(
            action="onboard", preferred_time="10:00", pressure="high",
            initiation="high", autonomy="high", recovery_style="immediate",
            note_text="금요일 오후는 정리만",
        )
        cmd, hint = natural.map_intent(intent, {})
        self.assertIsNone(hint)
        self.assertTrue(cmd.startswith("onboard_data "))
        payload = dict(api_app_id=transport.APP, team_id=transport.TEAM, event_id="nat-1",
                       event=dict(type="message", channel_type="im", user="U1", text="나 오전 10시에 제일 잘 집중돼"))
        with patch.dict(os.environ, COG_MODE="deep"), patch("cogshield.natural.interpret", return_value=(cmd, None)):
            res = transport.handle(self.db, dict(type="events_api", payload=payload))
        self.assertIn("성향 온보딩을 저장했습니다", res["text"])
        self.assertEqual(personal.load(self.db, "U1")["preferred"], 600)
        self.assertEqual(personal.load(self.db, "U1")["traits"]["pressure"], "high")
