"""Interactive first deployment on heart3. Requires Linux user systemd."""
import getpass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cogshield.engine import ProposalError
CONFIG = Path.home()/".config/cogshield/bot.env"
UNIT = Path.home()/".config/systemd/user/cogshield.service"
PROVIDERS = {
    "anthropic": ("ANTHROPIC_API_KEY","claude-sonnet-5-5"),
    "google_genai": ("GOOGLE_API_KEY","gemini-3.5-flash-lite"),
    "openai": ("OPENAI_API_KEY",None),
}
NAMES = ("COG_MODEL","SLACK_BOT_TOKEN","SLACK_APP_TOKEN",*(v[0] for v in PROVIDERS.values()))

def config(path):
    values = {}
    if path.exists():
        if path.is_symlink() or path.stat().st_uid!=os.getuid() or path.stat().st_mode & 0o077:
            raise RuntimeError("Expected an owner-only regular environment file (chmod 600)")
        for line in path.read_text().splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            k,eq,v=line.partition("=")
            if k not in NAMES or not eq or k in values:
                raise RuntimeError("Unexpected environment file format; file left untouched")
            values[k]=v
    model=values.get("COG_MODEL") or os.getenv("COG_MODEL")
    if not model:
        choice=input("1 Anthropic Sonnet 5.5 [default], 2 Gemini 3.5 Flash-Lite, or provider:model: ").strip() or "1"
        model={"1":"anthropic:claude-sonnet-5-5","2":"google_genai:gemini-3.5-flash-lite"}.get(choice,choice)
    provider=model.partition(":")[0]
    if provider not in PROVIDERS or not re.fullmatch(r"[a-z_]+:[a-zA-Z0-9_.-]+",model):
        raise ValueError("Unsupported provider or model")
    values["COG_MODEL"]=model
    for name in (PROVIDERS[provider][0],"SLACK_BOT_TOKEN","SLACK_APP_TOKEN"):
        v=values.get(name) or os.getenv(name)
        if not v:
            v=getpass.getpass(name+" (hidden): ").strip()
        if not re.fullmatch(r"[a-zA-Z0-9_.:/+-]+",v):
            raise ValueError("Invalid characters or empty "+name)
        values[name]=v
    for k,v in values.items():
        if v and not re.fullmatch(r"[a-zA-Z0-9_.:/+-]+",v):
            raise ValueError("Unsupported value for "+k)
    return values

def verify(values):
    import requests, websocket
    from cogshield.transport import TEAM,APP
    from cogshield.engine import decide,sample
    def api(method,name):
        response=requests.post("https://slack.com/api/"+method,
            headers={"Authorization":"Bearer "+values[name]},json={},timeout=12,allow_redirects=False)
        response.raise_for_status()
        obj=response.json()
        if not obj.get("ok"):
            raise RuntimeError(method+": "+obj.get("error","unknown"))
        return obj
    auth=api("auth.test","SLACK_BOT_TOKEN")
    if auth.get("team_id")!=TEAM or not auth.get("bot_id"):
        raise RuntimeError("Unexpected Slack team or token type")
    url=api("apps.connections.open","SLACK_APP_TOKEN")["url"]
    try:
        ws=websocket.create_connection(url,timeout=12,suppress_origin=True)
        try:
            msg=json.loads(ws.recv())
            if msg.get("type")!="hello" or msg.get("connection_info",{}).get("app_id")!=APP:
                raise RuntimeError("Unexpected Slack Socket Mode identity")
        finally:
            ws.close()
    except Exception as e:
        raise RuntimeError("Socket Mode handshake failed: "+type(e).__name__) from None
    print("Slack workspace, app and Socket Mode verified")
    os.environ.update(values)
    result=decide(sample("demo"),True)
    if result["mode"]!="deepagents" or result["decision"]!="PROPOSE":
        raise RuntimeError("Deep Agents validation failed")
    print("Deep Agents candidate:",result["plan"]["id"],"tools:",",".join(result["calls"]))

def save_config(path,values):
    with tempfile.NamedTemporaryFile(mode="w",dir=path.parent,delete=False) as tmp:
        tmp.write("".join(k+"="+values[k]+"\n" for k in NAMES if values.get(k)))
    os.replace(tmp.name,path)

def main():
    os.umask(0o077)
    os.chdir(ROOT)
    if not sys.stdin.isatty():
        raise RuntimeError("Use an interactive terminal")
    def ctl(*args,check=True):
        return subprocess.run(["systemctl","--user",*args],check=check,capture_output=True,text=True)
    ctl("show","--property=Version")
    if ctl("is-active","--quiet","cogshield.service",check=False).returncode==0:
        raise RuntimeError("Already running; existing service left intact")
    unit=UNIT.read_text().splitlines() if UNIT.is_file() else []
    if f"ExecStart={ROOT}/.venv/bin/python -u -m cogshield.transport --deep" not in unit:
        raise RuntimeError("Missing or different service file. Inspect existing unit before starting.")
    path=ROOT/".env" if f"EnvironmentFile={ROOT}/.env" in unit else CONFIG
    values=config(path)
    first_setup=not path.exists() or not any(
        line.partition("=")[2] for line in path.read_text().splitlines()
        if line.partition("=")[0] in NAMES and not line.startswith("COG_MODEL="))
    if first_setup:
        save_config(path,values)
    try:
        verify(values)
    except ProposalError as e:
        raise RuntimeError("Deep Agents: "+str(e)) from None
    except Exception as e:
        if type(e) is RuntimeError and str(e).startswith(("auth.test:", "apps.connections.open:", "Socket Mode", "Unexpected Slack")):
            raise
        detail=type(e).__name__
        status=getattr(e,"status_code",None) or getattr(getattr(e,"response",None),"status_code",None)
        if isinstance(status,int):
            detail+=f" HTTP {status}"
        code=getattr(e,"code",None)
        if isinstance(code,str) and re.fullmatch("[a-z_]{1,64}",code):
            detail+=" "+code
        if isinstance(e,ValueError):
            import traceback
            frame=traceback.extract_tb(e.__traceback__)[-1]
            detail+=f" at {Path(frame.filename).name}:{frame.lineno} {frame.name}"
        raise RuntimeError("Live check failed: "+detail) from None
    if not first_setup:
        save_config(path,values)
    ctl("daemon-reload")
    (ROOT/"socket.ready").unlink(missing_ok=True)
    ctl("start","cogshield.service")
    for _ in range(30):
        pid=ctl("show","-p","MainPID","--value","cogshield.service").stdout.strip()
        ready=ROOT/"socket.ready"
        if pid!="0" and ready.exists() and ready.read_text().strip()==pid and ctl("is-active","--quiet","cogshield.service",check=False).returncode==0:
            print("CogShield connected. Test /cogshield demo in Slack.")
            return
        time.sleep(1)
    ctl("stop","cogshield.service")
    raise RuntimeError("No Socket Mode readiness within 30s. Check journalctl --user -u cogshield")

if __name__=="__main__":
    try:
        main()
    except (RuntimeError,ValueError) as e:
        print("Deployment stopped:",str(e) if type(e) in (RuntimeError,ValueError) else type(e).__name__,file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print("Deployment stopped:",type(e).__name__,file=sys.stderr)
        sys.exit(1)
