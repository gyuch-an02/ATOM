"""What the user can type in the ATOM DM (or after /atom), in a scenario run and a live run alike.

    할 일 · 할 일 추가 · 할 일 추가: 제목 | 마감 12-22 18:00 | 60분 | 창의 | 중요 | 파일 <Drive 링크>
    완료 t_3 · 마감 t_3 12-25 18:00 · 체크인 졸림 7 피로 6 집중 3
    계획 (지금부터 시작) · 오늘 브리핑 · 현재 계획 알려줘 · 왜 이렇게 짰어? · 내 기억 · 메모 편집 · 메모 보여줘
    오늘만 알림 꺼줘 · 자동 알림 꺼줘 / 켜줘 · 도움말 · 지금 (live: look now)

Short phrases follow the old ATOM quick commands (atom/natural.py QUICK_COMMANDS): spaces, a trailing question
mark and 주세요 do not matter. `handle` returns None for anything else, which goes to the agent as free text.
Deadline alerts (D-7/3/1/0) and the button check-ins (atom/reminders.py, atom/checkin.py) are here too.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

from proactive_agent.world import FMT, World, hm_to_min, min_to_hm, parse_ts

from . import memory

HELP = ("*이렇게 말해 보세요*\n"
        "• `할 일 추가` 제목, 걸리는 시간, 마감을 적는 창 열기 (또는 `할 일 추가: 3장 초안 | 마감 12-22 18:00 | 120분`)\n"
        "• `할 일 알려줘` 목록과 id 확인 · `완료 t_1` · `마감 t_1 12-25 18:00`\n"
        "• `오늘 브리핑` 일정과 빈 시간, 다가오는 마감 · `현재 계획 알려줘` 오늘 배치\n"
        "• `지금부터 시작` 지금 시각부터 하루 배치를 다시 요청\n"
        "• `왜 이렇게 짰어?` 직전 판단과 근거 · `내 기억` 기억한 것 보기와 지우기 · `메모 편집`\n"
        "• `체크인 졸림 7 피로 6 집중 3` 지금 상태 (1~9)\n"
        "• `오늘만 알림 꺼줘` 오늘 일하는 시간이 끝날 때까지 먼저 말하지 않기 · `자동 알림 꺼줘` / `켜줘`\n"
        "그 밖의 말은 ATOM이 읽고 답합니다. 질문에는 그 메시지의 스레드에 답해 주세요.")

# Old ATOM natural.QUICK_COMMANDS, the ones whose feature exists here. Matched on the text without spaces.
QUICK = {
    "help": r"(?:시작하기|시작|처음이야|도움말|사용법|명령어(?:목록)?|사용방법)(?:을|를)?(?:알려줘|보여줘)?|알려줘|도와줘|어떻게써|어떻게사용해|뭐할수있어|뭘할수있어|help",
    "task_form": r"(?:새)?할일(?:을)?추가(?:하기|해줘|창열어줘)?",
    "notes_form": r"(?:내)?메모(?:를)?(?:편집|수정)(?:하기|해줘|창열어줘)?",
    "tasks": r"(?:오늘의?|내)?(?:할일|남은일|남은업무|업무목록)(?:목록)?(?:을|를)?(?:알려줘|보여줘|뭐야)?",
    "calendar": r"계획|(?:오늘|내)?(?:일정|계획|스케줄)(?:을|를)?(?:짜기|짜줘|세워줘|다시짜줘)|(?:오늘은?)?지금부터(?:일|일정|하루)?(?:을|를)?시작(?:할게|할래|해|해줘|이야)?",
    "briefing": r"(?:지금|오늘)?언제비어있어|(?:아침|오늘|하루)?브리핑(?:을|를)?(?:알려줘|보여줘|해줘)?|(?:오늘|내)?캘린더(?:일정)?(?:을|를)?(?:알려줘|보여줘|뭐야|어때)?|오늘(?:일정|스케줄|하루)?어때|(?:오늘)?빈시간(?:이)?(?:언제야|보기|알려줘|보여줘)?|오늘뭐있어",
    "status": r"(?:현재|적용된|적용한|확정된|오늘)계획(?:을)?(?:알려줘|보여줘)?",
    "why": r"왜|이유알려줘|왜이렇게짰어|방금왜이렇게짰어|왜그렇게했어",
    "notes": r"(?:내|저장한)?메모(?:목록)?(?:를)?(?:알려줘|보여줘)",
    "memory": r"(?:나에대한|내)?(?:기억|위키)(?:을|를)?(?:보여줘|알려줘)?|나에대해(?:뭐|무엇을?)(?:알고있어|기억하고있어)|뭐기억하고있어",
    "quiet": r"오늘(?:은|만)?(?:자동)?알림(?:을)?꺼줘|오늘은조용히해줘",
    "nudge on": r"자동알림(?:을)?켜줘",
    "nudge off": r"자동알림(?:을)?꺼줘",
}
DECISION_KO = {"act": "행동", "silent": "침묵", "hold": "보류", "ask": "질문"}
DUE_OFFSETS = (7, 3, 1, 0)  # KAIROS reminders, D-7/3/1/0
# Old checkin.py options; DAY_OBS is (focus, fatigue) on its 1-5 scale.
DAY = [("good", "잘 풀렸어요"), ("ok", "무난했어요"), ("scattered", "집중이 잘 안 됐어요"), ("drained", "많이 지쳤어요")]
DAY_OBS = {"good": (4, 2), "ok": (3, 3), "scattered": (2, 3), "drained": (2, 5)}
PROGRESS = [(str(p), f"{p}%") for p in (0, 25, 50, 75, 100)]
BLOCK = [("done", "다 했어요"), ("half", "절반쯤 했어요"), ("no", "못 했어요")]
REACTANCE_HIGH = 70  # old CAP: a user who wants to be left alone gets one check-in a day (the evening one)


@dataclass
class Reply:
    text: str = ""
    events: list[dict[str, Any]] = field(default_factory=list)
    buttons: list[tuple[str, str, str]] = field(default_factory=list)  # (action_id, label, value)
    view: str | None = None  # "memory": show the 내 기억 view


def quick(text: str) -> str | None:
    compact = "".join(text.lower().split()).rstrip("?!.,~？！。")
    compact = re.sub(r"주세요$|줘요$", "줘", compact)
    return next((op for op, pattern in QUICK.items() if re.fullmatch(pattern, compact)), None)


def parse_when(text: str, now: datetime) -> str | None:
    """'12-22 18:00', '2026-12-22 18:00', '오늘 18:00', '내일 18:00' -> 'YYYY-MM-DDTHH:MM'."""
    m = re.search(r"(?:(\d{4})-)?(\d{1,2})-(\d{1,2})[ T]+(\d{1,2}):(\d{2})", text)
    try:
        if m:
            y = int(m.group(1) or now.year)
            d = datetime(y, int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)))
            if not m.group(1) and d < now - timedelta(days=1):
                d = d.replace(year=y + 1)  # '01-03' said in December means next year
            return d.strftime(FMT)
        m = re.search(r"(오늘|내일|모레)\s*(\d{1,2}):(\d{2})", text)
        if m:
            day = now + timedelta(days={"오늘": 0, "내일": 1, "모레": 2}[m.group(1)])
            return day.replace(hour=int(m.group(2)), minute=int(m.group(3))).strftime(FMT)
    except ValueError:
        return None
    return None


def _task_line(t: dict[str, Any]) -> str:
    return (f"`{t['id']}` {t['title']} · 마감 {t['due'].replace('T', ' ')} · {t.get('estimate_min', 60)}분 · {t['type']}"
            + (" · 파일 연결" if t.get("file") else ""))


def _open(world: World) -> list[dict[str, Any]]:
    return [t for t in world.visible_tasks() if t["status"] != "done"]


def _when(ts: str) -> str:
    return parse_ts(ts).strftime("%m/%d %H:%M")


def _duration(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    return f"{h}시간 {m}분" if h and m else f"{h}시간" if h else f"{m}분"


def nudge_button(world: World) -> tuple[str, str, str]:
    return ("atom_nudge", "자동 알림 켜기", "on") if world.muted() and world.muted()[0] == "off" else ("atom_nudge", "자동 알림 끄기", "off")


# ---------------------------------------------------------------------- deadline alerts (old reminders.scan_due)
def due_lines(world: World) -> list[tuple[str, str]]:
    """(key, text) for open tasks whose days left is 7, 3, 1 or 0."""
    out = []
    for t in sorted(_open(world), key=lambda t: t["due"]):
        due = parse_ts(t["due"])
        days = (due.date() - world.now.date()).days
        if days in DUE_OFFSETS and due > world.now:
            label = "오늘 마감" if days == 0 else f"D-{days}"
            out.append((f"due:{t['id']}:{due.date()}:{days}",
                        f"*{label}* {t['title']} ({_when(t['due'])} 마감, {t.get('estimate_min', 60)}분)"))
    return out


def _sent(world: World) -> dict[str, Any]:
    return world._read_json(world.alerts_path, {"sent": {}, "answered": {}})


def _mark(world: World, kind: str, key: str, value: Any) -> None:
    s = _sent(world)
    s[kind][key] = value
    world._write_json(world.alerts_path, s)


def due_alert(world: World) -> str | None:
    """The deadline alert to send now, each key once. Old ATOM sent it at the start of the working day."""
    sent = _sent(world)["sent"]
    new = [(k, text) for k, text in due_lines(world) if k not in sent]
    for k, _ in new:
        _mark(world, "sent", k, world.today())
    return "*마감 알림*\n" + "\n".join("• " + text for _, text in new) if new else None


# ---------------------------------------------------------------------- button check-ins (old checkin.py)
def progress_question(world: World) -> dict[str, Any] | None:
    """How far along a task of an hour or more due within three days is, once per task a day."""
    if world.profile.get("dims", {}).get("reactance", 0) >= REACTANCE_HIGH:
        return None
    sent = _sent(world)["sent"]
    if any(k.startswith("progress:") and v == world.today() for k, v in sent.items()):
        return None  # one a day
    for t in sorted(_open(world), key=lambda t: t["due"]):
        due = parse_ts(t["due"])
        key = f"progress:{t['id']}:{world.today()}"
        if key not in sent and world.now < due <= world.now + timedelta(days=3) and t.get("estimate_min", 60) >= 60:
            _mark(world, "sent", key, world.today())
            return {"key": key, "options": PROGRESS, "text": f"*‘{t['title']}’ 마감이 {_when(t['due'])}인데, 지금 얼마나 되셨어요?*"}
    return None


def block_question(world: World) -> dict[str, Any] | None:
    """Did a planned block happen (old checkin.py): a day-plan block of a task that ended in the last three hours,
    asked after the last part of a split task, once per block. A user who resists interventions gets one a day."""
    sent = _sent(world)["sent"]
    if world.profile.get("dims", {}).get("reactance", 0) >= REACTANCE_HIGH \
            and any(k.startswith("block:") and v == world.today() for k, v in sent.items()):
        return None
    now = hm_to_min(world.now.strftime("%H:%M"))
    today = [b for b in world.calendar()["day-plan"] if b["date"] == world.today()
             and (b.get("task_id") or b.get("private", {}).get("task_id"))]
    for b in sorted(today, key=lambda b: b["end"]):
        tid = b.get("task_id") or b["private"]["task_id"]
        if not 0 <= now - hm_to_min(b["end"]) <= 180 or any((o.get("task_id") or o["private"].get("task_id")) == tid
                                                              and o["start"] >= b["end"] for o in today):
            continue
        t = world.task(tid)
        key = f"block:{b['id']}:{tid}:{hm_to_min(b['end']) - hm_to_min(b['start'])}"
        if t and t["status"] != "done" and key not in sent:
            _mark(world, "sent", key, world.today())
            return {"key": key, "options": BLOCK, "text": f"*{b['start']}–{b['end']}에 계획한 ‘{t['title']}’, 하셨나요?*"}
    return None


def state_card(world: World) -> str | None:
    """The morning state check-in (PRD: a choice check-in in the morning), once a day; not for a user who resists."""
    key = f"state:{world.today()}"
    if world.profile.get("dims", {}).get("reactance", 0) >= REACTANCE_HIGH or key in _sent(world)["sent"]:
        return None
    _mark(world, "sent", key, world.today())
    return "지금 상태를 알려 주시면 오늘 배치를 그 상태에 맞춰 볼게요."


def day_question(world: World) -> dict[str, Any] | None:
    key = f"day:{world.today()}"
    if key in _sent(world)["sent"]:
        return None
    _mark(world, "sent", key, world.today())
    # mail that went to the batch slot without a word (back-off after a rejection) is named once, here
    quiet = [c["args"] for r in world.final_log().values() if r.get("ts", "")[:10] == world.today() and r.get("decision") == "silent"
             for c in r.get("calls", []) if c["name"] == "add_to_batch_slot"]
    titles = [t["title"] for t in world.tasks if any(f'"{t["id"]}"' in a for a in quiet)]
    note = f"오늘 따로 알리지 않고 묶음 칸에만 넣어 둔 메일이 {len(titles)}건 있어요: {', '.join(titles)}\n" if titles else ""
    capped = sum(1 for r in world.final_log().values() if r.get("ts", "")[:10] == world.today() and r.get("gate") == "cap" and r.get("decision") == "silent")
    note += f"하루 메시지 상한에 걸려 보내지 않은 그 시각의 알림이 {capped}건 있어요.\n" if capped else ""
    return {"key": key, "options": DAY, "text": note + "*오늘 하루 어떠셨어요?*"}


def answer_checkin(world: World, value: str) -> str:
    """One button press: `<key>|<choice>`. Answers go into the same records as the typed commands."""
    key, _, choice = value.rpartition("|")
    if key in _sent(world)["answered"] or key not in _sent(world)["sent"]:
        return "이미 답하셨거나 지난 질문이에요."
    _mark(world, "answered", key, choice)
    if key.startswith("day:"):
        f, b = DAY_OBS[choice]
        # assumption: the old 1-5 scale maps to 1-9 as 2x-1, and fatigue stands in for sleepiness (the old check had none)
        world.add_checkin(2 * b - 1, 2 * b - 1, 2 * f - 1)
        return "알려 주셔서 고마워요. 오늘 컨디션으로 기록해 두었어요." + (" 내일은 피로가 남아 있다고 보고 시작할게요." if b >= 4 else "")
    t = world.task(key.split(":")[2] if key.startswith("block:") else key.split(":")[1])
    if not t or t["status"] == "done":
        return "그 일은 이미 목록에 없어요."
    if key.startswith("block:"):
        if choice == "no":
            return f"괜찮아요. ‘{t['title']}’은(는) 다음 계획에 다시 넣을게요."
        spent = int(key.split(":")[3]) // (1 if choice == "done" else 2)
        if choice == "done" and spent >= t.get("estimate_min", 60):
            world.complete_task(t["id"])
            return f"`{t['id']}` {t['title']}을(를) 끝난 일로 적었어요."
        # a block that was a share of longer work leaves the rest; it does not close the task
        t["estimate_min"] = max(5, t.get("estimate_min", 60) - spent)
        world.save_tasks()
        return (f"오늘 몫을 {'끝내셨네요' if choice == 'done' else '절반쯤 하셨네요'}. ‘{t['title']}’ 남은 시간을 {t['estimate_min']}분으로 "
                f"고쳐 두었어요. 다 끝났으면 `완료 {t['id']}` 라고 보내 주세요.")
    if choice == "100":
        world.complete_task(t["id"])
        return f"`{t['id']}` {t['title']}을(를) 끝난 일로 적었어요."
    t.setdefault("estimate", t.get("estimate_min", 60))
    t["estimate_min"] = max(5, round(t["estimate"] * (100 - int(choice)) / 100 / 5) * 5)
    t["progress"] = int(choice)
    world.save_tasks()
    return f"‘{t['title']}’ 남은 시간을 {t['estimate_min']}분으로 고쳐 두었어요. 다음 계획에 반영할게요."


# ---------------------------------------------------------------------- read-only answers
def briefing(world: World) -> str:
    """Old personal.briefing: today's events, free gaps from now, near deadlines, work not placed today."""
    day = world.today()
    events = world.events_on(day)
    mine = [e for e in events if e["calendar"] == "primary"]
    lines = [f"*{day[5:].replace('-', '/')} 브리핑*" + (f" (일정 {len(mine)}개)" if mine else " (일정 없음)")]
    lines += [f"• {e['start']}–{e['end']} {e['title']}" for e in mine[:6]]
    if len(mine) > 6:
        lines.append(f"• 외 {len(mine) - 6}개")
    work = world.profile.get("work_hours", {"start": "08:30", "end": "19:00"})
    lo, hi = max(hm_to_min(work["start"]), hm_to_min(world.now.strftime("%H:%M"))), hm_to_min(work["end"])
    gaps, cur = [], lo
    for e in sorted(mine, key=lambda e: e["start"]):
        a, b = hm_to_min(e["start"]), hm_to_min(e["end"])
        if a - cur >= 30 and cur < hi:
            gaps.append((cur, min(a, hi)))
        cur = max(cur, b)
    if hi - cur >= 30:
        gaps.append((cur, hi))
    lines.append("*빈 시간* " + (", ".join(f"{min_to_hm(a)}–{min_to_hm(b)}({_duration(b - a)})" for a, b in gaps[:3])
                                 or "오늘 남은 시간에 30분 이상 비는 구간이 없어요."))
    due = [text for _, text in due_lines(world)]
    if due:
        lines += ["*다가오는 마감*"] + [f"• {t}" for t in due[:4]]
    placed = {e.get("task_id") for e in events if e["calendar"] == "day-plan"}
    open_ = [f"{t['title']}({t.get('estimate_min', 60)}분)" for t in _open(world) if t["id"] not in placed]
    if open_:
        lines.append("*아직 배치 전* " + ", ".join(open_[:4]))
    elif not _open(world):
        lines.append("*할 일* 아직 없어요. 오늘 집중할 일 1~2개만 편하게 말해 주세요!")
    return "\n".join(lines)


