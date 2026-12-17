"""What the user can tell ATOM in the DM when it runs on real data (--live).

    할 일                                   열린 할 일 보기
    할 일 추가: 제목 | 마감 12-22 18:00 | 60분 | 창의 | 중요 | 파일 <Drive 링크>
    완료 t_3
    마감 t_3 12-25 18:00                    마감을 바꾸고 다시 판단하게 함
    체크인 졸림 7 피로 6 집중 3             지금 상태 (졸림 1-9, 피로 1-9, 집중 1-9)
    계획                                    지금 하루 배치를 다시 요청
    지금                                    기다리지 않고 지금 바로 확인

`handle` returns the reply text and the events to run through the agent. None means "not a command".
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from proactive_agent.live import Collector, LiveWorld
from proactive_agent.world import FMT

HELP = ("`할 일` 목록 보기 · `할 일 추가: 제목 | 마감 12-22 18:00 | 60분 | 창의 | 중요 | 파일 <Drive 링크>` · `완료 t_1` · "
        "`마감 t_1 12-25 18:00` · `체크인 졸림 7 피로 6 집중 3` · `계획` · `지금` · `상태`\n질문에는 그 메시지의 스레드에 답해 주세요.")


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


def handle(text: str, world: LiveWorld, collector: Collector) -> tuple[str, list[dict[str, Any]]] | None:
    text = text.strip()
    now = world.clock()

    if text in ("할 일", "할일", "할 일 목록"):
        rows = [t for t in world.tasks if t["status"] != "done"]
        return ("\n".join(_task_line(t) for t in rows) or "열린 할 일이 없어요. `할 일 추가: 제목 | 마감 12-22 18:00 | 60분`으로 알려 주세요."), []

    m = re.match(r"할\s?일\s*추가\s*[:：]?\s*(.+)", text, re.S)
    if m:
        parts = [p.strip() for p in m.group(1).split("|")]
        title, rest = parts[0], parts[1:]
        if not title:
            return "제목을 적어 주세요.", []
        due = next((w for p in rest if (w := parse_when(p, now))), None)
        if not due:
            return "마감을 알려 주세요. 예: `할 일 추가: 3장 초안 | 마감 12-22 18:00 | 120분`", []
        est = next((int(x.group(1)) * (60 if x.group(2) == "시간" else 1) for p in rest if (x := re.search(r"(\d+)\s*(분|시간)", p)) and "마감" not in p), 60)
        kind = "반복" if any("반복" in p for p in rest) else "창의"
        importance = 0.8 if any(re.search(r"중요(?!\s*하지)", p) and "덜" not in p for p in rest) else 0.4 if any("덜 중요" in p for p in rest) else 0.6
        file = next((x.group(0).rstrip(">") for p in rest if (x := re.search(r"https?://\S+", p))), None)
        t = world.add_task(title, due, est, kind, importance, file)
        assumed = [] if any(re.search(r"\d+\s*(분|시간)", p) and "마감" not in p for p in rest) else ["걸리는 시간은 60분으로 가정"]
        if not any("반복" in p or "창의" in p for p in rest):
            assumed.append("유형은 '창의'(집중이 필요한 일)로 가정")
        return "적어 두었어요.\n" + _task_line(t) + ("\n_" + ", ".join(assumed) + "했습니다._" if assumed else ""), []

    m = re.match(r"완료\s+(\S+)", text)
    if m:
        t = world.complete_task(m.group(1).strip("`"))
        return (f"`{t['id']}` {t['title']}을(를) 끝난 일로 적었어요." if t else "그 id의 할 일을 찾지 못했어요. `할 일`로 id를 확인해 주세요."), []

    m = re.match(r"마감\s+(\S+)\s+(.+)", text)
    if m:
        tid, due = m.group(1).strip("`"), parse_when(m.group(2), now)
        if not due:
            return "새 마감을 `12-25 18:00`처럼 적어 주세요.", []
        r = world.change_due(tid, due)
        if not r:
            return "그 id의 할 일을 찾지 못했어요.", []
        ev = collector._event(now, "deadline.changed", {"task_id": tid, "old_due": r[0], "new_due": r[1]})
        return f"`{tid}`의 마감을 {due.replace('T', ' ')}로 바꿨어요.", [ev]

    if text.startswith("체크인"):
        nums = {k: int(v) for k, v in re.findall(r"(졸림|피로|집중)\s*(\d)", text)}
        if set(nums) != {"졸림", "피로", "집중"} or not all(1 <= v <= 9 for v in nums.values()):
            return "`체크인 졸림 7 피로 6 집중 3`처럼 세 가지를 1~9로 알려 주세요.", []
        c = world.add_checkin(nums["졸림"], nums["피로"], nums["집중"])
        return "지금 상태를 적어 두었어요.", [collector._event(now, "state.checkin", {"checkin_id": c["id"]})]

    if text == "계획":
        return "", [collector._event(now, "day.start", {"date": now.strftime("%Y-%m-%d"), "requested_at": now.strftime("%H:%M")})]
    if text == "지금":
        return "", collector.poll()
    return None
