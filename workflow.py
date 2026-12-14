import json, sqlite3, secrets, time
from engine import sample, decide, render

def database(path):
    db=sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS plans(uid TEXT PRIMARY KEY, active TEXT DEFAULT '', prior TEXT DEFAULT '',
        pending TEXT DEFAULT '', nonce TEXT DEFAULT '', expires REAL DEFAULT 0, version INTEGER DEFAULT 0,
        blocked TEXT DEFAULT '', muted INTEGER DEFAULT 0, scenario TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS traces(uid TEXT, eid TEXT, stamp REAL, payload TEXT, PRIMARY KEY(uid,eid));
    """)
    return db

def act(db,uid,eid,cmd,token="",deep=False,context=None):
    now=time.time()
    with db:
        if db.execute("SELECT 1 FROM traces WHERE uid=? AND eid=?",(uid,eid)).fetchone():
            return {"decision":"DUPLICATE","notify":False}
        db.execute("INSERT OR IGNORE INTO plans(uid) VALUES(?)",(uid,))
        _,active,prior,pending,key,expires,v,blocked,muted,scenario=db.execute("SELECT * FROM plans WHERE uid=?",(uid,)).fetchone()
        row=dict(event=cmd,version_before=v,notify=False)
        if cmd in ("accept","reject","undo","mute"):
            if not token or token!=key or expires<now or ((cmd=="undo") != (not pending)):
                row.update(decision="STALE")
            else:
                if cmd=="accept":
                    prior,active,pending=active,pending,""
                    key=secrets.token_hex(12)
                    v+=1
                    expires=now+600
                    row.update(decision="APPLIED",text="모의 계획 적용 완료"+"\n"+active,notify=True)
                else:
                    if cmd=="undo":
                        active,prior=prior,""
                        v+=1
                    if cmd=="mute":
                        muted=(int(now+32400)//86400+1)*86400-32400
                    blocked=scenario
                    key=pending=""
                    row.update(decision=cmd.upper(),text={"reject":"기존 계획을 유지하고 같은 제안을 보류합니다.","mute":"오늘 남은 제안을 끕니다.","undo":"이전 모의 계획으로 복원했습니다."}[cmd],notify=True)
        elif cmd=="reset":
            active=prior=pending=key=blocked=scenario=""
            expires=muted=0
            v+=1
            row.update(decision="RESET",notify=True,text="시연 상태 초기화 완료")
        elif cmd=="status":
            row.update(decision="STATUS",notify=True,text=active or "적용된 모의 계획이 없습니다.")
        elif cmd in ("plan","focus","demo","delay","tight","late","solo","check"):
            s=context or sample("plan" if cmd=="late" else "demo" if cmd=="solo" else cmd,
                            "autonomous" if cmd=="solo" else "guided",cmd=="late")
            import hashlib
            signature={k:v for k,v in s.items() if k!="now"} if "day" in s else s
            sig=time.strftime("%Y%m%d",time.gmtime(now+32400))+hashlib.sha256(json.dumps(signature,sort_keys=True).encode()).hexdigest()
            row["inputs"]={k:s[k] for k in ("profile","now","report","meeting","tasks")}
            if muted>now or blocked==sig:
                row.update(decision="HOLD",reason="이전에 거절했거나 오늘 제안을 껐습니다.")
            elif scenario==sig and expires>=now and key:
                row.update(decision="DUPLICATE",reason="이미 처리한 상황입니다.")
            else:
                try:
                    result=decide(s,deep)
                    row.update(result)
                    if result["decision"]=="PROPOSE":
                        text=render(result)
                        if "day" in s:
                            text=f"Google Calendar · {s['day']} KST · 바쁜 구간 {len(s['fixed'])}개 반영 · 모의 업무\n"+text
                        if active==text:
                            row.update(decision="KEEP",reason="이미 적용된 계획")
                        else:
                            scenario=sig
                            pending=text
                            key=secrets.token_hex(12)
                            expires=now+600
                            row.update(notify=True,text=pending)
                except Exception as ex:
                    row.update(decision="ERROR",error=type(ex).__name__)
        else:
            row.update(decision="HELP",notify=True,text="calendar Google 일정 반영 · plan 아침 · focus 집중 보호(무응답) · demo 회의 연장+피로 · delay 연장만 · tight 마감 부족 · late 오후형 · solo 자율형 · check 2 4 집중/피로 · status 조회 · reset 시연 초기화")
        row["version_after"]=v
        db.execute("UPDATE plans SET active=?,prior=?,pending=?,nonce=?,expires=?,version=?,blocked=?,muted=?,scenario=? WHERE uid=?",
                   (active,prior,pending,key,expires,v,blocked,muted,scenario,uid))
        db.execute("INSERT INTO traces VALUES(?,?,?,?)",(uid,eid,now,json.dumps(row,ensure_ascii=False)))
        db.execute("DELETE FROM traces WHERE stamp<?",(now-14*86400,))
    if row["decision"] in ("PROPOSE","APPLIED"):
        row["key"]=key
    return row

def replay(deep=False):
    db=database(":memory:")
    history=[]
    key=""
    for i,event in enumerate(["plan","accept","focus","demo","reject","demo","solo","accept","undo","tight","late"]):
        row=act(db,"sample",str(i),event,key,deep)
        key=row.pop("key","")
        history.append(row)
        if row["decision"]=="ERROR":
            raise RuntimeError("Planning failed: "+row["error"])
    return history

if __name__=="__main__":
    import sys
    print(json.dumps(replay("--deep" in sys.argv),ensure_ascii=False,indent=2))
