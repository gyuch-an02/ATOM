"""CogShield Slack transport. Only the internal demonstration plan is changed."""
import getpass
import json
import os
import secrets
import sqlite3
import statistics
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

import os
from engine import sample
from workflow import act, database
from gcal import calendar_plan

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
        if a.get("action_id") not in ("cs_accept","cs_reject","cs_undo","cs_mute"):
            return
        user,cmd,eid,token=p["user"]["id"],a["action_id"][3:],p["trigger_id"],a["value"]
    else:
        return
    cmd=cmd.strip().lower()
    if not token and cmd in ("accept","reject","undo","mute"):
        return
    if cmd=="calendar":
        try:
            context=calendar_plan(user)
        except Exception as ex:
            print("Calendar lookup failed:",type(ex).__name__)
            return dict(channel=user,**card("Google Calendar를 조회할 수 없습니다. 계정 연결 및 공유 권한을 확인해 주세요."))
        cmd="plan"
    if cmd.startswith("check"):
        fields=cmd.split()
        if len(fields)==3 and fields[0]=="check" and all(x in ("1","2","3","4","5") for x in fields[1:]):
            cmd="check"
            context=sample("delay")
            context["report"]=[int(fields[1]),int(fields[2]),880]
        else:
            cmd="help"
    if cmd not in "plan focus demo delay tight late solo check status reset accept reject undo mute".split():
        cmd="help"
    deep=os.getenv("COG_MODE")=="deep"
    r=act(db,user,eid,cmd,token,deep,context)
    if r["decision"]=="ERROR":
        raise RuntimeError("Planner failed: "+r["error"])
    if not r["notify"]:
        return
    buttons={"PROPOSE":[("accept","모의 적용"),("reject","거절"),("mute","오늘 끄기")],
             "APPLIED":[("undo","적용 취소")]}.get(r["decision"],[])
    label="Deep Agents" if deep else "규칙 재생"
    return dict(channel=user,**card("CogShield · 시연 일정 · "+label+"\n"+r["text"],r.get("key"),buttons))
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
            reply=handle(db,env)
            if reply:
                    api("chat.postMessage",bot,**reply)
                    print("Slack DM delivered",os.environ["COG_MODE"])
        except Exception as ex:
            print("Dispatch error:",type(ex).__name__,str(ex) if isinstance(ex,RuntimeError) else "")
        finally:
            db.close()
    while True:
        url = api("apps.connections.open",app)["url"]
        try:
            sock = websocket.create_connection(url,timeout=12,suppress_origin=True)
            sock.settimeout(120)
        except Exception:
            raise RuntimeError("Socket connection failed") from None
        try:
            while True:
                try:
                    msg = sock.recv()
                except websocket.WebSocketTimeoutException:
                    sock.ping()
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
