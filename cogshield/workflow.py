import json, sqlite3, secrets, time
from datetime import datetime, timedelta
from cogshield import personal, wiki, onboard, care
from cogshield.engine import sample, decide, render, clock, conflicts, ProposalError
from cogshield.gcal import KST, calendar_plan, write_block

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


def act(db,uid,eid,cmd,token="",deep=False,context=None,raw=""):
    now=time.time()
    with db:
        if db.execute("SELECT 1 FROM traces WHERE uid=? AND eid=?",(uid,eid)).fetchone():
            return {"decision":"DUPLICATE","notify":False}
        db.execute("INSERT OR IGNORE INTO plans(uid) VALUES(?)",(uid,))
        _,active,prior,pending,key,expires,v,blocked,muted,scenario=db.execute("SELECT * FROM plans WHERE uid=?",(uid,)).fetchone()
        row=dict(event=cmd,version_before=v,notify=False)
        state=personal.load(db,uid)
        folder=wiki.root(db,uid)
        local=datetime.fromtimestamp(now,KST)
        cutoff=(local.date()-timedelta(days=14)).isoformat()
        state["observations"]=[x for x in state.get("observations",[]) if x[0]>=cutoff]
        bookings=state.setdefault("bookings",{})
        for ident in list(bookings):
            if bookings[ident]["day"]<cutoff:
                del bookings[ident]
        if cmd=="forget":
            if folder and folder.exists():
                import shutil
                shutil.rmtree(folder)
            db.execute("DELETE FROM traces WHERE uid=?",(uid,))
            db.execute("DELETE FROM plans WHERE uid=?",(uid,))
            db.execute("DELETE FROM personal WHERE uid=?",(uid,))
            return dict(decision="FORGOT",notify=True,text="기록과 설정을 지웠습니다. Google 일정은 유지되며 봇으로 취소할 수 없습니다.")
        if cmd=="onboard":
            row.update(decision="ONBOARD",notify=True,text=onboard.intro_text(state),onboard_prompt=True)
        elif cmd=="onboard_save":
            message=onboard.apply_traits(state,context or {},local)
            if state.get("pending"):
                pending=key=""
                state.pop("pending")
            state.pop("adapt_suggestion",None)
            row.update(decision="ONBOARDED",notify=True,text=message)
        elif cmd in ("adapt_apply","adapt_keep"):
            sug=state.get("adapt_suggestion")
            if not sug or (token and token!=str(sug["preferred"])):
                row.update(decision="STALE",notify=True,text="이미 처리했거나 변경된 적응 제안입니다. wiki로 현재 기억을 확인해 주세요.")
            elif cmd=="adapt_apply":
                state["preferred"]=sug["preferred"]
                state.pop("adapt_suggestion",None)
                state.pop("adapt_dismissed",None)
                if state.get("pending"):
                    pending=key=""
                    state.pop("pending")
                row.update(decision="ADAPTED",notify=True,
                           text=f"관찰된 집중 리듬({clock(sug['preferred'])}대)을 기본 선호에 반영했습니다. /wiki/profile.md가 업데이트되었어요.")
            else:
                state["adapt_dismissed"]=sug["preferred"]
                state.pop("adapt_suggestion",None)
                row.update(decision="ADAPT_KEPT",notify=True,
                           text="기존 설정을 유지합니다. 새로운 패턴이 쌓일 때까지 같은 제안을 반복하지 않아요.")
        elif cmd in ("dream","night","memory","wiki"):
            if cmd in ("dream","night") and folder:
                diff=wiki.consolidate(folder,state,local.date(),deep)
                row["change"]=diff
                if diff:
                    state["digest"]=diff
            message=wiki.summary(folder,state,local.date())
            row.update(decision="DREAM" if cmd in ("dream","night") else "MEMORY",
                       notify=cmd!="night",text=message)
            if state.get("adapt_suggestion") and cmd!="night":
                row["adapt"]=state["adapt_suggestion"]
        elif cmd=="reason":
            if state.get("rejected",0)<now-86400:
                row.update(decision="IGNORE",notify=True,text="최근 하루 안에 거절한 제안이 없습니다. 거절 버튼을 누른 뒤 이유를 알려 주세요.")
            else:
                row.update(decision="FEEDBACK",notify=True,signal=context,text="거절 이유를 기록했습니다. 다른 날에도 반복되면 기억에 반영합니다.")
                state.pop("rejected")
        elif cmd=="why":
            rows=db.execute("SELECT payload FROM traces WHERE uid=? ORDER BY stamp DESC LIMIT 12",(uid,)).fetchall()
            latest=None
            for (blob,) in rows:
                item=json.loads(blob)
                if item.get("event") not in ("why","status","help","memory","wiki"):
                    latest=item
                    break
            if not latest:
                row.update(decision="WHY",notify=True,text="아직 설명할 최근 판단 기록이 없습니다.")
            else:
                parts=[f"직전 판단 · {latest.get('decision','?')} ({latest.get('event','?')})"]
                if latest.get("reason"):
                    parts.append("사유 · "+latest["reason"])
                if latest.get("care"):
                    parts.append(f"심리 케어 · {latest['care']['summary']} [{latest['care']['theory']}]")
                if latest.get("sources"):
                    parts.append("참조 기억 · "+", ".join(latest["sources"]))
                if latest.get("calls"):
                    parts.append("호출 도구 · "+", ".join(dict.fromkeys(latest["calls"])))
                row.update(decision="WHY",notify=True,text="\n".join(parts))
        elif cmd=="defer":
            meta=context or {}
            row.update(decision="DEFER",notify=False,reason=meta.get("reason","경계까지 보류합니다."),
                       care={"key":"flow_protection","theory":care.STRATEGIES["flow_protection"]["theory"],
                             "summary":care.STRATEGIES["flow_protection"]["ko"]})
            if meta.get("deferred"):
                state["deferred"]=meta["deferred"]
        elif cmd=="pulse":
            meta=(context or {}).get("meta",{})
            text=(context or {}).get("text","")
            row.update(decision="PULSE",notify=bool(text),text=text,care=meta)
            if meta.get("adapt"):
                state["last_trait_pulse"]=local.date().isoformat()
                row["adapt"]=meta["adapt"]
        elif cmd=="feeling":
            row.update(decision="ASK",notify=True,text=care.gentle_mood_reply(raw))
            if any(w in (raw or "").lower() for w in ("피곤","지치","힘들","번아웃","안 돌아","졸려","머리 아")):
                row["signal"]="tired"
                row["care"]={"key":"attention_restoration","theory":care.STRATEGIES["attention_restoration"]["theory"],
                             "summary":care.STRATEGIES["attention_restoration"]["ko"]}
        elif cmd=="settings":
            try:
                message=personal.settings(state,context,local)
                if context.split()[0].lower() in ("task","done","prefer","check","note","pause") and state.get("pending"):
                    pending=key=""
                    state.pop("pending")
                row.update(decision="SAVED",notify=True,text=message)
                if context.startswith("check "):
                    obs=state["observations"][-1]
                    if obs[3]>=4:
                        row["signal"]="tired"
                    if obs[2]>=4 and obs[3]<=2:
                        row["activity_minutes"]=[obs[1]]
                elif context.startswith("done ") and ("목록에서 뺐습니다" in message or "완료 ·" in message):
                    row["activity_minutes"]=[local.hour*60+local.minute]
                    ds=state.pop("_last_done",None)
                    if ds:
                        row["duration_sample"]=ds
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
                    if state.get("active") and state["active"].get("blocks"):
                        mins=[a for a,b,n in state["active"]["blocks"] if n!="휴식"]
                        if mins:
                            row["activity_minutes"]=mins
                else:
                    if cmd=="undo":
                        state["active"]=state.pop("prior",None)
                        active,prior=prior,""
                        v+=1
                    if cmd=="reject":
                        state["rejected"]=now
                    if cmd=="mute":
                        muted=(int(now+32400)//86400+1)*86400-32400
                    state.pop("pending",None)
                    blocked=scenario
                    key=pending=""
                    row.update(decision=cmd.upper(),text={"reject":"기존 계획을 유지하고 같은 제안을 보류합니다. 이유를 DM으로 남겨도 좋아요.","mute":"오늘 남은 제안을 끕니다.","undo":"이전 내부 계획으로 복원했습니다. Google 등록은 bookings에서 별도로 취소하세요."}[cmd],notify=True)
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
            if "labels" in s:
                s["wiki"]=wiki.pages(state,folder,local.date())
                s["automatic"]=eid.startswith("auto-")
                row["change"]={"date":s["day"],"events":s.get("events",[]),"conflict":s.get("conflict",False)}
            signature={k:v for k,v in s.items() if k not in ("now","earliest","conflict","automatic","wiki")} if "day" in s else s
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
                    row["care"]=care.assess(s,state,result.get("plan"))
                    if result["decision"]=="PROPOSE":
                        if result["plan"].get("missing"):
                            alts=care.alternatives(s,result["plan"])
                            result["alternatives"]=alts
                            row["alternatives"]=alts
                        text=render(result)
                        if result.get("alternatives") and "labels" not in s:
                            text+="\n"+"\n".join(result["alternatives"])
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
                    row.update(decision="ERROR",error=str(ex) if type(ex) is ProposalError else type(ex).__name__)
        else:
            row.update(decision="HELP",notify=True,text=personal.HELP)
        if row["decision"]=="APPLIED" and state.get("active"):
            state["active"]["until"]=now+600
        if eid.startswith("auto-") and row["notify"]:
            today=local.date().isoformat()
            count=state.get("alerts",0) if state.get("alert_day")==today else 0
            state.update(last_alert=now,alert_day=today,alerts=count+1)
        if row["notify"] and state.get("digest"):
            row["text"]+="\n기억 변경\n"+state.pop("digest")
        if cmd in ("settings","reason","feeling","morning","memory","wiki","dream","night","onboard_save","adapt_apply","adapt_keep","pulse") or state.get("tasks") or state.get("counter") or state.get("nudge") or state.get("notes") or state.get("onboarded"):
            wiki.record(folder,state,local,row,raw)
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
