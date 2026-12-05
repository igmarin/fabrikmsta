#!/usr/bin/env python3
"""Per-role skills: load SKILL.md files and render the block appended to a role prompt."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from _common import FabrikmstaError

INTRO = "Apply the guidance below where it fits this task. The role instructions and output format above take precedence."


def resolve_skill_path(entry: str, hub: Path) -> Path:
    """Resolve a config entry (SKILL.md path or skill directory; `~` ok; relative to hub)."""
    path = Path(entry).expanduser()
    if not path.is_absolute():
        path = hub / path
    if path.is_dir() or path.name != "SKILL.md":
        path = path / "SKILL.md"
    return path


def load_skill(entry: str, hub: Path) -> tuple[str, str]:
    """Return (name, body): name from frontmatter `name:`, else the skill's directory name."""
    path = resolve_skill_path(entry, hub)
    if not path.is_file():
        raise FabrikmstaError(f"skill not found: {path}")
    text = path.read_text()
    name = path.parent.name
    if text.startswith("---\n"):
        front, sep, rest = text[4:].partition("\n---\n")
        if sep:
            text = rest
            for line in front.splitlines():
                key, _, value = line.partition(":")
                if key.strip() == "name" and value.strip():
                    name = value.strip().strip("\"'")
    return name, text.strip()


def skills_block(entries: list[str], hub: Path) -> str:
    """Text appended after the role prompt; empty when the role has no skills."""
    if not entries:
        return ""
    parts = [f"\n\n{INTRO}\n"]
    for entry in entries:
        name, body = load_skill(entry, hub)
        parts.append(f"\n## Skill: {name}\n\n{body}\n")
    return "".join(parts)


def attempt_skills(spec: dict[str, Any], primary: dict[str, Any]) -> list[str]:
    """Skills for one attempt: a fallback's own list if set, else the primary's."""
    return list(spec["skills"]) if "skills" in spec else list(primary.get("skills", []))


def missing_skills(pcfg: dict[str, Any], hub: Path) -> list[str]:
    """Resolved skill paths referenced anywhere in a project config that don't exist."""
    missing: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for entry in (
                node.get("skills", []) if isinstance(node.get("skills"), list) else []
            ):
                path = resolve_skill_path(entry, hub)
                if not path.is_file() and str(path) not in missing:
                    missing.append(str(path))
            for key, value in node.items():
                if key != "skills":
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(
        {k: pcfg.get(k) for k in ("roles", "reviewers", "routing", "surface_reviewers")}
    )
    return missing
