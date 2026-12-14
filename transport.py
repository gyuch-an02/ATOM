"""CogShield Slack Socket Mode transport."""
import getpass
import json
import os
import personal
from datetime import datetime
from engine import clock, conflicts, sample
import time
from pathlib import Path

TEAM = "T0CT4M0MJ9W"
APP = "A0CRUV04B3R"
def card(text, key=None, actions=()):
    blocks = [{"type":"section","text":{"type":"plain_text","text":text}}]
    if actions:
        blocks.append({"type":"actions","elements":[
            {"type":"button","action_id":"cs_"+a,"value":key,
             "text":{"type":"plain_text","text":label}} for a,label in actions]})
    return {"text":text, "blocks":blocks}

from workflow import act, database
from gcal import calendar_plan, KST, PRIVATE

def reply_for(user, r, deep):
    if not r["notify"]:
        if r["decision"]=="ERROR":
            return dict(channel=user,**card("계획 생성에 실패했습니다. 잠시 후 다시 요청해 주세요."))
        return
    live=r.get("live")
    personal_plan=r.get("personal")
    buttons={"PROPOSE":[("accept","내부 계획 적용" if personal_plan else "모의 적용"),("reject","거절"),("mute","오늘 끄기")],
             "APPLIED":[("undo","내부 적용 취소")]}.get(r["decision"],[])
    label="CogShield"
    if r["decision"]=="PROPOSE":
        label+=" · "+("Deep Agents" if deep else "규칙 재생")+" · 10분 내 선택"
    message=card(label+"\n"+r["text"],r.get("key"),buttons)
    if live and live["until"]>time.time() and os.getenv("COG_CALENDAR_WRITE")=="1":
        for a,b,name in live["blocks"]:
            if name in live["labels"] and name in r["bookable"]:
                action=f"Google 등록 · {clock(a)} {live['labels'][name][:35]}"
                message["blocks"].extend(card("",live["code"]+":"+name,[("book",action)])["blocks"][1:])
    for key,event in list(r.get("items",{}).items())[-40:][::-1]:
        action=f"등록 취소 · {event['day']} {clock(event['start'])} {event['title'][:35]}"
        message["blocks"].extend(card("",key,[("unbook",action)])["blocks"][1:])
    return dict(channel=user,**message)


def scheduled(db):
    now=datetime.now(KST)
    if now.weekday()>=5 or not 510<=now.hour*60+now.minute<1080:
        return
    if not (PRIVATE/"calendar.json").is_file():
        return
    config=json.loads((PRIVATE/"calendar.json").read_text())
    uid=config["slack_user_id"]
    state=personal.load(db,uid)
    if not state.get("nudge"):
        return
    record=db.execute("SELECT muted, expires, pending FROM plans WHERE uid=?",(uid,)).fetchone()
    if record and (record[0]>now.timestamp() or record[1]>now.timestamp() and record[2]):
        return
    active=state.get("active") or {}
    if active.get("day")!=now.date().isoformat() and (now.hour,now.minute)>=(9,30):
        return
    if state.get("last_alert",0)>now.timestamp()-1800 or (state.get("alert_day")==now.date().isoformat() and state.get("alerts",0)>=2):
        return
    s=calendar_plan(uid)
    event=personal.trigger(state,now,s["fixed"])
    if not event:
        return
    eid="auto-"+event
    if db.execute("SELECT 1 FROM traces WHERE uid=? AND eid=?",(uid,eid)).fetchone():
        return
    personal.personalize(s,state)
    if event.startswith("conflict-"):
        s["conflict"]=True
        # A past block without a collision is neither new work nor proof of completion.
        relevant={name for a,b,name in active["blocks"]
                  if a>=s["now"] or any(conflicts((a,b),i) for i in s["fixed"])}
        s["tasks"]=[t for t in s["tasks"] if t[0] in relevant]
    if not s["tasks"]:
        if state.get("tasks"):
            return
        result=act(db,uid,eid,"morning")
    else:
        result=act(db,uid,eid,"plan",deep=True,context=s)
    if result["decision"]=="ERROR":
        print("Automatic planning failed:",result["error"])
        return
    return reply_for(uid,result,True)


