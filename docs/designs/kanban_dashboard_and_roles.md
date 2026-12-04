# Kanban dashboard, visible roles, and per-role skills

Date: 2026-12-02. Status: ready for approval (builder check done).

## Intent

The operator can't tell, by looking, whether fabrikmsta is doing work or where a job stands. The first pilot (rs-nightshift #161) sat in `build` on the old dashboard with no sign that a worker was running, or that the run had already stopped with an error.

The goal is **clarity**, not more flexibility:

1. A kanban board where every job sits in a column for its stage, each stage has one color, and it is obvious whether work is happening right now.
2. The roles (which step does what, on which engine and model) visible on the board and explained in the docs.
3. Per-role skills: attach skill files to a role so that role works with the operator's existing expertise (for example `rust-review` for the code reviewer).

## Goals

- One-glance answers to: what is running, what is waiting for me, what is ready to merge, what failed.
- Same stage color everywhere: column header, card stripe, docs.
- A "running" signal that is true only while a worker process is alive.
- A roles panel per project, built from `projects/<name>.json`.
- A README section that explains each role in one table.
- A `skills` field on engine specs that works the same on every provider.

## Non-goals

- Changing the pipeline itself (no configurable role graph like rs-nightshift's). The state machine in `bin/job` stays as is.
- Controlling jobs from the board (start, stop, merge, feedback). The board is read-only.
- Editing config from the board. `concurrency` stays in `projects/<name>.json` (rs-nightshift is now set to 3).

## Anti-goals (would be a failure even if it works)

- The board says "running" for a job whose process died.
- Adding a dependency or a build step (fabrikmsta is stdlib Python plus one static HTML file).
- Loading the operator's whole `~/.claude` setup into workers again. Skills are opt-in per role.
- Untrusted issue text rendered as HTML.

## Constraints

- Python 3.10+ standard library only. One `dashboard.html`, no framework, no bundler.
- `bin/job` stays the only writer of `job.json`.
- The server binds to `127.0.0.1` only.

## Approaches considered

| | Approach | Trade-off | Decision |
|---|---|---|---|
| A | Static page polls `/api/state` every 3 s; the server derives running/elapsed/role/engine; skills are injected into the prompt text | Up to 3 s latency; simplest server; works on every provider | **Picked** (operator: "seems cleaner") |
| B | Same page, server pushes updates (SSE) | Instant updates; more server code for connections and reconnects; no visible gain at job speeds | Rejected |
| C | Skills loaded natively per engine (Claude plugin dirs, Codex skills) | Separate wiring per engine; local models get nothing; undoes worker isolation | Rejected |

Visual style: operator picked **"calm dark"** from three mockups (calm dark, light and colorful, compact lanes per project).

## Design

### 1. Board layout and style ("calm dark")

- Dark background (`#0d1117`), cards `#161b22` with a `#30363d` border and a 4 px **left stripe in the stage color**. Column headers show a colored dot, the column name, and a count.
- Nine columns, left to right:

| Column | Stages in it | Color |
|---|---|---|
| Intake | `intake` | `#a371f7` purple |
| Spec | `spec` | `#58a6ff` blue |
| Build | `build` | `#f0883e` orange |
| Gate | `gate` | `#d29922` yellow |
| Review | `review` | `#39c5cf` teal |
| Approve | `approve`, `merging` | `#db61a2` pink |
| Needs you | `needs-info`, `needs-human` | `#f85149` red |
| Ready to merge | `ready` | `#3fb950` green |
| Done | `merged`, `rejected` | `#8b949e` grey |

- Empty columns show a faint "nothing here".
- The board scrolls sideways on narrow screens; columns keep a minimum width of about 150 px.
- Existing behavior kept: project filter, click a card to open its artifacts (intake, spec, build, checks, reviews, decision).
- Header summary: jobs per state, running count, and total tracked cost.

### 2. Card content

```text
┌ BUILD ─────────────────────────┐
│ #161 Add --json flag to status │
│ ● running 4m12s                │   ← pulsing green dot, only while alive
│ codex · gpt-6.1-terra · medium │   ← engine of the current role
│ round 1/3 · no PR yet · $0.00  │
└────────────────────────────────┘
```

- **Running**: pulsing green dot plus the time in the current stage.
- **Stopped with an error**: no pulse; a red line `stopped: <stage> failed` plus the first line of the error. The job sits in its stage column; the operator re-runs `fabrikmsta run` to resume.
- **Idle** (in a working stage, no process, no error): grey `idle · run fabrikmsta run to continue`.
- Waiting columns show why: `needs-info` (first line of `## Questions` in `intake.md`), `needs-human` (first line of `## For the Human`, else `## Why`, in `decision.md`; or the build BLOCKED reason), and how long it has waited.
- Reviews show per reviewer: `code ✓`, `security ✗`, `ux …` (running). Status is read from the `round-<n>/review-<r>.md` files, because `job.json` `reviews` only updates on `job sync`.
- When the intake fallback ran (e.g. Fable unavailable, Opus used), the card shows the engine that actually ran, from the telemetry.
- All issue-derived text (title, decision excerpts) is HTML-escaped.

### 3. Liveness: knowing a worker is really running

- `bin/fabrikmsta` `drive_job` writes `state/<project>/jobs/<job-id>/running.json` (`{"pid", "stage", "round", "started"}`) when it starts a stage and deletes it when the stage ends, including on error (`try/finally`).
- `/api/state` reports a job as running only if `running.json` exists **and** its pid is alive (`os.kill(pid, 0)`) and that pid's command line is a fabrikmsta process (guards against pid reuse). A stale file (process killed with Ctrl-C) reads as idle and is ignored.
- "Stopped with an error" comes from the newest `logs/<stage>-r<round>.json` for the job's current stage with a non-zero `exit_code`, ignoring anything older than the stage's last `stage_start`.
- **The card shows the real cause, not the generic exception** (decided by the designer from the intent; the #161 pilot showed the generic text is useless). `bin/run-agent` extracts a one-line provider error into a new telemetry field `error`:
  - claude / rapid-mlx: the JSON `result` when `is_error` is true (e.g. "Fable 5.2 requires usage credits…").
  - codex: the message of the last `error` / `turn.failed` event on stdout (e.g. "The 'gpt-5-codex' model is not supported…").
  - otherwise: the last non-empty stderr line, else `exit <code>`.
  Unit tests cover both claude and codex outputs.
- `drive_job` logs an `error` event to `events.jsonl` in both run modes (`--issue` and queue drain); today only queue drain does.
- Elapsed time in stage: `running.json.started`, else the last `stage_start` event for the job.

`running.json` is written by the orchestrator, not `bin/job`, and is not part of `job.json`, so the single-writer rule still holds.

### 4. `/api/state` additions

Per project: `concurrency`, `running_count`, and `roles` (each role and reviewer route with provider, model, effort, fallback models and skill names, from the project config).

Per job, in addition to `job.json`: `running` (bool), `stage_started`, `current_engine` (`{provider, model, effort}` of the role for the current stage; for `review`, one per reviewer), `last_error` (stage + first line, or null), `waiting_reason`.

The server also stops serving the whole hub directory: only `dashboard.html`, `/api/state`, and files under `state/` are served (today `serve` exposes `projects/`, `bin/`, and the rest of the hub on localhost).

### 5. Roles panel

A collapsible panel above the board, one row per role for the selected project:

```text
intake    claude · fable · medium  → fallback opus · high     skills: —
spec      claude · sonnet                                     skills: —
build     codex · gpt-6.1-terra · medium                      skills: rust-best-practices
review    low: rapid-mlx qwen3.6 · medium: codex terra · high: claude opus
          + ui → ux, ui · + security → security
approver  claude · fable · medium  → fallback opus · high     skills: —
concurrency 3 · 1 running
```

### 6. Per-role skills

- Engine specs (roles, routing reviewers, surface reviewers, fallbacks) accept an optional `"skills": ["<path>", ...]`. Each entry is a path to a `SKILL.md` file or to a skill directory containing one; `~` is expanded; relative paths resolve against the hub.
- `bin/fabrikmsta` `_render_prompt` appends, after the role prompt, a section per skill:

  ```markdown
  ## Skill: <name from frontmatter, else directory name>
  <SKILL.md body without frontmatter>
  ```

- A fallback spec uses its own `skills` if given, else inherits the primary's. The prompt is rendered once per attempt so each fallback gets its own skills.
- The injected block is introduced with: "Apply the guidance below where it fits this task. The role instructions and output format above take precedence." This keeps a skill's own report format (e.g. `rust-review`) from overriding the `VERDICT:` / `DECISION:` first lines the state machine parses.
- Skills are not recommended on small local models (rapid-mlx): a 10 to 30 KB skill crowds their context.
- A missing skill file fails the stage before any model call, with a clear error naming the path.
- `fabrikmsta doctor` reports each project's missing skill files as `[fail]`.
- Only `SKILL.md` is injected, not other files in the skill directory (references, scripts). If a skill needs them, that is a later change.

### 7. Documentation

- README: a **Roles** section with one table: role, what it does, reads, writes, possible results, default engine. The nine-column board with the color legend. The `skills` field in the engine-spec table, with an example.
- `docs/plan.md`: liveness file, `/api/state` fields, skills injection.

## Tests (stdlib `unittest`, as today)

- Liveness: alive pid → running; dead pid or missing file → not running; error telemetry → `last_error`.
- `/api/state` returns roles, current engine per stage, waiting reason.
- `serve` refuses paths outside `dashboard.html`, `/api/state`, `state/`.
- Skills: injected section and order, frontmatter stripped, fallback inheritance, missing file fails before the model is called, doctor flags it.
- The board itself is checked by hand against the running pilot (no browser test framework).

## Pilot configuration

This work also configures `projects/rs-nightshift.json` (operator's choice), so the hand check covers skills:

| Role | Engine | Skills |
|---|---|---|
| `build` | codex · gpt-6.1-terra · medium | `~/.agents/skills/rust-best-practices` |
| `routing.high.code` reviewer | claude · opus | `~/.agents/skills/rust-review` |
| `surface_reviewers.security.security` | claude · opus | `~/.agents/skills/rust-review` |
| `routing.low.code` reviewer | rapid-mlx · qwen3.6 | none (small local model) |

`projects/_template.json` gets no skills: they are language-specific.

## Left to the builder

- Exact JS structure, polling cadence between 2 and 5 s, CSS details within the style above.
- How the roles panel collapses and whether it remembers its state.
- Naming of internal helpers.
- The exact shape of `/api/state` (`dashboard.html` is its only consumer).
