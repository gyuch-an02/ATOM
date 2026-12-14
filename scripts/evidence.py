"""Isolated, synthetic end-to-end examples. Never opens the live Slack database or Calendar."""
import json
import os
import sys
from datetime import datetime,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))

from scripts import activate
from cogshield import care, engine, personal, wiki, workflow
from cogshield.gcal import KST


def examples(db,run):
    uid="example"
    now=datetime.now(KST)
    folder=wiki.root(db,uid)
    state={"preferred":570,"onboarded":(now-timedelta(days=2)).date().isoformat(),
           "traits":{"pressure":"high","initiation":"high","autonomy":"medium","recovery_style":"natural_break"},
           "tasks":{"1":["논문 초록의 결과 문단 수정",45,930,1],
                    "2":["증빙 영수증 정리",20,1080,0]}}
    personal.save(db,uid,state)
    db.commit()
    def context(tight=False):
        s=dict(engine.sample(),day=now.date().isoformat(),now=830,meeting=None,
               fixed=[[780,840]],events=[[780,840,"meeting"]])
        if tight:
            s["fixed"]=[[780,840],[870,960]]
        return personal.personalize(s,personal.load(db,uid))
    def earliest():
        return min(a for plan in engine.options(context()) for a,b,n in plan["blocks"] if n!="휴식")
    before=earliest()
    p=run("proposal","plan",context=context())
    assert p["decision"]=="PROPOSE",p.get("error")
    assert run("rejection","reject",token=p["key"])["decision"]=="REJECT"
    assert run("repeat","plan",context=context())["decision"]=="HOLD"
    assert run("focus","focus")["decision"]=="KEEP"
    defer_st={"active":{"day":now.date().isoformat(),"blocks":[[570,630,"T1"],[840,900,"T2"]]},"tasks":{"1":["집중",60,720,1],"2":["후속",60,1020,1]}}
    g_defer=care.gate(defer_st,now.replace(hour=10,minute=0),[[840,900]],"conflict-demo-T2-840")
    assert g_defer["action"]=="DEFER"
    assert run("breakpoint-defer","defer",context={"reason":g_defer["reason"]})["decision"]=="DEFER"
    g_rel=care.gate(defer_st,now.replace(hour=10,minute=30),[[840,900]],"conflict-demo-T2-840")
    assert g_rel["action"]=="RELEASE"
    assert run("handoff","settings",context="pause 1 Fig 3 축 라벨 수정하다 회의 들어감")["decision"]=="SAVED"
    run("feedback","reason",context="break",raw="회의 끝나고 바로 시작하기 힘들어요")
    cur_state=personal.load(db,uid)
    wiki.record(folder,cur_state,now-timedelta(days=1),dict(event="reason",decision="FEEDBACK",signal="break"),
                "회의 뒤에 쉴 시간이 필요해요")
    for offset in (0,1):
        wiki.record(folder,cur_state,now-timedelta(days=offset),
                    dict(event="accept",decision="APPLIED",activity_minutes=[870,930]))
        wiki.record(folder,cur_state,now-timedelta(days=offset),
                    dict(event="settings",decision="SAVED",duration_sample={"estimated":60,"actual":75,"hard":1}))
    dream=run("dream","dream")
    assert "log/" in dream["text"]
    assert "적응 제안" in dream["text"]
    assert "시간 오차 보정" in dream["text"]
    adapt=run("adapt","adapt_apply",token=str(dream["adapt"]["preferred"]))
    assert adapt["decision"]=="ADAPTED"
    after=earliest()
    assert before==840 and after==855,(before,after)
    s=context()
    s["day"]=(now+timedelta(days=1)).date().isoformat()
    updated=run("next-day","plan",context=s)
    assert updated["decision"]=="PROPOSE",updated.get("error")
    assert all(a>=855 for a,b,n in updated["plan"]["blocks"] if n!="휴식")
    assert "25%" in updated["text"]
    assert "/wiki/profile.md" in updated["sources"]
    tight_s=context(tight=True)
    tight_s["day"]=(now+timedelta(days=2)).date().isoformat()
    tight=run("tight-alternatives","plan",context=tight_s)
    assert tight["decision"]=="PROPOSE" and tight.get("alternatives")
    why=run("why","why")
    assert why["decision"]=="WHY" and "심리 케어" in why["text"]
    final_state=personal.load(db,uid)
    return {"earliest_before":engine.clock(before),"earliest_after":engine.clock(after),
            "adapted_preferred":engine.clock(final_state["preferred"]),
            "calibration":final_state.get("calibration",{}),
            "breakpoint_deferred_to":engine.clock(g_defer["release_at"]),
            "patterns":final_state["patterns"]}


def main():
    os.umask(0o077)
    config=activate.config(activate.ROOT/".env")
    for key in ("COG_MODEL","OPENAI_API_KEY","GOOGLE_API_KEY","ANTHROPIC_API_KEY"):
        if key in config:
            os.environ[key]=config[key]
    keyfile=ROOT/"private/langsmith.key"
    remote=keyfile.is_file() and bool(keyfile.read_text().strip())
    os.environ["LANGSMITH_TRACING"]="true" if remote else "false"
    if remote:
        keyfile.chmod(0o600)
        os.environ["LANGSMITH_API_KEY"]=keyfile.read_text().strip()
        os.environ["LANGSMITH_PROJECT"]="CogShield-Synthetic"
        from langsmith import Client,trace
        client=Client()
    rows=[]
    ids=[]
    with TemporaryDirectory() as tmp:
        db=workflow.database(Path(tmp)/"examples.sqlite3")
        def run(name,cmd,**kwargs):
            inputs={"cmd":cmd,"context":kwargs.get("context")}
            def step():
                row=workflow.act(db,"example",name,cmd,deep=True,**kwargs)
                rows.append({"case":name,"inputs":inputs,"outcome":{k:v for k,v in row.items() if k!="key"}})
                print(name,row["decision"],flush=True)
                return row
            if not remote:
                return step()
            with trace(name,inputs=inputs,client=client,project_name="CogShield-Synthetic") as span:
                row=step()
                span.end(outputs=rows[-1]["outcome"])
                ids.append(span.id)
                return row
        try:
            changes=examples(db,run)
        finally:
            db.close()
    data={"model":config["COG_MODEL"],"synthetic":True,"changes":changes,"runs":rows}
    (ROOT/"examples").mkdir(exist_ok=True)
    out_file=ROOT/"examples/execution.json"
    out_file.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
    out_file.chmod(0o644)
    if remote:
        client.flush(timeout=30)
        links=[client.get_run_url(run=client.read_run(i),project_name="CogShield-Synthetic") for i in ids]
        (ROOT/"private/trace-links.txt").write_text("\n".join(links)+"\n")
        print("verified remote traces",len(links))


if __name__=="__main__":
    main()