def handle(db,env):
    p=env.get("payload",{})
    if p.get("api_app_id")!=APP or (p.get("team_id") or p.get("team",{}).get("id"))!=TEAM:
        return
    kind=env.get("type")
    token=""
    context=None
    if kind=="slash_commands" and p.get("command")=="/cogshield":
        user,cmd,eid=p["user_id"],p.get("text",""),p["trigger_id"]
    elif kind=="events_api":
        e=p["event"]
        if e.get("type")!="message" or e.get("channel_type")!="im" or e.get("bot_id") or e.get("subtype"):
            return
        user,cmd,eid=e["user"],e.get("text",""),p["event_id"]
    elif kind=="interactive" and p.get("type")=="block_actions":
        a=p["actions"][0]
        if a.get("action_id") not in ("cs_accept","cs_reject","cs_undo","cs_mute","cs_book","cs_unbook"):
            return
        user,cmd,eid,token=p["user"]["id"],a["action_id"][3:],p["trigger_id"],a["value"]
    else:
        return
    raw=cmd.strip()
    cmd=raw.lower()
    op=cmd.split()[0] if cmd else ""
    if not token and cmd in ("accept","reject","undo","mute","book","unbook"):
        return
    if op in ("task","tasks","done","prefer","check","nudge","quiet","forget","bookings","calendar"):
        try:
            linked=json.loads((PRIVATE/"calendar.json").read_text())["slack_user_id"]==user
        except FileNotFoundError:
            linked=False
        if op=="calendar":
            try:
                context=calendar_plan(user)
            except Exception as ex:
                print("Calendar lookup failed:",type(ex).__name__)
                return dict(channel=user,**card("Google Calendar를 조회할 수 없습니다. 계정 연결 및 공유 권한을 확인해 주세요."))
            state=personal.load(db,user)
            if state.get("tasks") or state.get("counter"):
                personal.personalize(context,state)
                if not context["tasks"]:
                    return dict(channel=user,**card("미등록 업무가 없습니다. 예) task 60 16:00 high 논문 수정"))
            cmd="plan"
        elif linked:
            if op=="forget":
                if cmd!="forget confirm":
                    return dict(channel=user,**card("개인 기록과 설정을 지우려면 forget confirm을 입력하세요. 먼저 bookings를 확인하세요. Google 일정은 남습니다."))
                cmd="forget"
            elif cmd not in ("quiet","bookings"):
                cmd,context="settings",raw
        elif op=="check":
            fields=cmd.split()
            if len(fields)==3 and all(x in list("12345") for x in fields[1:]):
                cmd="check"
                context=sample("delay")
                context["report"]=[int(fields[1]),int(fields[2]),880]
            else:
                cmd="help"
        else:
            return dict(channel=user,**card("연결된 사용자 전용 기능입니다."))
    if cmd not in "plan focus demo delay tight late solo check status reset accept reject undo mute settings quiet forget book unbook bookings".split():
        cmd="help"
    if op=="settings":
        cmd="help"
    deep=os.getenv("COG_MODE")=="deep"
    try:
        result=act(db,user,eid,cmd,token,deep,context)
    except Exception as exc:
        if cmd not in ("book","unbook","accept"):
            raise
        print("Calendar action failed:",type(exc).__name__)
        return dict(channel=user,**card("Google 처리 여부를 확인할 수 없습니다. 캘린더와 bookings를 확인해 주세요."))
    return reply_for(user,result,deep)


def main():
    from concurrent.futures import ThreadPoolExecutor
    import sys
    if "--deep" in sys.argv:
        os.environ["COG_MODE"]="deep"
        import deepagents
        if not os.getenv("COG_MODEL"):
            raise RuntimeError("Set COG_MODEL first")
    else:
        os.environ["COG_MODE"]="offline"
    import requests
    import websocket
    def credential(name,prefix):
        value = os.getenv(name) or getpass.getpass(name+" (hidden): ").strip()
        if not value.startswith(prefix+"-"):
            raise ValueError("Check "+name)
        return value

    def api(method,secret,**payload):
        try:
            r = requests.post("https://slack.com/api/"+method,
                headers={"Authorization":"Bearer "+secret},json=payload,timeout=10)
            r.raise_for_status()
            data = r.json()
        except (requests.RequestException,ValueError):
            raise RuntimeError(method+" network/response failure") from None
        if not data.get("ok"):
            raise RuntimeError(method+" "+data.get("error","unknown"))
        return data

    bot = credential("SLACK_BOT_TOKEN","xoxb")
    auth = api("auth.test",bot)
    if auth["team_id"]!=TEAM or not auth.get("bot_id"):
        raise RuntimeError("Wrong workspace or token type")
    app = credential("SLACK_APP_TOKEN","xapp")
    pool=ThreadPoolExecutor(max_workers=1)
    def dispatch(env):
        db=database(Path(__file__).with_name("session.sqlite3"))
        try:
            reply=scheduled(db) if env is None else handle(db,env)
            if reply:
                api("chat.postMessage",bot,**reply,mrkdwn=False,unfurl_links=False,unfurl_media=False)
                print("Slack DM delivered",os.environ["COG_MODE"])
        except Exception as ex:
            print("Dispatch error:",type(ex).__name__)
        finally:
            db.close()
    last_tick=None
    last_ping=0
    while True:
        url = api("apps.connections.open",app)["url"]
        try:
            sock = websocket.create_connection(url,timeout=12,suppress_origin=True)
            sock.settimeout(20)
        except Exception:
            raise RuntimeError("Socket connection failed") from None
        try:
            while True:
                tick=int(time.time()//300)
                if "--deep" in sys.argv and tick!=last_tick and Path("socket.ready").exists():
                    last_tick=tick
                    pool.submit(dispatch,None)
                try:
                    msg = sock.recv()
                except websocket.WebSocketTimeoutException:
                    if time.monotonic()-last_ping>90:
                        sock.ping()
                        last_ping=time.monotonic()
                    continue
                if not msg:
                    break
                env = json.loads(msg)
                if env["type"]=="hello":
                    if env["connection_info"]["app_id"]!=APP:
                        raise RuntimeError("Wrong app")
                    Path(__file__).with_name("socket.ready").write_text(str(os.getpid()))
                    print("Connected to CogShield. Try /cogshield plan")
                    continue
                if env["type"]=="disconnect":
                    break
                if "envelope_id" not in env:
                    continue
                sock.send(json.dumps({"envelope_id":env["envelope_id"]}))
                pool.submit(dispatch,env)
        finally:
            Path(__file__).with_name("socket.ready").unlink(missing_ok=True)
            sock.close()
        time.sleep(2)

if __name__=="__main__":
    main()
