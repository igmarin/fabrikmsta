# Kanban Dashboard, Visible Roles and Per-Role Skills Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the card grid with a "calm dark" kanban board that shows each job's stage, its engine, and whether a worker is really running; show roles per project; add opt-in per-role skills.

**Architecture:** The orchestrator writes a small `running.json` per job while a stage runs, and `run-agent` records a one-line provider error in its telemetry. A new `bin/_board.py` turns hub files into the `/api/state` payload, and `cmd_serve` only serves the board, the API and `state/`. A new `bin/_skills.py` appends `SKILL.md` bodies to role prompts. `dashboard.html` polls `/api/state` every 3 s and renders columns.

**Tech Stack:** Python 3.10+ stdlib only (`unittest`, `http.server`, `subprocess`), one static HTML file with vanilla JS/CSS.

**Spec:** [kanban_dashboard_and_roles.md](kanban_dashboard_and_roles.md)

## Global Constraints

- Python 3.10+ standard library only; no new dependency, no build step.
- `bin/job` stays the only writer of `job.json`. `running.json` is written only by `bin/fabrikmsta`.
- The server binds to `127.0.0.1` only.
- All issue-derived text rendered in the board is HTML-escaped.
- Stage colors (used verbatim): intake `#a371f7`, spec `#58a6ff`, build `#f0883e`, gate `#d29922`, review `#39c5cf`, approve/merging `#db61a2`, needs-info/needs-human `#f85149`, ready `#3fb950`, merged/rejected `#8b949e`.
- Skill intro line, verbatim: `Apply the guidance below where it fits this task. The role instructions and output format above take precedence.`
- Run the whole suite with `python3 -m unittest discover -s tests` after every task; it must stay green.

## Review Focus

- An issue title like `<img src=x onerror=alert(1)>` must render as text on the board, never as HTML → Task 5 manual check.
- `GET /state/../projects/rs-nightshift.json` (or URL-encoded `%2e%2e`) must be refused → Task 4 test `test_serve_path_allowed`.
- A job directory with no `job.json` yet, or a half-written one, must be skipped, not crash `/api/state` → Task 4 test `test_build_state_skips_unreadable_jobs`.
- A truncated last line in `events.jsonl` must be ignored → Task 4 test `test_stage_started_ignores_malformed_event_lines`.
- A stale `running.json` whose pid now belongs to another program must read as not running → Task 4 test `test_is_alive_checks_command_line_marker`.

---

### Task 1: Provider error extraction in `run-agent`

**Files:**
- Modify: `bin/run-agent` (add `_extract_error`, add `"error"` to telemetry around lines 230-241)
- Test: `tests/test_run_agent.py`

**Interfaces:**
- Produces: telemetry JSON `logs/<stage>-r<round>.json` gains `"error": str | None` (None when `exit_code == 0`). Task 4 reads it.
- Produces: `_extract_error(provider: str, stdout: str, stderr: str, returncode: int) -> str | None` in `bin/run-agent`.

- [ ] **Step 1: Write the failing tests** in `tests/test_run_agent.py`:

```python
def test_extract_error_claude_uses_result_when_is_error(self) -> None:
    out = json.dumps(
        {
            "is_error": True,
            "result": "Fable 5.2 requires usage credits. Switch to another model.",
        }
    )
    self.assertEqual(
        self.mod._extract_error("claude", out, "", 1),
        "Fable 5.2 requires usage credits. Switch to another model.",
    )


def test_extract_error_codex_uses_last_error_event(self) -> None:
    out = "\n".join(
        [
            json.dumps({"type": "thread.started"}),
            json.dumps(
                {
                    "type": "error",
                    "message": "The 'gpt-5-codex' model is not supported when using Codex with a ChatGPT account.",
                }
            ),
            json.dumps(
                {
                    "type": "turn.failed",
                    "error": {
                        "message": "The 'gpt-5-codex' model is not supported when using Codex with a ChatGPT account."
                    },
                }
            ),
        ]
    )
    self.assertEqual(
        self.mod._extract_error("codex", out, "rmcp noise\n", 1),
        "The 'gpt-5-codex' model is not supported when using Codex with a ChatGPT account.",
    )


def test_extract_error_falls_back_to_last_stderr_line_then_exit_code(self) -> None:
    self.assertEqual(
        self.mod._extract_error("claude", "not json", "warn\nboom: disk full\n", 2),
        "boom: disk full",
    )
    self.assertEqual(self.mod._extract_error("codex", "", "", 3), "exit 3")
    self.assertIsNone(self.mod._extract_error("claude", "", "", 0))
```

