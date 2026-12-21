"""Slack Block Kit for what the agent wants to show. Plain dicts, no Slack SDK needed."""

from __future__ import annotations

import re
from typing import Any

from proactive_agent.world import SCOPE_LABELS

from .bridge import Approval

LABEL = {"write_calendar": "하루 배치 캘린더에 쓰기", "send_email": "메일 보내기", "share_file": "파일 공유하기"}


def _section(text: str) -> dict[str, Any]:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text[:2900]}}


ZWSP = "\N{ZERO WIDTH SPACE}"


def to_mrkdwn(text: str) -> str:
    """Model markdown to Slack mrkdwn: **bold** and headings become *bold*, [text](url) becomes <url|text>.
    Zero-width spaces let the bold close before a Korean particle (Slack only formats at word edges)."""
    text = re.sub(r"\*\*(.+?)\*\*", lambda m: f"{ZWSP}*{m.group(1)}*{ZWSP}", text)
    text = re.sub(r"^#{1,6}\s*(.+)$", r"*\1*", text, flags=re.M)
    return re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"<\2|\1>", text)


def sections(text: str, size: int = 2900) -> list[dict[str, Any]]:
    """Section blocks split at paragraphs, so a long message is not cut at Slack's 3,000-character limit."""
    chunks: list[str] = []
    cur = ""
    for para in text.split("\n\n"):
        if cur and len(cur) + 2 + len(para) > size:
            chunks.append(cur)
            cur = ""
        cur = f"{cur}\n\n{para}" if cur else para
        while len(cur) > size:
            chunks.append(cur[:size])
            cur = cur[size:]
    if cur:
        chunks.append(cur)
    return [_section(c) for c in chunks]


def _action_text(a: dict[str, Any]) -> str:
    name, args = a["name"], a.get("args", {})
    if name == "write_calendar":
        lines = [f"*{LABEL[name]}* ({args.get('date', '')})"]
        for b in args.get("blocks", []):
            day = f" [{b['date']}]" if b.get("date") and b["date"] != args.get("date") else ""
            if b.get("cell") in ("고정", "내 일정"):
                mark = "  _내 캘린더 일정, 그대로 둠_"
            elif b.get("changed", True):
                mark = "  *바뀜*"
            else:
                mark = ""
            cell = f" · {b['cell']}" if b.get("cell") else ""
            lines.append(f"`{b['start']}–{b['end']}`{day} {b['title']}{cell}{mark}")
        return "\n".join(lines)
    if name == "send_email":
        body = "\n".join("> " + ln for ln in str(args.get("body", "")).splitlines())
        return f"*{LABEL[name]}*\n받는 사람: {args.get('to', '')}\n제목: {args.get('subject', '')}\n{body}"
    if name == "share_file":
        return f"*{LABEL[name]}*\n파일: `{args.get('path', '')}`\n받는 사람: {args.get('to', '')}\n> {args.get('message', '')}"
    return f"*{name}*\n```{args}```"


EDITABLE = {"send_email": [("to", "받는 사람", False), ("subject", "제목", False), ("body", "본문", True)],
            "share_file": [("to", "받는 사람", False), ("message", "함께 보낼 말", True)]}


def approval_blocks(a: Approval) -> list[dict[str, Any]]:
    blocks = [_section(_action_text(x)) for x in a.actions]
    note = a.actions[0].get("description") if a.actions else ""
    if note:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": note}]})
    blocks.append({"type": "actions", "block_id": f"approval:{a.event_id}", "elements": [
        {"type": "button", "action_id": "atom_approve", "style": "primary", "value": a.event_id,
         "text": {"type": "plain_text", "text": "승인"}},
        {"type": "button", "action_id": "atom_reject", "style": "danger", "value": a.event_id,
         "text": {"type": "plain_text", "text": "거절"}},
    ]})
    if len(a.actions) == 1 and a.actions[0]["name"] in EDITABLE:
        blocks[-1]["elements"].insert(1, {"type": "button", "action_id": "atom_edit", "value": a.event_id,
                                          "text": {"type": "plain_text", "text": "고쳐서 승인"}})
    return blocks


def edit_modal(event_id: str, action: dict[str, Any], channel: str, ts: str) -> dict[str, Any]:
    """The waiting mail or share with its fields open for changes; submitting approves the changed version."""
    blocks = []
    for key, label, multi in EDITABLE[action["name"]]:
        el: dict[str, Any] = {"type": "plain_text_input", "action_id": "text", "multiline": multi}
        if action["args"].get(key):
            el["initial_value"] = str(action["args"][key])
        blocks.append({"type": "input", "block_id": key, "label": {"type": "plain_text", "text": label}, "element": el})
    return {"type": "modal", "callback_id": "atom_edit_submit", "private_metadata": f"{event_id}|{channel}|{ts}",
            "title": {"type": "plain_text", "text": "고쳐서 승인"}, "submit": {"type": "plain_text", "text": "승인하기"},
            "close": {"type": "plain_text", "text": "취소"}, "blocks": blocks}


def approval_fallback(a: Approval) -> str:
    return "승인 요청: " + ", ".join(LABEL.get(x["name"], x["name"]) for x in a.actions)


def undo_blocks(event_id: str) -> list[dict[str, Any]]:
    return [{"type": "actions", "block_id": f"undo:{event_id}", "elements": [
        {"type": "button", "action_id": "atom_undo", "value": event_id, "text": {"type": "plain_text", "text": "되돌리기"}}]}]


def resolved_blocks(a_blocks: list[dict[str, Any]], outcome: str) -> list[dict[str, Any]]:
    """The same card with the buttons replaced by the outcome line."""
    kept = [b for b in a_blocks if b.get("type") != "actions"]
    return kept + [{"type": "context", "elements": [{"type": "mrkdwn", "text": outcome}]}]


def reject_modal(event_id: str, channel: str, ts: str) -> dict[str, Any]:
    return {
        "type": "modal", "callback_id": "atom_reject_reason", "private_metadata": f"{event_id}|{channel}|{ts}",
        "title": {"type": "plain_text", "text": "거절"},
        "submit": {"type": "plain_text", "text": "거절하기"},
        "close": {"type": "plain_text", "text": "취소"},
        "blocks": [{
            "type": "input", "block_id": "reason", "optional": True,
            "label": {"type": "plain_text", "text": "이유 (적어 주시면 다음부터 반영합니다)"},
            "element": {"type": "plain_text_input", "action_id": "text", "multiline": True},
        }, {
            "type": "input", "block_id": "scope", "optional": True,
            "label": {"type": "plain_text", "text": "어디까지 적용할까요"},
            "hint": {"type": "plain_text", "text": "고르지 않으면 이유에 적힌 말로 정합니다"},
            "element": {"type": "static_select", "action_id": "pick",
                        "placeholder": {"type": "plain_text", "text": "이유를 보고 정하기"},
                        "options": [{"text": {"type": "plain_text", "text": label}, "value": scope} for scope, label in SCOPE_LABELS.items()]},
        }],
    }
