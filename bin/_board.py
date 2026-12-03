#!/usr/bin/env python3
"""Board data for `fabrikmsta serve`: turns hub files into the /api/state payload."""

from __future__ import annotations

import json
import os
import posixpath
import subprocess
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Any

from _common import FabrikmstaError, first_line, jobs_dir, list_projects, load_project_config, parse_section

STAGE_ROLE = {"intake": "intake", "spec": "spec", "build": "build", "approve": "approver"}
ALLOWED_EXACT = {"/", "/dashboard.html", "/api/state"}


def is_alive(pid: int, marker: str = "fabrikmsta") -> bool:
    """True if `pid` runs and its command line contains `marker` (guards against pid reuse)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass  # exists, owned by someone else; the command-line check decides
    except OSError:
        return False
    res = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True)
    return res.returncode == 0 and marker in res.stdout


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _epoch(ts: str) -> float:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def _engine(spec: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(spec, dict) or "provider" not in spec:
        return None
    return {"provider": spec["provider"], "model": spec.get("model"), "effort": spec.get("effort")}


def _first_line_of_section(path: Path, heading: str) -> str | None:
    body = parse_section(path, heading)
    if not body:
        return None
    for line in body.splitlines():
        line = line.strip()
        if line:
            return line[2:].strip() if line.startswith("- ") else line
    return None


def _stage_started(hub: Path, project: str, job: dict[str, Any]) -> str | None:
    events = hub / "state" / project / "events.jsonl"
    last: str | None = None
    try:
        lines = events.read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if (isinstance(ev, dict) and ev.get("event") == "stage_start"
                and ev.get("job") == job["id"] and ev.get("stage") == job["stage"]):
            last = ev.get("ts")
    return last


def _last_error(job_dir: Path, job: dict[str, Any], since: str | None) -> dict[str, str] | None:
    newest: tuple[float, dict[str, str]] | None = None
    since_epoch = _epoch(since) if since else None
    for tel in job_dir.glob(f"logs/{job['stage']}*-r{job['round']}.json"):
        data = _read_json(tel)
        if not data or not data.get("exit_code"):
            continue
        mtime = tel.stat().st_mtime
        if since_epoch is not None and mtime < since_epoch:
            continue
        err = {"stage": job["stage"], "error": data.get("error") or f"exit {data['exit_code']}"}
        if newest is None or mtime > newest[0]:
            newest = (mtime, err)
    return newest[1] if newest else None


def _waiting_reason(job_dir: Path, stage: str) -> str | None:
    if stage == "needs-info":
        return _first_line_of_section(job_dir / "intake.md", "Questions")
    if stage == "needs-human":
        decision = job_dir / "decision.md"
        reason = _first_line_of_section(decision, "For the Human") or _first_line_of_section(decision, "Why")
        if reason:
            return reason
        if first_line(job_dir / "build.md") == "STATUS: BLOCKED":
            build = job_dir / "build.md"
            return _first_line_of_section(build, "Blocked") or _first_line_of_section(build, "Summary")
    return None


def _review_status(job_dir: Path, job: dict[str, Any]) -> dict[str, str]:
    status: dict[str, str] = {}
    for reviewer in (job.get("agents") or {}).get("reviewers", {}):
        head = first_line(job_dir / f"round-{job['round']}" / f"review-{reviewer}.md") or ""
        verdict = head.partition("VERDICT:")[2].strip()
        status[reviewer] = verdict if verdict in {"PASS", "CHANGES"} else "running"
    return status


def job_view(hub: Path, project: str, pcfg: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
    """job.json plus what the board needs: liveness, timing, engine, error, waiting reason."""
    job_dir = jobs_dir(hub, project) / job["id"]
    running_file = _read_json(job_dir / "running.json")
    running = bool(running_file and isinstance(running_file.get("pid"), int) and is_alive(running_file["pid"]))
    started = running_file.get("started") if running and running_file else _stage_started(hub, project, job)

    stage = job["stage"]
    if running and running_file and running_file.get("engine"):
        engine: Any = _engine(running_file["engine"])
    elif stage == "review":
        engine = {r: _engine(s) for r, s in ((job.get("agents") or {}).get("reviewers") or {}).items()}
    elif stage in STAGE_ROLE:
        engine = _engine((pcfg.get("roles") or {}).get(STAGE_ROLE[stage]))
    else:
        engine = None

    return {
        **job,
        "running": running,
        "stage_started": started,
        "current_engine": engine,
        "last_error": None if running else _last_error(job_dir, job, started),
        "waiting_reason": _waiting_reason(job_dir, stage),
        "review_status": _review_status(job_dir, job),
    }


def _skill_name(entry: str) -> str:
    path = Path(entry).expanduser()
    return path.parent.name if path.name == "SKILL.md" else path.name


def _role_row(role: str, spec: dict[str, Any]) -> dict[str, Any]:
    return {
        "role": role,
        "provider": spec.get("provider"),
        "model": spec.get("model"),
        "effort": spec.get("effort"),
        "fallback": [f.get("model") for f in spec.get("fallback", []) if isinstance(f, dict)],
        "skills": [_skill_name(s) for s in spec.get("skills", [])],
    }


def roles_summary(pcfg: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per role, per routing risk, and per surface reviewer, for the roles panel."""
    rows = [_role_row(r, spec) for r in ("intake", "spec", "build", "approver")
            if isinstance(spec := (pcfg.get("roles") or {}).get(r), dict)]
    for risk, reviewers in (pcfg.get("routing") or {}).items():
        for name, spec in (reviewers or {}).items():
            rows.append(_role_row(f"review:{risk}" if name == "code" else f"review:{risk}:{name}", spec))
    for surface, reviewers in (pcfg.get("surface_reviewers") or {}).items():
        for name, spec in (reviewers or {}).items():
            rows.append(_role_row(f"{surface}→{name}", spec))
    return rows


def build_state(hub: Path) -> dict[str, Any]:
    """The /api/state payload for every registered project."""
    projects: dict[str, Any] = {}
    for project in list_projects(hub):
        try:
            pcfg = load_project_config(hub, project)
        except FabrikmstaError as exc:
            projects[project] = {"error": str(exc), "jobs": [], "roles": [], "concurrency": 0, "running_count": 0}
            continue
        views = []
        pdir = jobs_dir(hub, project)
        for jd in sorted(pdir.iterdir()) if pdir.exists() else []:
            job = _read_json(jd / "job.json")
            if job and "id" in job and "stage" in job:
                views.append(job_view(hub, project, pcfg, job))
        projects[project] = {
            "concurrency": int(pcfg.get("concurrency", 0)),
            "running_count": sum(1 for v in views if v["running"]),
            "roles": roles_summary(pcfg),
            "jobs": views,
        }
    return {"projects": projects}


def serve_path_allowed(url_path: str) -> bool:
    """Only the board, the API, and job state are served; nothing else in the hub."""
    path = posixpath.normpath(urllib.parse.unquote(url_path.split("?", 1)[0]))
    return path in ALLOWED_EXACT or path.startswith("/state/")