Also extend `test_run_agent_executes_fake_providers_and_writes_telemetry`: assert `tel1["error"] is None`.

- [ ] **Step 2: Run** `python3 -m unittest tests.test_run_agent -v`. Expected: the three new tests FAIL with `AttributeError: ... '_extract_error'`.

- [ ] **Step 3: Implement `_extract_error`** as specified: return None on returncode 0; claude/rapid-mlx: `result` of the stdout JSON object when `is_error` is true; codex: message of the last stdout line whose event `type` is `error` (`message`) or `turn.failed` (`error.message`); otherwise last non-empty stderr line; otherwise `f"exit {returncode}"`. Truncate the returned string to its first line. Add `"error": _extract_error(provider, res.stdout, res.stderr, res.returncode)` to the telemetry dict.

- [ ] **Step 4: Run** `python3 -m unittest discover -s tests`. Expected: OK.

- [ ] **Step 5: Commit**

```bash
git add bin/run-agent tests/test_run_agent.py
git commit -m "feat(run-agent): record a one-line provider error in telemetry"
```

---

### Task 2: Per-role skills

**Files:**
- Create: `bin/_skills.py`
- Modify: `bin/fabrikmsta` (`_render_prompt`, `_run_role`), `bin/doctor` (per-project check), `projects/rs-nightshift.json` (pilot skills)
- Modify: `README.md` (engine-spec table: add `skills` row + example)
- Test: `tests/test_skills.py` (new), `tests/test_doctor.py`, `tests/test_fabrikmsta_loop.py`

**Interfaces:**
- Produces in `bin/_skills.py`:
  - `resolve_skill_path(entry: str, hub: Path) -> Path` — `~` expanded; relative → `hub / entry`; a directory → `dir / "SKILL.md"`.
  - `load_skill(entry: str, hub: Path) -> tuple[str, str]` — `(name, body)`; name from frontmatter `name:`, else the skill directory's name; body without frontmatter. Raises `FabrikmstaError(f"skill not found: {path}")`.
  - `skills_block(entries: list[str], hub: Path) -> str` — `""` for no entries; else `"\n\n" + INTRO + "\n"` followed by `"\n## Skill: <name>\n\n<body>\n"` per entry, in order.
  - `attempt_skills(spec: dict, primary: dict) -> list[str]` — `spec["skills"]` if the key is present, else `primary.get("skills", [])`.
  - `missing_skills(pcfg: dict, hub: Path) -> list[str]` — resolved paths that don't exist, across `roles`, `routing`, `surface_reviewers` and nested `fallback` specs.
- Changes `_render_prompt(hub, project, template_name, vars_map, dest, skills: list[str] = ())` in `bin/fabrikmsta`.

- [ ] **Step 1: Write the failing tests** in `tests/test_skills.py` (import with `sys.path.insert(0, str(REAL_HUB / "bin")); import _skills`), using a temp dir:

