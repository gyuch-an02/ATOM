import unittest
from cogshield.engine import *
from cogshield.workflow import *
from cogshield.transport import handle,TEAM,APP

class Cases(unittest.TestCase):
    def setUp(self):
        self.db=database(":memory:")
        self.addCleanup(self.db.close)
    def test_day(self):
        self.assertIn("09:30–11:00",render(decide(sample())))
    def test_pattern(self):
        self.assertNotEqual(render(decide(sample())),render(decide(sample(late=True))))
    def test_sparse(self):
        self.assertFalse(baseline(fixture()[:54]*4))
    def test_calendar(self):
        for k in ("plan","demo","delay","tight"):
            s=sample(k)
            for p in options(s):
                for i,(a,b,n) in enumerate(p["blocks"]):
                    self.assertFalse(any(conflicts((a,b),x) for x in p["blocks"][i+1:]+s["fixed"]))
                    for name,m,due,_ in s["tasks"]:
                        if name==n:
                            self.assertLessEqual(b,due)
                            self.assertEqual(b-a,m)
    def test_focus(self):
        self.assertFalse(act(self.db,"u","1","focus")["notify"])
    def test_fatigue(self):
        self.assertIn("휴식",render(decide(sample("demo"))))
        self.assertNotIn("휴식",render(decide(sample("delay"))))
    def test_stale_report(self):
        s=sample("demo")
        s["report"][2]-=61
        self.assertNotIn("휴식",render(decide(s)))
    def test_tight(self):
        self.assertIn("미배정",render(decide(sample("tight"))))
    def test_personal(self):
        self.assertFalse(decide(sample("demo","autonomous"))["first_step"])
        self.assertTrue(decide(sample("demo"))["first_step"])
    def test_approval(self):
        a=act(self.db,"u","1","plan")
        self.assertFalse(act(self.db,"u","1","plan")["notify"])
        self.assertEqual(act(self.db,"v","2","accept",a["key"])["decision"],"STALE")
        r=act(self.db,"u","3","accept",a["key"])
        self.assertEqual(r["version_after"],1)
        self.assertEqual(act(self.db,"u","4","accept",a["key"])["decision"],"STALE")
        self.assertEqual(act(self.db,"u","5","undo",r["key"])["decision"],"UNDO")
    def test_reject(self):
        self.assertEqual(replay()[5]["decision"],"HOLD")
    def test_slack(self):
        p=dict(api_app_id=APP,team_id=TEAM,event_id="1",event=dict(type="message",channel_type="im",user="U1",text="check 2 4"))
        r=handle(self.db,dict(type="events_api",payload=p))
        self.assertEqual(r["channel"],"U1")
        self.assertIn("휴식",r["text"])
        p["team_id"]="other"
        self.assertIsNone(handle(self.db,dict(type="events_api",payload=p)))
    def test_mute(self):
        k=act(self.db,"u","1","demo")["key"]
        act(self.db,"u","2","mute",k)
        self.assertEqual(act(self.db,"u","3","tight")["decision"],"HOLD")
    def test_failure(self):
        from unittest.mock import patch
        with patch("cogshield.workflow.decide",side_effect=ValueError("bad data")):
            r=act(self.db,"u","1","plan",deep=True)
        self.assertEqual(r["decision"],"ERROR")
        self.assertFalse(r["notify"])
