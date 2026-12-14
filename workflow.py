import json, sqlite3, secrets, time
from datetime import datetime, timedelta
import personal
from engine import sample, decide, render, clock, conflicts
from gcal import KST, calendar_plan, write_block

def database(path):
    db=sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS personal(uid TEXT PRIMARY KEY, data TEXT);
    CREATE TABLE IF NOT EXISTS plans(uid TEXT PRIMARY KEY, active TEXT DEFAULT '', prior TEXT DEFAULT '',
        pending TEXT DEFAULT '', nonce TEXT DEFAULT '', expires REAL DEFAULT 0, version INTEGER DEFAULT 0,
        blocked TEXT DEFAULT '', muted INTEGER DEFAULT 0, scenario TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS traces(uid TEXT, eid TEXT, stamp REAL, payload TEXT, PRIMARY KEY(uid,eid));
    """)
    return db

def available(uid, plan):
    current=calendar_plan(uid)
    return current["day"]==plan["day"] and all(
        a>=current["now"] and not any(conflicts((a,b),i) for i in current["fixed"])
        for a,b,_ in plan["blocks"])


def booking(state,uid,cmd,token,local):
    items=state["bookings"]
    stale=dict(decision="STALE",notify=True,text="만료됐거나 변경된 일정입니다. status 또는 bookings로 확인해 주세요.")
    if cmd=="bookings":
        if not items:
            return dict(decision="EMPTY",notify=True,text="등록한 일정이 없습니다.")
        return dict(decision="BOOKINGS",notify=True,text="직접 수정한 일정은 삭제하지 않습니다.")
    if cmd=="unbook":
        if token not in items:
            return stale
        event=items[token]
        try:
            write_block(uid,event,remove=True)
        except ValueError:
            return dict(decision="STALE",notify=True,text="Google 일정이 변경되어 삭제하지 않았습니다.")
        del items[token]
        return dict(decision="REMOVED",notify=True,text="선택한 Google 일정을 취소했습니다. 내부 계획은 유지됩니다.")
    plan=state.get("active")
    code,_,name=token.partition(":")
    if not plan or code!=plan["code"] or plan["until"]<=local.timestamp() or name not in plan["labels"]:
        return stale
    if name[1:] not in state.get("tasks",{}) or any(e["day"]==plan["day"] and e["name"]==name for e in items.values()):
        return stale
    for a,b,n in plan["blocks"]:
        if n==name:
            if not available(uid,dict(day=plan["day"],blocks=[[a,b,n]])):
                return stale
            ident=secrets.token_hex(16)
            event=dict(id=ident,day=plan["day"],start=a,end=b,name=n,title=plan["labels"][n])
            event["etag"]=write_block(uid,event)
            items[ident]=event
            return dict(decision="BOOKED",notify=True,text=f"Google 등록 완료 · {event['day']} {clock(a)}–{clock(b)} {event['title']}")
    return stale


def act(db,uid,eid,cmd,token="",deep=False,context=None):
    now=time.time()
    with db:
        if db.execute("SELECT 1 FROM traces WHERE uid=? AND eid=?",(uid,eid)).fetchone():
            return {"decision":"DUPLICATE","notify":False}
        db.execute("INSERT OR IGNORE INTO plans(uid) VALUES(?)",(uid,))
        _,active,prior,pending,key,expires,v,blocked,muted,scenario=db.execute("SELECT * FROM plans WHERE uid=?",(uid,)).fetchone()
        row=dict(event=cmd,version_before=v,notify=False)
        state=personal.load(db,uid)
        local=datetime.fromtimestamp(now,KST)
        cutoff=(local.date()-timedelta(days=14)).isoformat()
        state["observations"]=[x for x in state.get("observations",[]) if x[0]>=cutoff]
        bookings=state.setdefault("bookings",{})
        for ident in list(bookings):
            if bookings[ident]["day"]<cutoff:
                del bookings[ident]
        if cmd=="forget":
            db.execute("DELETE FROM traces WHERE uid=?",(uid,))
            db.execute("DELETE FROM plans WHERE uid=?",(uid,))
            db.execute("DELETE FROM personal WHERE uid=?",(uid,))
            return dict(decision="FORGOT",notify=True,text="기록과 설정을 지웠습니다. Google 일정은 유지되며 봇으로 취소할 수 없습니다.")
        if cmd=="settings":
            try:
                message=personal.settings(state,context,local)
                if context.split()[0].lower() in ("task","done","prefer","check") and state.get("pending"):
                    pending=key=""
                    state.pop("pending")
                row.update(decision="SAVED",notify=True,text=message)
            except ValueError:
                row.update(decision="INVALID",notify=True,text=personal.HELP)
        elif cmd=="quiet":
            muted=(int(now+32400)//86400+1)*86400-32400
            row.update(decision="MUTE",notify=True,text="오늘 남은 제안을 껐습니다.")
        elif cmd=="morning":
            row.update(decision="ASK",notify=True,text="오늘 집중할 일 하나를 알려 주세요. 예) task 60 16:00 high 논문 수정\n등록 후 calendar로 계획을 받아 보세요.")
        elif cmd in ("book","unbook","bookings"):
            row.update(booking(state,uid,cmd,token,local))
        elif cmd in ("accept","reject","undo","mute"):
            if not token or token!=key or expires<now or ((cmd=="undo") != (not pending)):
                row.update(decision="STALE",notify=True,text="이미 처리했거나 10분이 지난 버튼입니다. status로 확인해 주세요.")
            elif cmd=="accept" and state.get("pending") and not available(uid,state["pending"]):
                key=pending=""
                state.pop("pending")
                row.update(decision="STALE",notify=True,text="일정이나 시간이 달라졌습니다. calendar로 다시 계획해 주세요.")
            else:
                if cmd=="accept":
                    state["prior"]=state.get("active")
                    state["active"]=state.pop("pending",None)
                    prior,active,pending=active,pending,""
                    key=secrets.token_hex(12)
                    v+=1
                    expires=now+600
                    row.update(decision="APPLIED",text=("내부 계획 적용 완료 · Google 등록은 아래에서 별도 선택" if state["active"] else "모의 계획 적용 완료")+"\n"+active,notify=True)
                else:
                    if cmd=="undo":
                        state["active"]=state.pop("prior",None)
                        active,prior=prior,""
                        v+=1
                    if cmd=="mute":
                        muted=(int(now+32400)//86400+1)*86400-32400
                    state.pop("pending",None)
                    blocked=scenario
                    key=pending=""
                    row.update(decision=cmd.upper(),text={"reject":"기존 계획을 유지하고 같은 제안을 보류합니다.","mute":"오늘 남은 제안을 끕니다.","undo":"이전 내부 계획으로 복원했습니다. Google 등록은 bookings에서 별도로 취소하세요."}[cmd],notify=True)
        elif cmd=="reset":
            for field in ("active","prior","pending"):
                state.pop(field,None)
            active=prior=pending=key=blocked=scenario=""
            expires=muted=0
            v+=1
            row.update(decision="RESET",notify=True,text="내부 계획을 초기화했습니다. 업무·설정·Google 일정은 유지됩니다.")
        elif cmd=="status":
            row.update(decision="STATUS",notify=True,text=active or "적용된 모의 계획이 없습니다.")
        elif cmd in ("plan","focus","demo","delay","tight","late","solo","check"):
            s=context or sample("plan" if cmd=="late" else "demo" if cmd=="solo" else cmd,
                            "autonomous" if cmd=="solo" else "guided",cmd=="late")
            import hashlib
            signature={k:v for k,v in s.items() if k not in ("now","earliest","conflict")} if "day" in s else s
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
                        live=None
                        if "labels" in s:
                            live=dict(day=s["day"],blocks=result["plan"]["blocks"],labels=s["labels"],
                                      code=secrets.token_hex(10),until=now+600)
                            row["personal"]=True
                            text=personal.describe(s,result)
                        elif "day" in s:
                            text=f"Google Calendar · {s['day']} KST · 바쁜 구간 {len(s['fixed'])}개 반영 · 모의 업무\n"+text
                        if active==text:
                            row.update(decision="KEEP",reason="이미 적용된 계획")
                        else:
                            state["pending"]=live
                            scenario=sig
                            pending=text
                            key=secrets.token_hex(12)
                            expires=now+600
                            row.update(notify=True,text=pending)
                except Exception as ex:
                    row.update(decision="ERROR",error=type(ex).__name__)
        else:
            row.update(decision="HELP",notify=True,text=personal.HELP)
        if row["decision"]=="APPLIED" and state.get("active"):
            state["active"]["until"]=now+600
        if eid.startswith("auto-") and row["notify"]:
            today=local.date().isoformat()
            count=state.get("alerts",0) if state.get("alert_day")==today else 0
            state.update(last_alert=now,alert_day=today,alerts=count+1)
        personal.save(db,uid,state)
        row["version_after"]=v
        db.execute("UPDATE plans SET active=?,prior=?,pending=?,nonce=?,expires=?,version=?,blocked=?,muted=?,scenario=? WHERE uid=?",
                   (active,prior,pending,key,expires,v,blocked,muted,scenario,uid))
        audit={k:v for k,v in row.items() if k!="text"}
        db.execute("INSERT INTO traces VALUES(?,?,?,?)",(uid,eid,now,json.dumps(audit,ensure_ascii=False)))
        db.execute("DELETE FROM traces WHERE stamp<?",(now-14*86400,))
    if row["decision"] in ("BOOKINGS","BOOKED"):
        row["items"]=bookings
    if row["decision"] in ("APPLIED","STATUS") and state.get("active"):
        row["live"]=state["active"]
        row["bookable"]={"T"+k for k in state.get("tasks",{})} - {
            e["name"] for e in bookings.values() if e["day"]==row["live"]["day"]}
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
    db.close()
    return history

if __name__=="__main__":
    import sys
    print(json.dumps(replay("--deep" in sys.argv),ensure_ascii=False,indent=2))
