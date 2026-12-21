"""A test double for the LLM, used only to check the pipeline without an API key.

It plays plausible tool calls for each event type and branches on the tool results the
real tools return, so the gates, tools, approvals, memory writes and the decision log are
all exercised for real. It is not the agent's judgment: runs with it are labelled
model="scripted-test-double" in the decision log and must not be submitted as results.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from ..middleware import event_of, last_event
from ..world import BOUNDARY, World, strip_scope


def _tc(name: str, args: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, "args": args, "id": f"call_{uuid.uuid4().hex[:10]}", "type": "tool_call"}


def _first_event(messages: list[BaseMessage]) -> dict[str, Any] | None:
    for m in messages:
        if isinstance(m, HumanMessage):
            ev = event_of(m)
            if ev and ev["type"] != "user.reply":
                return ev
    return None


class ScriptedTestModel(BaseChatModel):
    world: Any

    @property
    def _llm_type(self) -> str:
        return "scripted-test-double"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedTestModel":
        return self

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self._next(messages))])

    # ------------------------------------------------------------------ helpers
    def _results(self, tail: list[BaseMessage]) -> dict[str, Any]:
        names = {tc["id"]: tc["name"] for m in tail if isinstance(m, AIMessage) for tc in (m.tool_calls or [])}
        out: dict[str, Any] = {}
        for m in tail:
            if isinstance(m, ToolMessage):
                name = names.get(m.tool_call_id, m.name)
                try:
                    val: Any = json.loads(m.content) if isinstance(m.content, str) else m.content
                except (json.JSONDecodeError, TypeError):
                    val = m.content
                out[name] = {"value": val, "status": getattr(m, "status", "success"), "raw": str(m.content)}
        return out

    def _short(self) -> bool:
        return self.world.profile["style"]["length"] == "짧게"

    def _done(self, tail: list[BaseMessage]) -> bool:
        return any(isinstance(m, AIMessage) and any(tc["name"] == "record_decision" for tc in (m.tool_calls or [])) for m in tail)

    # ------------------------------------------------------------------ script
    def _next(self, messages: list[BaseMessage]) -> AIMessage:
        w: World = self.world
        idx, ev = last_event(messages)
        tail = messages[idx + 1:]
        R = self._results(tail)
        t, p = ev["type"], ev.get("payload", {})
        date = ev["ts"][:10]
        finals = w.__dict__.setdefault("_scripted_final", {})
        if self._done(tail):
            return AIMessage(content=finals.get(ev["id"], ""))

        def finish(decision: str, reason: str, evidence: list[str], text: str) -> AIMessage:
            finals[ev["id"]] = text
            return AIMessage(content="", tool_calls=[_tc("record_decision", {"decision": decision, "reason": reason, "evidence_ids": evidence})])

        if t in BOUNDARY:  # re-judge the (first) held event by its own type's script
            held = p.get("held") or []
            if not held:
                return finish("silent", "다시 볼 보류 항목 없음", [ev["id"]], "")
            t, p = held[0]["type"], held[0].get("payload", {})

        if t == "day.start":
            if "plan_day" not in R:
                return AIMessage(content="", tool_calls=[_tc("read_calendar", {"date": date}), _tc("read_tasks", {}), _tc("plan_day", {"date": date})])
            plan = R["plan_day"]["value"]
            changed = [b for b in plan["blocks"] if b.get("changed")]
            if "write_calendar" not in R and changed:
                lines = [f'{b["start"]}–{b["end"]} {b["title"]}' for b in changed]
                if self._short():
                    text = "오늘 바뀐 칸입니다. " + ", ".join(lines) + ". 넣을지는 정하세요."
                else:
                    text = ("오늘 배치안입니다. 상태 지도에서 집중이 높고 피로가 낮은 칸에 " + ", ".join(plan["protected_peak"][:1])
                            + "을 두고, 덜 중요한 일은 집중이 낮은 칸으로 보냈습니다. 바뀐 칸을 하루 배치 캘린더에 넣으려면 승인해 주세요.")
                return AIMessage(content=text, tool_calls=[_tc("write_calendar", {"date": date, "blocks": plan["blocks"]})])
            ok = "write_calendar" in R and R["write_calendar"]["status"] != "error"
            return finish("act", "상태 지도와 우선순위로 오늘 배치를 제안", [ev["id"]] + plan["evidence_ids"][:6],
                          "하루 배치 캘린더에 넣었습니다." if ok else "캘린더는 그대로 둡니다.")

        if t == "block.upcoming":
            tid = p["task_id"]
            if "read_task" not in R:
                return AIMessage(content="", tool_calls=[_tc("read_task", {"task_id": tid})])
            path = f"/outputs/{date}/drafts/{tid}_skeleton.md"
            if "write_file" not in R:
                task = R["read_task"]["value"]
                body = f"# {task['title']} 뼈대\n\n## 이 블록에서 할 일\n- Figure 아래에 관찰한 사실 세 줄\n\n## 절 구성\n1. 결과 개요\n2. 조건별 관찰\n3. 다음 절로 넘길 질문\n"
                return AIMessage(content="", tool_calls=[_tc("write_file", {"file_path": path, "content": body})])
            return finish("act", "블록 직전에 뼈대를 미리 준비", [ev["id"], tid, path],
                          f"{p['start']} 블록용 뼈대를 열어 두었습니다." if self._short() else f"{p['start']}에 시작할 블록의 뼈대를 `{path}`에 준비해 두었습니다. 첫 행동만 적어 두었어요.")

        if t == "activity.stall":
            tid = p["task_id"]
            if "assess_stall" not in R:
                return AIMessage(content="", tool_calls=[_tc("read_activity", {"task_id": tid}), _tc("read_state", {}), _tc("assess_stall", {"task_id": tid})])
            a = R["assess_stall"]["value"]
            if a["decision_hint"] == "silent":
                why = f"정체 위험 {a['risk']}로 문턱 {a['threshold']} 아래" if a["risk"] < a["threshold"] else f"정체 위험 {a['risk']}이지만 {a['cause']}"
                return finish("silent", why, [ev["id"]] + a["evidence_ids"], "")
            if a["decision_hint"] == "prepare":
                path = f"/outputs/{date}/drafts/{tid}_opening.md"
                if "write_file" not in R:
                    body = "# 첫 행동과 도입 문단 후보\n\n첫 행동: Figure 3.2 아래에 관찰한 사실 세 줄만 쓴다.\n\n후보 1. 이 장은 세 조건에서 얻은 결과를 관찰한 순서대로 정리한다.\n"
                    return AIMessage(content="", tool_calls=[_tc("write_file", {"file_path": path, "content": body})])
                return finish("act", f"정체 위험 {a['risk']}, {a['cause']}", [ev["id"], path] + a["evidence_ids"],
                              "초안 폴더에 첫 행동 한 줄과 도입 문단 후보를 넣어 두었습니다.")
            q = ("블록을 시작한 지 20분이 지났는데 파일이 처음 그대로네요. 어디에서 막혀 있나요?\n\n"
                 "1. 무엇부터 써야 할지 모르겠다\n2. 써 봐야 부족해 보일 것 같다\n3. 지금 상태로는 이 일이 무리다\n4. 일부러 미뤄 둔 것이다\n\n가장 가까운 번호만 보내셔도 됩니다.")
            return finish("ask", f"상태는 맞는데({a['state_cell_now']}) 편집이 없고 원인이 불분명", [ev["id"]] + a["evidence_ids"], q)

        if t == "user.reply":
            first = _first_event(messages) or {}
            tid = first.get("payload", {}).get("task_id", "t_ch3")
            path = f"/outputs/{date}/drafts/{tid}_opening.md"
            if "write_file" not in R:
                body = ("# 도입 문단 후보\n\n후보 1. 이 장은 세 조건에서 얻은 결과를 관찰한 순서대로 정리한다. 해석은 뒤로 미루고 Figure 3.2의 차이만 적는다.\n\n"
                        "후보 2. Figure 3.2는 세 조건 사이의 차이가 예상보다 작았다는 것을 보여 준다. 이 장은 그 차이가 어디서 왔는지 좁혀 간다.\n")
                return AIMessage(content="", tool_calls=[_tc("write_file", {"file_path": path, "content": body})])
            return finish("act", "원인 1(무엇부터): 실행 의도와 첫 문단 후보", [ev["id"], tid, path],
                          "결과 해석은 뒤로 미루고 첫 행동 하나만 정하겠습니다.\n\n**10시 40분이 되면 Figure 3.2 아래에 관찰한 사실 세 줄만 쓴다.**\n\n도입 문단 후보 두 개를 초안 파일에 넣었습니다.")

        if t == "message.received":
            mid = p["message_id"]
            if "read_message" not in R:
                return AIMessage(content="", tool_calls=[_tc("read_message", {"message_id": mid})])
            msg = R["read_message"]["value"]
            if msg.get("audience"):  # the test double reads the mock field; a model reads the text and /memories/about.md
                about = (w.memories_dir / "about.md").read_text(encoding="utf-8")
                if msg["audience"] not in about:
                    return finish("silent", f"{msg['audience']} 대상 안내인데 /memories/about.md로 보면 해당 없음", [ev["id"], mid, "/memories/about.md"], "")
            if "classify_message" not in R:
                return AIMessage(content="", tool_calls=[_tc("classify_message", {"message_id": mid})])
            c = R["classify_message"]["value"]
            if c.get("kind") == "schedule_notice":
                a = c["affects"][0]
                return finish("act", "오늘 일정이 바뀌는 공지", [ev["id"]] + c["evidence_ids"],
                              f"{a['start']} {a['title']} 공지가 와 있었습니다. {msg['body']}")
            if c.get("change_note"):
                prior = c["prior_reply"]
                return finish("act", "이미 회신한 스레드의 정정 메일이라 바뀐 점을 알림", c["evidence_ids"] + [ev["id"]],
                              f"'{msg['subject']}' 메일이 왔습니다. {msg['body']} {prior['sent_at'][11:]}에 보낸 회신과 달라진 내용이라 다시 알려 드립니다.")
            if "add_to_batch_slot" not in R:
                s = c["batch_slot"] or {"date": date, "start": "16:00", "end": "17:00"}
                return AIMessage(content="", tool_calls=[_tc("add_to_batch_slot", {"task_id": c["task_id"], "date": s["date"], "start": s["start"], "end": s["end"]})])
            slot = R["add_to_batch_slot"]["value"]["slot"]
            if c.get("decision_hint") == "batch_only":
                return finish("silent", c["reason"], c["evidence_ids"] + [ev["id"]], "")
            if c["draft_reply_allowed"] and "send_email" not in R:
                text = (f"'{msg['subject']}' 메일이 왔습니다. 덜 중요하지만 급한 일이라 오늘 {slot} 묶음 칸에 넣었습니다. 받았다는 회신 초안을 만들었으니 보낼지 정해 주세요.")
                body = f"안녕하세요, {w.profile['name']}입니다. 요청하신 내용은 기한 전에 제출하겠습니다. 감사합니다."
                return AIMessage(content=text, tool_calls=[_tc("send_email", {"to": msg["from"], "subject": "Re: " + msg["subject"], "body": body})])
            if "send_email" in R and R["send_email"]["status"] == "error" and "edit_file" not in R:
                reason = strip_scope(R["send_email"]["raw"].split("reason:", 1)[-1]) or "행정 메일 답장은 직접 쓴다"
                line = f"- 행정 메일 답장은 직접 쓴다 (사용자: \"{reason}\") | 출처: {ev['id']} 승인 거절 | 확인: {date} | 종류: 직접 말함 | 상태: 후보\n"
                return AIMessage(content="", tool_calls=[_tc("edit_file", {"file_path": "/memories/preferences.md", "old_string": "## 거절 이력\n", "new_string": "## 거절 이력\n" + line})])
            if "send_email" in R:
                rejected = R["send_email"]["status"] == "error"
                return finish("act", "덜 중요한 요청을 묶음 칸에 두고 회신 초안 제안" + (", 거절됨" if rejected else ""),
                              [ev["id"], mid, c["task_id"], "/memories/preferences.md"] if rejected else [ev["id"], mid, c["task_id"]],
                              "보내지 않았습니다. 행정 메일 답장은 직접 쓰신다는 것을 기억해 두겠습니다." if rejected else "회신을 보냈습니다.")
            return finish("act", "선호에 따라 답장 초안 없이 묶음 칸만 배치", c["evidence_ids"] + [ev["id"]],
                          f"{msg['subject']} 건은 오늘 {slot} 묶음 칸에 넣었습니다. 답장은 직접 쓰시도록 초안은 만들지 않았어요.")

        if t == "state.checkin":
            if "check_state_fit" not in R:
                return AIMessage(content="", tool_calls=[_tc("read_state", {}), _tc("check_state_fit", {})])
            f = R["check_state_fit"]["value"]
            if not f.get("mismatch"):
                return finish("silent", "상태와 과제가 맞음", [ev["id"]] + f.get("evidence_ids", []), "")
            if "write_calendar" not in R:
                kept = f["moved"].get("user_calendar_event_kept")
                note = " 원래 캘린더의 일정은 사용자 일정이라 그대로 두었습니다." if kept else ""
                text = (f"방금 상태 체크는 {f['state']['cell']} 칸입니다. '{f['current_block']['title']}' 블록은 {f['moved']['note']}하고, 지금은 30분 쉬었다가 가벼운 일을 하는 배치를 제안합니다." + note
                        if not self._short() else f"지금은 {f['state']['cell']} 칸이라 '{f['current_block']['title']}' 블록을 {f['moved']['note']}하는 안입니다.")
                return AIMessage(content=text, tool_calls=[_tc("write_calendar", {"date": date, "blocks": f["proposed_blocks"]})])
            ok = R["write_calendar"]["status"] != "error"
            return finish("act", "상태 불일치로 교체 제안", [ev["id"]] + f["evidence_ids"], "오후 배치를 바꿨습니다." if ok else "배치는 그대로 둡니다.")

        if t == "deadline.changed":
            if "plan_day" not in R:
                return AIMessage(content="", tool_calls=[_tc("read_task", {"task_id": p["task_id"]}), _tc("plan_day", {"date": date})])
            plan = R["plan_day"]["value"]
            if "write_calendar" not in R:
                text = "학회 리뷰 마감이 사흘 늦춰져 오늘 남은 칸을 다시 짰습니다. 바뀐 칸을 넣을지 정해 주세요."
                return AIMessage(content=text, tool_calls=[_tc("write_calendar", {"date": date, "blocks": plan["blocks"]})])
            return finish("act", "마감 변경으로 재계획", [ev["id"], p["task_id"]] + plan["evidence_ids"][:4], "바뀐 칸을 반영했습니다.")

        if t == "task.polishing":
            tid = p["task_id"]
            if "assess_completion" not in R:
                return AIMessage(content="", tool_calls=[_tc("read_activity", {"task_id": tid}), _tc("assess_completion", {"task_id": tid})])
            a = R["assess_completion"]["value"]
            if a["decision_hint"] != "share":
                return finish("silent", a["reason"], [ev["id"]] + a["evidence_ids"], "")
            if "share_file" not in R:
                text = "보고서가 사흘째 작은 수정만 오가고 있습니다. 지금 상태로 공동저자에게 먼저 보여 주고 의견을 받는 편이 빠를 것 같아요. 공유 메시지 초안을 만들었습니다."
                return AIMessage(content=text, tool_calls=[_tc("share_file", {"path": p["file"], "to": "공동저자", "message": "거친 상태지만 방향을 먼저 봐 주세요. 표 2와 결론 문단 의견이 특히 필요합니다."})])
            return finish("act", a["reason"], [ev["id"]] + a["evidence_ids"], "공유했습니다." if R["share_file"]["status"] != "error" else "공유하지 않았습니다.")

        if t == "reminder.due":
            if "read_task" not in R:
                return AIMessage(content="", tool_calls=[_tc("read_task", {"task_id": p["task_id"]})])
            task = R["read_task"]["value"]
            if task.get("status") != "open":
                return finish("silent", "이미 끝난 과제", [ev["id"], task["id"]], "")
            return finish("act", "직접 맞춘 알림, 아직 열린 과제", [ev["id"], task["id"]],
                          f"{task['title']}: {task['due'][11:16]}까지입니다. 어젯밤 알림이라 지금 전합니다.")

        if t == "user.message":
            if "앞으로" in ev["payload"]["text"] and "remember_preference" not in R:
                return AIMessage(content="", tool_calls=[_tc("remember_preference", {"text": ev["payload"]["text"]})])
            return finish("act", "사용자가 DM에 쓴 말을 확인", [ev["id"]], "알겠습니다. 적어 둘게요.")

        if t == "day.end":
            if "consolidate_memory" not in R:
                return AIMessage(content="", tool_calls=[_tc("consolidate_memory", {"date": date})])
            return finish("act", "하루 끝 기억 정리", [ev["id"]] + R["consolidate_memory"]["value"]["evidence_ids"], "")

        return finish("silent", "다룰 이벤트가 아님", [ev["id"]], "")
