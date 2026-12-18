"""Change one thing about a user, keep everything else the same, and see whether ATOM's judgment changes.

    python -m eval.one_change        # prints the table and writes eval/one_change.md

No model is called: these are the deterministic hints the rule tools hand the model (assess_stall,
classify_message, assess_completion), which the prompt tells the model to follow. The model runs in
records/ show the same situations end to end.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Callable

from proactive_agent.scoring import completion_stall, stall_risk
from proactive_agent.tools import make_tools
from proactive_agent.world import World, parse_ts

ROOT = Path(__file__).resolve().parent.parent


def _reject(w: World) -> None:
    """jeong's scenario rejection at e06: '답장은 제가 직접 쓸게요' on a 행정 mail draft."""
    w.log({"event_id": "e06", "event_type": "message.received", "ts": "2026-12-21T11:30", "decision": "act", "approval": "rejected",
           "gated": ["send_email"], "rejection_scope": "kind", "rejected_category": "admin"})
    pref = w.memories_dir / "preferences.md"
    pref.write_text(pref.read_text(encoding="utf-8") + "- 답장은 제가 직접 쓸게요 | 출처: e06 승인 거절 | 범위: 같은 종류 메일에 | 상태: 후보\n", encoding="utf-8")


def _classify(w: World) -> str:
    t = next(t for t in make_tools(w) if t.name == "classify_message")
    return json.loads(t.invoke({"message_id": "mail_0201"}))["decision_hint"]


# (user, what changes, path in profile, new value, situation, time, setup, judgment)
CASES: list[tuple[str, str, tuple[str, str], Any, str, str, Callable[[World], None] | None, Callable[[World], str]]] = [
    ("seo_jiwon", "온보딩 30번: 문서가 멈췄을 때 바라는 도움", ("intervention_pref", "stall"), "only_when_asked",
     "논문 3장 블록 20분째 편집 없음 (12/21 10:20)", "2026-12-21T10:20", None, lambda w: stall_risk(w, "t_ch3")["decision_hint"]),
    ("jeong_woojin", "개입 반발 점수", ("dims", "reactance"), 40,
     "답장 초안을 거절한 다음 날 행정 메일 도착 (12/22 09:10)", "2026-12-22T09:10", _reject, _classify),
    ("seo_jiwon", "완벽주의 염려 점수", ("dims", "perfectionism_concern"), 30,
     "실험 보고서를 며칠째 조금씩만 고침 (12/22 17:40)", "2026-12-22T17:40", None, lambda w: completion_stall(w, "t_report")["decision_hint"]),
]
LABEL = {"suggest_and_wait": "먼저 제안하고 승인 대기", "only_when_asked": "물어볼 때만", "prepare_silently": "말없이 준비"}


def run() -> list[dict[str, Any]]:
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, (user, what, (a, b), new, situation, ts, setup, judge) in enumerate(CASES):
            out = []
            for k, change in enumerate((False, True)):
                w = World(user, Path(tmp) / f"{i}{k}")
                w.now = parse_ts(ts)
                old = w.profile[a][b]
                if change:
                    w.profile[a][b] = new
                if setup:
                    setup(w)
                out.append(judge(w))
            rows.append({"user": user, "what": what, "from": LABEL.get(old, old), "to": LABEL.get(new, new),
                         "situation": situation, "before": out[0], "after": out[1]})
    return rows


def table(rows: list[dict[str, Any]]) -> str:
    lines = ["| 사용자 | 바꾼 것 하나 | 원래 값 | 바꾼 값 | 상황 | 판단 (원래) | 판단 (바꾼 뒤) |", "|---|---|---|---|---|---|---|"]
    lines += [f"| {r['user']} | {r['what']} | {r['from']} | {r['to']} | {r['situation']} | {r['before']} | {r['after']} |" for r in rows]
    return "\n".join(lines)


def main() -> None:
    text = ("# 선호 하나만 바꾸면\n\n같은 사용자, 같은 시각, 같은 자료에서 프로필의 값 하나만 바꿨을 때 ATOM의 판단 힌트가 어떻게 달라지는지 "
            "보여 줍니다. 모델은 부르지 않습니다(`python -m eval.one_change`).\n\n" + table(run()) + "\n")
    (ROOT / "eval" / "one_change.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
