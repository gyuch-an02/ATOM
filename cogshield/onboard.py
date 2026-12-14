"""Onboarding session and work-style psychological traits with response-specific Slack Block Kit UI."""
from cogshield.engine import clock
from cogshield.natural import normalize_time

TRAIT_LABELS = {
    "pressure": {
        "high": "여유 필수 (마감 30분 버퍼)",
        "medium": "적당히 (마감 15분 버퍼)",
        "low": "막판 집중 (버퍼 없음)",
    },
    "initiation": {
        "high": "자주 막막함 (구체적 첫 5분 안내)",
        "medium": "가끔 막막함 (고난도 첫 5분 안내)",
        "low": "바로 시작함 (첫 행동 생략)",
    },
    "autonomy": {
        "high": "최소 개입 (1일 1회 · 충돌만 알림)",
        "medium": "균형 (1일 2회 · 아침/충돌)",
        "low": "적극 지원 (1일 2회 · 회복 제안 포함)",
    },
    "recovery_style": {
        "immediate": "회의 직후 15분 휴식 우선",
        "natural_break": "자연스러운 전환점에 휴식",
        "light_task": "휴식 대신 가벼운 업무로 전환",
    },
}

DEFAULTS = {
    "pressure": "low",
    "initiation": "high",
    "autonomy": "medium",
    "recovery_style": "natural_break",
}


def pressure_buffer(state):
    level = state.get("traits", {}).get("pressure", "low")
    return {"high": 30, "medium": 15, "low": 0}.get(level, 0)


def alert_limit(state):
    level = state.get("traits", {}).get("autonomy", "medium")
    return 1 if level == "high" else 2


def _opt(text, value, desc=None):
    obj = {"text": {"type": "plain_text", "text": text}, "value": value}
    if desc:
        obj["description"] = {"type": "plain_text", "text": desc}
    return obj


def _initial(options, value):
    return next((o for o in options if o["value"] == value), options[0])


def modal_view(state):
    """Native Slack Modal using the right UI control for each response type."""
    traits = {**DEFAULTS, **state.get("traits", {})}
    pref_time = clock(state.get("preferred", 570))

    pressure_opts = [
        _opt("여유 필수 (30분 전 완료)", "high", "마감이 촉박하면 집중이 흔들려 30분 여유를 확보합니다"),
        _opt("적당히 (15분 전 완료)", "medium", "15분 정도 여유가 있으면 안정적으로 진행합니다"),
        _opt("막판 집중 (여유 불필요)", "low", "마감 직전까지 집중 시간을 최대한 활용합니다"),
    ]
    initiation_opts = [
        _opt("자주 막막함 · 첫 5분 안내", "high", "핵심 업무마다 아주 작은 첫 5분 행동을 함께 제시합니다"),
        _opt("가끔 막막함 · 기본 안내", "medium", "어려운 업무에 짧은 착수 가이드를 제공합니다"),
        _opt("바로 시작함 · 안내 생략", "low", "첫 행동 안내 없이 일정표만 간결하게 보여줍니다"),
    ]
    autonomy_opts = [
        _opt("최소 개입 · 충돌만 (1일 1회)", "high"),
        _opt("균형 · 아침 + 충돌 (1일 2회)", "medium"),
        _opt("적극 지원 · 회복 제안 포함", "low"),
    ]
    recovery_opts = [
        _opt("회의 직후 15분 회복 우선", "immediate"),
        _opt("자연스러운 종료점에 휴식", "natural_break"),
        _opt("휴식 대신 가벼운 업무 전환", "light_task"),
    ]

    blocks = [
        {
            "type": "context",
            "elements": [{
                "type": "plain_text",
                "text": "진단 척도가 아닌 가벼운 초기 기준선입니다. 사용하며 쌓이는 실제 집중·업무 패턴에 따라 계속 적응합니다.",
            }],
        },
        {
            "type": "input",
            "block_id": "preferred",
            "label": {"type": "plain_text", "text": "1. 머리가 가장 맑은 집중 시작 시각"},
            "element": {
                "type": "timepicker",
                "action_id": "val",
                "initial_time": pref_time,
                "placeholder": {"type": "plain_text", "text": "시각 선택"},
            },
            "hint": {"type": "plain_text", "text": "09:00~17:30 사이로 선택해 주세요. 고난도 업무를 우선 배치합니다."},
        },
        {
            "type": "input",
            "block_id": "pressure",
            "label": {"type": "plain_text", "text": "2. 마감 압박 민감도"},
            "element": {
                "type": "radio_buttons",
                "action_id": "val",
                "options": pressure_opts,
                "initial_option": _initial(pressure_opts, traits["pressure"]),
            },
        },
        {
            "type": "input",
            "block_id": "initiation",
            "label": {"type": "plain_text", "text": "3. 어려운 업무 착수 부담"},
            "element": {
                "type": "radio_buttons",
                "action_id": "val",
                "options": initiation_opts,
                "initial_option": _initial(initiation_opts, traits["initiation"]),
            },
        },
        {
            "type": "input",
            "block_id": "autonomy",
            "label": {"type": "plain_text", "text": "4. 자율성 및 방해 민감도"},
            "element": {
                "type": "static_select",
                "action_id": "val",
                "options": autonomy_opts,
                "initial_option": _initial(autonomy_opts, traits["autonomy"]),
            },
        },
        {
            "type": "input",
            "block_id": "recovery_style",
            "label": {"type": "plain_text", "text": "5. 회의·피로 후 선호하는 회복 방식"},
            "element": {
                "type": "static_select",
                "action_id": "val",
                "options": recovery_opts,
                "initial_option": _initial(recovery_opts, traits["recovery_style"]),
            },
        },
        {
            "type": "input",
            "block_id": "note",
            "optional": True,
            "label": {"type": "plain_text", "text": "6. 나만의 작업 규칙·메모 (선택)"},
            "element": {
                "type": "plain_text_input",
                "action_id": "val",
                "multiline": True,
                "max_length": 200,
                "placeholder": {"type": "plain_text", "text": "예) 화요일 오후 랩미팅 뒤엔 논문 대신 행정만 하고 싶어요"},
            },
        },
    ]

    return {
        "type": "modal",
        "callback_id": "cs_onboard_submit",
        "title": {"type": "plain_text", "text": "CogShield 성향 온보딩"},
        "submit": {"type": "plain_text", "text": "저장하기"},
        "close": {"type": "plain_text", "text": "취소"},
        "blocks": blocks,
    }


