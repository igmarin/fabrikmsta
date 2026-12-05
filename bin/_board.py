#!/usr/bin/env python3
"""Board data for `fabrikmsta serve`: turns hub files into the /api/state payload."""

from __future__ import annotations

import json
import os
import posixpath
import re
import subprocess
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from _common import (
    FabrikmstaError,
    first_line,
    jobs_dir,
    list_projects,
    load_global_config,
    load_project_config,
    parse_section,
)

STAGE_ROLE = {
    "intake": "intake",
    "spec": "spec",
    "build": "build",
    "approve": "approver",
}
WAITING = {"needs-info", "needs-human"}
# Stages where the job waits for the owner (bin/job WAITING minus nothing: it stops there).
OWNER_STAGES = {"needs-info", "needs-human", "ready", "paused"}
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
    res = subprocess.run(
        ["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True
    )
    return res.returncode == 0 and marker in res.stdout


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _epoch(ts: str) -> float:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def _provider(accounts: dict[str, Any], name: Any) -> str | None:
    account = accounts.get(name) if isinstance(name, str) else None
    return account.get("provider") if isinstance(account, dict) else None


def _engine(
    spec: dict[str, Any] | None, accounts: dict[str, Any]
) -> dict[str, Any] | None:
    if not isinstance(spec, dict) or "account" not in spec:
        return None
    return {
        "account": spec["account"],
        "provider": _provider(accounts, spec["account"]),
        "model": spec.get("model"),
        "effort": spec.get("effort"),
    }


def _first_line_of_section(path: Path, heading: str) -> str | None:
    body = parse_section(path, heading)
    if not body:
        return None
    for line in body.splitlines():
        line = line.strip()
        if line:
            return line[2:].strip() if line.startswith("- ") else line
    return None


def _stage_events(
    hub: Path, project: str, job: dict[str, Any]
) -> tuple[str | None, str | None]:
    """(ts of the last stage_start for the job's stage, detail of the last error event after it)."""
    started: str | None = None
    error: str | None = None
    try:
        lines = (hub / "state" / project / "events.jsonl").read_text().splitlines()
    except OSError:
        return None, None
    for line in lines:
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if (
            not isinstance(ev, dict)
            or ev.get("job") != job["id"]
            or ev.get("stage") != job["stage"]
        ):
            continue
        if ev.get("event") == "stage_start":
            started, error = ev.get("ts"), None
        elif ev.get("event") == "error":
            error = str(ev.get("detail") or "error")
    return started, error


def _last_error(
    job_dir: Path, job: dict[str, Any], since: str | None, event_error: str | None
) -> dict[str, str] | None:
    newest: tuple[float, dict[str, str]] | None = None
    since_epoch = _epoch(since) if since else None
    for tel in job_dir.glob(f"logs/{job['stage']}*-r{job['round']}.json"):
        data = _read_json(tel)
        if not data or not data.get("exit_code"):
            continue
        mtime = tel.stat().st_mtime
        if since_epoch is not None and mtime < since_epoch:
            continue
        err = {
            "stage": job["stage"],
            "error": data.get("error") or f"exit {data['exit_code']}",
        }
        if newest is None or mtime > newest[0]:
            newest = (mtime, err)
    if newest:
        return newest[1]
    if event_error:  # failures with no failing telemetry: missing skill, bad output header, gate error, git/gh
        return {
            "stage": job["stage"],
            "error": (event_error.strip().splitlines() or ["error"])[0],
        }
    return None


def _waiting_reason(job_dir: Path, stage: str) -> str | None:
    if stage == "needs-info":
        return _first_line_of_section(job_dir / "intake.md", "Questions")
    if stage == "needs-human":
        decision = job_dir / "decision.md"
        reason = _first_line_of_section(
            decision, "For the Human"
        ) or _first_line_of_section(decision, "Why")
        if reason:
            return reason
        if first_line(job_dir / "build.md") == "STATUS: BLOCKED":
            build = job_dir / "build.md"
            return _first_line_of_section(build, "Blocked") or _first_line_of_section(
                build, "Summary"
            )
    return None


def _review_status(
    job_dir: Path, job: dict[str, Any], reviewers: Any
) -> dict[str, str]:
    status: dict[str, str] = {}
    for reviewer in reviewers if isinstance(reviewers, dict) else {}:
        head = (
            first_line(job_dir / f"round-{job['round']}" / f"review-{reviewer}.md")
            or ""
        )
        verdict = head.partition("VERDICT:")[2].strip()
        status[reviewer] = verdict if verdict in {"PASS", "CHANGES"} else "pending"
    return status


def _last_account(job: dict[str, Any]) -> str | None:
    attempts = job.get("attempts")
    last = attempts[-1] if isinstance(attempts, list) and attempts else None
    account = last.get("account") if isinstance(last, dict) else None
    return account if isinstance(account, str) else None


def _criteria_passing(job_dir: Path) -> str | None:
    """ "n/m" from the newest round's evidence.json, or None if absent or malformed.

    Only `exit_status` is read. A row passes on the integer 0; a bool, string or
    missing key is malformed (False == 0 in Python, so bool is checked first).
    """
    rounds = [
        (int(m.group(1)), p)
        for p in job_dir.glob("round-*/evidence.json")
        if (m := re.fullmatch(r"round-(\d+)", p.parent.name))
    ]
    if not rounds:
        return None
    try:
        rows = json.loads(max(rounds)[1].read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(rows, list) or not rows:
        return None
    passed = 0
    for row in rows:
        if not isinstance(row, dict) or "exit_status" not in row:
            return None
        code = row["exit_status"]
        if code is not None and (isinstance(code, bool) or not isinstance(code, int)):
            return None
        passed += code == 0
    return f"{passed}/{len(rows)}"


def _waiting_since(job: dict[str, Any]) -> str | None:
    """When the job started waiting for the owner (bin/job stamps `ended` on entry)."""
    ended = job.get("ended")
    if job["stage"] not in OWNER_STAGES or not isinstance(ended, str):
        return None
    try:
        _epoch(ended)
    except ValueError:
        return None
    return ended


def job_view(
    hub: Path,
    project: str,
    pcfg: dict[str, Any],
    job: dict[str, Any],
    accounts: dict[str, Any],
) -> dict[str, Any]:
    """job.json plus what the board needs: liveness, timing, engine, error, waiting reason.

    `accounts` is config.json "accounts", only to show each account's provider.
    """
    job_dir = jobs_dir(hub, project) / job["id"]
    running_file = _read_json(job_dir / "running.json")
    running = bool(
        running_file
        and isinstance(running_file.get("pid"), int)
        and is_alive(running_file["pid"])
    )
    stage = job["stage"]
    event_started, event_error = _stage_events(hub, project, job)
    started = running_file.get("started") if running and running_file else event_started
    if (
        not started and stage in WAITING
    ):  # no stage_start is logged for waiting stages; bin/job writes job.json on entry
        mtime = (job_dir / "job.json").stat().st_mtime
        started = datetime.fromtimestamp(mtime, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    reviewers = pcfg.get("reviewers") or {}
    if stage == "review":
        engine: Any = {r: _engine(s, accounts) for r, s in reviewers.items()}
    elif running and running_file and running_file.get("engine"):
        engine = _engine(running_file["engine"], accounts)
    elif stage in STAGE_ROLE:
        engine = _engine((pcfg.get("roles") or {}).get(STAGE_ROLE[stage]), accounts)
    else:
        engine = None

    return {
        **job,
        "running": running,
        "stage_started": started,
        "current_engine": engine,
        "last_error": None
        if running
        else _last_error(job_dir, job, started, event_error),
        "waiting_reason": _waiting_reason(job_dir, stage),
        "stop_reason": job["stop_reason"]
        if isinstance(job.get("stop_reason"), str)
        else None,
        "account": _last_account(job),
        "criteria_passing": _criteria_passing(job_dir),
        "waiting_since": _waiting_since(job),
        "review_status": _review_status(job_dir, job, reviewers),
    }


def _skill_name(entry: str) -> str:
    path = Path(entry).expanduser()
    return path.parent.name if path.name == "SKILL.md" else path.name


def _role_row(
    role: str, spec: dict[str, Any], accounts: dict[str, Any], profile: str | None
) -> dict[str, Any]:
    return {
        "role": role,
        "account": spec.get("account"),
        "provider": _provider(accounts, spec.get("account")),
        "model": spec.get("model"),
        "effort": spec.get("effort"),
        "profile": profile,
        "fallback": [
            f.get("model") for f in spec.get("fallback", []) if isinstance(f, dict)
        ],
        "skills": [_skill_name(s) for s in spec.get("skills", [])],
    }


def roles_summary(
    pcfg: dict[str, Any], accounts: dict[str, Any]
) -> list[dict[str, Any]]:
    """One row per role, per routing risk, and per surface reviewer, for the roles panel.

    `accounts` is config.json "accounts", used to show each account's provider.
    Entries are already expanded by the loader; `pcfg["profiles_used"]` says
    which of them came from a profile, by path.
    """
    used = pcfg.get("profiles_used") or {}
    rows = [
        _role_row(r, spec, accounts, used.get(f"roles.{r}"))
        for r in ("intake", "spec", "build", "approver")
        if isinstance(spec := (pcfg.get("roles") or {}).get(r), dict)
    ]
    rows += [
        _role_row(f"review:{name}", spec, accounts, used.get(f"reviewers.{name}"))
        for name, spec in (pcfg.get("reviewers") or {}).items()
        if isinstance(spec, dict)
    ]
    for risk, reviewers in (pcfg.get("routing") or {}).items():
        for name, spec in (reviewers or {}).items():
            rows.append(
                _role_row(
                    f"review:{risk}" if name == "code" else f"review:{risk}:{name}",
                    spec,
                    accounts,
                    used.get(f"routing.{risk}.{name}"),
                )
            )
    for surface, reviewers in (pcfg.get("surface_reviewers") or {}).items():
        for name, spec in (reviewers or {}).items():
            rows.append(
                _role_row(
                    f"{surface}→{name}",
                    spec,
                    accounts,
                    used.get(f"surface_reviewers.{surface}.{name}"),
                )
            )
    return rows


def _waiting_list(projects: dict[str, Any]) -> list[dict[str, Any]]:
    """Jobs waiting for the owner across projects, oldest first; no timestamp sorts last."""
    rows = [
        {
            "project": name,
            **{
                k: v[k]
                for k in (
                    "id",
                    "issue",
                    "title",
                    "stage",
                    "stop_reason",
                    "waiting_reason",
                    "account",
                    "criteria_passing",
                    "waiting_since",
                )
                if k in v
            },
        }
        for name, p in projects.items()
        for v in p["jobs"]
        if v["stage"] in OWNER_STAGES and not v["running"]
    ]
    rows.sort(
        key=lambda r: (
            r["waiting_since"] is None,
            _epoch(r["waiting_since"]) if r["waiting_since"] else 0.0,
            r["project"],
            str(r["id"]),
        )
    )
    return rows


def build_state(hub: Path) -> dict[str, Any]:
    """The /api/state payload for every registered project."""
    # Read once per render for display. load_project_config still reads and
    # validates against its own fresh copy on every load.
    accounts = load_global_config(hub).get("accounts", {})
    projects: dict[str, Any] = {}
    for project in list_projects(hub):
        try:
            pcfg = load_project_config(hub, project)
        except FabrikmstaError as exc:
            projects[project] = {
                "error": str(exc),
                "jobs": [],
                "roles": [],
                "concurrency": 0,
                "running_count": 0,
            }
            continue
        views = []
        pdir = jobs_dir(hub, project)
        for jd in sorted(pdir.iterdir()) if pdir.exists() else []:
            job = _read_json(jd / "job.json")
            if job and "id" in job and "stage" in job:
                views.append(job_view(hub, project, pcfg, job, accounts))
        projects[project] = {
            "concurrency": int(pcfg.get("concurrency", 0)),
            "running_count": sum(1 for v in views if v["running"]),
            "roles": roles_summary(pcfg, accounts),
            "jobs": views,
        }
    return {"projects": projects, "waiting": _waiting_list(projects)}


def serve_route(url_path: str) -> str | None:
    """The normalized path to serve, or None if it is outside the board, the API and job state."""
    raw = url_path.split("?", 1)[0].split("#", 1)[
        0
    ]  # same order as SimpleHTTPRequestHandler.translate_path
    path = posixpath.normpath(urllib.parse.unquote(raw))
    return path if path in ALLOWED_EXACT or path.startswith("/state/") else None


def serve_path_allowed(url_path: str) -> bool:
    """Only the board, the API, and job state are served; nothing else in the hub."""
    return serve_route(url_path) is not None
