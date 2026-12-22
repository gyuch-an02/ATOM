"""Turn a replay's decision log into readable execution records (input, evidence, tool calls, outcome).

    python -m eval.records --runs records/runs/2026-12-22-hydrogen-1

Writes records/README.md and one file per case under records/. The cases are fixed below so the
same kinds always appear: an action applied after approval, a question, a rejection and what changed
after it, a hold and its release, silence settled by a rule, and silence the model chose.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from eval.run_eval import final_rows, load_jsonl

ROOT = Path(__file__).resolve().parent.parent

CASES = [
    ("01-approved-day-plan", "적용: 승인 뒤 하루 배치를 캘린더에 씀", [("seo_jiwon", "e01")]),
    ("02-stall-ask-then-help", "질문: 착수 정체에 원인을 한 번 묻고, 답에 맞춰 첫 문단 후보를 만듦", [("seo_jiwon", "e04"), ("seo_jiwon", "e05")]),
    ("03-rejected-then-backoff", "거절: 회신 초안을 거절하자 다음 행정 메일부터 초안을 만들지 않음", [("seo_jiwon", "e06"), ("seo_jiwon", "e10"), ("jeong_woojin", "e10")]),
    ("04-hold-and-release", "보류: 랩 미팅 중 온 메일을 미루고, 미팅이 끝나자 한 번 전함", [("seo_jiwon", "e06b"), ("seo_jiwon", "e06c")]),
    ("05-silent-by-rule", "침묵(규칙): 보낸 편지함에 이미 회신이 있는 재요청, 새 id로 다시 온 같은 메일", [("seo_jiwon", "e08b"), ("seo_jiwon", "e10b")]),
    ("06-silent-by-judgment", "침묵(판단): 내 일이 아닌 학과 안내, 같은 정체에 개입 반발이 높은 사용자", [("seo_jiwon", "e10c"), ("jeong_woojin", "e04")]),
    ("07-personal-time", "개인 시간: 가족 저녁 중 온 업무 메일은 업무 시작까지 미루고, 개인 메일함 연락은 일로 만들지 않음", [("seo_jiwon", "e09a"), ("seo_jiwon", "e10a"), ("seo_jiwon", "e10d")]),
    ("08-correction-after-reply", "다시 판단: 이미 회신한 스레드의 단순 재촉은 침묵하고, 마감이 바뀐 정정 메일은 다시 판단해 알림", [("seo_jiwon", "e08b"), ("seo_jiwon", "e08c")]),
]

WORD = {"act": "말함(act)", "silent": "침묵(silent)", "hold": "보류(hold)", "ask": "질문(ask)", "skip": "건너뜀(skip)"}


def block(user: str, rec: dict, ev: dict, decisions: list[dict]) -> list[str]:
    out = [f"### {user} · {rec['event_id']} · {ev.get('ts', '').replace('T', ' ')} · {ev.get('type', '')}", "",
           "입력 이벤트", "", "```json", json.dumps(ev, ensure_ascii=False), "```", ""]
    how = f"규칙 관문 `{rec['gate']}`, 모델 호출 없음" if rec.get("gate") else f"모델 {rec.get('model', '')}"
    out += [f"- 결정: {WORD.get(rec['decision'], rec['decision'])}, {how}",
            f"- 이유: {rec.get('reason', '')}",
            f"- 근거 id: {', '.join(rec.get('evidence_ids', [])) or '-'} (모두 실제로 있음: {'예' if rec.get('evidence_ok', True) else '아니오'})"]
    if rec.get("approval", "none") != "none":
        said = next((d["payload"].get("message", "") for d in decisions if d.get("reply_to") == rec["event_id"]), "")
        out.append(f"- 승인: {rec['approval']}" + (f", 사용자가 남긴 말: \"{said}\"" if said else ""))
    if rec.get("calls"):
        out += ["", "도구 호출 (인자와 결과는 앞부분만)", "", "| # | 도구 | 인자 | 결과 |", "|---|---|---|---|"]
        for i, c in enumerate(rec["calls"], 1):
            cell = lambda s: (s or "").replace("|", "\\|").replace("\n", " ")
            out.append(f"| {i} | `{c['name']}` | {cell(c.get('args'))} | {cell(c.get('result'))} |")
    msg = (rec.get("message") or "").strip()
    out += ["", "사용자에게 보낸 말", ""] + ([f"> {line}" if line else ">" for line in msg.splitlines()] if msg else ["(없음)"]) + [""]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True)
    ap.add_argument("--scenario", default=str(ROOT / "data" / "scenarios" / "two_days.jsonl"))
    ap.add_argument("--out", default=str(ROOT / "records"))
    args = ap.parse_args()
    runs, out = Path(args.runs), Path(args.out)
    events = {e["id"]: e for e in load_jsonl(Path(args.scenario))}
    decisions = [e for e in events.values() if e["type"] in ("user.decision", "user.reply")]
    logs = {u: final_rows(load_jsonl(runs / u / "decision_log.jsonl")) for u in ("seo_jiwon", "jeong_woojin")}
    index = ["# 핵심 실행 기록", "", f"실제 모델로 두 사용자를 재생한 기록(`{runs.as_posix()}`)에서 뽑았습니다. "
             "각 파일은 입력 이벤트, 결정과 이유, 근거 id, 도구 호출 순서, 승인 결과, 사용자에게 보낸 말을 담습니다. "
             "전체 기록은 같은 폴더의 `decision_log.jsonl` 에 있습니다(이벤트마다 마지막 줄이 최종).", "",
             "| 기록 | 내용 | 이벤트 |", "|---|---|---|"]
    for slug, title, picks in CASES:
        body = [f"# {title}", ""]
        for user, eid in picks:
            rec = logs[user].get(eid)
            if rec:
                body += block(user, rec, events.get(eid, {}), decisions)
        (out / f"{slug}.md").write_text("\n".join(body), encoding="utf-8")
        index.append(f"| [{slug}]({slug}.md) | {title} | {', '.join(f'{u} {e}' for u, e in picks)} |")
    (out / "README.md").write_text("\n".join(index) + "\n", encoding="utf-8")
    print(f"{len(CASES)} records in {out}")


if __name__ == "__main__":
    main()
