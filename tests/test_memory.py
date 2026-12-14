import json
import os
import tempfile
import unittest
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import patch
from cogshield import engine, personal, wiki, workflow, transport, gcal


class Memory(unittest.TestCase):
    def setUp(self):
        tmp=self.enterContext(tempfile.TemporaryDirectory())
        self.db=workflow.database(Path(tmp)/"sample.db")
        self.addCleanup(self.db.close)
        self.folder=wiki.root(self.db,"U1")
        self.now=datetime(2026,12,15,13,50,tzinfo=gcal.KST)

    def test_dream(self):
        state={"tasks":{"1":["논문",60,1020,1]}}
        def first():
            s=dict(engine.sample(),meeting=None,fixed=[[780,840]],events=[[780,840,"meeting"]],day="2026-12-15",now=830)
            personal.personalize(s,state)
            return engine.options(s)[0]["blocks"][0][0]
        for _ in range(2):
            wiki.record(self.folder,state,self.now,dict(event="reason",decision="FEEDBACK",signal="break"))
        self.assertFalse(wiki.consolidate(self.folder,state,self.now.date()))
        self.assertEqual(first(),840)
        wiki.record(self.folder,state,self.now-timedelta(days=1),dict(event="reason",decision="FEEDBACK",signal="break"))
        self.assertIn("2026-12-14",wiki.consolidate(self.folder,state,self.now.date()))
        self.assertEqual(first(),855)
        self.assertIn("log/2026-12-15.md",(self.folder/"patterns.md").read_text())
        self.assertFalse(wiki.consolidate(self.folder,state,self.now.date()))
        wiki.consolidate(self.folder,state,self.now.date()+timedelta(days=16))
        self.assertEqual(first(),840)
        self.assertFalse(list((self.folder/"log").glob("*.md")))

    def test_private_notes_and_forget(self):
        workflow.act(self.db,"U1","a","settings",context="task 60 12:00 high private",raw="private")
        p=self.folder/"profile.md"
        p.write_text(p.read_text()+"my note")
        workflow.act(self.db,"U1","b","settings",context="tasks")
        self.assertIn("my note",p.read_text())
        self.assertNotIn("private",self.db.execute("select payload from traces limit 1").fetchone()[0])
        self.assertFalse(wiki.root(self.db,"U2").exists())
        workflow.act(self.db,"U1","c","forget")
        self.assertFalse(self.folder.exists())

    def test_many_tasks(self):
        state={}
        for i in range(12):
            personal.settings(state,f"task 45 18:00 high 업무{i}",self.now)
        s=personal.personalize(dict(engine.sample(),day="2026-12-15"),state)
        for p in engine.options(s):
            blocks=[x for x in p["blocks"] if x[2].startswith("T")]
            self.assertEqual(len(blocks)+len(p["missing"]),12)
            for i,(a,b,_) in enumerate(blocks):
                self.assertLessEqual(b,1080)
                self.assertFalse(any(engine.conflicts((a,b),t) for t in blocks[i+1:]+s["fixed"]+[s["meeting"]]))

    def test_natural_dm_only(self):
        payload=dict(api_app_id=transport.APP,team_id=transport.TEAM,event_id="1",
                     event=dict(type="message",channel_type="im",user="U1",text="논문 수정 1시간 추가해줘"))
        with patch("cogshield.transport.PRIVATE") as base,patch.dict(os.environ,COG_MODE="deep"),patch("cogshield.natural.interpret",return_value=("task 60 18:00 high 논문 수정",None)) as n:
            (base/"calendar.json").read_text.return_value=json.dumps({"slack_user_id":"U1"})
            result=transport.handle(self.db,dict(type="events_api",payload=payload))
            self.assertIn("논문 수정",result["text"])
            payload["event"]["channel_type"]="channel"
            self.assertIsNone(transport.handle(self.db,dict(type="events_api",payload=payload)))
            n.assert_called_once()

    def test_wiki_live_index_notes_and_contradiction(self):
        state={"tasks":{"1":["논문 서론 수정",45,900,1]},"since":{"1":"2026-12-10"},
               "profile":"guided","preferred":570,"notes":["화요일 랩미팅 뒤엔 행정만 배치"]}
        rendered=wiki.pages(state,self.folder,self.now.date())
        self.assertIn("personal notes: 1",rendered["/wiki/INDEX.md"])
        self.assertIn("stalled (>=3d): 1",rendered["/wiki/INDEX.md"])
        self.assertIn("due 15:00 (high)",rendered["/wiki/tasks.md"])
        self.assertIn("stalled 5d",rendered["/wiki/tasks.md"])
        self.assertIn("화요일 랩미팅 뒤엔 행정만 배치",rendered["/wiki/profile.md"])
        for offset in (0,1):
            d=self.now-timedelta(days=offset)
            wiki.record(self.folder,state,d,dict(event="reason",decision="FEEDBACK",signal="autonomy"))
            wiki.record(self.folder,state,d,dict(event="reason",decision="FEEDBACK",signal="early"))
        wiki.consolidate(self.folder,state,self.now.date())
        patterns=state["patterns"]
        self.assertIn("충돌 해소: 명시적 guided 설정 우선",patterns)
        self.assertIn("충돌 해소: 명시적 선호 09:30 우선",patterns)
        self.assertIn("지연 주의 · 논문 서론 수정 (5일째 미완료)",patterns)

    def test_slack_notes_wiki_and_direct_reason(self):
        def send(text,seq):
            payload=dict(api_app_id=transport.APP,team_id=transport.TEAM,event_id=seq,
                         event=dict(type="message",channel_type="im",user="U1",text=text))
            return transport.handle(self.db,dict(type="events_api",payload=payload))
        with patch("cogshield.transport.PRIVATE") as base,patch.dict(os.environ,COG_MODE="offline"):
            (base/"calendar.json").read_text.return_value=json.dumps({"slack_user_id":"U1"})
            self.assertIn("메모를 저장했습니다",send("note 오후 2시 이후엔 논문 대신 행정","n1")["text"])
            self.assertIn("오후 2시 이후엔 논문 대신 행정",send("notes","n2")["text"])
            self.assertIn("오후 2시 이후엔 논문 대신 행정",send("wiki","n3")["text"])
            p=workflow.act(self.db,"U1","p1","plan")
            workflow.act(self.db,"U1","r1","reject",token=p["key"])
            r=send("reason break","n4")
            self.assertIn("거절 이유를 기록했습니다",r["text"])
            trace=json.loads(self.db.execute("select payload from traces where eid='n4'").fetchone()[0])
            self.assertEqual(trace["signal"],"break")
            self.assertIn("비웠습니다",send("note clear","n5")["text"])

    def test_natural_normalization_and_extended_intents(self):
        from cogshield import natural
        state={"tasks":{"1":["논문",60,1020,1]},"preferred":570,"profile":"guided"}
        cmd,hint=natural.map_intent(natural.Intent(action="add",title="메일 정리",minutes=12,due="9:30",high=False),state)
        self.assertIsNone(hint)
        self.assertEqual(cmd,"task 15 09:30 low 메일 정리")
        cmd,hint=natural.map_intent(natural.Intent(action="add",title="야근",minutes=30,due="20:00",high=True),state)
        self.assertIsNone(cmd)
        self.assertIn("09:05~18:00",hint)
        self.assertEqual(natural.map_intent(natural.Intent(action="prefer",preferred_time="10:00"),state),("prefer 10:00 guided",None))
        self.assertEqual(natural.map_intent(natural.Intent(action="prefer",support="solo"),state),("prefer 09:30 solo",None))
        self.assertEqual(natural.map_intent(natural.Intent(action="note",note_text="금요일 오후는 정리만"),state),("note 금요일 오후는 정리만",None))
        for action in ("quiet","status","memory","dream"):
            self.assertEqual(natural.map_intent(natural.Intent(action=action),state),(action,None))

    def test_reasoning_fenced_json_and_profile_note_guard(self):
        import sys
        from cogshield import reasoning
        from unittest.mock import MagicMock
        self.assertEqual(reasoning._parse_json('```json\n{"decision":"PROPOSE"}\n```')["decision"],"PROPOSE")
        with self.assertRaisesRegex(engine.ProposalError,"invalid model JSON"):
            reasoning._parse_json("not json")
        state={"tasks":{"1":["논문 수정",45,900,1]},"notes":["오전엔 꼭 집중"]}
        s=personal.personalize(dict(engine.sample(),day="2026-12-15",now=510,meeting=None,fixed=[]),state)
        s["wiki"]=wiki.pages(state,self.folder,self.now.date())
        initial=engine.options(s)
        data={"routine":s["routine"],"calendar":{},"profile":{"support":"guided"},"tasks":s["tasks"],"candidates":initial}
        fake_mod=MagicMock()
        fake_utils=MagicMock(create_file_data=lambda v:v)
        def make_agent(*,tools,**kwargs):
            def invoke(*args):
                tools[0]()
                tools[1]("T1",False)
                msg=MagicMock(tool_calls=[
                    {"name":"read_file","args":{"file_path":"/wiki/INDEX.md"}},
                    {"name":"read_file","args":{"file_path":"/wiki/tasks.md"}},
                    {"name":"read_file","args":{"file_path":"/wiki/patterns.md"}},
                    {"name":"read_context","args":{}},
                    {"name":"simulate","args":{"priority":"T1","recovery":False}},
                ],status=None)
                final=MagicMock(tool_calls=[],status=None,content='{"decision":"PROPOSE","candidate_id":"work","reason":"이유","first_step":"첫 행동","sources":["/wiki/tasks.md"]}')
                return {"messages":[msg,final]}
            return MagicMock(invoke=invoke)
        fake_mod.create_deep_agent.side_effect=make_agent
        with patch.dict(sys.modules,{"deepagents":fake_mod,"deepagents.backends":MagicMock(),"deepagents.backends.utils":fake_utils}), \
             patch.dict(os.environ,COG_MODEL="openai:gpt-5.4-mini"):
            with self.assertRaisesRegex(engine.ProposalError,"missing wiki evidence"):
                reasoning.choose(s,initial,data)
