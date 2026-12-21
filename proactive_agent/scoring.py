"""Deterministic scoring the agent calls as tools: state cells, Eisenhower, day placement,
stall risk and state fit. Numbers follow the PRD (chapters 9 and 10). The state map starts from the
onboarding prior (or a persona sample) and World.state_map corrects each slot with the user's own check-ins."""

from __future__ import annotations

import math
from datetime import timedelta, datetime
from typing import Any

from .onboarding import PREF_LABEL
from .world import World, checkin_levels, hm_to_min, min_to_hm, parse_ts

# ------------------------------------------------------------------ state grid
FIT = {  # task type -> cell -> fit (PRD 10.2)
    "창의": {"창의": 1.0, "반복": 0.2, "여가": 0.0, "휴식": 0.0},
    "반복": {"창의": 0.5, "반복": 1.0, "여가": 0.2, "휴식": 0.0},
    "여가": {"창의": 0.2, "반복": 0.2, "여가": 1.0, "휴식": 0.5},
    "휴식": {"창의": 0.0, "반복": 0.2, "여가": 0.5, "휴식": 1.0},
}


def cell_of(focus: str, fatigue: str) -> str:
    if fatigue == "high":
        return "여가" if focus == "high" else "휴식"
    return "창의" if focus == "high" else "반복"


def state_from_checkin(c: dict[str, Any]) -> dict[str, str]:
    """PRD 9.5: fatigue high if KSS >= 7 or mental fatigue >= 6; low if KSS <= 4 and fatigue <= 3.
    Focus (before calibration): high if self-rated focus >= 5, low if <= 3."""
    focus, fatigue = checkin_levels(c)
    return {"focus": focus, "fatigue": fatigue, "cell": cell_of(focus, fatigue)}


# ------------------------------------------------------------------ Eisenhower (PRD 9.7)
def eisenhower(task: dict[str, Any], now: datetime) -> dict[str, Any]:
    due = parse_ts(task["due"])
    hours_left = (due - now).total_seconds() / 3600
    est_h = task.get("estimate_min", 60) * 1.5 / 60  # planning-fallacy correction rho = 1.5
    slack_ratio = hours_left / max(est_h, 0.25)
    important = task.get("importance", 0.5) >= 0.6
    urgent = hours_left <= 48 or slack_ratio <= 2
    quadrant = {(True, True): "Q1 중요·긴급", (True, False): "Q2 중요·비긴급", (False, True): "Q3 덜 중요·긴급", (False, False): "Q4 덜 중요·비긴급"}[(important, urgent)]
    return {"task_id": task["id"], "important": important, "urgent": urgent, "quadrant": quadrant, "hours_left": round(hours_left, 1)}


# ------------------------------------------------------------------ day placement (PRD 10.3, greedy)
def plan_day(world: World, date: str) -> dict[str, Any]:
    events = world.events_on(date)
    fixed = [e for e in events if e["calendar"] == "primary" and e.get("fixed")]
    user_task_events = {e.get("task_id"): e for e in events if e["calendar"] == "primary" and e.get("task_id")}
    now = world.now
    open_tasks = [t for t in world.visible_tasks() if t["status"] == "open" and parse_ts(t["due"]) >= now
                  and not world.said_done(t)]  # the user said in the DM it is done
    for t in open_tasks:
        t["_eis"] = eisenhower(t, now)
    # importance first, then urgency
    open_tasks.sort(key=lambda t: (not t["_eis"]["important"], not t["_eis"]["urgent"], t["due"]))
    remaining = {t["id"]: int(t.get("estimate_min", 60) * 1.0) for t in open_tasks}
    blocks: list[dict[str, Any]] = []
    work = world.profile.get("work_hours", {"start": "08:30", "end": "19:00"})
    work_start = hm_to_min(work["start"]) + 10
    work_end = hm_to_min(work["end"])
    start_of_day = max(work_start, hm_to_min(now.strftime("%H:%M")) + 10) if now.strftime("%Y-%m-%d") == date else work_start
    for slot in world.state_map:
        if slot.get("meal"):
            continue
        s, e = max(hm_to_min(slot["start"]), start_of_day), hm_to_min(slot["end"])
        if e <= s or s >= work_end:
            continue
        e = min(e, work_end)
        cell = cell_of(slot["focus"], slot["fatigue"])
        # carve out fixed events
        cursor = s
        pieces = []
        for f in sorted(fixed, key=lambda f: f["start"]):
            fs, fe = hm_to_min(f["start"]), hm_to_min(f["end"])
            if fe <= cursor or fs >= e:
                continue
            if fs > cursor:
                pieces.append((cursor, fs))
            cursor = max(cursor, fe)
        if cursor < e:
            pieces.append((cursor, e))
        for ps, pe in pieces:
            if cell in ("여가", "휴식"):
                title = "산책이나 취미" if cell == "여가" else "휴식"
                blocks.append({"start": min_to_hm(ps), "end": min_to_hm(min(pe, ps + 60)), "title": title, "cell": cell})
                continue
            cur = ps
            for t in open_tasks:
                if cur >= pe:
                    break
                if remaining[t["id"]] <= 0 or FIT[t["type"]][cell] < 1.0:
                    continue
                dur = min(remaining[t["id"]], pe - cur)
                if dur < 30:
                    continue
                blocks.append({"start": min_to_hm(cur), "end": min_to_hm(cur + dur), "title": t["title"], "cell": cell, "task_id": t["id"]})
                remaining[t["id"]] -= dur
                cur += dur + 10
    for f in fixed:
        blocks.append({"start": f["start"], "end": f["end"], "title": f["title"], "cell": "고정"})
    blocks.sort(key=lambda b: b["start"])
    # merge adjacent blocks of the same task
    merged: list[dict[str, Any]] = []
    for b in blocks:
        if merged and b.get("task_id") and merged[-1].get("task_id") == b.get("task_id") and hm_to_min(b["start"]) - hm_to_min(merged[-1]["end"]) <= 10:
            merged[-1]["end"] = b["end"]
        else:
            merged.append(dict(b))
    # mark what differs from the user's own calendar
    for b in merged:
        if b["cell"] == "고정":
            continue
        own = user_task_events.get(b.get("task_id"))
        b["changed"] = not (own and own["start"] == b["start"] and own["end"] == b["end"])
    protected = [b for b in merged if b.get("task_id") and b["cell"] == "창의"]
    return {
        "date": date,
        "blocks": merged,
        "protected_peak": [f'{b["start"]}–{b["end"]} {b["title"]}' for b in protected],
        "evidence_ids": ["state_map"] + [t["id"] for t in open_tasks] + [e["id"] for e in events],
    }


