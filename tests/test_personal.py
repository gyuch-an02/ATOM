import json
import os
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch
from cogshield import engine, gcal, personal, transport, workflow


class Personal(unittest.TestCase):
    def setUp(self):
        self.db = workflow.database(":memory:")
        self.addCleanup(self.db.close)
        self.now = datetime(2026,12,15,8,30,tzinfo=gcal.KST)
        self.seq = 0
        self.enterContext(patch("cogshield.workflow.time.time",side_effect=lambda:self.now.timestamp()))
        self.enterContext(patch("cogshield.transport.datetime")).now.side_effect=lambda tz:self.now
        self.enterContext(patch.dict(os.environ,COG_CALENDAR_WRITE="1",COG_MODE="offline"))
        private = self.enterContext(patch("cogshield.transport.PRIVATE"))
        (private/"calendar.json").read_text.return_value='{"slack_user_id":"U1"}'
        self.busy = []
        def cal(uid):
            self.assertEqual(uid,"U1")
            return dict(engine.sample(),day="2026-12-15",now=self.now.hour*60+self.now.minute,
                        meeting=None,fixed=self.busy)
        self.enterContext(patch("cogshield.transport.calendar_plan",side_effect=cal))
        self.enterContext(patch("cogshield.workflow.calendar_plan",side_effect=cal))
        self.write = self.enterContext(patch("cogshield.workflow.write_block",return_value="etag"))

    def send(self, command, uid="U1"):
        self.seq += 1
        payload=dict(api_app_id=transport.APP,team_id=transport.TEAM,trigger_id=str(self.seq))
        if isinstance(command,dict):
            payload.update(type="block_actions",actions=[command],user={"id":uid})
            return transport.handle(self.db,dict(type="interactive",payload=payload))
        payload.update(command="/cogshield",user_id=uid,text=command)
        return transport.handle(self.db,dict(type="slash_commands",payload=payload))

    def button(self,msg,name):
        return next(e for b in msg["blocks"] for e in b.get("elements",[]) if e["action_id"]=="cs_"+name)

    def proposal(self):
        self.send("task 60 16:00 high Thesis A")
        return self.send("calendar")

    def test_booking(self):
        proposal=self.proposal()
        self.assertIn("Thesis A",proposal["text"])
        accept=self.button(proposal,"accept")
        self.send(accept,"U2")
        applied=self.send(accept)
        self.write.assert_not_called()
        add=self.button(applied,"book")
        self.send(add,"U2")
        self.write.assert_not_called()
        remove=self.button(self.send(add),"unbook")
        self.send(add)
        self.write.assert_called_once()
        self.write.side_effect=ValueError()
        self.assertIn("삭제하지",self.send(remove)["text"])
        self.write.side_effect=None
        self.send(remove)
        self.assertTrue(self.write.call_args.kwargs["remove"])
        self.assertEqual(self.write.call_args.args[1]["etag"],"etag")
        self.assertFalse(personal.load(self.db,"U1")["bookings"])
        self.send(self.button(applied,"undo"))
        self.assertIsNone(personal.load(self.db,"U1")["active"])

    def test_stale(self):
        accept=self.button(self.proposal(),"accept")
        self.busy.append([540,1080])
        self.assertIn("달라졌",self.send(accept)["text"])
        self.assertFalse(personal.load(self.db,"U1").get("active"))

    def test_private(self):
        self.send("task 30 12:00 high secret","U2")
        self.assertFalse(personal.load(self.db,"U2"))
        for text in ("task -5 15:00 high x","task 15 33:00 high x","check 0 1","prefer 25:00 solo"):
            self.assertIn("개인 계획",self.send(text)["text"])
        self.send("task 30 12:00 high secret")
        self.send("prefer 10:30 solo")
        self.send("check 2 5")
        state=personal.load(self.db,"U1")
        s=personal.personalize(dict(day="2026-12-15",now=520),state)
        self.assertEqual(s["report"],[2,5,510])
        self.assertEqual(s["profile"],"autonomous")
        self.assertEqual(s["tasks"],[["T1",30,720,1]])
        self.assertEqual(s["routine"],{})
        s["now"]=575
        self.assertIsNone(personal.personalize(s,state)["report"])
        self.send("done 1")
        self.assertIn("업무가 없습니다",self.send("tasks")["text"])
        self.send("forget confirm")
        self.assertFalse(personal.load(self.db,"U1"))

    def test_automatic(self):
        self.assertIsNone(transport.scheduled(self.db))
        self.send("nudge on")
        self.busy.append([510,540])
        self.assertIsNone(transport.scheduled(self.db))
        self.busy.clear()
        self.assertIn("오늘 집중",transport.scheduled(self.db)["text"])
        self.now=self.now.replace(hour=9,minute=5)
        self.assertIsNone(transport.scheduled(self.db))

    def test_disruption(self):
        self.send("nudge on")
        self.send("task 60 16:00 high Thesis")
        with patch("cogshield.workflow.decide",side_effect=lambda s,deep:engine.decide(s)) as model:
            card=transport.scheduled(self.db)
            self.send(self.button(card,"accept"))
            self.now=self.now.replace(hour=9,minute=35)
            self.assertIsNone(transport.scheduled(self.db))
            self.busy.append([555,600])
            self.assertIsNone(transport.scheduled(self.db))
            self.now=self.now.replace(hour=10,minute=0)
            change=transport.scheduled(self.db)
            self.assertIn("→",change["text"])
            self.send(self.button(change,"reject"))
            self.assertIsNone(transport.scheduled(self.db))
            self.assertEqual(model.call_count,2)

    def test_write_guard(self):
        session=MagicMock()
        session.delete.return_value.status_code=412
        with patch("cogshield.gcal.access",return_value=("test",session)):
            with self.assertRaises(ValueError):
                gcal.write_block("U1",{"id":"123","etag":"original"},remove=True)
            self.assertEqual(session.delete.call_args.kwargs["headers"],{"If-Match":"original"})

    def test_changed_or_expired_before_booking(self):
        add=self.button(self.send(self.button(self.proposal(),"accept")),"book")
        self.busy.append([540,1080])
        self.send(add)
        self.busy.clear()
        self.now=self.now.replace(minute=41)
        self.send(add)
        self.write.assert_not_called()

    def test_read_only_default(self):
        private=MagicMock()
        (private/"calendar.json").read_text.return_value='{"slack_user_id":"U1","calendar_id":"only"}'
        with patch.object(gcal,"PRIVATE",private), patch.dict(os.environ,COG_ALLOWED_CALENDAR="only",COG_CALENDAR_WRITE="0"):
            with self.assertRaises(PermissionError):
                gcal.access("U1",write=True)

    def test_duplicate_restart(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            db=workflow.database(tmp+"/test.db")
            workflow.act(db,"U1","opt","settings",context="nudge on")
            self.assertIsNotNone(transport.scheduled(db))
            db.close()
            db=workflow.database(tmp+"/test.db")
            self.now=self.now.replace(hour=9,minute=10)
            self.assertIsNone(transport.scheduled(db))
            db.close()

    def test_observation_threshold(self):
        rows=[[f"2026-12-{d}",570,5,1] for d in (11,12,13,14)]
        s=dict(day="2026-12-15",now=510)
        state={"observations":rows}
        self.assertEqual(personal.personalize(s,state)["routine"][570],[5,1,4])
        self.assertIsNone(s["report"])

    def test_recent_focus_and_quiet(self):
        self.send("nudge on")
        self.send("check 5 1")
        self.assertIsNone(transport.scheduled(self.db))
        self.send("check 1 4")
        self.send("quiet")
        self.assertIsNone(transport.scheduled(self.db))

    def test_checkin_is_current_during_approval_window(self):
        s=engine.sample()
        s.update(day="2026-12-15",meeting=None,now=650)
        state={"tasks":{"1":["test",30,1080,1]},"observations":[["2026-12-15",595,1,4]]}
        personal.personalize(s,state)
        self.assertIn([660,675,"휴식"],engine.options(s)[0]["blocks"])
