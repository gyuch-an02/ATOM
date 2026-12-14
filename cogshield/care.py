"""Evidence-based (non-clinical) cognitive & behavioral psychology care engine.

Grounded in five established work-psychology frameworks:
1. Flow Theory (Csikszentmihalyi) — protect deep focus with silence.
2. Attention Restoration & Cognitive Load (Kaplan / Sweller) — reduce extraneous info and schedule recovery under fatigue.
3. Implementation Intentions & Behavioral Activation (Gollwitzer) — concrete 5-minute If-Then starters for friction/stalled work.
4. Self-Determination Theory (Deci & Ryan) — autonomy-supportive tone, choice over commands, minimal nagging.
5. Job Demand-Control & Zeigarnik Effect (Karasek / Zeigarnik) — offload interrupted loops via handoff memos and restore control with concrete trade-offs when deadlines are tight.
"""
from datetime import date
from cogshield.engine import clock, options
from cogshield import onboard

STRATEGIES = {
    "flow_protection": {
        "theory": "Flow Theory & Defer-to-Breakpoint (Mark et al. 2008 / Iqbal & Bailey 2008)",
        "ko": "몰입 보호 · 집중 흐름을 깨지 않고 침묵하거나 자연 경계까지 보류",
    },
    "attention_restoration": {
        "theory": "Attention Restoration & Micro-Breaks (Kaplan / Albulescu et al. 2022)",
        "ko": "주의 회복 · 피로/회의 직후 인지 부하를 낮추고 회복 우선",
    },
    "implementation_intention": {
        "theory": "Implementation Intentions & Ready-to-Resume (Gollwitzer 2006 / Leroy & Glomb 2018)",
        "ko": "실행 의도 · 착수 장벽이나 중단 업무에 아주 작은 첫 5분 복귀 행동 연결",
    },
    "demand_control_buffer": {
        "theory": "Job Demand-Control & Cognitive Closure (Karasek / Masicampo & Baumeister 2011)",
        "ko": "통제감 회복 · 마감 압박·시간 부족 시 선택 가능한 대안과 조정 초안 준비",
    },
    "autonomy_support": {
        "theory": "Self-Determination & Reactance Guard (Deci & Ryan 2000 / Brehm 1966)",
        "ko": "자율성 지지 · 선택지를 존중하고 반복 거절 시 스스로 개입 강도 하향",
    },
}


def reactance_active(state):
    return bool((state or {}).get("reactance_backoff"))


def effective_alert_limit(state):
    if reactance_active(state):
        return 1
    return onboard.alert_limit(state or {})


def in_focus_or_meeting(state, now, fixed=()):
    """Check whether interrupting right now violates an active meeting, focus block, or flow report."""
    minute = now.hour * 60 + now.minute
    day = now.date().isoformat()
    for a, b in fixed:
        if a <= minute < b:
            return True, b, "meeting"
    active = (state or {}).get("active") or {}
    if active.get("day") == day:
        for a, b, name in active.get("blocks", []):
            if a <= minute < b and not any(a < fb and fa < b for fa, fb in fixed):
                return True, b, "focus_block"
    rows = (state or {}).get("observations", [])
    if rows:
        d, t, f, b = rows[-1]
        if d == day and 0 <= minute - t < 60 and f >= 4 and b <= 2:
            return True, min(1080, t + 60), "flow_report"
    return False, None, ""


def gate(state, now, fixed=(), conflict_event=None):
    """Horvitz EV-vs-COI & Iqbal-Bailey Defer-to-Breakpoint gate.

    - If busy (meeting / active focus block / recent flow) when a non-immediate conflict arrives:
      DEFER it to the next natural breakpoint instead of breaking flow or losing it.
    - When a natural breakpoint is reached and not busy: RELEASE the deferred event once.
    """
    minute = now.hour * 60 + now.minute
    day = now.date().isoformat()
    busy, bp, why_busy = in_focus_or_meeting(state, now, fixed)
    deferred = (state or {}).get("deferred")
    if deferred and deferred.get("day") != day:
        state.pop("deferred", None)
        deferred = None

    if not busy and deferred and minute >= deferred.get("release_at", 0):
        item = state.pop("deferred")
        return {
            "action": "RELEASE",
            "event": item["event"],
            "deferred_from": item.get("at"),
            "reason": "집중·회의가 끝난 틈에 아까 보류했던 일정 변화를 전달합니다.",
        }

    if conflict_event:
        if busy and bp is not None:
            if not deferred or deferred.get("event") != conflict_event:
                state["deferred"] = {"day": day, "event": conflict_event, "release_at": bp, "at": minute, "because": why_busy}
                return {
                    "action": "DEFER",
                    "event": conflict_event,
                    "release_at": bp,
                    "because": why_busy,
                    "reason": f"현재 {why_busy} 중이라 {clock(bp)} 경계까지 개입을 보류합니다.",
                }
            return {"action": "WAIT", "event": conflict_event, "release_at": bp}
        return {"action": "NOW", "event": conflict_event}

    return {"action": "NONE"}


