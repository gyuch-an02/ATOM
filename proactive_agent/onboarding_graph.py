"""Onboarding as a chat: ATOM asks the questions one at a time and writes the profile at the end.

Registered as assistant `onboarding` in langgraph.json, so `langgraph dev` serves it beside the
judging agent and Agent Chat UI can open it (NEXT_PUBLIC_ASSISTANT_ID=onboarding). It needs no
model and no API key: every turn checks the reply against the question, stores it and asks the
next one, and the last turn scores the answers and saves

    data/users/<user>/onboarding.json   the answers
    data/users/<user>/profile.json      what the judging agent reads
    data/users/<user>/state_map.json    a starting focus/fatigue map, if the user has none
    data/users/<user>/memories/         the voice line in preferences.md

<user> is `configurable.user_id`, else PROACTIVE_ONBOARD_USER, else `me`. The sample personas
are never overwritten. To run the judging agent for the new user, set PROACTIVE_USER to it.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from proactive_agent.onboarding import PERSONAS, USERS, Session, summary_text, write_user


class OnboardingState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    step: int
    values: dict[str, Any]
    profile_path: str


def _text(message: AnyMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return " ".join(b.get("text", "") for b in content if isinstance(b, dict))


def make_graph(users_root: Path | str | None = None, user_id: str | None = None, checkpointer: Any = None) -> Any:
    root = Path(users_root or os.environ.get("PROACTIVE_USERS_DIR", USERS))

    def turn(state: OnboardingState, config: RunnableConfig) -> dict[str, Any]:
        uid = (config.get("configurable") or {}).get("user_id") or user_id or os.environ.get("PROACTIVE_ONBOARD_USER", "me")
        if uid in PERSONAS:
            return {"messages": [AIMessage(content=f"{uid}는 예시 페르소나라 덮어쓰지 않습니다. 다른 사용자 이름으로 시작해 주세요.")]}
        session = Session(step=state.get("step", -1), values=dict(state.get("values") or {}))
        last = (state.get("messages") or [None])[-1]
        reply, finished = session.answer(_text(last) if isinstance(last, HumanMessage) else "")
        update: dict[str, Any] = {"step": session.step, "values": session.values}
        if finished:
            profile = write_user(session.record(uid), root)
            reply = summary_text(profile)
            update["profile_path"] = str(root / uid / "profile.json")
        update["messages"] = [AIMessage(content=reply)]
        return update

    g = StateGraph(OnboardingState)
    g.add_node("turn", turn)
    g.add_edge(START, "turn")
    g.add_edge("turn", END)
    return g.compile(checkpointer=checkpointer, name="atom-onboarding")


graph = make_graph()
