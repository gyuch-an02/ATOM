"""The Slack surface with a fake Slack client and the scripted test double (no network, no keys)."""

import json
from pathlib import Path

import pytest

from proactive_agent.world import ROOT, World
from slack_app.bridge import Approval, Bridge, Say
from slack_app.surface import Surface

EVENTS = {e["id"]: e for e in (json.loads(l) for l in open(ROOT / "data" / "scenarios" / "two_days.jsonl", encoding="utf-8") if l.strip())}


class FakeSlack:
    def __init__(self):
        self.posts, self.updates, self.views = [], [], []

    def chat_postMessage(self, **kw):
        ts = f"{1000 + len(self.posts)}.000"
        self.posts.append(dict(kw, ts=ts))
        return {"ts": ts}

    def chat_update(self, **kw):
        self.updates.append(kw)
        return {"ok": True}

    def views_open(self, **kw):
        self.views.append(kw)
        return {"ok": True}

    def reactions_add(self, **kw):
        self.reactions = getattr(self, "reactions", []) + [("add", kw["timestamp"])]
        return {"ok": True}

    def reactions_remove(self, **kw):
        self.reactions = getattr(self, "reactions", []) + [("remove", kw["timestamp"])]
        return {"ok": True}


def make(tmp_path: Path, user: str = "seo_jiwon"):
    bridge = Bridge(World(user, tmp_path / user), "scripted")
    slack = FakeSlack()
    return bridge, slack, Surface(bridge, slack, "D1")


def play(surface: Surface, upto: str) -> None:
    """Feed events in order up to `upto`, approving along the way as the scenario does."""
    for ev in EVENTS.values():
        if ev["type"] == "user.decision":
            if ev["payload"]["decision"] == "approve":
                surface.on_approve(ev["reply_to"])
            else:
                surface.on_reject(ev["reply_to"], ev["payload"].get("message", ""))
        elif ev["type"] == "user.reply":
            surface.on_thread_reply(surface.root_ts.get(ev["reply_to"], ""), ev["payload"]["text"])
        else:
            surface.on_event(ev)
        if ev["id"] == upto:
            return


def test_day_plan_asks_for_approval_then_runs(tmp_path):
    bridge, slack, surface = make(tmp_path)
    r = surface.on_event(EVENTS["e01"])
    assert isinstance(r.out[0], Approval) and r.out[0].actions[0]["name"] == "write_calendar"
    card = slack.posts[0]
    assert card["channel"] == "D1" and "thread_ts" not in card
    assert [e["action_id"] for b in card["blocks"] if b["type"] == "actions" for e in b["elements"]] == ["atom_approve", "atom_reject"]
    assert not bridge.world.calendar()["day-plan"]  # nothing written before approval

    surface.on_approve("e01")
    assert bridge.world.calendar()["day-plan"]
    assert slack.updates and all(e["action_id"] == "atom_undo" for b in slack.updates[0]["blocks"] if b["type"] == "actions"
                                 for e in b["elements"])  # 승인 / 거절 are gone, only 되돌리기 is left
    assert slack.posts[-1]["thread_ts"] == card["ts"]  # the result goes into the card's thread
    assert bridge.world.final_log()["e01"]["approval"] == "approved"
    surface.on_approve("e01")  # a second press does nothing
    assert len(slack.updates) == 1


def test_silent_and_hold_post_nothing(tmp_path):
    _, slack, surface = make(tmp_path)
    play(surface, "e02")
    n = len(slack.posts)
    r = surface.on_event(EVENTS["e03"])  # timestamp-only re-collection
    assert r.decision == "silent" and r.gate == "prefilter" and len(slack.posts) == n


def test_question_is_answered_in_its_thread(tmp_path):
    bridge, slack, surface = make(tmp_path)
    play(surface, "e03")
    r = surface.on_event(EVENTS["e04"])
    assert r.decision == "ask" and isinstance(r.out[0], Say)
    question = slack.posts[-1]
    n = len(slack.posts)
    assert surface.on_thread_reply(question["ts"], EVENTS["e05"]["payload"]["text"])
    assert len(slack.posts) > n and slack.posts[-1]["thread_ts"] == question["ts"]
    assert not surface.on_thread_reply("9999.000", "아무 말")  # not a thread of an event


def test_other_persona_stays_silent_on_the_same_stall(tmp_path):
    bridge, slack, surface = make(tmp_path, "jeong_woojin")
    play(surface, "e03")
    n = len(slack.posts)
    r = surface.on_event(EVENTS["e04"])
    assert r.decision == "silent" and len(slack.posts) == n
    assert bridge.reply("e04", "1번이요") is None  # no open question to answer


def test_reject_with_reason_is_remembered_and_nothing_is_sent(tmp_path):
    bridge, slack, surface = make(tmp_path)
    play(surface, "e05")
    r = surface.on_event(EVENTS["e06"])
    assert r.out[0].actions[0]["name"] == "send_email"
    surface.on_reject_click("e06", "trig", "D1", slack.posts[-1]["ts"])
    assert slack.views[0]["view"]["callback_id"] == "atom_reject_reason"
    surface.on_reject("e06", "답장은 제가 직접 쓸게요")
    assert bridge.world.final_log()["e06"]["approval"] == "rejected"
    assert not bridge.world.outbox_path.exists()
    assert "답장은 제가 직접 쓸게요" in (bridge.world.memories_dir / "preferences.md").read_text(encoding="utf-8")
    assert "거절함" in slack.updates[-1]["text"]


@pytest.mark.parametrize("user", ["seo_jiwon", "jeong_woojin"])
def test_slack_run_matches_expected_decisions(tmp_path, user):
    """The whole scenario through the Slack surface gives the same decisions as the replay labels."""
    bridge, _, surface = make(tmp_path, user)
    play(surface, "e14")
    final = bridge.world.final_log()
    labels = [json.loads(l) for l in open(ROOT / "data" / "expected" / f"{user}_labels.jsonl", encoding="utf-8") if l.strip()]
    for lab in labels:
        if lab.get("decision") == "skip":
            continue
        ev = EVENTS[lab["event_id"]]
        # a reply typed in Slack has no scenario id; the bridge names it <event it answers>r<n>
        got = final[f'{ev["reply_to"]}r1' if ev["type"] == "user.reply" else ev["id"]]
        assert (got["decision"], got["approval"]) == (lab["decision"], lab.get("approval", "none")), lab["event_id"]
