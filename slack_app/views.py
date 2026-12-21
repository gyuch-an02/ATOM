"""Block Kit for the restored old-ATOM screens: command replies with buttons, 내 기억, the Home tab, the
할 일 추가 and 메모 편집 modals, and the check-in questions. Plain dicts; the callers post or publish them."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from proactive_agent.world import World

from . import commands, memory
from .render import sections


def button(action_id: str, label: str, value: str, primary: bool = False) -> dict[str, Any]:
    b = {"type": "button", "action_id": action_id, "value": value, "text": {"type": "plain_text", "text": label[:75]}}
    return dict(b, style="primary") if primary else b


def card(text: str, buttons: list[tuple[str, str, str]] = ()) -> list[dict[str, Any]]:
    blocks = sections(text or " ")
    if buttons:
        blocks.append({"type": "actions", "elements": [button(*b, primary=i == 0) for i, b in enumerate(buttons)]})
    return blocks


def memory_blocks(world: World, page: int = 0) -> list[dict[str, Any]]:
    """내 기억: counts per file, then ten lines a page, each deletable unless it came from onboarding."""
    rows = memory.items(world)
    pages = max(1, -(-len(rows) // memory.PAGE))
    page = min(max(page, 0), pages - 1)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["file"]] = counts.get(r["file"], 0) + 1
    head = (f"*내 기억* {len(rows)}줄 ({', '.join(f'{f} {n}' for f, n in counts.items())})"
            + (" · 자동 알림 꺼짐" if world.muted() and world.muted()[0] == "off" else ""))
    blocks: list[dict[str, Any]] = [{"type": "section", "text": {"type": "mrkdwn", "text": head}}]
    for r in rows[page * memory.PAGE:(page + 1) * memory.PAGE]:
        text = f"{r['text']}\n_{r['file']} › {r['section']} · {r['meta']}_"[:2900]
        b: dict[str, Any] = {"type": "section", "text": {"type": "mrkdwn", "text": text}}
        if r["deletable"]:
            b["accessory"] = button("atom_mem_del", "지우기", f"{page}|{r['key']}")
        blocks.append(b)
    if not rows:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "기억할 내용이 있다면 ‘메모 편집’에서 추가해 주세요."}})
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text":
                   f"{page + 1}/{pages}쪽 · 온보딩에서 온 줄은 여기서 지우지 않습니다(같은 답으로 시스템 프롬프트를 만들기 때문). 하루 기록은 파일에만 있습니다."}]})
    nav = ([button("atom_mem_page", "이전 10개", str(page - 1))] if page > 0 else []) \
        + ([button("atom_mem_page", "다음 10개", str(page + 1))] if page + 1 < pages else []) \
        + [button("atom_notes_open", "메모 편집", "notes"), button("atom_mem_file", "전체 파일로 받기", "file")]
    blocks.append({"type": "actions", "elements": nav})
    return blocks


def checkin_blocks(q: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"type": "section", "text": {"type": "mrkdwn", "text": q["text"]}},
            {"type": "actions", "elements": [button("atom_checkin", label, f"{q['key']}|{v}") for v, label in q["options"]]}]


HOME_NAV = (("prev", "이전 7일"), ("this", "오늘부터"), ("next", "다음 7일"), ("refresh", "새로고침"))


def home_view(world: World, start: str | None = None) -> dict[str, Any]:
    """App Home (old transport.home): seven days of the user's calendar, ATOM's placements and deadlines.
    Read-only: nothing here reaches the model."""
    today = world.now.date()
    try:
        first = date.fromisoformat(start) if start else today
    except ValueError:
        first = today
    week = [first + timedelta(days=n) for n in range(7)]
    target = {"prev": first - timedelta(days=7), "this": today, "next": first + timedelta(days=7), "refresh": first}
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": f"{first:%m/%d}~{week[-1]:%m/%d} 일정과 할 일"}},
        {"type": "actions", "elements": [button("atom_home_" + a, label, target[a].isoformat()) for a, label in HOME_NAV]}]
    tasks = commands._open(world)
    for d in week:
        day = d.isoformat()
        rows = [f"{e['start']}–{e['end']} " + (f"*{e['title']}* (ATOM 배치)" if e["calendar"] == "day-plan" else e["title"])
                for e in world.events_on(day)]
        due = sorted((t for t in tasks if t["due"][:10] == day), key=lambda t: t["due"])
        title = f"*{d:%m/%d} ({'월화수목금토일'[d.weekday()]})*" + (" 오늘" if d == today else "")
        blocks += [{"type": "divider"},
                   {"type": "section", "text": {"type": "mrkdwn", "text": (title + "\n" + ("\n".join(rows) or ("" if due else "예정된 항목 없음")))[:2900]}}]
        # Each deadline is its own row so it can carry a menu; Slack allows 100 blocks and a week uses far fewer.
        blocks += [{"type": "section", "text": {"type": "mrkdwn", "text": f"{t['due'][11:]} 마감: {t['title']} ({t.get('estimate_min', 60)}분)"},
                    "accessory": {"type": "overflow", "action_id": "atom_task_menu", "options": [
                        {"text": {"type": "plain_text", "text": "완료했어요"}, "value": "done:" + t["id"]},
                        {"text": {"type": "plain_text", "text": "마감 하루 미루기"}, "value": "defer:" + t["id"]}]}}
                   for t in due[:8]]
    blocks += [{"type": "divider"}, {"type": "section", "text": {"type": "mrkdwn", "text": f"열린 할 일 {len(tasks)}개"}},
               {"type": "actions", "elements": [button("atom_task_open", "할 일 추가", "task", primary=True)]
                + ([button("atom_plan_now", "계획 짜기", "plan")] if tasks else []) + [button("atom_memory", "내 기억", "0")]},
               {"type": "context", "elements": [{"type": "mrkdwn", "text": "버튼을 누르면 결과는 메시지 탭으로 보내 드려요."}]}]
    return {"type": "home", "blocks": blocks[:100]}


def _opt(label: str, value: str) -> dict[str, Any]:
    return {"text": {"type": "plain_text", "text": label}, "value": value}


def task_modal(world: World) -> dict[str, Any]:
    """Old onboard.task_view, with the deadline defaulting to the world's day (the scenario date in a scenario run)."""
    durations = [_opt(f"{n}분", str(n)) for n in (15, 30, 45, 60, 90, 120, 180, 240)]
    fields = [
        ("title", "무슨 일을 할까요?", {"type": "plain_text_input", "max_length": 80,
                                    "placeholder": {"type": "plain_text", "text": "예) 논문 초록 다듬기"}}),
        ("duration", "얼마나 걸릴까요?", {"type": "static_select", "options": durations,
                                     "placeholder": {"type": "plain_text", "text": "골라 주세요"}}),
        ("due_day", "어느 날까지인가요?", {"type": "datepicker", "initial_date": world.today()}),
        ("due", "몇 시까지 끝내야 하나요?", {"type": "timepicker", "initial_time": "18:00"}),
        ("level", "어떤 일인가요?", {"type": "radio_buttons", "options": [_opt("집중이 필요해요", "high"), _opt("가볍게 할 수 있어요", "low")]}),
        ("importance", "얼마나 중요한가요?", {"type": "radio_buttons", "options": IMPORTANCE, "initial_option": IMPORTANCE[1]}),
    ]
    return {"type": "modal", "callback_id": "atom_task_submit", "title": {"type": "plain_text", "text": "할 일 하나 추가"},
            "submit": {"type": "plain_text", "text": "추가하기"}, "close": {"type": "plain_text", "text": "취소"},
            "blocks": [{"type": "input", "block_id": k, "label": {"type": "plain_text", "text": label},
                        "element": dict(action_id="val", **element)} for k, label, element in fields]}