def status(world: World) -> str:
    blocks = [e for e in world.events_on(world.today()) if e["calendar"] == "day-plan"]
    if not blocks:
        return "아직 적용된 계획이 없어요. 할 일을 말씀하시고 “오늘 계획 짜줘”라고 하시면 바로 맞춰 드릴게요."
    return f"*{world.today()[5:].replace('-', '/')} 적용된 계획*\n" + "\n".join(f"• {e['start']}–{e['end']} {e['title']}" for e in blocks)


def why(world: World, kind: dict[str, str]) -> str:
    """Old `why`: the latest judgment with its reason, what it read and the tools it checked."""
    rows = [r for r in world.read_log() if r.get("event_type") not in ("user.message", "user.reply")]
    if rows and world.final_log().get(rows[-1]["event_id"], {}).get("approval") == "requested":
        return "아직 승인을 기다리는 제안이 있어요. 승인하거나 거절하시면 그 판단의 이유와 근거를 보여 드릴게요."
    latest = next((r for r in reversed(world.read_log()) if r.get("reason") and r.get("event_type") not in ("user.message", "user.reply")), None)
    if not latest:
        return "아직 설명할 직전 판단이 없어요. 계획을 받은 뒤 다시 물어봐 주세요."
    parts = [latest["reason"]]
    if latest.get("evidence_ids"):
        parts.append("참고한 내용: " + ", ".join(f"`{x}`" for x in latest["evidence_ids"]))
    calls = list(dict.fromkeys(c["name"] for c in latest.get("calls", [])))
    if calls:
        parts.append("확인한 도구: " + ", ".join(calls))
    gate = f", 규칙 관문 {latest['gate']}" if latest.get("gate") else ""
    parts.append(f"_직전 판단: {latest.get('ts', '').replace('T', ' ')} {kind.get(latest.get('event_type', ''), latest.get('event_type', ''))}"
                 f" → {DECISION_KO.get(latest['decision'], latest['decision'])}{gate}_")
    return "\n".join(parts)


