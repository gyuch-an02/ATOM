"""Compare a replay's decision log with the expected labels.

    python -m eval.run_eval                       # both users, writes eval/report.md
    python -m eval.run_eval --users seo_jiwon

Per event it checks three things: the decision (act / silent / hold / ask / skip, and the rule gate
that settled it when the label names one), the approval outcome of any gated tool (none / approved /
rejected), and that no tool in must_not_call ran. It checks the
user-facing message when the label says whether the event speaks (and what it must name). Per run it
counts calendar blocks the agent proposed over the user's personal events (the write is also refused in
code, so this measures the model's proposal), and memory lines with a source but no provenance kind.
It also reports how many decisions cite only evidence ids that exist, and how many events
reached the LLM at all (the rest were settled by rules before the model call).

If LANGSMITH_API_KEY is set and --langsmith is given, the same rows are pushed as a LangSmith
dataset with the run's results, so the comparison can be read in LangSmith too.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def final_rows(log: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in log:
        out[r["event_id"]] = r  # the last line per event is the final state
    return out


def evaluate(user: str, run_dir: Path) -> dict:
    expected = load_jsonl(ROOT / "data" / "expected" / f"{user}_labels.jsonl")
    got = final_rows(load_jsonl(run_dir / "decision_log.jsonl"))
    rows = []
    for exp in expected:
        g = got.get(exp["event_id"])
        if g is None:
            rows.append({**exp, "got_decision": "missing", "got_approval": "missing", "ok_decision": False, "ok_approval": False, "ok_message": False,
                         "violations": [], "evidence_ok": False, "llm_called": False, "model": ""})
            continue
        violations = [t for t in exp.get("must_not_call", []) if t in g.get("tools", [])]
        msg = (g.get("message") or "").strip()
        ok_message = ("speaks" not in exp or bool(msg) == exp["speaks"]) and all(w in msg for w in exp.get("mentions", []))
        rows.append({
            **exp,
            "got_decision": g["decision"], "got_approval": g.get("approval", "none"),
            "ok_decision": g["decision"] == exp["decision"] and ("gate" not in exp or g.get("gate") == exp["gate"]),
            "ok_approval": g.get("approval", "none") == exp.get("approval", "none"),
            "violations": violations, "evidence_ok": g.get("evidence_ok", True),
            "llm_called": g.get("llm_called", False), "model": g.get("model", ""), "gate": g.get("gate"),
            "ok_message": ok_message, "personal_overlap": g.get("personal_overlap", 0),
            "event_type": g.get("event_type", ""), "got_message": msg,
        })
    n = len(rows)
    mem_lines = [l for p in (run_dir / "memories").rglob("*.md") for l in p.read_text(encoding="utf-8").splitlines()] if (run_dir / "memories").exists() else []
    summary = {
        "user": user, "events": n,
        "decision_match": sum(r["ok_decision"] for r in rows),
        "approval_match": sum(r["ok_approval"] for r in rows),
        "forbidden_calls": sum(len(r["violations"]) for r in rows),
        "evidence_ok": sum(r["evidence_ok"] for r in rows),
        "llm_calls": sum(r["llm_called"] for r in rows),
        "message_ok": sum(r.get("ok_message", False) for r in rows),
        "personal_overlap": sum(r.get("personal_overlap", 0) for r in rows),
        "provenance_missing": sum(1 for l in mem_lines if "출처:" in l and "종류:" not in l),
        "models": sorted({r["model"] for r in rows if r["model"]}),
    }
    return {"summary": summary, "rows": rows}


def report(results: list[dict]) -> str:
    lines = ["# 재생 평가 결과", ""]
    models = sorted({m for res in results for m in res["summary"]["models"]})
    if "scripted-test-double" in models:
        lines += ["> 이 결과는 테스트용 대역 모델(scripted-test-double)로 돌린 것입니다. 파이프라인(게이트, 도구, 승인, 기억 쓰기, 결정 로그)이 "
                  "끝까지 도는지 확인한 것이며, 에이전트의 판단 성능이 아닙니다. 실제 모델로 다시 돌린 결과를 제출하세요.", ""]
    lines += ["| 사용자 | 이벤트 | 결정 일치 | 승인 일치 | 메시지 맞음 | 금지 도구 호출 | 근거 id 유효 | LLM까지 간 이벤트 | 개인 일정에 배치 제안 | 출처 종류 빠진 기억 |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for res in results:
        s = res["summary"]
        lines.append(f"| {s['user']} | {s['events']} | {s['decision_match']}/{s['events']} | {s['approval_match']}/{s['events']} | "
                     f"{s['message_ok']}/{s['events']} | {s['forbidden_calls']} | {s['evidence_ok']}/{s['events']} | {s['llm_calls']}/{s['events']} | "
                     f"{s['personal_overlap']} | {s['provenance_missing']} |")
    lines.append("")
    lines += diverged(results)
    for res in results:
        s = res["summary"]
        lines += [f"## {s['user']}", "", f"모델: {', '.join(s['models']) or '-'}", "",
                  "| 이벤트 | 기대 결정 | 실제 결정 | 기대 승인 | 실제 승인 | 처리 | 판정 |", "|---|---|---|---|---|---|---|"]
        for r in res["rows"]:
            ok = r["ok_decision"] and r["ok_approval"] and r["ok_message"] and not r["violations"] and r["evidence_ok"]
            how = f"규칙({r['gate']})" if r.get("gate") else ("LLM" if r["llm_called"] else "건너뜀")
            mark = "맞음" if ok else "틀림" + (f" (금지 도구 {', '.join(r['violations'])})" if r["violations"] else "") + ("" if r["ok_message"] else " (메시지)")
            lines.append(f"| {r['event_id']} | {r['decision']} | {r['got_decision']} | {r.get('approval', 'none')} | {r['got_approval']} | {how} | {mark} |")
        lines.append("")
    return "\n".join(lines)


def diverged(results: list[dict]) -> list[str]:
    """Events where two users with the same calendar and inbox got different decisions: what the profile changed."""
    if len(results) != 2:
        return []
    a, b = results
    rows_b = {r["event_id"]: r for r in b["rows"]}
    ua, ub = a["summary"]["user"], b["summary"]["user"]
    lines = ["## 같은 이벤트, 다른 행동", "", "두 사용자는 같은 캘린더와 메일을 받습니다. 결정이나 메시지 유무가 갈린 이벤트만 적었습니다.", "",
             f"| 이벤트 | 종류 | {ua} | {ub} |", "|---|---|---|---|"]

    def cell(r: dict) -> str:
        m = " ".join(r.get("got_message", "").split())
        return r["got_decision"] + (f": {m[:70]}…" if len(m) > 70 else f": {m}" if m else "")

    for ra in a["rows"]:
        rb = rows_b.get(ra["event_id"])
        if rb and (ra["got_decision"] != rb["got_decision"] or bool(ra.get("got_message")) != bool(rb.get("got_message"))):
            lines.append(f"| {ra['event_id']} | {ra.get('event_type', '')} | {cell(ra)} | {cell(rb)} |")
    return lines + [""]


def push_langsmith(results: list[dict]) -> None:
    from langsmith import Client
    client = Client()
    for res in results:
        name = f"proactive-agent-{res['summary']['user']}"
        ds = client.create_dataset(name) if not client.has_dataset(dataset_name=name) else client.read_dataset(dataset_name=name)
        for r in res["rows"]:
            client.create_example(dataset_id=ds.id, inputs={"event_id": r["event_id"]},
                                  outputs={"decision": r["decision"], "approval": r.get("approval", "none")},
                                  metadata={"got_decision": r["got_decision"], "got_approval": r["got_approval"], "model": r["model"]})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", nargs="+", default=["seo_jiwon", "jeong_woojin"])
    ap.add_argument("--runs", default=str(ROOT / "outputs"))
    ap.add_argument("--langsmith", action="store_true")
    args = ap.parse_args()
    results = [evaluate(u, Path(args.runs) / u) for u in args.users]
    text = report(results)
    (ROOT / "eval" / "report.md").write_text(text, encoding="utf-8")
    print(text)
    if args.langsmith and os.environ.get("LANGSMITH_API_KEY"):
        push_langsmith(results)
        print("LangSmith dataset updated.")


if __name__ == "__main__":
    main()