def intro_text(state):
    status = f"(마지막 설정: {state['onboarded']})" if state.get("onboarded") else "(선택 · 초기 기준선)"
    return (
        f"성향 온보딩 {status}\n"
        "온보딩은 고정 페르소나가 아니라 가벼운 출발점입니다. 안 하셔도 실제 집중·업무 패턴을 관찰해 자동으로 맞춰갑니다.\n"
        "• 아래 버튼으로 항목별 맞춤 폼(시간 선택·라디오·드롭다운·자유 메모)을 열거나\n"
        "• DM으로 편하게 말씀해 주셔도 바로 반영됩니다.\n"
        "  예) 오전 10시에 제일 잘 집중되고, 마감 30분 전엔 끝나야 안심돼. 시작할 때 막막해서 첫 5분 안내가 필요하고, 회의 뒤엔 15분 쉬고 싶어"
    )


def parse_submission(values):
    """Extract normalized trait payload from Slack view_submission state.values."""
    raw_time = values.get("preferred", {}).get("val", {}).get("selected_time")
    pressure = values.get("pressure", {}).get("val", {}).get("selected_option", {}).get("value")
    initiation = values.get("initiation", {}).get("val", {}).get("selected_option", {}).get("value")
    autonomy = values.get("autonomy", {}).get("val", {}).get("selected_option", {}).get("value")
    recovery = values.get("recovery_style", {}).get("val", {}).get("selected_option", {}).get("value")
    note = (values.get("note", {}).get("val", {}).get("value") or "").strip()
    note = " ".join(note.splitlines()).strip()[:200]
    return {
        "preferred_time": raw_time,
        "pressure": pressure,
        "initiation": initiation,
        "autonomy": autonomy,
        "recovery_style": recovery,
        "note": note,
    }


def apply_traits(state, data, local):
    """Validate and apply onboarding traits to user state; returns a transparent summary."""
    traits = {**DEFAULTS, **state.get("traits", {})}
    clamped_note = ""

    raw_time = data.get("preferred_time")
    if raw_time:
        norm = normalize_time(raw_time, "")
        if norm:
            h, m = map(int, norm.split(":"))
            mins = h * 60 + m
            if mins < 540:
                mins = 540
                clamped_note = f" (입력 시각 {norm}은 근무 시작 09:00로 보정)"
            elif mins > 1050:
                mins = 1050
                clamped_note = f" (입력 시각 {norm}은 17:30로 보정)"
            state["preferred"] = mins

    for field in ("pressure", "initiation", "autonomy", "recovery_style"):
        val = data.get(field)
        if val in TRAIT_LABELS[field]:
            traits[field] = val

    state["traits"] = traits
    state["profile"] = "autonomous" if traits["initiation"] == "low" else "guided"
    state["onboarded"] = local.date().isoformat()

    note = (data.get("note") or "").strip()
    if note:
        note = " ".join(note.splitlines())[:200]
        notes = state.setdefault("notes", [])
        if note not in notes:
            notes.append(note)
        state["notes"] = notes[-20:]

    return format_summary(state, clamped_note)


def format_summary(state, clamped_note=""):
    traits = {**DEFAULTS, **state.get("traits", {})}
    pref = clock(state.get("preferred", 570))
    lines = [
        f"성향 온보딩을 저장했습니다 (/wiki/profile.md 반영){clamped_note}",
        f"• 집중 피크 · {pref}부터 90분 고난도 우선",
        f"• 마감 압박 · {TRAIT_LABELS['pressure'][traits['pressure']]}",
        f"• 착수 부담 · {TRAIT_LABELS['initiation'][traits['initiation']]}",
        f"• 자율성/방해 · {TRAIT_LABELS['autonomy'][traits['autonomy']]}",
        f"• 회복 선호 · {TRAIT_LABELS['recovery_style'][traits['recovery_style']]}",
    ]
    if state.get("notes"):
        lines.append("• 개인 메모 · " + " / ".join(state["notes"][-3:]))
    lines.append("이제 업무를 추가하거나 calendar로 첫 개인화 계획을 받아 보세요. (언제든 onboard로 수정 가능)")
    return "\n".join(lines)


def wiki_lines(state):
    """Human- and LLM-readable trait summary for /wiki/profile.md."""
    traits = state.get("traits")
    if not traits:
        return []
    merged = {**DEFAULTS, **traits}
    return [
        "",
        "## Psychological & work traits (explicit onboarding)",
        f"- Deadline pressure sensitivity: {merged['pressure']} ({TRAIT_LABELS['pressure'][merged['pressure']]})",
        f"- Task initiation friction: {merged['initiation']} ({TRAIT_LABELS['initiation'][merged['initiation']]})",
        f"- Autonomy & interruption sensitivity: {merged['autonomy']} ({TRAIT_LABELS['autonomy'][merged['autonomy']]})",
        f"- Recovery style: {merged['recovery_style']} ({TRAIT_LABELS['recovery_style'][merged['recovery_style']]})",
        f"- Onboarded at: {state.get('onboarded', '?')}",
    ]
