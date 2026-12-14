"""Single-user planning inputs. Task labels stay out of model calls."""
import json
import re
from engine import baseline, clock, conflicts

HELP = """개인 계획 · Slack DM
task 60 16:00 high 논문 수정  ·  분, 마감, high/low, 업무명
tasks  ·  목록과 설정 보기    done 1  ·  업무 빼기
calendar  ·  Google 빈 시간에 배치 (18시부터 내일)
check 2 4  ·  집중·피로 각 1~5 기록
prefer 09:30 guided  ·  선호 시각과 착수 도움 (solo는 생략)
nudge on / off  ·  평일 08:30 계획 및 충돌 알림
quiet  ·  오늘 제안 끄기    forget  ·  개인 기록 초기화
status  ·  적용한 계획    bookings  ·  Google 등록 취소
reset  ·  내부 계획 초기화
시연 전용 · plan, demo, focus, delay, tight, solo, late"""


def load(db, uid):
    row = db.execute("SELECT data FROM personal WHERE uid=?", (uid,)).fetchone()
    return json.loads(row[0]) if row else {}


def save(db, uid, state):
    db.execute("INSERT OR REPLACE INTO personal VALUES(?,?)",
               (uid, json.dumps(state, ensure_ascii=False)))


def minutes(value):
    if not re.fullmatch(r"(?:0[89]|1[0-7]):[0-5][0-9]|18:00", value):
        raise ValueError
    h, m = map(int, value.split(":"))
    return h*60+m


def settings(state, cmd, now):
    parts = cmd.split(maxsplit=4)
    op = parts[0].lower()
    tasks = state.setdefault("tasks", {})
    if op == "tasks":
        mode = "켜짐" if state.get("nudge") else "꺼짐"
        pref = clock(state.get("preferred",570))
        support = "solo" if state.get("profile")=="autonomous" else "guided"
        rows = [f"{key} · {title} · {length}분 · {clock(due)} 마감 · {'high' if hard else 'low'}"
                for key,(title,length,due,hard) in tasks.items()]
        return f"자동 알림 {mode} · 집중 {pref} · {support}\n" + ("\n".join(rows) or "업무가 없습니다. 예) task 60 16:00 high 논문 수정")
    if op == "task":
        _, duration, deadline, level, title = parts
        n, due = int(duration), minutes(deadline)
        if not (5 <= n <= 540 and n%5 == 0 and due >= 545 and level in ("high","low")
                and 0 < len(title) <= 80 and len(title.splitlines())==1):
            raise ValueError
        if len(tasks) >= 3:
            return "한 번에 업무 3개까지 계획합니다. tasks로 확인 후 done 번호로 정리해 주세요."
        state["counter"] = state.get("counter",0)+1
        key = str(state["counter"])
        tasks[key] = [title,n,due,int(level=="high")]
        return f"{key}번 추가 · {title} · {n}분 · {deadline} 마감\ncalendar로 제안을 받아 보세요. done 전까지 다음 날에도 남습니다."
    if op == "done":
        _, key = parts
        if key not in tasks:
            return "tasks로 업무 번호를 확인해 주세요."
        del tasks[key]
        return f"{key}번을 목록에서 뺐습니다. 이미 등록한 Google 일정은 유지됩니다."
    if op == "prefer":
        _, t, support = parts
        pref = minutes(t)
        if not 540 <= pref <= 1050 or support not in ("guided","solo"):
            raise ValueError
        state.update(preferred=pref,profile="guided" if support=="guided" else "autonomous")
        return f"선호 집중 시각 {t} · {support} 저장"
    if op == "nudge":
        _, setting = parts
        if setting not in ("on","off"):
            raise ValueError
        state["nudge"] = setting=="on"
        return ("평일 08:30과 승인한 계획에 충돌이 생길 때 DM을 보냅니다. nudge off로 중단합니다."
                if state["nudge"] else "자동 제안을 껐습니다.")
    if op == "check":
        _, f, b = parts
        if f not in list("12345") or b not in list("12345"):
            raise ValueError
        rows = state.setdefault("observations",[])
        rows.append([now.date().isoformat(),now.hour*60+now.minute,int(f),int(b)])
        return f"집중 {f}/5 · 피로 {b}/5 기록. 60분간 반영합니다. calendar로 다시 계획할 수 있어요."
    raise ValueError


def personalize(s, state):
    day = s["day"]
    rows = state.get("observations",[])
    s.update(routine=baseline(rows,day),preferred=state.get("preferred",570),
             profile=state.get("profile","guided"),release={},original={},report=None)
    if rows:
        d,t,f,b = rows[-1]
        if d==day and 0 <= s["now"]-t <= 60:
            s["report"] = [f,b,t]
    # Keep the observation timestamp separate from the approval window.
    s["earliest"] = s["now"]+10
    active = state.get("active") or {}
    if active.get("day")==day:
        s["original"] = {name:a for a,b,name in active["blocks"] if name!="휴식"}
    tasks = state.get("tasks",{})
    booked = {v["name"] for v in state.get("bookings",{}).values() if v["day"]==day}
    s["labels"] = {"T"+k:v[0] for k,v in tasks.items()}
    s["tasks"] = [["T"+k,*v[1:]] for k,v in tasks.items() if "T"+k not in booked]
    return s


def trigger(state, now, fixed):
    minute = now.hour*60+now.minute
    day = now.date().isoformat()
    if not state.get("nudge") or now.weekday()>=5 or not 510<=minute<1080:
        return
    if state.get("observations"):
        d,t,f,b = state["observations"][-1]
        if d==day and 0<=minute-t<60 and f>=4 and b<=2:
            return
    if any(a<=minute<b for a,b in fixed):
        return
    active = state.get("active") or {}
    if active.get("day") != day:
        if minute<570:
            return "morning-"+day
        return
    booked = {v["name"] for v in state.get("bookings",{}).values() if v["day"]==day}
    for a,b,name in active["blocks"]:
        if a<=minute<b and not any(conflicts((a,b),i) for i in fixed):
            return
    for a,b,name in active["blocks"]:
        if name in booked or name[1:] not in state.get("tasks",{}):
            continue
        if b>minute-60 and any(conflicts((a,b),i) for i in fixed):
            return f"conflict-{day}-{name}-{a}"


def describe(s, result):
    labels = s["labels"]
    source = f"14일 관측 {len(s['routine'])}개 시간대" if s["routine"] else "관측 부족 · 선호 시각 사용"
    lines = [f"Google Calendar · {s['day']} KST · {source}"]
    if s.get("conflict"):
        lines.append("기존 업무와 Google 일정이 겹쳐 남은 시간을 다시 계산했습니다.")
    if s["report"]:
        f,b,_ = s["report"]
        lines.append(f"최근 집중 {f}/5 · 피로 {b}/5")
    def label(match):
        return labels.get(match[0],match[0])
    lines.append(re.sub(r"T\d+",label,result["reason"][:350])[:450])
    for a,b,name in result["plan"]["blocks"]:
        old = s["original"].get(name,a)
        before = f"{clock(old)} → " if old != a else ""
        lines.append(f"{before}{clock(a)}–{clock(b)}  {labels.get(name,name)}")
    for name,n,due,_ in result["plan"]["missing"]:
        lines.append(f"미배정 · {labels[name]} {n}분 ({clock(due)} 마감)")
    if result["first_step"]:
        lines.append("첫 5분 · "+re.sub(r"T\d+",label,result["first_step"][:250])[:350])
    return "\n".join(lines)