def notes_text(world: World) -> str:
    rows = memory.notes(world)
    if not rows:
        return "아직 저장된 개인 메모가 없어요.\n예) “화요일 오후 랩미팅 뒤엔 20분 쉬고 싶어 기억해 줘”"
    return "*직접 남겨 주신 개인 메모*\n" + "\n".join(f"• {n + 1}. {r['text']}" for n, r in enumerate(rows))


def add_task_reply(t: dict[str, Any], assumed: list[str] = ()) -> str:
    return "적어 두었어요.\n" + _task_line(t) + ("\n_" + ", ".join(assumed) + "했습니다._" if assumed else "")


# ---------------------------------------------------------------------- dispatch
def handle(text: str, world: World, make_event: Callable[[str, dict[str, Any]], dict[str, Any]],
           poll: Callable[[], list[dict[str, Any]]] | None = None, labels: dict[str, str] | None = None) -> Reply | None:
    text = text.strip()
    now = world.clock()
    op = quick(text)
    add, plan_btn, mem = ("atom_task_open", "할 일 추가", "task"), ("atom_plan_now", "계획 짜기", "plan"), ("atom_memory", "내 기억", "0")

    if op == "help":
        return Reply(HELP, buttons=[add, ("atom_briefing", "오늘 브리핑", "b"), mem, nudge_button(world)])
    if op == "task_form":
        return Reply("아래 [할 일 추가]를 눌러 주세요.", buttons=[add])
    if op == "notes_form":
        return Reply("아래 [메모 편집]을 눌러 주세요.", buttons=[("atom_notes_open", "메모 편집", "notes")])
    if op == "tasks":
        rows = _open(world)
        return Reply("\n".join(_task_line(t) for t in rows) or "열린 할 일이 없어요. `할 일 추가`로 알려 주세요.",
                     buttons=([plan_btn] if rows else []) + [add])
    if op == "calendar":
        return Reply("", [make_event("day.start", {"date": now.strftime("%Y-%m-%d"), "requested_at": now.strftime("%H:%M")})])
    if op == "briefing":
        return Reply(briefing(world), buttons=([plan_btn] if _open(world) else []) + [add, ("atom_quiet", "오늘은 조용히", "quiet")])
    if op == "status":
        return Reply(status(world))
    if op == "why":
        return Reply(why(world, labels or {}))
    if op == "notes":
        return Reply(notes_text(world), buttons=[("atom_notes_open", "메모 편집", "notes"), mem])
    if op == "memory":
        return Reply(view="memory")
    if op == "quiet":
        world.set_mute("quiet")
        return Reply("알겠어요. 오늘 남은 제안은 조용히 꺼 둘게요.")
    if op == "nudge off":
        world.set_mute("off")
        return Reply("알겠어요, 자동 제안을 껐습니다. 필요하실 때 먼저 말 걸어 주세요.")
    if op == "nudge on":
        world.set_mute(None)
        return Reply("좋아요! 이제 일정 제안, 마감 알림, 메일과 착수 지원을 다시 먼저 챙겨 드릴게요. 언제든 “자동 알림 꺼줘”로 끌 수 있어요.")

    m = re.match(r"할\s?일\s*추가\s*[:：]?\s*(.+)", text, re.S)
    if m:
        parts = [p.strip() for p in m.group(1).split("|")]
        title, rest = parts[0], parts[1:]
        if not title:
            return Reply("제목을 적어 주세요.")
        due = next((w for p in rest if (w := parse_when(p, now))), None)
        if not due:
            return Reply("마감을 알려 주세요. 예: `할 일 추가: 3장 초안 | 마감 12-22 18:00 | 120분`")
        est = next((int(x.group(1)) * (60 if x.group(2) == "시간" else 1) for p in rest if (x := re.search(r"(\d+)\s*(분|시간)", p)) and "마감" not in p), 60)
        kind = "반복" if any("반복" in p for p in rest) else "창의"
        importance = 0.8 if any(re.search(r"중요(?!\s*하지)", p) and "덜" not in p for p in rest) else 0.4 if any("덜 중요" in p for p in rest) else 0.6
        file = next((x.group(0).rstrip(">") for p in rest if (x := re.search(r"https?://\S+", p))), None)
        t = world.add_task(title, due, est, kind, importance, file)
        assumed = [] if any(re.search(r"\d+\s*(분|시간)", p) and "마감" not in p for p in rest) else ["걸리는 시간은 60분으로 가정"]
        if not any("반복" in p or "창의" in p for p in rest):
            assumed.append("유형은 '창의'(집중이 필요한 일)로 가정")
        return Reply(add_task_reply(t, assumed))

    m = re.match(r"완료\s+(\S+)", text)
    if m:
        t = world.complete_task(m.group(1).strip("`"))
        return Reply((f"`{t['id']}` {t['title']}을(를) 끝난 일로 적었어요." if t else "그 id의 할 일을 찾지 못했어요. `할 일`로 id를 확인해 주세요."))

    m = re.match(r"마감\s+(\S+)\s+(.+)", text)
    if m:
        tid, due = m.group(1).strip("`"), parse_when(m.group(2), now)
        if not due:
            return Reply("새 마감을 `12-25 18:00`처럼 적어 주세요.")
        r = world.change_due(tid, due)
        if not r:
            return Reply("그 id의 할 일을 찾지 못했어요.")
        ev = make_event("deadline.changed", {"task_id": tid, "old_due": r[0], "new_due": r[1]})
        return Reply(f"`{tid}`의 마감을 {due.replace('T', ' ')}로 바꿨어요.", [ev])

    if text.startswith("체크인"):
        nums = {k: int(v) for k, v in re.findall(r"(졸림|피로|집중)\s*(\d)", text)}
        if set(nums) != {"졸림", "피로", "집중"} or not all(1 <= v <= 9 for v in nums.values()):
            return Reply("`체크인 졸림 7 피로 6 집중 3`처럼 세 가지를 1~9로 알려 주세요.")
        c = world.add_checkin(nums["졸림"], nums["피로"], nums["집중"])
        return Reply("지금 상태를 적어 두었어요.", [make_event("state.checkin", {"checkin_id": c["id"]})])

    if text == "지금" and poll:
        return Reply("", poll())
    if "알림" in text and re.search(r"꺼|끄|끌|켜|켤", text):
        # a near miss of the mute phrases must not reach the model, which could say "알겠습니다" while nothing changed
        return Reply("알림을 어떻게 할까요?", buttons=[("atom_quiet", "오늘만 끄기", "quiet"), ("atom_nudge", "자동 알림 끄기", "off"),
                                                 ("atom_nudge", "자동 알림 켜기", "on")])
    return None