# ------------------------------------------------------------------ stall risk (PRD 9.9, logistic)
def stall_risk(world: World, task_id: str) -> dict[str, Any]:
    act = world.activity_for(task_id)
    prof = world.profile["dims"]
    if not act:
        return {"task_id": task_id, "risk": 0.0, "decision_hint": "silent", "reason": "편집 기록 없음"}
    minutes = (parse_ts(act["to"]) - parse_ts(act["from"])).total_seconds() / 60
    # The only activity signal is the draft file linked to the block: how many characters changed since the
    # block started. ATOM does not watch windows, keystrokes or the screen.
    idle = 1.0 if act.get("edited_chars", 0) == 0 else 0.0
    hesitation = prof["initiation_hesitation"] / 100
    z = -2.48 + 0.06 * minutes + 1.2 * idle + 2.4 * (hesitation - 0.5)
    risk = 1 / (1 + math.exp(-z))
    threshold = 0.5
    ck = world.latest_checkin()
    state = state_from_checkin(ck) if ck else None
    slot = world.state_slot(world.now.strftime("%H:%M"))
    cell_now = state["cell"] if state else (cell_of(slot["focus"], slot["fatigue"]) if slot else "반복")
    task = world.task(task_id) or {}
    fit = FIT.get(task.get("type", "반복"), {}).get(cell_now, 0.5)
    # what the user chose for exactly this situation in onboarding item 30
    pref = world.profile.get("intervention_pref", {}).get("stall", "suggest_and_wait")
    if risk < threshold:
        hint, cause = "silent", "위험 낮음"
    elif pref in ("only_when_asked", "nothing"):
        hint, cause = "silent", f"온보딩 30번 선택: {PREF_LABEL[pref]}"
    elif fit < 0.5:
        hint, cause = "swap", "상태 불일치"
    elif pref == "prepare_silently":
        hint, cause = "prepare", f"온보딩 30번 선택: {PREF_LABEL[pref]}"
    else:
        hint, cause = "ask", "불분명"
    return {
        "task_id": task_id, "risk": round(risk, 2), "threshold": threshold, "minutes": int(minutes),
        "edited_chars": act.get("edited_chars", 0),
        "state_cell_now": cell_now, "fit": fit, "cause": cause, "decision_hint": hint,
        "stall_preference": PREF_LABEL.get(pref, pref),
        "evidence_ids": [act["id"]] + ([ck["id"]] if ck else []) + ["profile"],
    }


def completion_stall(world: World, task_id: str) -> dict[str, Any]:
    """Finishing-stage stall: high completeness, many small revisions. Targets perfectionism concern (PRD 11)."""
    act = world.activity_for(task_id)
    task = world.task(task_id) or {}
    perf = world.profile["dims"]["perfectionism_concern"] / 100
    looping = bool(act) and act.get("pattern") == "small_revisions" and act.get("edit_days", 0) >= 3
    # a progress check-in answers in buckets; 75% is the last one before done, so it counts as finishing
    complete = task.get("completeness", 0) >= 0.85 or task.get("progress", 0) >= 75
    hint = "share" if looping and complete and perf >= 0.6 else "silent"
    return {"task_id": task_id, "completeness": task.get("completeness"), "edit_days": act.get("edit_days") if act else 0,
            "perfectionism_concern": int(perf * 100), "decision_hint": hint,
            "reason": "완성도는 높은데 사흘째 작은 수정만 반복" if hint == "share" else "완료 단계 개입 대상 아님",
            "evidence_ids": [task_id] + ([act["id"]] if act else []) + ["profile"]}