IMPORTANCE = [_opt("꼭 해야 하는 일", "0.8"), _opt("보통", "0.6"), _opt("덜 중요한 일", "0.4")]


def task_from_modal(values: dict[str, Any]) -> tuple[str, str, int, str, float]:
    """(title, due, minutes, type, importance) from a submitted 할 일 추가 modal."""
    v = {k: values[k]["val"] for k in values}
    due = f"{v['due_day']['selected_date']}T{v['due']['selected_time']}"
    kind = "창의" if v["level"]["selected_option"]["value"] == "high" else "반복"
    importance = float(((v.get("importance") or {}).get("selected_option") or {}).get("value", 0.6))
    return v["title"]["value"].strip(), due, int(v["duration"]["selected_option"]["value"]), kind, importance


STATE_ITEMS = [
    ("kss", "지금 얼마나 졸린가요?", {1: "매우 또렷함", 3: "또렷함", 5: "보통", 7: "졸림", 9: "매우 졸림"}),
    ("fatigue", "머리가 얼마나 지쳤나요?", {1: "전혀", 5: "보통", 9: "매우 지침"}),
    ("focus", "지금 집중이 얼마나 되나요?", {1: "전혀 안 됨", 5: "보통", 9: "아주 잘 됨"}),
]


def state_modal() -> dict[str, Any]:
    """The state check-in as one window: sleepiness (KSS), mental fatigue and focus, 1-9 (the 체크인 command's scale)."""
    blocks = [{"type": "input", "block_id": k, "label": {"type": "plain_text", "text": label},
               "element": {"type": "static_select", "action_id": "val", "placeholder": {"type": "plain_text", "text": "1~9"},
                           "options": [_opt(f"{n} {anchors[n]}" if n in anchors else str(n), str(n)) for n in range(1, 10)]}}
              for k, label, anchors in STATE_ITEMS]
    return {"type": "modal", "callback_id": "atom_state_submit", "title": {"type": "plain_text", "text": "지금 상태"},
            "submit": {"type": "plain_text", "text": "알려 주기"}, "close": {"type": "plain_text", "text": "취소"}, "blocks": blocks}