def assess(s, state=None, plan=None):
    """Select the primary non-clinical psychology care strategy for this moment."""
    state = state or {}
    traits = {**onboard.DEFAULTS, **state.get("traits", {}), **s.get("traits", {})}
    report = s.get("report")
    fresh = bool(report and 0 <= s.get("now", 0) - report[2] <= 60)
    focus = report[0] if fresh else None
    fatigue = report[1] if fresh else None
    missing = (plan or {}).get("missing", [])
    handoffs = state.get("handoffs", {})
    has_handoff = any(t[0][1:] in handoffs for t in s.get("tasks", []) if t[0].startswith("T"))

    if s.get("kind") == "focus" or (fresh and focus >= 4 and fatigue <= 2 and not missing and not s.get("conflict")):
        key = "flow_protection"
    elif missing or (traits["pressure"] == "high" and s.get("pressure_buffer", 0) >= 30 and s.get("conflict")):
        key = "demand_control_buffer"
    elif (fresh and fatigue >= 4) or s.get("transition") or s.get("recovery"):
        key = "attention_restoration"
    elif has_handoff or traits["initiation"] == "high" or (fresh and focus <= 2 and fatigue <= 2):
        key = "implementation_intention"
    else:
        key = "autonomy_support"

    info = STRATEGIES[key]
    return {"key": key, "theory": info["theory"], "summary": info["ko"]}


def alternatives(s, plan):
    """When tasks cannot fit before deadlines, precompute concrete, zero-overlap next-step options."""
    missing = plan.get("missing") or []
    if not missing:
        return []
    labels = s.get("labels", {})
    out = []
    urgent = sorted(missing, key=lambda x: (-x[3], x[2]))[0]
    u_id, u_len, u_due, u_hard = urgent
    u_name = labels.get(u_id, u_id)

    # Option 1: Trade-off — defer one lower-priority or later-due task to fit the urgent missing task
    scheduled_ids = [name for _, _, name in plan["blocks"] if name not in ("회의", "휴식")]
    defer_candidates = [t for t in s["tasks"] if t[0] in scheduled_ids and t[0] != u_id]
    defer_candidates.sort(key=lambda t: (t[3], -t[2]))  # low demand & later due first
    for drop in defer_candidates:
        alt_s = dict(s, tasks=[t for t in s["tasks"] if t[0] != drop[0]])
        alt_plans = options(alt_s)
        hit = next(
            (b for p in alt_plans for b in p["blocks"] if b[2] == u_id and all(m[0] != u_id for m in p["missing"])),
            None,
        )
        if hit:
            d_name = labels.get(drop[0], drop[0])
            out.append(f"대안 1 · ‘{d_name}’를 내일로 미루면 ‘{u_name}’을 {clock(hit[0])}–{clock(hit[1])}에 마감 전 완료할 수 있어요.")
            break

    # Option 2: Scope split — fit a 45m or 30m starter chunk before deadline
    for chunk in (45, 30):
        if u_len > chunk:
            alt_tasks = [[u_id, chunk, u_due, u_hard] if t[0] == u_id else t for t in s["tasks"]]
            alt_s = dict(s, tasks=alt_tasks)
            alt_plans = options(alt_s)
            hit = next(
                (b for p in alt_plans for b in p["blocks"] if b[2] == u_id and all(m[0] != u_id for m in p["missing"])),
                None,
            )
            if hit:
                out.append(f"대안 {len(out)+1} · 우선 {chunk}분 핵심 초안만 {clock(hit[0])}–{clock(hit[1])}에 먼저 확보해 둘 수 있어요.")
                break

    # Option 3: Ready-to-send coordination draft (restores perceived control)
    out.append(
        f"조율 초안 · “안녕하세요, 오늘 일정 충돌로 ‘{u_name}’ 완성본은 내일 오전까지 전달드려도 될까요? 오늘 {clock(u_due)} 전까지 중간 진행본 먼저 공유드리겠습니다.”"
    )
    return out