# ------------------------------------------------------------------ state fit and swap (PRD 10.6)
def check_fit(world: World) -> dict[str, Any]:
    ck = world.latest_checkin()
    if not ck:
        return {"mismatch": False, "reason": "상태 체크 없음"}
    st = state_from_checkin(ck)
    today = world.today()
    now_hm = world.now.strftime("%H:%M")
    events = world.events_on(today)
    current = [e for e in events if e["start"] <= now_hm < e["end"] or (e["start"] >= now_hm and hm_to_min(e["start"]) - hm_to_min(now_hm) <= 10)]
    target = next((e for e in current if not e.get("fixed")), None)
    if not target:
        return {"mismatch": False, "state": st, "reason": "지금 칸에 바꿀 블록 없음", "evidence_ids": [ck["id"]]}
    task = world.task(target.get("task_id") or "") or next((t for t in world.tasks if t["title"] == target["title"]), {})
    ttype = task.get("type", "반복")
    fit = FIT[ttype][st["cell"]]
    if fit >= 0.5:
        return {"mismatch": False, "state": st, "fit": fit, "evidence_ids": [ck["id"], target["id"]]}
    end_m = hm_to_min(target["end"])
    s0 = hm_to_min(now_hm)
    rest_end = min(s0 + 30, end_m)
    if rest_end <= s0:
        return {"mismatch": False, "state": st, "reason": "지금 칸에 남은 시간이 없음", "evidence_ids": [ck["id"], target["id"]]}
    review = next((t for t in world.visible_tasks() if t["status"] == "open" and t["type"] == "반복"
                   and t["id"] != task.get("id") and parse_ts(t["due"]) >= world.now and not world.said_done(t)), None)
    swap = [{"start": min_to_hm(s0), "end": min_to_hm(rest_end), "title": "휴식", "cell": "휴식", "changed": True}]
    if review and rest_end < end_m:
        swap.append({"start": min_to_hm(rest_end), "end": min_to_hm(end_m), "title": review["title"], "cell": "반복", "changed": True, "task_id": review["id"]})
    # keep the agent's other blocks today, so the write replaces only this window
    keep = [{"start": e["start"], "end": e["end"], "title": e["title"], "cell": e.get("private", {}).get("cell", ""), "changed": True, "task_id": e.get("task_id")}
            for e in events if e["calendar"] == "day-plan" and hm_to_min(e["start"]) >= end_m]  # earlier blocks stay as the record
    tomorrow = (world.now + timedelta(days=1)).strftime("%Y-%m-%d")
    tom_fixed = [e for e in world.events_on(tomorrow) if e["calendar"] == "primary" and e.get("fixed")]
    moved_block = None
    peak_start = None
    if ttype == "창의":
        want_dur = end_m - hm_to_min(target["start"])
        for s in world.state_map:
            if s.get("meal") or cell_of(s["focus"], s["fatigue"]) != "창의":
                continue
            cur, se = hm_to_min(s["start"]), hm_to_min(s["end"])
            pieces = []
            for f in sorted(tom_fixed, key=lambda f: f["start"]):
                fs, fe = hm_to_min(f["start"]), hm_to_min(f["end"])
                if fe <= cur or fs >= se:
                    continue
                if fs > cur:
                    pieces.append((cur, fs))
                cur = max(cur, fe)
            if cur < se:
                pieces.append((cur, se))
            fit_piece = next(((ps, pe) for ps, pe in pieces if pe - ps >= 30), None)
            if fit_piece:
                ps, pe = fit_piece
                dur = min(want_dur, pe - ps)
                peak_start = min_to_hm(ps)
                moved_block = {"date": tomorrow, "start": peak_start, "end": min_to_hm(ps + dur),
                               "title": task.get("title", target["title"]), "cell": "창의", "changed": True, "task_id": task.get("id")}
                break
    # the user's own event stays in their calendar: shown beside the proposal, never written
    own = [{"start": target["start"], "end": target["end"], "title": target["title"], "cell": "내 일정", "changed": False}] \
        if target["calendar"] == "primary" else []
    proposed = sorted(keep + swap + own, key=lambda b: b["start"]) + ([moved_block] if moved_block else [])
    moved = {"date": tomorrow, "start": peak_start, "title": target["title"],
             "note": f"다음 창의 칸(내일 {peak_start})으로 이동" if moved_block else "옮길 창의 칸 없음",
             "user_calendar_event_kept": target["id"] if target["calendar"] == "primary" else None}
    return {"mismatch": True, "state": st, "fit": fit, "current_block": {"id": target["id"], "title": target["title"], "start": target["start"], "end": target["end"]},
            "proposed_blocks": proposed, "moved": moved, "evidence_ids": [ck["id"], target["id"]] + ([review["id"]] if review else [])}
