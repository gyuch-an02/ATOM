"""Entry point for `langgraph dev`: one user's agent, writing under outputs/live/<user>.

Set PROACTIVE_USER (seo_jiwon or jeong_woojin) and PROACTIVE_MODEL in .env.
"""

import os
from pathlib import Path

from proactive_agent.graph import build_agent
from proactive_agent.world import ROOT, World

_user = os.environ.get("PROACTIVE_USER", "seo_jiwon")
_world = World(_user, Path(os.environ.get("PROACTIVE_RUN_DIR", ROOT / "outputs" / "live" / _user)))
graph = build_agent(_world)
