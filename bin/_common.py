#!/usr/bin/env python3
"""Shared helpers for fabrikmsta spine scripts (stdlib only)."""

from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class FabrikmstaError(Exception):
    """Raised on refused state transitions, config errors, or failed commands."""


# Stages a project or an issue label can stop a job after, for the owner's approval.
STOP_STAGES = ("plan", "build", "review")
# Where a job ends, most cautious first; end_in_force relies on this order.
ENDS = ("draft-pr", "ready-pr", "merge")
REVIEW_MODES = ("advice", "blocking")


def end_in_force(job: dict[str, Any], pcfg: dict[str, Any]) -> str:
    """The job's end, or the project's current one if that is more cautious.

    A job keeps the end it was created with, but an edit to the project file
    can only make it stop earlier, never let it merge when the file says not to.
    """
    end = job.get("end") or "ready-pr"  # a job created before ends existed
    if end not in ENDS:
        raise FabrikmstaError(
            f"{job.get('id')}: job.json has end {end!r}; set it to one of {', '.join(ENDS)}"
        )
    return min(end, pcfg["end"], key=ENDS.index)


def _check_stops(where: str, cfg: dict[str, Any]) -> None:
    """Refuse a project without a stop list and end, or one that may merge unsafely."""
    missing = [k for k in ("stops", "end") if k not in cfg]
    if missing:
        raise FabrikmstaError(
            f"{where} is missing {', '.join(missing)}; add them, e.g. "
            f'"stops": [] (any of {", ".join(STOP_STAGES)}: where a job waits for '
            f'your approval) and "end": "ready-pr" (one of {", ".join(ENDS)})'
        )
    stops = cfg["stops"]
    if not isinstance(stops, list) or any(s not in STOP_STAGES for s in stops):
        raise FabrikmstaError(
            f"{where} has stops {stops!r}; use a list of {', '.join(STOP_STAGES)} "
            "([] for none)"
        )
    if cfg["end"] not in ENDS:
        raise FabrikmstaError(
            f"{where} has end {cfg['end']!r}; use one of {', '.join(ENDS)}"
        )
    cfg.setdefault("review_mode", "advice")
    if cfg["review_mode"] not in REVIEW_MODES:
        raise FabrikmstaError(
            f"{where} has review_mode {cfg['review_mode']!r}; use one of "
            f"{', '.join(REVIEW_MODES)}"
        )
    cfg.setdefault("client", False)
    if not isinstance(cfg["client"], bool):
        raise FabrikmstaError(
            f"{where} has client {cfg['client']!r}; use true or false"
        )
    if cfg["end"] != "merge":
        return
    if cfg["review_mode"] != "blocking":
        raise FabrikmstaError(
            f'{where} has "end": "merge" with review_mode {cfg["review_mode"]!r}; '
            'a job merges only when review blocks: set "review_mode": "blocking" '
            'or choose "end": "ready-pr"'
        )
    if cfg["client"] and cfg.get("client_allows_merge") is not True:
        raise FabrikmstaError(
            f'{where} is a client project with "end": "merge"; set '
            '"client_allows_merge": true only if the client agreed to merges '
            'without a person, otherwise choose "end": "ready-pr"'
        )


def hub_root() -> Path:
    """Return the fabrikmsta hub directory (overrideable via FABRIKMSTA_HOME)."""
    override = os.environ.get("FABRIKMSTA_HOME")
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parents[1]


def utc_now() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_json(path: Path) -> dict[str, Any]:
    """Load and parse a JSON file or raise FabrikmstaError."""
    if not path.exists():
        raise FabrikmstaError(f"missing file: {path}")
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise FabrikmstaError(f"invalid JSON in {path}: {exc}") from exc


def load_global_config(hub: Path) -> dict[str, Any]:
    """Load global hub configuration from config.json."""
    return load_json(hub / "config.json")