```python
def test_load_skill_strips_frontmatter_and_reads_name(self):
    # SKILL.md: "---\nname: rust-review\ndescription: x\n---\n# Review\nCheck unwraps.\n"
    self.assertEqual(
        _skills.load_skill(str(skill_dir), hub),
        ("rust-review", "# Review\nCheck unwraps."),
    )


def test_load_skill_without_frontmatter_uses_directory_name(self):
    # dir "plain-skill" containing SKILL.md "Just text\n"
    self.assertEqual(
        _skills.load_skill(str(plain_dir / "SKILL.md"), hub),
        ("plain-skill", "Just text"),
    )


def test_skills_block_order_and_intro(self):
    block = _skills.skills_block([str(a), str(b)], hub)
    self.assertIn(
        "Apply the guidance below where it fits this task. The role instructions and output format above take precedence.",
        block,
    )
    self.assertLess(block.index("## Skill: a"), block.index("## Skill: b"))
    self.assertEqual(_skills.skills_block([], hub), "")


def test_missing_skill_raises_with_path(self):
    with self.assertRaisesRegex(
        _skills.FabrikmstaError, "skill not found: .*nope/SKILL.md"
    ):
        _skills.load_skill(str(tmp / "nope"), hub)


def test_attempt_skills_inherits_unless_overridden(self):
    primary = {"model": "fable", "skills": ["s1"]}
    self.assertEqual(_skills.attempt_skills({"model": "opus"}, primary), ["s1"])
    self.assertEqual(
        _skills.attempt_skills({"model": "opus", "skills": []}, primary), []
    )


def test_missing_skills_walks_nested_fallbacks(self):
    pcfg = {
        "roles": {
            "intake": {
                "provider": "claude",
                "model": "fable",
                "fallback": [
                    {
                        "provider": "claude",
                        "model": "opus",
                        "skills": [str(tmp / "gone")],
                    }
                ],
            }
        }
    }
    self.assertEqual(
        _skills.missing_skills(pcfg, hub), [str(tmp / "gone" / "SKILL.md")]
    )
```

In `tests/test_doctor.py` add `test_doctor_flags_missing_skill`: run `bin/doctor` in a `HubFixture` (copy `doctor`, `_skills.py`) whose project build spec has `"skills": ["/nonexistent/skill"]`; assert exit code 2 and `"[fail]"` plus `"skill not found"` or the path in stdout.

In `tests/test_fabrikmsta_loop.py` add `test_build_prompt_includes_skill_and_missing_skill_fails_before_model`:
- write `<tmp>/demo-skill/SKILL.md` = `"---\nname: demo-skill\n---\nAlways add a test.\n"`; set the demo project's `roles.build.skills = [that dir]`; run `fabrikmsta run --project demo`; assert `logs/build-r1.prompt.md` contains `"## Skill: demo-skill"` and `"Always add a test."` after the role prompt.
- second case: `roles.build.skills = ["/nonexistent"]`; run; assert return code 1, `"skill not found"` in stderr, and no `logs/build-r1.json` (the model was never called).