def state_from_modal(values: dict[str, Any]) -> str:
    """The 체크인 command the window stands for."""
    n = {k: values[k]["val"]["selected_option"]["value"] for k in ("kss", "fatigue", "focus")}
    return f"체크인 졸림 {n['kss']} 피로 {n['fatigue']} 집중 {n['focus']}"


def notes_modal(world: World) -> dict[str, Any]:
    """Old onboard.notes_view: up to 20 lines, one field each; an emptied field deletes that note."""
    notes = [r["text"] for r in memory.notes(world)]
    blocks: list[dict[str, Any]] = [{"type": "context", "elements": [{"type": "plain_text", "text":
                                     "메모를 고칠 수 있어요. 지우려면 해당 칸을 비우고 저장하세요. 메모는 ATOM이 판단할 때마다 읽어요."}]}]
    for i, note in enumerate((notes + [""])[:20]):
        field: dict[str, Any] = {"type": "plain_text_input", "action_id": "val", "max_length": 200}
        if note:
            field["initial_value"] = note
        blocks.append({"type": "input", "block_id": str(i), "optional": True, "element": field,
                       "label": {"type": "plain_text", "text": f"메모 {i + 1}" if note else "새 메모"}})
    return {"type": "modal", "callback_id": "atom_notes_submit", "private_metadata": memory.notes_version(world),
            "title": {"type": "plain_text", "text": "메모 편집"}, "submit": {"type": "plain_text", "text": "저장"},
            "close": {"type": "plain_text", "text": "취소"}, "blocks": blocks}


def notes_from_modal(values: dict[str, Any]) -> list[str]:
    out = [" ".join((values[k]["val"].get("value") or "").split()) for k in sorted(values, key=int)]
    return [x for x in dict.fromkeys(out) if x]
