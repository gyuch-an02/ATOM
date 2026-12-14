"""Google Calendar busy intervals for one Slack user, in KST."""
from datetime import datetime, timedelta, timezone
import json
import os
from math import ceil, floor
from pathlib import Path

from cogshield import ROOT
from cogshield.engine import sample

PRIVATE = ROOT / "private"
KST = timezone(timedelta(hours=9))


def busy_minutes(data, calendar_id, start):
    calendar = data["calendars"][calendar_id]
    if calendar.get("errors"):
        raise ValueError("Calendar unavailable")
    busy = []
    for item in calendar["busy"]:
        a, b = (datetime.fromisoformat(item[k]) for k in ("start", "end"))
        if b <= a:
            raise ValueError("Invalid Calendar interval")
        lo = max(0, floor((a - start).total_seconds() / 60))
        hi = min(1440, ceil((b - start).total_seconds() / 60))
        if lo < hi:
            busy.append([lo, hi])
    return sorted(busy)


def access(user, write=False):
    config = json.loads((PRIVATE / "calendar.json").read_text())
    if not user or user != config["slack_user_id"]:
        raise PermissionError
    cid = config["calendar_id"]
    if not cid or cid != os.getenv("COG_ALLOWED_CALENDAR"):
        raise PermissionError("Calendar not allowed")
    if write and os.getenv("COG_CALENDAR_WRITE") != "1":
        raise PermissionError("Calendar writes disabled")
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials
    credentials = Credentials.from_service_account_file(
        PRIVATE / "google.json",
        scopes=["https://www.googleapis.com/auth/calendar.events"+("" if write else ".freebusy")])
    return cid, AuthorizedSession(credentials)


def event_types(user,start):
    """Classify locally; titles, descriptions and attendees never leave this function."""
    from urllib.parse import quote
    cid,session=access(user,write=True)
    url="https://www.googleapis.com/calendar/v3/calendars/"+quote(cid,safe="")+"/events"
    params=dict(timeMin=start.isoformat(),timeMax=(start+timedelta(days=1)).isoformat(),
                singleEvents="true",fields="items(summary,start,end,transparency),nextPageToken")
    groups={"meeting":("회의","미팅","세미나","연구 모임","저널 클럽","스터디","meeting"),
            "meal":("식사","점심","저녁","lunch"),"exercise":("헬스","운동"),
            "research":("연구","논문","분석")}
    events=[]
    with session:
        while True:
            res=session.get(url,params=params,timeout=10,allow_redirects=False)
            res.raise_for_status()
            page=res.json()
            for item in page.get("items",[]):
                if item.get("transparency")=="transparent" or "dateTime" not in item["start"]:
                    continue
                title=item.get("summary","").lower()
                tag=next((k for k,words in groups.items() if any(w in title for w in words)),"busy")
                a,b=[datetime.fromisoformat(item[k]["dateTime"]) for k in ("start","end")]
                events.append([max(0,floor((a-start).total_seconds()/60)),min(1440,ceil((b-start).total_seconds()/60)),tag])
            if not page.get("nextPageToken"):
                return sorted(events)
            params["pageToken"]=page["nextPageToken"]


def calendar_plan(user):
    cid, session = access(user)
    now = datetime.now(KST)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if now.hour >= 18:
        start += timedelta(days=1)
    with session:
        response = session.post("https://www.googleapis.com/calendar/v3/freeBusy",
            json={"timeMin": start.isoformat(), "timeMax": (start+timedelta(days=1)).isoformat(),
                  "items": [{"id": cid}]}, timeout=10, allow_redirects=False)
        response.raise_for_status()
        busy = busy_minutes(response.json(), cid, start)
    context = sample()
    context.update(day=start.date().isoformat(), meeting=None, fixed=busy,
                   now=max(510, ceil((now-start).total_seconds()/300)*5))
    if os.getenv("COG_CALENDAR_WRITE")=="1":
        context["events"]=event_types(user,start)
    return context


def write_block(user, event, remove=False):
    from urllib.parse import quote
    cid, session = access(user, write=True)
    url = "https://www.googleapis.com/calendar/v3/calendars/"+quote(cid,safe="")+"/events"
    item = url+"/"+event["id"]
    with session:
        if remove:
            response = session.delete(item,headers={"If-Match":event["etag"]},
                                      params={"sendUpdates":"none"},timeout=10,allow_redirects=False)
            if response.status_code == 412:
                raise ValueError("Calendar event edited")
            if response.status_code not in (204,410):
                response.raise_for_status()
                raise ValueError("Could not confirm deletion")
            return
        day = datetime.fromisoformat(event["day"]).replace(tzinfo=KST)
        def moment(m):
            return {"dateTime":(day+timedelta(minutes=m)).isoformat(),"timeZone":"Asia/Seoul"}
        body = dict(id=event["id"],summary="CogShield · "+event["title"],
                    start=moment(event["start"]),end=moment(event["end"]),
                    visibility="private",reminders={"useDefault":False},
                    extendedProperties={"private":{"cogshield":event["id"]}})
        response = session.post(url,json=body,params={"sendUpdates":"none"},timeout=10,allow_redirects=False)
        response.raise_for_status()
        obj = response.json()
        if obj["id"]!=event["id"] or obj["extendedProperties"]["private"]["cogshield"]!=event["id"]:
            raise ValueError("Unexpected event")
        return obj["etag"]