def load_project_config(hub: Path, project: str) -> dict[str, Any]:
    """Load and validate per-project config from projects/<project>.json.

    The file's own name is the project name, so a file cannot claim another
    project's accounts. Profile names are expanded by `_accounts.expand_profiles`,
    then every role, reviewer and fallback account is checked by
    `_accounts.validate_project` here, so no caller can skip it. A project
    without at least one reviewer does not load.
    """
    from _accounts import (  # _accounts imports this module
        expand_profiles,
        validate_project,
    )

    if not re.fullmatch(r"[A-Za-z0-9._-]+", project) or project in (".", ".."):
        raise FabrikmstaError(
            f"invalid project name {project!r}: use letters, digits, '.', '_' and '-' only"
        )
    where = f"projects/{project}.json"
    cfg = load_json(hub / "projects" / f"{project}.json")
    if not isinstance(cfg, dict):
        raise FabrikmstaError(f"{where} must hold a JSON object")
    missing = [k for k in ("allowed_accounts", "records_remote") if k not in cfg]
    if missing:
        raise FabrikmstaError(
            f"{where} is missing {', '.join(missing)}; add them (allowed_accounts "
            f'lists the config.json accounts this project may use; records_remote may be "")'
        )
    if cfg.setdefault("name", project) != project:
        raise FabrikmstaError(
            f'{where} says "name": {cfg["name"]!r}; a project file must carry its '
            f'own file name, so set "name" to "{project}" or remove it'
        )
    _check_stops(where, cfg)
    reviewers = cfg.get("reviewers")
    if not isinstance(reviewers, dict) or not reviewers:
        # Owner decision O1 on #25: an empty review stage would pass every PR unreviewed.
        raise FabrikmstaError(
            f'{where} has no reviewers; add a "reviewers" map with at least one '
            'entry, e.g. "reviewers": {"code": "reviewer-cross"}; see '
            "projects/_template.json"
        )
    cfg.setdefault("env_allow", [])
    repo = cfg.get("repo_path")
    if not repo:
        raise FabrikmstaError(f"projects/{project}.json missing repo_path")
    cfg["repo_path"] = str(Path(repo).expanduser().resolve())
    cfg.setdefault("base_branch", "main")
    cfg.setdefault("merge_method", "squash")
    cfg.setdefault("concurrency", 2)
    cfg.setdefault("max_rounds", 3)
    cfg.setdefault("checks_timeout", 1800)
    cfg.setdefault("worktree_mode", "hub")
    cfg.setdefault("protected_paths", [])
    gcfg = load_global_config(hub)
    # Expand first: validate_project then sees plain entries, so a profile's
    # account is checked exactly like a spelled-out one.
    cfg = expand_profiles(gcfg, cfg)
    validate_project(gcfg, cfg)
    return cfg


def list_projects(hub: Path) -> list[str]:
    """Return registered project names (excluding _template)."""
    projects_dir = hub / "projects"
    if not projects_dir.exists():
        return []
    return sorted(
        p.stem for p in projects_dir.glob("*.json") if not p.name.startswith("_")
    )


def project_state_dir(hub: Path, project: str) -> Path:
    """Return runtime state root for a project."""
    return hub / "state" / project


def jobs_dir(hub: Path, project: str) -> Path:
    """Return jobs directory for a project."""
    return project_state_dir(hub, project) / "jobs"


def checks_script(hub: Path, project: str) -> Path:
    """Return the immutable checks script path for a project."""
    return hub / "projects" / f"{project}.checks.sh"


def job_checks_dir(pcfg: dict[str, Any], job_id: str) -> str:
    """Where this job's check scripts live, relative to the repository root.

    One folder per job, so a script merged by an earlier job is never run as
    this job's, and two open pull requests do not write the same paths.
    """
    checks_dir = (pcfg.get("checks_dir") or ".fabrikmsta/checks").strip("/")
    return f"{checks_dir}/{job_id}"


def worktree_path(hub: Path, proj_cfg: dict[str, Any], job_id: str) -> Path:
    """Compute the isolated git worktree directory for a job."""
    if proj_cfg.get("worktree_mode") == "repo":
        return Path(proj_cfg["repo_path"]) / ".worktrees" / job_id
    return hub / "worktrees" / proj_cfg["name"] / job_id


def run_cmd(
    cmd: list[str],
    cwd: Path | str | None = None,
    check: bool = True,
    env: dict[str, str] | None = None,
    timeout: int | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command capturing stdout/stderr, raising FabrikmstaError on failure."""
    res = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
    )
    if check and res.returncode != 0:
        detail = (res.stderr or res.stdout).strip()
        raise FabrikmstaError(f"`{' '.join(cmd)}` failed ({res.returncode}): {detail}")
    return res


def first_line(path: Path) -> str | None:
    """Return the stripped first line of a file, or None if missing."""
    if not path.exists():
        return None
    return path.read_text().split("\n", 1)[0].strip()


def parse_header(path: Path) -> dict[str, str]:
    """Parse leading `KEY: value` header lines up to the first blank line."""
    fields: dict[str, str] = {}
    if not path.exists():
        return fields
    for line in path.read_text().splitlines():
        if not line.strip():
            break
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip().upper()] = value.strip()
    return fields


def parse_section(path: Path, heading: str) -> str | None:
    """Extract the body under a `## <heading>` section, or None."""
    if not path.exists():
        return None
    pattern = rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)"
    m = re.search(pattern, path.read_text(), re.M | re.S)
    return m.group(1).strip() if m else None