(Copy `_skills.py` into the fixture hub in `setUp` alongside `run-agent`/`fabrikmsta`/`doctor`; also add it to `HubFixture`'s copied files in `tests/helpers.py`.)

- [ ] **Step 2: Run** `python3 -m unittest tests.test_skills tests.test_doctor tests.test_fabrikmsta_loop -v`. Expected: new tests FAIL (`ModuleNotFoundError: _skills`, missing prompt section).

- [ ] **Step 3: Implement `bin/_skills.py`** per the Interfaces block (`INTRO` constant = the verbatim intro line).

- [ ] **Step 4: Wire it in `bin/fabrikmsta`.** `_render_prompt` appends `skills_block(skills, hub)` to the rendered text. In `_run_role`: compute `attempts`; before any call, `load_skill` every entry of `attempt_skills(spec, provider_spec)` for every attempt (raises → stage fails, no model call); then render the prompt once per attempt with that attempt's skills, inside the loop, before `run-agent`.

- [ ] **Step 5: Wire it in `bin/doctor`.** In the per-project loop, for each path in `missing_skills(pcfg, hub)` print `[fail]  proj:<name>  skill not found: <path>` and set `ok_all = False`.

- [ ] **Step 6: Configure the pilot** in `projects/rs-nightshift.json` exactly as the spec's "Pilot configuration" table: `roles.build.skills = ["~/.agents/skills/rust-best-practices"]`; `routing.high.code.skills` and `surface_reviewers.security.security.skills` = `["~/.agents/skills/rust-review"]`; none on `routing.low.code`; `projects/_template.json` unchanged. Run `bin/fabrikmsta doctor`; expected: no skill `[fail]` lines.

- [ ] **Step 7: README.** Add a `skills` row to the "Engine specs" field table (optional; list of `SKILL.md` paths or skill directories; `~` expanded; appended to that role's prompt; fallbacks inherit unless they set their own; avoid on small local models) and add `"skills": ["~/.agents/skills/rust-best-practices"]` to the build example.

- [ ] **Step 8: Run** `python3 -m unittest discover -s tests`. Expected: OK.

- [ ] **Step 9: Commit**

```bash
git add bin/_skills.py bin/fabrikmsta bin/doctor projects/rs-nightshift.json README.md tests/
git commit -m "feat: opt-in per-role skills injected into role prompts"
```

---

### Task 3: Liveness file and error events in `drive_job`

**Files:**
- Modify: `bin/fabrikmsta` (`drive_job`, `_run_role`, `cmd_run`)
- Test: `tests/test_fabrikmsta_loop.py`

**Interfaces:**
- Produces: `state/<project>/jobs/<job-id>/running.json` = `{"pid": int, "stage": str, "round": int, "started": "<utc_now()>", "engine": {"provider": str, "model": str, "effort": str | None} | None}` while a stage runs; deleted when the stage ends (success or exception). `engine` is updated by `_run_role` before each attempt (for `review`, the last reviewer started; Task 4 reads reviewer status from files instead).
- Produces: one `{"job", "stage", "round", "event": "error", "detail"}` line in `events.jsonl` per failed stage, in both `--issue` and queue modes (logged in `drive_job`; remove the duplicate logging from `cmd_run`).
- Produces: helpers `_write_running(job_dir: Path, **fields) -> None` and `_update_running_engine(job_dir: Path, spec: dict) -> None` in `bin/fabrikmsta` (write via temp file + `replace()`).

- [ ] **Step 1: Write the failing tests** in `tests/test_fabrikmsta_loop.py`:

```python
def test_running_file_present_during_stage_and_removed_after(self):
    # wrap fake claude: before delegating, copy every state/demo/jobs/*/running.json it finds
    # into <tmp>/seen-running.jsonl (one JSON per line)
    res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
    self.assertEqual(res.returncode, 0, res.stderr)
    seen = [json.loads(l) for l in seen_file.read_text().splitlines()]
    intake = next(s for s in seen if s["stage"] == "intake")
    self.assertEqual(intake["engine"]["model"], "fable")
    self.assertIsInstance(intake["pid"], int)
    self.assertFalse(
        list((self.fx.hub / "state" / "demo" / "jobs").glob("*/running.json"))
    )


def test_fallback_updates_running_engine(self):
    # extend the existing fable-fails wrapper to also record running.json engine per call
    self.assertEqual([e["model"] for e in engines[:2]], ["fable", "opus"])


def test_issue_mode_logs_error_event_and_clears_running_file(self):
    # claude always exits 1; run with --issue
    res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo", "--issue", "18")
    self.assertEqual(res.returncode, 1)
    events = [
        json.loads(l)
        for l in (self.fx.hub / "state/demo/events.jsonl").read_text().splitlines()
    ]
    self.assertEqual([e["stage"] for e in events if e["event"] == "error"], ["intake"])
    self.assertFalse(
        list((self.fx.hub / "state" / "demo" / "jobs").glob("*/running.json"))
    )
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_fabrikmsta_loop -v`. Expected: the new tests FAIL (no `running.json`, no error event in `--issue` mode).

- [ ] **Step 3: Implement.** In `drive_job`, after `stage_start` is logged: `_write_running(job_dir, pid=os.getpid(), stage=stage, round=job["round"], started=utc_now(), engine=None)`; wrap the stage body in `try/except Exception as exc: _log_event(... "event": "error", "detail": str(exc)); raise` / `finally: (job_dir / "running.json").unlink(missing_ok=True)`. In `_run_role`, call `_update_running_engine(job_dir, spec)` before each attempt. In `cmd_run`, drop the now-duplicate `_log_event(... "error" ...)`. In `--issue` mode, catch `FabrikmstaError` from `drive_job`, print `ERROR: <exc>` to stderr and return 1 (same message shape as queue mode).

- [ ] **Step 4: Run** `python3 -m unittest discover -s tests`. Expected: OK.

- [ ] **Step 5: Commit**

```bash
git add bin/fabrikmsta tests/test_fabrikmsta_loop.py
git commit -m "feat: running.json liveness file and error events in every run mode"
```

---

### Task 4: Board state API and restricted serving

**Files:**
- Create: `bin/_board.py`
- Modify: `bin/fabrikmsta` (`cmd_serve` uses `_board`), `tests/helpers.py` (copy `_board.py` into the fixture hub next to `_common.py` and `_skills.py`, since `bin/fabrikmsta` imports it)
- Test: `tests/test_board.py` (new)

**Interfaces:**
- Consumes: telemetry `error` (Task 1), `running.json` and `error` events (Task 3), `parse_section`, `first_line`, `load_project_config`, `list_projects`, `jobs_dir` from `_common`.
- Produces in `bin/_board.py`:
  - `is_alive(pid: int, marker: str = "fabrikmsta") -> bool` — `os.kill(pid, 0)` succeeds and `ps -o command= -p <pid>` output contains `marker`.
  - `job_view(hub: Path, project: str, pcfg: dict, job: dict) -> dict` — `job` plus `running: bool`, `stage_started: str | None`, `current_engine: dict | dict[str, dict] | None`, `last_error: {"stage": str, "error": str} | None`, `waiting_reason: str | None`, `review_status: dict[str, "PASS" | "CHANGES" | "running"]`.
  - `roles_summary(pcfg: dict) -> list[dict]` — rows `{"role", "provider", "model", "effort", "fallback": [model, ...], "skills": [name, ...]}` for intake, spec, build, approver; plus one row per routing risk (`"role": "review:low"` etc.) and per surface reviewer (`"role": "ui→ux"` etc.).
  - `build_state(hub: Path) -> dict` — `{"projects": {name: {"concurrency": int, "running_count": int, "roles": [...], "jobs": [job_view, ...]}}}`.
  - `serve_path_allowed(url_path: str) -> bool` — True only for `/`, `/dashboard.html`, `/api/state`, and paths under `/state/` after URL-decoding and `posixpath.normpath`.

Rules `job_view` must follow (from the spec):
- `running`: `running.json` exists, parses, and `is_alive(pid)`.
- `stage_started`: `running.json["started"]` if running, else the `ts` of the last `stage_start` event for this job in `events.jsonl` (skip lines that don't parse).
- `current_engine`: if running and `running.json["engine"]`, that; else the configured spec for the stage (`intake`→`roles.intake`, `spec`→`roles.spec`, `build`→`roles.build`, `approve`→`roles.approver`, `review`→`job["agents"]["reviewers"]` as a dict); else None. Only `provider`, `model`, `effort`.
- `last_error`: newest `logs/<stage>*-r<round>.json` with non-zero `exit_code` and mtime ≥ `stage_started`; `error` field, else `f"exit {exit_code}"`. None when running.
- `waiting_reason`: `needs-info` → first line of `## Questions` in `intake.md`; `needs-human` → first line of `## For the Human`, else `## Why`, in `decision.md`; else, if `build.md` first line is `STATUS: BLOCKED`, first line of its `## Summary`. Strip leading `- `.
- `review_status`: for each reviewer in `job["agents"]["reviewers"]`, the `VERDICT:` value from the first line of `round-<round>/review-<r>.md`, else `"running"`.
- A job dir without a readable `job.json` is skipped.

- [ ] **Step 1: Write the failing tests** in `tests/test_board.py` (build hub state by hand in a temp dir with `config.json`, `projects/demo.json` from the template, and `state/demo/jobs/<id>/...`):

```python
def test_is_alive_checks_command_line_marker(self):
    self.assertTrue(_board.is_alive(os.getpid(), marker="python"))
    self.assertFalse(_board.is_alive(os.getpid(), marker="fabrikmsta-nope"))
    self.assertFalse(_board.is_alive(999999))

def test_running_only_with_live_pid(self):
    write running.json with pid=os.getpid() → monkeypatch _board.is_alive to lambda *a, **k: True → running True,
    current_engine == {"provider": "codex", "model": "gpt-6.1-terra", "effort": "medium"} from running.json engine
    same file with is_alive → False → running False, current_engine from roles.build

def test_last_error_from_telemetry_newer_than_stage_start(self):
    stage_start event ts T; logs/build-r1.json exit_code 1, error "model not supported", mtime after T
    → last_error == {"stage": "build", "error": "model not supported"}
    older failing telemetry (mtime before T) only → last_error is None

def test_waiting_reasons(self):
    needs-info + intake.md "## Questions\n- Which DB?\n" → "Which DB?"
    needs-human + decision.md with "## For the Human\nApprove the CI change.\n" → "Approve the CI change."
    needs-human + decision.md with only "## Why\nTouches billing.\n" → "Touches billing."

def test_review_status_from_files(self):
    agents.reviewers {code, security}; round-1/review-code.md "VERDICT: PASS\n..." only
    → {"code": "PASS", "security": "running"}

def test_roles_summary_lists_fallback_and_skill_names(self):
    row = next(r for r in _board.roles_summary(pcfg) if r["role"] == "intake")
    self.assertEqual((row["model"], row["effort"], row["fallback"]), ("fable", "medium", ["opus"]))
    build_row skills ["~/.agents/skills/rust-best-practices"] → ["rust-best-practices"]

def test_build_state_skips_unreadable_jobs(self):
    jobs/001-ok/job.json valid; jobs/002-empty/ (no job.json); jobs/003-bad/job.json = '{"id": '
    → [j["id"] for j in state["projects"]["demo"]["jobs"]] == ["001-ok"]; concurrency and running_count present

def test_stage_started_ignores_malformed_event_lines(self):
    events.jsonl: valid stage_start line + '{"job": "001-ok", "ev' (truncated) → stage_started == the valid ts

def test_serve_path_allowed(self):
    for ok in ("/", "/dashboard.html", "/api/state", "/state/demo/jobs/001/intake.md"): assertTrue
    for bad in ("/projects/demo.json", "/bin/job", "/state/../projects/demo.json",
                "/state/%2e%2e/config.json", "/.git/config", "/README.md"): assertFalse
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_board -v`. Expected: FAIL with `ModuleNotFoundError: _board`.

- [ ] **Step 3: Implement `bin/_board.py`** per the Interfaces block and rules above. Reuse `_skills`' name logic for skill names (directory basename after resolving).

- [ ] **Step 4: Wire `cmd_serve`.** `/api/state` returns `json.dumps(_board.build_state(hub))`; any path where `serve_path_allowed` is False gets `404`; `/` serves `dashboard.html`. Keep `ThreadingHTTPServer(("127.0.0.1", port), ...)`.

- [ ] **Step 5: Run** `python3 -m unittest discover -s tests`. Expected: OK. Then smoke-test: `bin/fabrikmsta serve --port 8099 &`, `curl -s localhost:8099/api/state | python3 -m json.tool | head`, `curl -s -o /dev/null -w "%{http_code}" localhost:8099/projects/rs-nightshift.json` → `404`; stop the server.

- [ ] **Step 6: Commit**

```bash
git add bin/_board.py bin/fabrikmsta tests/test_board.py
git commit -m "feat: board state API with liveness, engines, errors; serve only board and state"
```

---

### Task 5: Calm dark kanban `dashboard.html`

**Files:**
- Modify (rewrite): `dashboard.html`

**Interfaces:**
- Consumes: `/api/state` shape from Task 4 (`projects[name].{concurrency, running_count, roles, jobs[]}`; job fields from `job_view`). Artifacts fetched from `/state/<project>/jobs/<id>/<file>` as today.

Requirements (from the spec; layout/JS structure is the builder's call):
- Columns left to right with the Global Constraints colors: Intake (`intake`), Spec (`spec`), Build (`build`), Gate (`gate`), Review (`review`), Approve (`approve`, `merging`), Needs you (`needs-info`, `needs-human`), Ready to merge (`ready`), Done (`merged`, `rejected`). Header: colored dot, name, count. Empty column: faint "nothing here". Min column width ~150 px; board scrolls sideways.
- Style: background `#0d1117`; cards `#161b22`, border `#30363d`, 4 px left stripe in the stage color.
- Card: `#<issue> <title>`; state line — running: pulsing green dot + `running <m>m<ss>s` (from `stage_started`, ticking client-side between polls); `last_error`: red `stopped: <stage> failed` + the error line; otherwise in a working stage: grey `idle · run fabrikmsta run to continue`; waiting columns: `waiting_reason` + time waited. Engine line `provider · model · effort` from `current_engine` (review: one chip per reviewer with `review_status` as ✓ / ✗ / …). Footer `round r/limit · PR #n | no PR yet · $cost`.
- Header summary: counts per column group, `N running`, total cost. Project filter kept.
- Roles panel: collapsible, above the board, rows from `roles` for the selected project (all projects: one panel per project), plus `concurrency C · R running`.
- Poll `/api/state` every 3 s; keep the open artifact modal open across refreshes.
- One `esc()` used for every value inserted into HTML.

- [ ] **Step 1: Rewrite `dashboard.html`** to the requirements above (single file, inline CSS/JS, no external assets).

- [ ] **Step 2: Manual check against the pilot.** Start `bin/fabrikmsta serve`, open `http://127.0.0.1:8080/`. Confirm: rs-nightshift job `001-add-json-flag-to` appears in the column for its current stage with the stage color; roles panel shows the skills from Task 2; while `fabrikmsta-work run --project rs-nightshift --issue 161` runs the card pulses and the timer ticks; after Ctrl-C it shows idle within one poll.

- [ ] **Step 3: Manual XSS check.** Temporarily create `state/rs-nightshift/jobs/999-xss/job.json` copied from the real job with `"id": "999-xss"`, `"title": "<img src=x onerror=alert(1)>"`; reload; the title shows as literal text and no alert fires. Delete `999-xss`.

- [ ] **Step 4: Run** `python3 -m unittest discover -s tests`. Expected: OK.

- [ ] **Step 5: Commit**

```bash
git add dashboard.html
git commit -m "feat(dashboard): calm dark kanban with live status, engines and roles panel"
```

---

### Task 6: Documentation

**Files:**
- Modify: `README.md`, `docs/plan.md`

- [ ] **Step 1: README.** Add a **Roles** section after "Pipeline" with one table — columns: Role, What it does, Reads, Writes, Results, Default engine — rows: intake, spec, build, gate (script), review (code/ux/ui/security), approver; values taken from `prompts/*.md` and `projects/_template.json`. Replace the `serve` description with the board: the nine columns and their colors (the spec's table), what running / idle / stopped mean, and the roles panel.

- [ ] **Step 2: `docs/plan.md`.** Document `running.json` (fields, lifecycle, who writes it), the telemetry `error` field, the `/api/state` fields, `serve`'s allowed paths, and skills injection (intro line, fallback inheritance, missing-file failure).

- [ ] **Step 3: Check links and commands.** `grep -n "dashboard\|serve\|skills" README.md docs/plan.md` reads consistently; every command shown exists in `bin/fabrikmsta --help`.

- [ ] **Step 4: Commit**

```bash
git add README.md docs/plan.md
git commit -m "docs: roles table, board legend, liveness and skills"
```
