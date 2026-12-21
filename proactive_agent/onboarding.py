"""Onboarding: the trait and chronotype questions of PRD 9.3-9.4, and how the answers become
the profile the agent reads.

    python -m proactive_agent.onboarding ask --user me          # answer in the terminal
    python -m proactive_agent.onboarding score --user seo_jiwon # rebuild a profile from its answers
    python -m proactive_agent.onboarding show --user seo_jiwon  # print the scores

The same questions run as a chat in `onboarding_graph.py` (assistant id `onboarding` in
`langgraph dev`). Both use the step engine below, so the wording, the checks on each answer
and the scoring are one implementation.

Scoring
- Each trait is the mean of its items after reverse-scoring the (R) items, put on 0-100 as
  percent of the maximum possible: (mean - lowest) / (highest - lowest) * 100, rounded half up.
  Seven-point items run 1-7; the workload items run on the five-point frequency scale.
- Item 19 (high standards) is the contrast item: it is kept apart and never enters the
  perfectionism-concern score.
- Items 29-32 are the user's chosen agent behaviour in four situations; item 33 is the voice.
- Items 34-37 give the chronotype (MCTQ mid-sleep on free days, corrected for sleep debt);
  item 38, if answered, is the prior for the clearest two hours of the day.
These are design-time rules, not a diagnosis: the scores only pick placements and interventions.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable

from .world import DATA, hm_to_min, min_to_hm

USERS = DATA / "users"
PERSONAS = {"seo_jiwon", "jeong_woojin"}  # sample personas whose answers are written by hand, not people

AGREE7 = {1: "전혀 그렇지 않다", 4: "보통이다", 7: "매우 그렇다"}
FREQ5 = ["전혀 없었다", "한 달에 한두 번", "일주일에 한두 번", "거의 매일", "하루에도 여러 번"]
PREF_CHOICES = [
    ("prepare_silently", "말없이 준비해 두고 옆에 표시만 한다"),
    ("suggest_and_wait", "먼저 제안하고 내 승인을 기다린다"),
    ("only_when_asked", "내가 물어볼 때만 돕는다"),
    ("nothing", "아무것도 하지 않는다"),
]
PREF_LABEL = dict(PREF_CHOICES)
STALL_DOES = {  # what the stall decision does for each choice of item 30 (scoring.stall_risk)
    "prepare_silently": "묻지 않고 첫 행동 한 줄과 도입 문단 후보만 준비해 둡니다.",
    "suggest_and_wait": "막힌 이유를 먼저 묻고, 답에 맞춰 돕습니다.",
    "only_when_asked": "먼저 말을 걸지 않고, 물어보실 때만 돕습니다.",
    "nothing": "아무것도 하지 않습니다.",
}
VOICE_CHOICES = [("plain", "담백하게 사실과 제안만"), ("warm", "다정하게"), ("coach", "코치처럼 분명하게")]

# trait key -> (Korean name, items). Order is the order of PRD 9.2.
DIMENSIONS: dict[str, tuple[str, list[int]]] = {
    "initiation_hesitation": ("착수 망설임", [1, 2, 3, 4]),
    "procrastination": ("지연 경향", [5, 6, 7, 8]),
    "self_efficacy": ("자기효능감", [9, 10, 11]),
    "impulsivity": ("충동성·주의 분산", [12, 13, 14, 15]),
    "perfectionism_concern": ("완벽주의 염려", [16, 17, 18]),
    "workload": ("업무 부담", [20, 21, 22, 23, 24]),
    "reactance": ("개입 반발", [25, 26, 27, 28]),
}
SITUATIONS = {29: "deadline_not_started", 30: "stall", 31: "missed_plan", 32: "overload"}
SITUATION_LABEL = {
    "deadline_not_started": "마감 3일 전인데 아직 시작하지 않음",
    "stall": "문서를 연 채 10분째 쓰지 않고 다른 앱을 오감",
    "missed_plan": "어제 계획의 절반을 못 함",
    "overload": "회의로 꽉 찬 날에 할 일이 12개",
}

# thresholds that turn a score into a phrase the agent follows; starting values, to be tuned with use
REACTANCE_HIGH = 70
PERFECTIONISM_HIGH = 60
REF_MSF_SC = 4.0     # a mid-sleep (sleep-debt corrected) of 04:00 ...
REF_PEAK_CENTER = 11.0  # ... maps to a clearest two hours centred on 11:00; each hour later moves it an hour


@dataclass(frozen=True)
class Item:
    no: int
    kind: str  # agree7 | freq5 | pref | voice | sleep | workdays | yesno | peak
    text: str
    reverse: bool = False
    optional: bool = False


ITEMS: list[Item] = [
    # 착수 망설임
    Item(1, "agree7", "해야 할 일이 분명해도 실제로 손을 대기까지 시간이 오래 걸린다."),
    Item(2, "agree7", "중요한 일을 앞두면 무엇부터 할지 고민만 하다가 시간을 보내곤 한다."),
    Item(3, "agree7", "마음먹은 일은 대개 그날 바로 시작한다.", reverse=True),
    Item(4, "agree7", "첫발을 떼는 데 유난히 큰 에너지가 든다."),
    # 지연 경향
    Item(5, "agree7", "미루면 손해라는 걸 알면서도 결국 미룬다."),
    Item(6, "agree7", "마감 직전에야 몰아서 끝내는 일이 잦다."),
    Item(7, "agree7", "미룬 탓에 결과물이나 내 컨디션이 나빠진 적이 많다."),
    Item(8, "agree7", "계획한 때에 맞춰 일을 시작하는 편이다.", reverse=True),
    # 자기효능감
    Item(9, "agree7", "어려운 일이 주어져도 결국 방법을 찾아낼 수 있다고 생각한다."),
    Item(10, "agree7", "처음 해 보는 종류의 일 앞에서는 해낼 수 있을지 자신이 없다.", reverse=True),
    Item(11, "agree7", "지금까지 맡은 일을 대부분 끝까지 해냈기 때문에, 웬만한 일은 해낼 수 있다고 본다."),
    # 충동성·주의 분산
    Item(12, "agree7", "일하다가도 알림이나 재미있는 것이 보이면 쉽게 그쪽으로 옮겨 간다."),
    Item(13, "agree7", "당장 즐거운 일 때문에 나중의 목표를 미뤄 두곤 한다."),
    Item(14, "agree7", "한번 집중하면 주변 자극에 잘 흔들리지 않는다.", reverse=True),
    Item(15, "agree7", "충분히 따져 보기 전에 즉흥적으로 결정하는 일이 많다."),
    # 완벽주의 염려 (19 is the high-standards contrast item)
    Item(16, "agree7", "일을 끝내고 나서도 '이 정도로는 부족하다'는 생각이 자주 든다."),
    Item(17, "agree7", "결과물이 충분히 좋아질 때까지 남에게 보여주지 않고 붙잡고 있는 편이다."),
    Item(18, "agree7", "내가 바라는 수준과 실제 결과 사이의 차이 때문에 실망할 때가 많다."),
    Item(19, "agree7", "일의 완성도에 대한 내 눈높이는 높은 편이다."),
    # 업무 부담 (지난 한 달, 5점 빈도)
    Item(20, "freq5", "주어진 시간 안에 끝내기 버거울 만큼 일이 몰린 적이 얼마나 있었나요?"),
    Item(21, "freq5", "일의 양 때문에 질을 포기해야 했던 적이 얼마나 있었나요?"),
    Item(22, "freq5", "하루 계획보다 처리해야 할 일이 넘쳤던 적이 얼마나 있었나요?"),
    Item(23, "freq5", "감당할 일이 쌓여서 통제할 수 없다고 느낀 적이 얼마나 있었나요?"),
    Item(24, "freq5", "중요한 일을 내 뜻대로 다룰 수 있다고 느낀 적이 얼마나 있었나요?", reverse=True),
    # 개입 반발
    Item(25, "agree7", "누가 무엇을 하라고 정해 주면 오히려 하기 싫어진다."),
    Item(26, "agree7", "조언이나 권유를 들으면 반대로 하고 싶은 마음이 든다."),
    Item(27, "agree7", "내 선택을 제한하는 규칙이나 알림이 있으면 짜증이 난다."),
    Item(28, "agree7", "다른 사람의 제안을 대체로 기꺼이 받아들이는 편이다.", reverse=True),
    # 개입 선호
    Item(29, "pref", "마감이 3일 남은 보고서를 아직 시작하지 않았다."),
    Item(30, "pref", "일을 시작하기로 한 시간이 20분 지났는데 초안 파일이 처음 그대로다."),
    Item(31, "pref", "어제 계획한 일의 절반을 하지 못했다."),
    Item(32, "pref", "오늘 일정이 회의로 꽉 차 있고 할 일이 12개 쌓여 있다."),
    Item(33, "voice", "에이전트가 말을 걸 때 가장 편한 말투는?"),
    # 일주기 프로파일 (PRD 9.4)
    Item(34, "sleep", "일하는 날(출근·등교하는 날)에는 보통 몇 시에 잠들고 몇 시에 일어나나요?"),
    Item(35, "sleep", "쉬는 날(알람 없이 자는 날)에는 보통 몇 시에 잠들고 몇 시에 일어나나요?"),
    Item(36, "workdays", "일주일에 일하는 날은 며칠인가요?"),
    Item(37, "yesno", "쉬는 날에도 알람을 맞추고 일어나나요?"),
    Item(38, "peak", "하루 중 머리가 가장 맑다고 느끼는 시간대를 2시간 단위로 골라 주세요.", optional=True),
]
ITEM = {i.no: i for i in ITEMS}
SCALE = {"agree7": (1, 7), "freq5": (1, 5)}


# ------------------------------------------------------------------ scoring
def round_half_up(x: float) -> int:
    return int(x + 0.5)


def item_score(item: Item, raw: int) -> int:
    lo, hi = SCALE[item.kind]
    if not lo <= raw <= hi:
        raise ValueError(f"{item.no}번 답 {raw}이(가) {lo}–{hi} 밖입니다")
    return lo + hi - raw if item.reverse else raw


def pomp(items: list[int], answers: dict[int, Any]) -> int:
    """Percent of maximum possible over the given items, after reverse scoring."""
    lo, hi = SCALE[ITEM[items[0]].kind]
    vals = [item_score(ITEM[n], int(answers[n])) for n in items]
    mean = sum(vals) / len(vals)
    return round_half_up((mean - lo) / (hi - lo) * 100)


def score_traits(answers: dict[int, Any]) -> dict[str, int]:
    return {key: pomp(items, answers) for key, (_, items) in DIMENSIONS.items()}


def _clock(h: float) -> str:
    m = round_half_up((h % 24) * 60) % (24 * 60)
    return min_to_hm(m)


def _hours(hm: str, bedtime: bool = False) -> float:
    """Clock time to hours; a bedtime at or after noon counts as the evening before (negative)."""
    h = hm_to_min(hm) / 60
    return h - 24 if bedtime and h >= 12 else h


def chronotype(answers: dict[int, Any]) -> dict[str, Any]:
    """PRD 9.4: MSF = SO_f + SD_f / 2; sleep-debt corrected MSF_sc when free-day sleep is longer."""
    so_w, wake_w = _hours(answers[34]["sleep"], True), _hours(answers[34]["wake"])
    so_f, wake_f = _hours(answers[35]["sleep"], True), _hours(answers[35]["wake"])
    sd_w, sd_f = wake_w - so_w, wake_f - so_f
    w = int(answers[36])
    sd_week = (w * sd_w + (7 - w) * sd_f) / 7
    msf = so_f + sd_f / 2
    msf_sc = msf - (sd_f - sd_week) / 2 if sd_f > sd_week else msf
    peak = answers.get(38)
    if peak:
        start, source = hm_to_min(peak["start"]), "38번 응답"
    else:
        center = REF_PEAK_CENTER + (msf_sc - REF_MSF_SC)
        start, source = round_half_up(center - 1) * 60, "수면 중간점으로 추정"
    return {
        "msf": _clock(msf), "msf_sc": _clock(msf_sc),
        "sleep_workday_h": round(sd_w, 2), "sleep_freeday_h": round(sd_f, 2), "workdays": w,
        "reliability": "낮음" if answers[37] else "보통",  # an alarm on free days hides the natural rhythm
        "peak_prior": {"start": min_to_hm(start), "end": min_to_hm(start + 120), "source": source},
    }


def style_from(voice: str, dims: dict[str, int]) -> dict[str, Any]:
    tone, length = {
        "plain": ("담백하게, 바뀐 것만 짧게", "짧게"),
        "warm": ("다정하게, 이유를 붙인 제안형", "보통"),
        "coach": ("코치처럼 분명하게, 다음 행동 하나만", "보통"),
    }[voice]
    avoid: list[str] = []
    if dims["reactance"] >= REACTANCE_HIGH:
        tone += ", 선택권을 돌려주는 말투"
        avoid += ["명령조", "잦은 알림", "자동 발송"]
    if dims["perfectionism_concern"] >= PERFECTIONISM_HIGH:
        avoid += ["진척도 숫자 들이밀기", "남과 비교"]
    return {"voice": voice, "tone": tone, "length": length, "avoid": avoid}


def normalize_answers(raw: dict[Any, Any]) -> dict[int, Any]:
    return {int(k): v for k, v in raw.items()}


def build_profile(record: dict[str, Any]) -> dict[str, Any]:
    """The profile the agent reads, from one onboarding record (who the user is, and the answers)."""
    a = normalize_answers(record["answers"])
    missing = [i.no for i in ITEMS if i.no not in a and not i.optional]
    if missing:
        raise ValueError(f"답이 없는 문항: {missing}")
    dims = score_traits(a)
    chrono = chronotype(a)
    return {
        "user_id": record["user_id"],
        "name": record["name"],
        "role": record["role"],
        "goal": record["goal"],
        "dims": dims,
        "high_standards": pomp([19], a),
        "intervention_pref": {SITUATIONS[n]: a[n] for n in SITUATIONS},
        "style": style_from(a[33], dims),
        "sleep": {"start": a[34]["sleep"], "end": a[34]["wake"]},
        "chronotype": chrono,
        "replan_cap_per_day": record.get("replan_cap_per_day", 2),
        "work_hours": record.get("work_hours", {"start": "08:30", "end": "19:00"}),
        "daily_message_cap": record.get("daily_message_cap", 8),
        "timezone": record.get("timezone", "Asia/Seoul"),
        "source": {"kind": record.get("kind", "onboarding"), "answers": "onboarding.json", "answered_at": record["answered_at"]},
    }


# ------------------------------------------------------------------ what a new user starts with
def prior_state_map(profile: dict[str, Any]) -> list[dict[str, Any]]:
    """A starting focus/fatigue map from the chronotype, in 30-minute steps merged into slots:
    the clearest two hours are high focus and low fatigue, lunch and the hour after it dip,
    the evening is tired. The two weeks of state check-ins in PRD 9.5 would replace it."""
    wake = hm_to_min(profile["sleep"]["end"])
    bed = hm_to_min(profile["sleep"]["start"])
    start = ((wake + 60 + 29) // 30) * 30
    end = min(bed if bed > start else 24 * 60, 23 * 60 + 30)
    ps = hm_to_min(profile["chronotype"]["peak_prior"]["start"])
    pe = hm_to_min(profile["chronotype"]["peak_prior"]["end"])
    meal = (12 * 60, 13 * 60) if not (ps < 13 * 60 and pe > 12 * 60) else (pe, pe + 60)

    def label(t: int) -> tuple[str, str, bool]:
        if meal[0] <= t < meal[1]:
            return ("low", "mid", True)
        if ps <= t < pe:
            return ("high", "low", False)
        if t >= 19 * 60:
            return ("low", "high", False)
        if meal[1] <= t < meal[1] + 60:
            return ("low", "mid", False)
        return ("low", "low", False) if t < meal[0] else ("mid", "mid", False)

    slots: list[dict[str, Any]] = []
    for t in range(start, end, 30):
        focus, fatigue, is_meal = label(t)
        if slots and (slots[-1]["focus"], slots[-1]["fatigue"], slots[-1].get("meal", False)) == (focus, fatigue, is_meal):
            slots[-1]["end"] = min_to_hm(t + 30)
            continue
        s = {"start": min_to_hm(t), "end": min_to_hm(t + 30), "focus": focus, "fatigue": fatigue, "source": "prior"}
        if is_meal:
            s["meal"] = True
        slots.append(s)
    return slots


def _tone_line(profile: dict[str, Any], when: str) -> str:
    return f"- {profile['style']['tone']} | 출처: 온보딩 33번 | 확인: {when} | 종류: 직접 말함 | 상태: 확정"


def seed_memories(user_dir: Path, profile: dict[str, Any]) -> None:
    """Create the memory files for a new user, or rewrite the voice line of existing ones."""
    when = profile["source"]["answered_at"]
    mem = user_dir / "memories"
    mem.mkdir(parents=True, exist_ok=True)
    idx = mem / "index.md"
    if not idx.exists():
        idx.write_text(f"# {profile['name']}\n\n- [나에 대해](about.md)\n- [선호](preferences.md)\n", encoding="utf-8")
    about = mem / "about.md"
    if not about.exists():
        about.write_text(
            f"# 나에 대해\n\n"
            f"- {profile['role']} | 출처: 온보딩 | 확인: {when} | 종류: 직접 말함 | 상태: 확정\n"
            f"- 목표: {profile['goal']} | 출처: 온보딩 | 확인: {when} | 종류: 직접 말함 | 상태: 확정\n",
            encoding="utf-8",
        )
    prefs = mem / "preferences.md"
    if not prefs.exists():
        prefs.write_text(f"# 선호\n\n## 말투\n{_tone_line(profile, when)}\n\n## 거절 이력\n", encoding="utf-8")
        return
    text = prefs.read_text(encoding="utf-8")
    new = re.sub(r"(## 말투\n)- [^\n]*", lambda m: m.group(1) + _tone_line(profile, when), text, count=1)
    if new != text:
        prefs.write_text(new, encoding="utf-8")


def write_user(record: dict[str, Any], users_root: Path = USERS) -> dict[str, Any]:
    """Save the answers and the profile built from them; give a new user a state map and memories."""
    user_dir = Path(users_root) / record["user_id"]
    user_dir.mkdir(parents=True, exist_ok=True)
    profile = build_profile(record)
    rec = dict(record, answers={str(k): v for k, v in sorted(normalize_answers(record["answers"]).items())})
    (user_dir / "onboarding.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (user_dir / "profile.json").write_text(json.dumps(profile, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not (user_dir / "state_map.json").exists():
        (user_dir / "state_map.json").write_text(json.dumps(prior_state_map(profile), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    seed_memories(user_dir, profile)
    return profile


def consequences(profile: dict[str, Any]) -> list[str]:
    """What the agent will do differently because of these answers. Only behaviour the code has."""
    d, out = profile["dims"], []
    hes = d["initiation_hesitation"]
    out.append(f"착수 망설임 점수({hes})가 정체 위험 계산에 들어갑니다. "
               + ("같은 멈춤이라도 더 일찍 막힘으로 봅니다." if hes >= 50 else "같은 멈춤이라도 더 오래 지켜봅니다."))
    out.append("문서를 연 채 멈춰 있을 때는 고르신 대로 " + STALL_DOES[profile["intervention_pref"]["stall"]])
    if d["perfectionism_concern"] >= PERFECTIONISM_HIGH:
        out.append("마무리 단계에서 작은 수정만 며칠 이어지면, 지금 상태로 공유하자고 제안합니다.")
    out.append(f"말투는 이렇게 씁니다: {profile['style']['tone']}."
               + (f" 피할 것: {', '.join(profile['style']['avoid'])}." if profile["style"]["avoid"] else ""))
    out.append(f"자는 시간({profile['sleep']['start']}–{profile['sleep']['end']})에는 말을 걸지 않습니다.")
    pk = profile["chronotype"]["peak_prior"]
    out.append(f"머리가 가장 맑은 시간은 {pk['start']}–{pk['end']}로 두고, 가장 어려운 일을 그 칸에 먼저 놓습니다.")
    out.append("메일 발송, 캘린더 반영, 파일 공유는 언제나 승인을 받은 뒤에만 합니다.")
    return out


def summary_text(profile: dict[str, Any]) -> str:
    d = profile["dims"]
    lines = [f"{profile['name']}님의 답을 이렇게 읽었습니다. 점수는 0–100이고, 유형을 나누는 진단이 아닙니다.", ""]
    lines += [f"- {name} {d[key]}" for key, (name, _) in DIMENSIONS.items()]
    c = profile["chronotype"]
    lines += [f"- 쉬는 날 수면 중간점 {c['msf_sc']} (신뢰도 {c['reliability']})", "", "그래서 ATOM은 이렇게 움직입니다.", ""]
    lines += [f"- {s}" for s in consequences(profile)]
    return "\n".join(lines)


# ------------------------------------------------------------------ the step engine (chat and terminal)
_TIME = re.compile(r"(\d{1,2})\s*(?::|시)\s*(?:(\d{1,2})\s*분?|(반))?|(\d{1,2})(?=\s|$|[~\-–])")


def _times(text: str) -> list[str]:
    out = []
    for m in _TIME.finditer(text):
        if m.group(4):
            h, mi = int(m.group(4)), 0
        else:
            h = int(m.group(1))
            mi = 30 if m.group(3) else int(m.group(2) or 0)
        if not (0 <= h <= 24 and 0 <= mi < 60):
            continue
        out.append(f"{h % 24:02d}:{mi:02d}")
    return out


def _number(text: str) -> int | None:
    t = text.strip().translate(str.maketrans("①②③④⑤⑥⑦１２３４５６７", "12345671234567"))
    m = re.search(r"\d+", t)
    return int(m.group()) if m else None


@dataclass
class Step:
    key: str  # "name", "role", "goal" or the item number as text
    ask: str
    parse: Callable[[str], tuple[bool, Any]]
    item: Item | None = None


def _free_text(what: str) -> Callable[[str], tuple[bool, Any]]:
    def parse(text: str) -> tuple[bool, Any]:
        t = text.strip()
        return (True, t) if t else (False, f"{what}을(를) 한 줄로 적어 주세요.")
    return parse


def _ask_item(item: Item, k: int, total: int) -> str:
    head = f"**문항 {k} / {total}**\n\n"
    if item.kind == "agree7":
        return head + f"{item.text}\n\n1 전혀 그렇지 않다 · 4 보통이다 · 7 매우 그렇다. 숫자 하나로 답해 주세요."
    if item.kind == "freq5":
        opts = "\n".join(f"{i} {s}" for i, s in enumerate(FREQ5, 1))
        return head + f"지난 한 달을 떠올려 주세요.\n\n{item.text}\n\n{opts}"
    if item.kind == "pref":
        opts = "\n".join(f"{i} {s}" for i, (_, s) in enumerate(PREF_CHOICES, 1))
        return head + f"이럴 때 ATOM이 어떻게 하길 바라나요?\n\n{item.text}\n\n{opts}"
    if item.kind == "voice":
        opts = "\n".join(f"{i} {s}" for i, (_, s) in enumerate(VOICE_CHOICES, 1))
        return head + f"{item.text}\n\n{opts}"
    if item.kind == "sleep":
        return head + f"{item.text}\n\n'23:30 7:30'처럼 잠드는 시각과 일어나는 시각을 적어 주세요."
    if item.kind == "workdays":
        return head + f"{item.text}\n\n0–7 사이 숫자로 답해 주세요."
    if item.kind == "yesno":
        return head + f"{item.text}\n\n1 예 · 2 아니오"
    return head + f"{item.text}\n\n'10-12'처럼 시작과 끝 시각을 적어 주세요. 잘 모르겠으면 '건너뛰기'라고 적어 주세요."


def _parse_item(item: Item) -> Callable[[str], tuple[bool, Any]]:
    def parse(text: str) -> tuple[bool, Any]:
        t = text.strip()
        if item.kind in ("agree7", "freq5"):
            lo, hi = SCALE[item.kind]
            n = _number(t)
            return (True, n) if n is not None and lo <= n <= hi else (False, f"{lo}부터 {hi}까지 숫자 하나로 답해 주세요.")
        if item.kind in ("pref", "voice"):
            choices = PREF_CHOICES if item.kind == "pref" else VOICE_CHOICES
            n = _number(t)
            return (True, choices[n - 1][0]) if n is not None and 1 <= n <= len(choices) else (False, f"1부터 {len(choices)}까지 번호 하나를 골라 주세요.")
        if item.kind == "sleep":
            ts = _times(t)
            if len(ts) != 2:
                return False, "잠드는 시각과 일어나는 시각, 두 개를 '23:30 7:30'처럼 적어 주세요."
            span = (hm_to_min(ts[1]) - hm_to_min(ts[0])) % (24 * 60)
            if not 3 * 60 <= span <= 14 * 60:
                return False, f"{ts[0]}에 잠들어 {ts[1]}에 일어나면 {span // 60}시간 {span % 60}분입니다. 시각을 다시 확인해 주세요."
            return True, {"sleep": ts[0], "wake": ts[1]}
        if item.kind == "workdays":
            n = _number(t)
            return (True, n) if n is not None and 0 <= n <= 7 else (False, "0부터 7까지 숫자로 답해 주세요.")
        if item.kind == "yesno":
            if t.startswith(("1", "예", "네", "응")) or t.lower().startswith("y"):
                return True, True
            if t.startswith(("2", "아니")) or t.lower().startswith("n"):
                return True, False
            return False, "1(예) 또는 2(아니오)로 답해 주세요."
        # peak
        if any(w in t for w in ("건너", "모르", "없", "skip")):
            return True, None
        ts = _times(t)
        if len(ts) == 1:
            end_m = hm_to_min(ts[0]) + 120
            if end_m >= 24 * 60:
                return False, "하루 안에서 끝나는 2시간짜리 구간을 '10-12'처럼 적거나 '건너뛰기'라고 적어 주세요."
            ts.append(min_to_hm(end_m))
        if len(ts) != 2 or (hm_to_min(ts[1]) - hm_to_min(ts[0])) != 120:
            return False, "2시간짜리 구간을 '10-12'처럼 적거나 '건너뛰기'라고 적어 주세요."
        return True, {"start": ts[0], "end": ts[1]}
    return parse


def build_steps() -> list[Step]:
    steps = [
        Step("name", "어떻게 불러 드리면 될까요? 이름만 적어 주세요.", _free_text("이름")),
        Step("role", "하는 일을 한 줄로 알려 주세요. 예: 박사과정 3년차", _free_text("하는 일")),
        Step("goal", "요즘 ATOM과 함께 지키고 싶은 목표를 한 줄로 적어 주세요.", _free_text("목표")),
    ]
    for k, item in enumerate(ITEMS, 1):
        steps.append(Step(str(item.no), _ask_item(item, k, len(ITEMS)), _parse_item(item), item))
    return steps


STEPS = build_steps()
INTRO = ("안녕하세요, ATOM입니다. 먼저 어떤 분인지 알아가려고 합니다. "
         f"이름과 하는 일, 목표를 묻고 나서 문항 {len(ITEMS)}개를 하나씩 드립니다. 5분 정도 걸립니다. "
         "앞 문항으로 돌아가려면 '뒤로'라고 적어 주세요.")
BACK = ("뒤로", "이전", "back")


@dataclass
class Session:
    """Where a user is in onboarding. Plain data so a LangGraph state can carry it."""
    step: int = -1
    values: dict[str, Any] = field(default_factory=dict)

    @property
    def done(self) -> bool:
        return self.step >= len(STEPS)

    def start(self) -> str:
        self.step = 0
        return f"{INTRO}\n\n{STEPS[0].ask}"

    def answer(self, text: str) -> tuple[str, bool]:
        """Take one reply. Returns the next thing to say and whether onboarding just finished."""
        if self.step < 0:
            return self.start(), False
        if self.done:
            return "온보딩은 이미 끝났습니다. 다시 하려면 새 대화에서 시작해 주세요.", False
        if text.strip().lower() in BACK:
            self.step = max(0, self.step - 1)
            self.values.pop(STEPS[self.step].key, None)
            return STEPS[self.step].ask, False
        ok, value = STEPS[self.step].parse(text)
        if not ok:
            return f"{value}\n\n{STEPS[self.step].ask}", False
        self.values[STEPS[self.step].key] = value
        self.step += 1
        if self.done:
            return "", True
        return STEPS[self.step].ask, False

    def record(self, user_id: str, answered_at: str | None = None) -> dict[str, Any]:
        v = self.values
        answers = {k: val for k, val in v.items() if k.isdigit() and val is not None}
        return {"kind": "onboarding", "user_id": user_id, "name": v["name"], "role": v["role"], "goal": v["goal"],
                "answered_at": answered_at or date.today().isoformat(), "answers": answers}


# ------------------------------------------------------------------ CLI
def _cmd_ask(args: argparse.Namespace) -> None:
    if args.user in PERSONAS:
        sys.exit(f"{args.user}는 예시 페르소나라 덮어쓰지 않습니다. 다른 --user를 주세요.")
    s = Session()
    print(s.start())
    while not s.done:
        try:
            reply, finished = s.answer(input("> "))
        except EOFError:
            sys.exit("\n중간에 끝났습니다. 저장하지 않았습니다.")
        if finished:
            break
        print("\n" + reply)
    profile = write_user(s.record(args.user), Path(args.root))
    print("\n" + summary_text(profile))
    print(f"\n저장: {Path(args.root) / args.user}/profile.json")


def _cmd_score(args: argparse.Namespace) -> None:
    for user in args.user:
        record = json.loads((Path(args.root) / user / "onboarding.json").read_text(encoding="utf-8"))
        profile = write_user(record, Path(args.root))
        print(f"{user}: " + ", ".join(f"{DIMENSIONS[k][0]} {v}" for k, v in profile["dims"].items()))


def _cmd_show(args: argparse.Namespace) -> None:
    for user in args.user:
        profile = json.loads((Path(args.root) / user / "profile.json").read_text(encoding="utf-8"))
        print(summary_text(profile) + "\n")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m proactive_agent.onboarding")
    p.add_argument("--root", default=str(USERS), help="사용자 폴더들이 있는 곳")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("ask", help="터미널에서 문항에 답하고 프로필을 만든다")
    a.add_argument("--user", default="me")
    a.set_defaults(fn=_cmd_ask)
    s = sub.add_parser("score", help="저장된 답(onboarding.json)으로 프로필을 다시 만든다")
    s.add_argument("--user", nargs="+", default=sorted(PERSONAS))
    s.set_defaults(fn=_cmd_score)
    w = sub.add_parser("show", help="프로필 점수와 그에 따른 행동을 보여 준다")
    w.add_argument("--user", nargs="+", default=sorted(PERSONAS))
    w.set_defaults(fn=_cmd_show)
    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
