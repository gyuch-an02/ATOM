"""Shows the bridge's output in one Slack DM and routes button presses and replies back.

`client` is anything with Slack's Web API methods used here (chat_postMessage, chat_update,
views_open), so the tests drive this class with a fake.

Each event that has something to show becomes one top-level DM message. Follow-ups for the same
event (the result after an approval, the answer to a reply) go into that message's thread, and
the user answers a question by replying in that thread. Silent and hold decisions post nothing.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable

from proactive_agent.world import SCOPE_LABELS, rejection_scope

from . import commands, memory, views
from .bridge import Approval, Bridge, Result, Say
from .render import approval_blocks, approval_fallback, edit_modal, reject_modal, resolved_blocks, sections, to_mrkdwn, undo_blocks

log = logging.getLogger("atom.slack")
OUTPUT_RE = re.compile(r"/outputs/[\w./-]+\.md")

KIND = {"day.start": "하루 시작", "day.end": "하루 마무리", "block.upcoming": "블록 직전", "activity.stall": "착수 정체 감지",
        "message.received": "메일 도착", "state.checkin": "상태 체크", "deadline.changed": "마감 변경",
        "task.polishing": "마무리 단계", "reminder.due": "알림 시각", "calendar.synced": "캘린더 재수집",
        "user.message": "보낸 말에 답함", "calendar.ended": "보류했던 일 (일정 끝남)", "work.start": "보류했던 일 (업무 시작)", "sleep.end": "보류했던 일 (수면 보호 끝)"}


class Surface:
    def __init__(self, bridge: Bridge, client: Any, channel: str):
        self.bridge, self.client, self.channel = bridge, client, channel
        self.root_ts: dict[str, str] = {}      # event id -> ts of its top-level message
        self.event_of_ts: dict[str, str] = {}  # ts of a top-level message -> event id
        self.cards: dict[str, tuple[str, list[dict[str, Any]]]] = {}  # event id -> (ts, blocks) of the open approval card
        self.card_tools: dict[str, list[str]] = {}  # event id -> gated tools on its open card
        self.applied: dict[str, tuple[str, list[dict[str, Any]]]] = {}  # event id -> (ts, blocks) of an approved plan card
        self.checkins: dict[str, dict[str, Any]] = {}  # ts of an open check-in question -> the question
        self._reactions_off: set[str] = set()  # reaction methods the app may not call (no reactions:write)
        self.home_user: str | None = None  # set once the user opened the Home tab; it is republished after each change
        self.home_start: str | None = None

    # ------------------------------------------------------------------ out
    def _post(self, event_id: str, text: str, blocks: list[dict[str, Any]] | None = None) -> str:
        root = self.root_ts.get(event_id)
        kwargs: dict[str, Any] = {"channel": self.channel, "text": text}
        if blocks:
            kwargs["blocks"] = blocks
        if root:
            kwargs["thread_ts"] = root
        ts = self.client.chat_postMessage(**kwargs)["ts"]
        if not root:
            self.root_ts[event_id] = ts
            self.event_of_ts[ts] = event_id
        return ts

    def show(self, r: Result | None) -> None:
        if r is None:
            return
        log.info("%s decision=%s approval=%s %s%s", r.event_id, r.decision, r.approval,
                 f"gate={r.gate} " if r.gate else "", r.reason)
        if not r.out:
            return
        try:
            self._show(r)
        except Exception as e:  # the decision stands, but the log must not count it as seen by the user
            log.exception("%s: Slack delivery failed", r.event_id)
            self._mark_delivered(r.event_id, False, type(e).__name__)
            return
        self._mark_delivered(r.event_id, True)

    def _mark_delivered(self, event_id: str, ok: bool, error: str = "") -> None:
        """Append a full copy of the event's last record with the delivery outcome (the last line per event wins)."""
        world = self.bridge.world
        rec = world.final_log().get(event_id)
        if rec:
            world.log(dict(rec, delivered=ok, **({"delivery_error": error} if error else {})))

    def _show(self, r: Result) -> None:
        for o in r.out:
            if isinstance(o, Approval):
                blocks = self._header(o.event_id) + approval_blocks(o)
                ts = self._post(o.event_id, approval_fallback(o), blocks)
                self.cards[o.event_id] = (ts, blocks)
                self.card_tools[o.event_id] = [a["name"] for a in o.actions]
            elif isinstance(o, Say):
                tail = "\n_이 메시지의 스레드에 답해 주세요._" if o.decision == "ask" else ""
                first = o.event_id not in self.root_ts
                text = to_mrkdwn(o.text) + tail
                blocks = (self._header(o.event_id) + sections(text)) if first else (sections(text) if len(text) > 2900 else None)
                self._post(o.event_id, text, blocks)
                self._attach_outputs(o.event_id, o.text)

    def _attach_outputs(self, event_id: str, text: str) -> None:
        """A draft the agent wrote is a path nobody can open from a DM, so its content goes into the thread."""
        root = self.bridge.world.outputs_dir.resolve()
        for path in dict.fromkeys(OUTPUT_RE.findall(text)):
            f = (root / path[len("/outputs/"):]).resolve()
            if f.is_file() and f.is_relative_to(root):
                self._post(event_id, path, sections(f"`{path}`\n\n" + to_mrkdwn(f.read_text(encoding="utf-8"))))

    def _header(self, event_id: str) -> list[dict[str, Any]]:
        ev = self.bridge.events.get(event_id)
        if not ev or event_id in self.root_ts:
            return []
        label = KIND.get(ev["type"], ev["type"])
        return [{"type": "context", "elements": [{"type": "mrkdwn", "text": f"{ev['ts'].replace('T', ' ')} · {label}"}]}]

    def react(self, ts: str | None, name: str) -> None:
        """A reaction on a DM the user wrote; "-name" takes it back off. Reactions decorate a reply and must never
        cost one: a missing scope or setting turns that method off for the rest of the run."""
        method = "reactions_remove" if name.startswith("-") else "reactions_add"
        if not ts or method in self._reactions_off:
            return
        try:
            getattr(self.client, method)(channel=self.channel, timestamp=ts, name=name.lstrip("-"))
        except Exception as e:
            if any(x in str(e) for x in ("missing_scope", "not_enabled")):
                self._reactions_off.add(method)
            if "already_reacted" not in str(e):
                log.warning("Slack reaction skipped: %s", str(e)[:80])

    def handle_dm(self, ts: str, work: Callable[[], bool | None]) -> bool:
        """A DM the user wrote: eyes when seen, an hourglass while ATOM works on it, a check when it is answered,
        a warning when it failed (and a line saying so instead of going quiet). `work` returns False on a failure it reported itself."""
        self.react(ts, "eyes")
        self.react(ts, "hourglass_flowing_sand")
        try:
            ok = work() is not False
        except Exception:
            log.exception("DM %s failed", ts)  # details stay in the log, not in the DM
            self.client.chat_postMessage(channel=self.channel, text="_방금 보낸 말을 처리하다 문제가 생겨 끝내지 못했습니다. 잠시 뒤 한 번만 다시 보내 주세요. 자세한 내용은 실행 로그에 남겼습니다._")
            ok = False
        finally:
            self.react(ts, "-hourglass_flowing_sand")
        self.react(ts, "white_check_mark" if ok else "warning")
        return ok

    # ------------------------------------------------------------------ in
    def on_event(self, ev: dict[str, Any]) -> Result:
        r = self.bridge.handle_event(ev)
        self.show(r)
        try:
            self._after(ev)
        except Exception:  # a template reminder must never cost the event its record
            log.exception("%s: template messages failed", ev["id"])
        return r

    def _after(self, ev: dict[str, Any]) -> None:
        """What the old ATOM sent from templates at fixed points, with no model: the deadline alert (D-7/3/1/0) and
        a progress check-in when the working day starts, the day check-in when it closes. Never while muted."""
        world = self.bridge.world
        if world.muted():
            return
        q = None
        if ev["type"] in ("day.start", "work.start"):
            text = commands.due_alert(world)
            if text:
                self.post_card(text)
            state = commands.state_card(world)
            if state:
                self.post_card(state, [("atom_state_open", "지금 상태 알려 주기", "state")])
            q = commands.progress_question(world)
        elif ev["type"] == "day.end":
            q = commands.day_question(world)
        if not q and not ev["type"].startswith("user."):
            q = commands.block_question(world)
        if q:
            ts = self.client.chat_postMessage(channel=self.channel, text=q["text"].strip("*"), blocks=views.checkin_blocks(q))["ts"]
            self.checkins[ts] = q

    # ------------------------------------------------------------------ restored old-ATOM screens
    def post_card(self, text: str, buttons: list[tuple[str, str, str]] = ()) -> str:
        """A reply to a command: text with buttons. It counts as DM history for the agent's next free-text answer."""
        self.bridge.world.add_dm(text, "atom")
        return self.client.chat_postMessage(channel=self.channel, text=text, blocks=views.card(text, list(buttons)))["ts"]

    def show_memory(self, page: int = 0, ts: str | None = None) -> None:
        blocks = views.memory_blocks(self.bridge.world, page)
        if ts:
            self.client.chat_update(channel=self.channel, ts=ts, text="내 기억", blocks=blocks)
        else:
            self.client.chat_postMessage(channel=self.channel, text="내 기억", blocks=blocks)

    def on_memory_delete(self, value: str, ts: str) -> None:
        page, _, key = value.partition("|")
        item = memory.delete(self.bridge.world, key)
        self.show_memory(int(page or 0), ts)
        self.client.chat_postMessage(channel=self.channel, thread_ts=ts,
                                     text=f"지웠어요: _{item['text']}_" if item else "이미 지웠거나 여기서 지울 수 없는 줄이에요.")

    def export_memory(self) -> None:
        """The whole memory as one markdown file (needs files:write and files:read)."""
        try:
            self.client.files_upload_v2(channel=self.channel, content=memory.export(self.bridge.world), filename="atom-memory.md",
                                        title="ATOM이 기억하는 것", initial_comment="지금까지 기억한 내용 전체예요. 줄을 지우려면 ‘내 기억’에서 지우기를 누르세요.")
        except Exception as e:
            log.warning("memory export failed: %s", str(e)[:120])
            self.client.chat_postMessage(channel=self.channel, text="_파일을 올리지 못했어요. 앱에 files:write, files:read 권한이 있는지 확인해 주세요._")

    def on_checkin(self, value: str, ts: str) -> None:
        q = self.checkins.pop(ts, None)
        reply = commands.answer_checkin(self.bridge.world, value)
        choice = value.rpartition("|")[2]
        label = dict(q["options"]).get(choice, choice) if q else choice
        blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": q["text"]}}] if q else []
        self.client.chat_update(channel=self.channel, ts=ts, text=label,
                                blocks=resolved_blocks(blocks, f"답: {label}") if q else None)
        self.client.chat_postMessage(channel=self.channel, thread_ts=ts, text=reply)
        self.refresh_home()

    def refresh_home(self, start: str | None = None) -> None:
        if not self.home_user:
            return
        self.home_start = start or self.home_start
        try:
            self.client.views_publish(user_id=self.home_user, view=views.home_view(self.bridge.world, self.home_start))
        except Exception as e:  # the Home tab decorates the DM and must never cost a reply
            log.warning("home tab not published: %s", str(e)[:120])

    def on_user_message(self, text: str) -> Result:
        r = self.bridge.message(text)
        self.show(r)
        return r

    def on_approve(self, event_id: str) -> None:
        self._decide(event_id, "approve", "", "✅ 승인함, 실행했습니다")

    def on_reject_click(self, event_id: str, trigger_id: str, channel: str, ts: str) -> None:
        self.client.views_open(trigger_id=trigger_id, view=reject_modal(event_id, channel, ts))

    def on_reject(self, event_id: str, reason: str, scope: str | None = None) -> None:
        # say back how far ATOM will carry this rejection: the scope picked in the window, or read from the reason
        reach = (SCOPE_LABELS.get(scope or "") or rejection_scope(reason)[1]) + " 적용"
        self._decide(event_id, "reject", reason, f"🚫 거절함{': ' + reason if reason else ''} ({reach})", scope)

    def on_edit_click(self, event_id: str, trigger_id: str, channel: str, ts: str) -> None:
        actions = self.bridge.actions.get(event_id)
        if actions and self.bridge.pending.get(event_id):
            self.client.views_open(trigger_id=trigger_id, view=edit_modal(event_id, actions[0], channel, ts))

    def on_edit(self, event_id: str, args: dict[str, str]) -> None:
        self._decide(event_id, "edit", "", "✅ 고쳐서 승인함, 실행했습니다", edited=args)

    def _decide(self, event_id: str, decision: str, message: str, outcome: str, scope: str | None = None,
                edited: dict[str, str] | None = None) -> None:
        r = self.bridge.decide(event_id, decision, message, scope, edited)
        card = self.cards.pop(event_id, None)
        tools = self.card_tools.pop(event_id, [])
        if r is None:
            log.info("%s: nothing waiting for a decision", event_id)
            return
        if card:
            ts, blocks = card
            done = resolved_blocks(blocks, outcome)
            if decision in ("approve", "edit") and {"write_calendar", "send_email", "share_file"} & set(tools):  # each can be taken back
                self.applied[event_id] = (ts, done)
                done = done + undo_blocks(event_id)
            self.client.chat_update(channel=self.channel, ts=ts, text=outcome, blocks=done)
        self.show(r)

    def on_undo(self, event_id: str) -> None:
        got = self.bridge.undo(event_id)
        card = self.applied.pop(event_id, None)
        if got is None:
            self._post(event_id, "_되돌릴 것이 없습니다. 이미 되돌렸거나 이미 지난 칸입니다._")
            return
        parts = []
        if got["plan"] is not None:
            parts.append("하루 배치 캘린더를 이 승인 전으로 돌렸습니다" + (f" (이전 칸 {got['plan']}개 복원)" if got["plan"] else ""))
        if got["mail"]:
            parts.append("메일 보내기를 취소했습니다")
        if got["share"]:
            parts.append("파일 공유를 거뒀습니다")
        if got["late"]:
            parts.append(f"메일은 승인 뒤 {self.bridge.world.SEND_DELAY_MIN}분이 지나 이미 보냈으므로 되돌리지 못했습니다")
        outcome = "되돌림: " + ", ".join(parts)
        if card:
            ts, blocks = card
            self.client.chat_update(channel=self.channel, ts=ts, text=outcome, blocks=resolved_blocks(blocks, outcome))

    def on_thread_reply(self, thread_ts: str, text: str) -> bool:
        """A user message in the thread of an event. True if it answered an open question."""
        event_id = self.event_of_ts.get(thread_ts)
        if not event_id:
            return False
        r = self.bridge.reply(event_id, text)
        self.show(r)
        return r is not None