def periodic_pulse(state, now, fixed=(), events=()):
    """Decide whether a gentle, non-intrusive periodic psychological state or trait check-in is helpful.

    Never interrupts during focus, meetings, quiet mode, or when daily alert budget is reached.
    Returns (event_id, message, care_meta) or None.
    """
    minute = now.hour * 60 + now.minute
    day = now.date().isoformat()
    traits = {**onboard.DEFAULTS, **state.get("traits", {})}
    if not state.get("nudge") or now.weekday() >= 5 or not 510 <= minute < 1080:
        return None
    if any(a <= minute < b for a, b in fixed):
        return None

    rows = state.get("observations", [])
    today_obs = [r for r in rows if r[0] == day]
    if today_obs:
        _, t, f, b = today_obs[-1]
        if 0 <= minute - t < 60 and f >= 4 and b <= 2:
            return None  # Flow protection

    # 1. Weekly adaptive trait pulse (once every 7 days when drift/adaptation is ready, morning window)
    if state.get("adapt_suggestion") and 510 <= minute < 600:
        last_pulse = state.get("last_trait_pulse")
        due_weekly = True
        if last_pulse:
            try:
                due_weekly = (now.date() - date.fromisoformat(last_pulse)).days >= 7
            except ValueError:
                due_weekly = True
        if due_weekly:
            sug = state["adapt_suggestion"]
            win = "오전" if sug["window"] == "morning" else "오후"
            return (
                f"pulse-trait-{day}",
                f"최근 며칠간 실제 집중과 업무가 {win} {clock(sug['preferred'])}대에 몰려 있었어요. 일정 리듬을 여기에 맞춰 볼까요?",
                {"key": "autonomy_support", "theory": STRATEGIES["autonomy_support"]["theory"], "adapt": sug},
            )

    # High-autonomy users or users in Reactance Backoff opt out of optional emotional/state check-ins
    if traits["autonomy"] == "high" or reactance_active(state):
        return None

    # 2. Morning warm follow-up if yesterday ended with high fatigue (>=4) and no check-in yet today
    if 510 <= minute < 600 and not today_obs and rows:
        prev_day = rows[-1][0]
        prev_high_fatigue = any(r[0] == prev_day and r[3] >= 4 for r in rows)
        if prev_day < day and prev_high_fatigue:
            return (
                f"pulse-care-{day}",
                "어제 피로가 꽤 높으셨는데 오늘은 컨디션이 좀 어떠세요? 괜찮으실 때 편하게 알려 주시면 오늘 강도를 맞춰 둘게요.",
                {"key": "attention_restoration", "theory": STRATEGIES["attention_restoration"]["theory"]},
            )

    # 3. Gentle midday pulse right after a meeting (>=45m) if no check-in today and afternoon high-load work remains
    if 810 <= minute < 990 and not today_obs:
        has_hard_open = any(v[3] for v in state.get("tasks", {}).values())
        if has_hard_open:
            for start, end, kind in events:
                if kind == "meeting" and (end - start) >= 45 and 0 <= minute - end < 10:
                    return (
                        f"pulse-midday-{day}-{end}",
                        "긴 회의 수고하셨어요. 지금 머리 상태가 괜찮으신가요, 잠깐 쉬었다 갈까요? (예: 집중 2, 피로 4 또는 괜찮아)",
                        {"key": "attention_restoration", "theory": STRATEGIES["attention_restoration"]["theory"]},
                    )
    return None


def gentle_mood_reply(raw_text):
    """Warm, non-clinical response for qualitative fatigue/mood DM without forcing rigid numbers."""
    text = (raw_text or "").lower()
    if any(w in text for w in ("피곤", "지치", "힘들", "번아웃", "안 돌아", "졸려", "머리 아")):
        return (
            "많이 지치셨네요. 무리해서 바로 어려운 일에 들어가면 오히려 소모가 커져요.\n"
            "잠깐 10~15분 숨을 돌리거나 가벼운 정리 업무로 낮춰 볼까요?\n"
            "원하시면 ‘집중 2, 피로 4’처럼 알려 주시면 지금 바로 남은 일정을 덜 버겁게 다시 짜 드릴게요."
        )
    if any(w in text for w in ("막막", "손이 안", "하기 싫", "미루", "시작이 안")):
        return (
            "시작 전 장벽이 클 때는 전체를 끝내려 하기보다 딱 5분짜리 첫 동작만 정하는 게 훨씬 덜 버거워요.\n"
            "‘calendar’라고 하시면 지금 가장 급한 일의 첫 5분 행동까지 같이 정리해 드릴게요."
        )
    return (
        "컨디션 알려 주셔서 고마워요. 지금 집중과 피로가 대략 어느 정도인지(예: 집중 3, 피로 4) "
        "편하실 때 남겨 주시면 오늘 강도에 바로 반영할게요."
    )
