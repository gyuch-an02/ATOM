"""Single-user planning inputs and Self-Wiki preferences."""
import json
import re
from cogshield import care, onboard
from cogshield.engine import baseline, clock, conflicts

HELP = """개인 계획 · Slack DM
onboard · 성향 기준선 설정 (선택 · 안 해도 실제 패턴에 자동 적응)
“오후 4시까지 논문 수정 45분 추가해 줘” · “논문 수정 끝냈어”
“오늘 좀 지치네” · “집중 2, 피로 4” · “방금 왜 이렇게 짰어?”
pause 번호 메모 · 중단 지점 기록    why · 직전 판단 근거
wiki / memory · 기억과 근거    dream · 지금 정리
note 내용 · 기억 메모 추가    notes · 메모 보기
task 60 16:00 high 논문 수정  ·  분, 마감, high/low, 업무명
tasks  ·  목록과 설정 보기    done 1  ·  업무 빼기
calendar  ·  Google 빈 시간에 배치 (18시부터 내일)
prefer 09:30 guided  ·  선호 시각과 착수 도움 (solo는 생략)
nudge on / off  ·  평일 자동 계획·충돌·컨디션 케어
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
        state["counter"] = state.get("counter",0)+1
        key = str(state["counter"])
        state.setdefault("since",{})[key]=now.date().isoformat()
        tasks[key] = [title,n,due,int(level=="high")]
        return f"{key}번 추가 · {title} · {n}분 · {deadline} 마감\ncalendar로 제안을 받아 보세요. done 전까지 다음 날에도 남습니다."
    if op == "done":
        rest = cmd.split()
        if len(rest) not in (2, 3):
            raise ValueError
        key = rest[1]
        if key not in tasks:
            return "tasks로 업무 번호를 확인해 주세요."
        title, est, _, hard = tasks[key]
        actual = None
        if len(rest) == 3:
            actual = int(rest[2])
            if not (5 <= actual <= 720):
                raise ValueError
        del tasks[key]
        state.get("since",{}).pop(key,None)
        state.get("handoffs",{}).pop(key,None)
        if actual is not None:
            state["_last_done"] = {"estimated": est, "actual": actual, "hard": hard}
            return f"{key}번 완료 · {title} (예상 {est}분 → 실제 {actual}분 기록). 반복되면 다음 계획 시간에 자동 반영할게요."
        return f"{key}번을 목록에서 뺐습니다. 이미 등록한 Google 일정은 유지됩니다."
    if op == "pause":
        rest = cmd.partition(" ")[2].strip()
        key, _, memo = rest.partition(" ")
        memo = memo.strip()
        if key not in tasks:
            return "tasks로 중단 메모를 남길 업무 번호를 확인해 주세요."
        if not memo or len(memo) > 160 or len(memo.splitlines()) != 1:
            raise ValueError
        state.setdefault("handoffs", {})[key] = memo
        return f"{key}번 중단 메모를 기억해 두었어요 · {memo}\n다시 시작할 때 이 지점부터 바로 이어갈 수 있게 안내할게요."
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
    if op == "notes":
        notes = state.get("notes", [])
        if not notes:
            return "저장된 개인 메모가 없습니다. 예) note 화요일 오후엔 랩미팅 뒤 20분 휴식"
        return "직접 남긴 기억 메모\n" + "\n".join(f"{i+1} · {item}" for i, item in enumerate(notes))
    if op == "note":
        body = cmd.partition(" ")[2].strip()
        if body.lower() == "clear":
            state["notes"] = []
            return "직접 남긴 기억 메모를 비웠습니다."
        if not body or len(body) > 200 or len(body.splitlines()) != 1:
            raise ValueError
        notes = state.setdefault("notes", [])
        if body not in notes:
            notes.append(body)
        state["notes"] = notes[-20:]
        return f"기억에 메모를 저장했습니다 · {body}\nwiki로 전체 기억을 확인할 수 있어요."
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
    learned=state.get("learned",[])
    rows = state.get("observations",[])
    default_pref = state.get("observed_peak")
    if default_pref is None:
        default_pref = 600 if "early" in learned else 570
    s.update(routine=baseline(rows,day),preferred=state.get("preferred",default_pref),
             profile=state.get("profile","autonomous" if "autonomy" in learned else "guided"),release={},original={},report=None)
    if rows:
        d,t,f,b = rows[-1]
        if d==day and 0 <= s["now"]-t <= 60:
            s["report"] = [f,b,t]
    # Keep the observation timestamp separate from the approval window.
    s["earliest"] = s["now"]+10
    traits = state.get("traits", {})
    s["pressure_buffer"] = onboard.pressure_buffer(state)
    if traits:
        s["traits"] = traits
    explicit_recovery = traits.get("recovery_style")
    want_break = (explicit_recovery == "immediate") or ("break" in learned and explicit_recovery != "light_task")
    if want_break:
        ends=[end for a,end,kind in s.get("events",[]) if kind=="meeting"]
        s["recovery"]=any(0<=s["now"]-end<=15 for end in ends)
        s["fixed"] = s["fixed"]+[[end,end+15] for end in ends if end>s["now"] and end<1080]
    active = state.get("active") or {}
    if active.get("day")==day:
        s["original"] = {name:a for a,b,name in active["blocks"] if name!="휴식"}
    tasks = state.get("tasks",{})
    booked = {v["name"] for v in state.get("bookings",{}).values() if v["day"]==day}
    cal = state.get("calibration", {})
    s["labels"] = {"T"+k:v[0] for k,v in tasks.items()}
    s["calibrated"] = {}
    planned_tasks = []
    for k, v in tasks.items():
        if "T"+k in booked:
            continue
        length, due, hard = v[1], v[2], v[3]
        tier = "high" if hard else "low"
        ratio = cal.get(tier, 1.0)
        adj = length
        if ratio > 1.0:
            adj = min(540, max(5, ((int(round(length * ratio)) + 4) // 5) * 5))
            if adj != length:
                s["calibrated"]["T"+k] = (length, adj, ratio)
        planned_tasks.append(["T"+k, adj, due, hard])
    s["tasks"] = sorted(planned_tasks, key=lambda x:(x[2],-x[3]))
    return s


def detect_conflict(state, now, fixed):
    """Detect a future or active scheduled task block colliding with a calendar event (even while busy)."""
    minute = now.hour * 60 + now.minute
    day = now.date().isoformat()
    active = state.get("active") or {}
    if active.get("day") != day:
        return None
    booked = {v["name"] for v in state.get("bookings", {}).values() if v["day"] == day}
    for a, b, name in active["blocks"]:
        if name in booked or name[1:] not in state.get("tasks", {}):
            continue
        if b > minute - 60 and any(conflicts((a, b), i) for i in fixed):
            return f"conflict-{day}-{name}-{a}"
    return None


def trigger(state, now, fixed, events=()):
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
    traits = state.get("traits", {})
    explicit_recovery = traits.get("recovery_style")
    want_recovery_nudge = (
        traits.get("autonomy") != "high"
        and not state.get("reactance_backoff")
        and ((explicit_recovery == "immediate") or ("break" in state.get("learned", []) and explicit_recovery != "light_task"))
    )
    if want_recovery_nudge:
        for start,end,kind in events:
            if kind=="meeting" and 0<=minute-end<10 and any(
                minute<a<end+15 and n not in booked and n[1:] in state.get("tasks",{})
                for a,b,n in active["blocks"]):
                return f"recovery-{day}-{end}"


def describe(s, result):
    """Calm, low-cognitive-load DM rendering. Full wiki/theory trace is available on demand via `why`."""
    labels = s["labels"]
    def label(match):
        return labels.get(match[0],match[0])
    lines = []
    if s.get("conflict"):
        lines.append("일정이 겹쳐서 남은 시간을 덜 버겁게 다시 정리했어요.")
    elif s.get("transition"):
        lines.append("회의 직후 바로 몰아치지 않도록 잠시 숨 고를 여유를 챙겨 봤어요.")
    lines.append(re.sub(r"T\d+",label,result["reason"][:350])[:450])
    for a,b,name in result["plan"]["blocks"]:
        old = s["original"].get(name,a)
        before = f"{clock(old)} → " if old != a else ""
        lines.append(f"{before}{clock(a)}–{clock(b)}  {labels.get(name,name)}")
    for name,n,due,_ in result["plan"]["missing"]:
        lines.append(f"시간 부족 · {labels[name]} {n}분 ({clock(due)} 마감)")
    for alt in result.get("alternatives") or care.alternatives(s, result["plan"]):
        lines.append(alt)
    if s.get("calibrated"):
        ratios = [r for _, _, r in s["calibrated"].values()]
        pct = int(round((max(ratios) - 1.0) * 100))
        if pct >= 10:
            lines.append(f"평소 실제 소요가 예상보다 약 {pct}% 더 걸려 시간을 조금 여유 있게 잡았어요.")
    if result["first_step"]:
        lines.append("첫 5분 · "+re.sub(r"T\d+",label,result["first_step"][:250])[:350])
    return "\n".join(lines)
