"""Builds the judging agent with LangChain Deep Agents.

    create_deep_agent(
        model, tools, system_prompt,
        middleware=[EventGateMiddleware, DecisionAuditMiddleware],
        interrupt_on={write_calendar, send_email, share_file},
        backend=CompositeBackend(default=StateBackend, /memories/ and /outputs/ on disk),
        memory=[/memories/index.md, /memories/preferences.md],
    )

`proactive_agent/server.py` is the entry point for `langgraph dev` (Agent Chat UI, LangSmith Studio).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from deepagents import create_deep_agent
from deepagents.backends import CompositeBackend, FilesystemBackend, StateBackend

from .middleware import DecisionAuditMiddleware, EventGateMiddleware
from .prompts import build_system_prompt
from .tools import make_tools
from .world import ROOT, World

APPROVAL = {
    "write_calendar": {"allowed_decisions": ["approve", "edit", "reject"],
                       "description": "캘린더에 쓰는 일은 승인한 뒤에만 실행합니다. 에이전트 전용 '하루 배치' 캘린더에만 씁니다."},
    "send_email": {"allowed_decisions": ["approve", "edit", "reject"],
                   "description": "사용자 이름으로 메일을 보내는 일은 승인한 뒤에만 실행합니다."},
    "share_file": {"allowed_decisions": ["approve", "edit", "reject"],
                   "description": "파일을 다른 사람과 공유하는 일은 승인한 뒤에만 실행합니다."},
}

DEFAULT_MODEL = "google_genai:gemini-4-hydrogen"


def load_model(spec: str | None, world: World) -> Any:
    spec = spec or os.environ.get("PROACTIVE_MODEL", DEFAULT_MODEL)
    if spec == "scripted":
        from .testing.scripted_model import ScriptedTestModel
        world.model_name = "scripted-test-double"
        return ScriptedTestModel(world=world)
    from langchain.chat_models import init_chat_model
    world.model_name = spec
    # Newer Anthropic models refuse a non-default temperature; Gemini 3+ is tuned for its default and may loop below it.
    kwargs = {} if spec.startswith(("anthropic:", "google_genai:")) else {"temperature": 0}
    return init_chat_model(spec, **kwargs)


def build_agent(world: World, model: str | None = None, checkpointer: Any = None) -> Any:
    backend = CompositeBackend(
        default=StateBackend(),
        routes={
            "/memories/": FilesystemBackend(root_dir=world.memories_dir, virtual_mode=True),
            "/outputs/": FilesystemBackend(root_dir=world.outputs_dir, virtual_mode=True),
        },
    )
    return create_deep_agent(
        model=load_model(model, world),
        tools=make_tools(world),
        system_prompt=build_system_prompt(world.profile),
        middleware=[EventGateMiddleware(world), DecisionAuditMiddleware(world)],
        interrupt_on=APPROVAL,
        backend=backend,
        memory=["/memories/index.md", "/memories/about.md", "/memories/preferences.md"],
        checkpointer=checkpointer,
        name="proactive-agent",
    )
