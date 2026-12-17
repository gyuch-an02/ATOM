"""What ATOM remembers about the user, as lines the user can read and delete (내 기억, 메모 편집, 파일로 받기).

The memory files are markdown under the run's memories/. Each bullet line is one item: its text, then
` | 출처: … | 확인: … | 종류: … | 상태: …`. Daily episodes are a log, not something ATOM decides by, so the
view leaves them out (the file export keeps them). Lines from onboarding are read-only here: the system
prompt is built from the same answers in profile.json, so deleting the line would not change what ATOM does.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from proactive_agent.world import World

NOTES = "## DM에서 말한 선호"  # the section remember_preference writes; 메모 편집 edits the same lines
ORDER = ("preferences.md", "about.md")  # what changes ATOM's decisions most comes first
PAGE = 10


def _files(world: World) -> list[Path]:
    root = world.memories_dir
    files = [p for p in root.rglob("*.md") if p.name != "index.md" and "episodes" not in p.relative_to(root).parts]
    return sorted(files, key=lambda p: (ORDER.index(p.name) if p.name in ORDER else len(ORDER), str(p)))


def key_of(rel: str, line: str) -> str:
    return hashlib.sha1(f"{rel}\n{line}".encode()).hexdigest()[:12]


def items(world: World) -> list[dict[str, Any]]:
    """Every remembered line, newest first within a file."""
    out: list[dict[str, Any]] = []
    for p in _files(world):
        rel = str(p.relative_to(world.memories_dir))
        section = ""
        rows = []
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.startswith("#"):
                section = line.lstrip("#").strip()
            elif line.startswith("- "):
                text, _, meta = line[2:].partition(" | ")
                rows.append({"file": rel, "section": section, "text": text.strip(), "meta": meta.strip(), "line": line,
                             "key": key_of(rel, line), "deletable": "출처: 온보딩" not in meta})
        out += reversed(rows)
    return out


def delete(world: World, key: str) -> dict[str, Any] | None:
    """Remove the line with this key. None when it is gone already or is read-only."""
    item = next((i for i in items(world) if i["key"] == key), None)
    if not item or not item["deletable"]:
        return None
    p = world.memories_dir / item["file"]
    lines = p.read_text(encoding="utf-8").splitlines()
    lines.remove(item["line"])
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return item


def notes(world: World) -> list[dict[str, Any]]:
    """The lines under ## DM에서 말한 선호, oldest first."""
    return [i for i in reversed(items(world)) if i["file"] == "preferences.md" and "## " + i["section"] == NOTES]


def notes_version(world: World) -> str:
    return hashlib.sha256("\n".join(i["line"] for i in notes(world)).encode()).hexdigest()[:16]


def set_notes(world: World, texts: list[str]) -> None:
    """Rewrite ## DM에서 말한 선호 to these texts: a kept text keeps its line and source, a new one is marked as
    written in 메모 편집. Other sections stay as they are."""
    p = world.memories_dir / "preferences.md"
    old = {i["text"]: i["line"] for i in notes(world)}
    new = [old.get(t) or f"- {t} | 출처: 메모 편집 | 확인: {world.today()} | 종류: 직접 말함 | 상태: 확정" for t in texts]
    body = p.read_text(encoding="utf-8").rstrip("\n")
    if NOTES in body:
        start = body.index(NOTES)
        end = body.find("\n## ", start + len(NOTES))
        end = len(body) if end < 0 else end
        body = body[:start].rstrip("\n") + "\n\n" + body[end:].lstrip("\n")
    if new:
        block = NOTES + "\n" + "\n".join(new)
        at = body.find("## 거절 이력")  # before the rejection history, like remember_preference
        body = f"{body[:at].rstrip()}\n\n{block}\n\n{body[at:]}" if at >= 0 else f"{body.rstrip()}\n\n{block}"
    p.write_text(body.strip("\n") + "\n", encoding="utf-8")


def export(world: World) -> str:
    """All memory files, episodes included, as one markdown file."""
    root = world.memories_dir
    parts = [f"<!-- {p.relative_to(root)} -->\n{p.read_text(encoding='utf-8').strip()}" for p in sorted(root.rglob("*.md"))]
    return "\n\n".join(parts) + "\n"
