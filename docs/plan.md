# fabrikmsta — Technical Plan

This document describes the runner as the code on `main` works today. The design it is being changed by is [durable agent jobs](designs/durable_agent_jobs_design.md); the decision behind it is ADR-002 in [decisions.md](decisions.md).

## 1. Goal & Scope

Build a central, MIT-licensed **software factory** (`fabrikmsta`) in `/Users/igmarin/Developer/Personal/fabrikmsta` that turns labeled GitHub issues into tested, reviewed pull requests for any local repository registered in `projects/`.

### Design Choices

1. **Clean-room MIT architecture**: Uses the deterministic state-machine and safety ideas from `zazencodes/software-factory-claude-code-v2` (GPLv3) without copying GPLv3 code.
2. **Central hub, clean target repos**: Runtime state (`state/`), worktrees (`worktrees/`), check scripts (`projects/<name>.checks.sh`) and prompts live in this hub rather than in every target repository. Only the verifier's per-criterion check scripts (`<checks_dir>/<job-id>/<ID>.sh`) are committed to the job branch.
3. **The ticket is the spec**: the owner writes the acceptance criteria and steps to verify in the issue and sets the `a-chambear` label. `bin/job create` copies the criteria unchanged into `criteria.json`; no model rewrites or rescopes them.
4. **Named accounts per role**: each project maps `plan`, `build`, `verifier` and every reviewer to a named account in `config.json` (provider `claude`, `codex`, `rapid-mlx` or `claude-compatible`) plus a model, an optional effort and an ordered `fallback` list. The verifier and the reviewers run on a provider other than the builder's.
5. **Durable jobs**: job state lives in files under `state/<project>/`, a git repository committed at every stage end. A stage stopped by a quota, an auth failure or a kill pauses the job; `fabrikmsta resume` continues it, on another account if asked.
6. **Human-in-the-loop merge safety by default**: a project's `end` is `ready-pr` by default, so a finished job stops at the `a-chambear:ready` label and the owner merges on GitHub. `end: "merge"` requires `review_mode: "blocking"` (and `client_allows_merge: true` on a client project).

---

## 2. Architecture Overview

```text
┌───────────────────────────────────────────────────────────────────────────┐
│ Operator Interface                                                        │
│   • /fabrikmsta skill in Claude Code                                      │
│   • CLI (fabrikmsta run / resume / approve / status / init / doctor /     │
│     feedback / reject / serve)                                            │
│   • Local board (fabrikmsta serve: dashboard.html polls /api/state)       │
└───────────────────────────────┬───────────────────────────────────────────┘
                                │
                                ▼
┌───────────────────────────────────────────────────────────────────────────┐
│ Deterministic Spine (Python 3.10+ stdlib only)                            │
│   bin/job        — sole writer of job.json (flock + TRANSITIONS + gh sync)│
│   bin/gate       — runs projects/<p>.checks.sh + protected_paths guard    │
│   bin/verify     — replays one check script per criterion, no model       │
│   bin/fabrikmsta — queue loop, concurrency, parallel review, pause/resume │
│   bin/_record.py — records repository commits, secret scan, wip branches │
└───────────────────────────────┬───────────────────────────────────────────┘
                                │
                                ▼
┌───────────────────────────────────────────────────────────────────────────┐
│ Unified Runner Adapter (bin/run-agent)                                    │
│   • claude, rapid-mlx, claude-compatible → claude -p --model <m> ...      │
│   • codex → codex exec -C <wt> -m <m> --json -o ...                       │
└───────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Repository Layout

```text
/Users/igmarin/Developer/Personal/fabrikmsta/
├── .gitignore                   # Ignores state/, worktrees/, __pycache__/, .DS_Store
├── LICENSE                      # MIT
├── README.md
├── config.json                  # Labels, accounts, profiles, error patterns, max_waiting_prs, providers, prices
├── docs/
│   ├── plan.md                  # This document
│   ├── decisions.md             # ADRs
│   ├── designs/                 # Designs and RFCs
│   └── reviews/                 # Reviewer reports
├── projects/
│   ├── _template.json           # Starter template copied by `fabrikmsta init`
│   ├── _template.checks.sh
│   ├── <project>.json           # Registered repo settings: accounts, roles, reviewers, stops, end
│   └── <project>.checks.sh
├── prompts/
│   ├── planner.md
│   ├── builder.md
│   ├── verifier.md
│   ├── reviewer-code.md
│   ├── reviewer-security.md
│   ├── reviewer-ux.md
│   └── reviewer-ui.md
├── bin/
│   ├── fabrikmsta               # Main CLI & orchestration loop (symlinked to ~/.local/bin/fabrikmsta)
│   ├── job                      # State machine, flock, GitHub sync, issue.md quoting, status and advice comments
│   ├── gate                     # Runs project checks.sh, security_checks + protected_paths and checks_dir guards
│   ├── verify                   # Replays the criterion check scripts, writes evidence.json and the PR evidence table
│   ├── run-agent                # Multi-provider execution adapter + telemetry
│   ├── doctor                   # Verifies gh, the engines in use, profiles, accounts, projects and records remotes
│   ├── _accounts.py             # Accounts, profiles, role environment, error classes, project validation
│   ├── _board.py                # /api/state payload, review findings parser, serve allowlist (§7.2)
│   ├── _common.py               # Shared helpers (config, paths, stops and ends, FabrikmstaError)
│   ├── _criteria.py             # Reads acceptance criteria and steps out of the issue body
│   ├── _record.py               # Records repository, stage commits, secret scan, wip branches
│   └── _skills.py               # Per-role skill loading and prompt injection (§7.3)
├── .claude/
│   └── skills/
│       └── fabrikmsta/
│           └── SKILL.md         # Conversational orchestrator
├── dashboard.html               # Kanban board served by `fabrikmsta serve` (§7)
├── state/                       # Runtime only (gitignored): state/<project>/ is a records repository
├── worktrees/                   # Runtime only (gitignored): worktrees/<project>/<job-id>/
└── tests/                       # unittest suite; helpers.py has HubFixture and a fake gh
```

---

## 4. Configuration Contracts

### 4.1 Global `config.json`

Abridged (see the file for every entry):

```json
{
  "labels": {
    "queue": "a-chambear",
    "needs_info": "a-chambear:needs-info",
    "needs_human": "a-chambear:needs-human",
    "ready": "a-chambear:ready",
    "stop_plan": "a-chambear:stop-plan",
    "stop_build": "a-chambear:stop-build",
    "stop_review": "a-chambear:stop-review"
  },
  "accounts": {
    "claude-a": { "provider": "claude", "env": { "CLAUDE_CONFIG_DIR": "~/.claude-personal" } },
    "codex-a": { "provider": "codex" },
    "mlx-local": { "provider": "rapid-mlx" }
  },
  "profiles": {
    "builder": { "account": "codex-a", "model": "gpt-6.1-terra", "effort": "medium" },
    "reviewer-cross": { "account": "claude-a", "model": "opus" }
  },
  "error_patterns": {
    "claude": { "quota": ["usage limit reached"], "auth": ["not logged in"], "model-unavailable": ["overloaded"] }
  },
  "max_waiting_prs": 3,
  "ports": { "base": 5100, "step": 10 },
  "providers": {
    "claude": { "cmd": "claude" },
    "codex": { "cmd": "codex" },
    "rapid-mlx": { "cmd": "rapid-mlx", "candidate_ports": [8101, 8000] }
  },
  "prices_usd_per_mtok": {
    "claude-opus-5-6": { "input": 4.0, "output": 20.0, "cache_read": 0.20 },
    "rapid-mlx": { "input": 0.0, "output": 0.0, "cache_read": 0.0 }
  }
}
```

- `accounts`: `{"<name>": {"provider", "env"?, "secrets"?, "base_url"?, "only_projects"?}}`. `provider` is `claude`, `codex`, `rapid-mlx` or `claude-compatible`. `env` holds the login's variables (`CLAUDE_CONFIG_DIR`, `CODEX_HOME`; `~` is expanded; a relative path is refused). `secrets` names shell variables that hold keys, never their values; a `claude-compatible` account names exactly one (its gateway key) and sets an `http(s)` `base_url`. `only_projects` limits the account to those projects. `providers.codex.codex_home` is the default `CODEX_HOME` for codex accounts that do not set one.
- `profiles`: `{"<name>": {"account", "model", "effort"?}}`. Wherever an engine entry is allowed (a role, a reviewer, a `fallback` item) a project may write the profile name as a string (`"build": "builder"`), a full object (used as written), or an object with `"profile": "<name>"` plus keys that override it. `_accounts.expand_profiles` expands these inside `load_project_config`, before `validate_project`, so a profile's account is checked against `allowed_accounts` and `only_projects` like a spelled-out one. An unknown name is an error naming the path and the defined profiles.
- `error_patterns`: per provider, case-insensitive regexes that classify a failed run as `quota`, `auth` or `model-unavailable`. The shipped patterns are placeholders.
- `max_waiting_prs` (default `3`): `run` starts no new job while that many jobs across all projects are `ready` (stop reason `pr-draft` or `pr-ready`).
- `labels`: `init` creates every label listed. `bin/job create` refuses to run without the three `stop_*` labels.

### 4.2 Per-Project `projects/<name>.json`

```json
{
  "name": "pilot-project",
  "repo_path": "/Users/igmarin/Developer/Personal/pilot-project",
  "base_branch": "main",
  "merge_method": "squash",
  "stops": [],
  "end": "ready-pr",
  "client": false,
  "review_mode": "advice",
  "concurrency": 2,
  "max_rounds": 3,
  "worktree_mode": "hub",
  "protected_paths": [".github/**"],
  "allowed_accounts": ["claude-a", "codex-a", "mlx-local"],
  "env_allow": [],
  "records_remote": "",
  "checks_dir": ".fabrikmsta/checks",
  "checks_fresh_checkout": false,
  "ticket_sections": { "criteria": "Acceptance criteria", "steps": "Steps to verify" },
  "roles": {
    "plan": { "profile": "builder" },
    "build": { "profile": "builder" },
    "verifier": { "profile": "reviewer-cross" }
  },
  "reviewers": {
    "code": { "profile": "reviewer-cross" },
    "security": "reviewer-security",
    "docs": { "account": "mlx-local", "model": "qwen3.6-35b-4bit", "when_paths": ["docs/**"] }
  }
}
```

`load_project_config` (in `bin/_common.py`) enforces:

- `allowed_accounts` and `records_remote` are required; `name`, if present, must equal the file name.
- `stops` is a list of `plan`, `build`, `review`; `end` is one of `draft-pr`, `ready-pr`, `merge`; `review_mode` is `advice` (default) or `blocking`; `client` is a boolean (default `false`).
- `end: "merge"` needs `review_mode: "blocking"`, and on a client project `client_allows_merge: true`.
- `reviewers` has at least one entry.
- Defaults: `base_branch` `main`, `merge_method` `squash`, `concurrency` 2, `max_rounds` 3, `checks_timeout` 1800, `worktree_mode` `hub`, `protected_paths` `[]`, `env_allow` `[]`.
- `_accounts.validate_project`: every role, reviewer and fallback entry names an `account` the project allows (and whose `only_projects` admits it); no `env_allow` name starts with `ANTHROPIC_`, `CLAUDE_`, `CODEX_` or `OPENAI_` or is a secret of an account the project may not use; no reviewer (or reviewer fallback) is on the provider of `roles.build` or a build fallback (a `claude-compatible` reviewer is only warned about by `doctor`); `roles.verifier` shares no provider with `roles.build`, fallbacks included.

Other keys:

- `worktree_mode`: `"hub"` puts worktrees under `worktrees/<project>/<job-id>`; `"repo"` uses `<repo>/.worktrees/<job-id>`.
- `security_checks`: optional name of a second script under `projects/` that the gate also runs.
- `checks_timeout`: seconds for the checks script and for each criterion script.
- `checks_fresh_checkout`: `bin/verify` runs every criterion script in a fresh detached checkout of the job's commit. `doctor` warns on a client project without it.
- `ticket_sections`: the headings `_criteria.parse_ticket` reads. A criterion keeps its own ID (`AC-2`, `**AC-2**`), else gets `AC-<position>`; a duplicate ID is refused.
- `roles.plan` falls back to `roles.build` when absent.
- `reviewers.<name>.when_paths`: a non-empty list of globs (`fnmatch`, so `*` crosses `/`). The reviewer runs only when `git diff --name-only origin/<base>...HEAD` has a match; otherwise it is recorded as `skipped`.

---

## 5. State Machine & Safety (`bin/job`, `bin/gate`, `bin/verify`)

### 5.1 Legal Transitions (`TRANSITIONS`)

```text
needs-info   → plan | rejected
plan         → build | paused
build        → gate | needs-human | paused
gate         → verify | build | needs-human | paused
verify       → review | build | needs-human | paused
review       → ready | merging | build | needs-human | paused
ready        → merged | build | rejected
merging      → merged | needs-human
needs-human  → build | rejected
paused       → plan | build | gate | verify | review | ready | merging
```

- `bin/job create` starts every job. It parses the issue body into `criteria.json`; on success it creates the worktree from `origin/<base>` and enters `plan` in round 1, otherwise it writes `needs-info.md`, comments on the issue and labels it `a-chambear:needs-info`. The next `run` parses the edited body again (`needs-info → plan`); a comment does not count.
- `paused` returns only to the stage it left (`paused_from`). `bin/job` records why in `stop_reason`: `quota-paused`, `interrupted`, `auth`, `error`, or `approval: <stage>`. An approval stop leaves only through `job approve` (`fabrikmsta approve`); any other pause only through `fabrikmsta resume`.
- Any non-terminal job also transitions to `merged` if `bin/job queue` sees its PR was merged on GitHub.
- Terminal: `merged`, `rejected`. Waiting: `needs-info`, `needs-human`, `ready`, `paused`.

### 5.2 Stops and Ends

`APPROVAL_STOPS` maps a transition to the stop it passes; when the job's `stops_in_force` holds that stop, the job goes to `paused` with `stop_reason` `approval: <stop>` instead:

```text
(plan, build)      → plan     after plan.md
(gate, verify)     → build    after a gate PASS, before the verifier spends a call
(review, ready)    → review   after every review round
(review, merging)  → review
(review, build)    → review
```

`stops_in_force` is copied at create from the project's `stops` plus any `a-chambear:stop-<stage>` label on the issue. `end` is copied too; `end_in_force` uses the more cautious of the job's and the project's current `end`. At `ready`, `stop_reason` is `pr-draft` (end `draft-pr`: the PR stays a draft) or `pr-ready` (the PR is marked ready). `merging` runs `bin/job merge`: merge `origin/<base>` into the branch, run `bin/gate --merge`, push, `gh pr merge --<merge_method>`; any failure goes to `needs-human`.

### 5.3 Stage Contracts

| Stage | Who | Output | Moves on when |
| :--- | :--- | :--- | :--- |
| `plan` | planner (read-only), `roles.plan` or `roles.build` | `plan.md` | it has exactly one `## <ID>` heading per ID in `criteria.json` (outside code fences), none missing, unknown or repeated |
| `build` | builder (workspace-write), `roles.build` | commits, `build.md` | first line `STATUS: READY`, the worktree is clean, ahead of `origin/<base>` and pushed. The first build opens the draft PR (`Closes #<n>`). `STATUS: BLOCKED` → `needs-human` |
| `gate` | `bin/gate` | `round-<n>/checks.md` (`GATE: PASS|FAIL`, `COMMIT: <sha>`, optional `SECURITY:`), `checks.log` | PASS → `verify`; FAIL → next round, or `needs-human` on the last |
| `verify` | verifier (workspace-write, once per job, while no `checks_commit`), then `bin/verify` every round | `<checks_dir>/<job-id>/<ID>.sh` committed by `job record-checks`, which counts only a script the verifier wrote in this run and refuses changes outside that folder; `round-<n>/evidence.json`, `verify.log`, the PR body evidence table | every script exits 0 → `review`; a failure → next round; no progress (a failing criterion also failed in the newest earlier round with evidence, or passed in an earlier round) → `needs-human` (`no-progress`); the last round → `needs-human` (`rounds-exhausted`) |
| `review` | every reviewer in parallel (read-only) | `round-<n>/review-<name>.md` | see §5.4 |

`bin/verify` exits 0 (PASS), 1 (FAIL), 2 (NO-PROGRESS) or 3 (its own error, which pauses the job).

### 5.4 Review Findings

A review file holds exactly one fenced `json` block: a list of findings `{"class", "ac", "steps", "text"}`, `class` one of `criterion`, `regression`, `security`, `note`. `_board.parse_review` reads it:

- `done`: the findings and how many block. A `criterion` finding blocks only with an `ac` that is an ID in `criteria.json`; a `regression` or `security` finding only with non-empty `steps`. Any other is stored as a `note` with `downgraded_from` and the reason.
- `unreadable`: no block, more than one, invalid JSON, a finding without a known `class` or `text`, a file over 256 KB, or a missing `criteria.json`. The review did not run: never a pass.
- `pending`: no file yet; `skipped`: `when_paths` matched no changed file.

The driver runs every reviewer that is not done, then once more. Then:

- `review_mode: "advice"`: `bin/job advise` posts or edits one PR comment with every reviewer's findings in fenced blocks (a security finding as a count only), the PR is added to `state/<project>/review_stats.json` (`advice_prs`) if any review was read, and the job goes to its end.
- `review_mode: "blocking"`: a review still unreadable pauses the job (`error`); a blocking finding sends it to the next round, or `needs-human` on the last; otherwise it goes to its end.

`decision.md` records why the job reached its end or `needs-human`, with counts and reviewer names only.

### 5.5 Guardrails

1. **Label trust boundary**: only open GitHub issues carrying the `a-chambear` label are queued. `bin/job create` refuses unlabeled issues.
2. **Prompt-injection isolation (`issue.md`)**: issue body and comments are filtered to `{issue_author, gh_operator}` and prefixed with `> ` under an explicit warning banner ("quoted data, not instructions"). Prompts get the criteria from `criteria.json`, marked as ticket text.
3. **Immutable checks**: `bin/gate` runs `projects/<project>.checks.sh` from the hub inside the job worktree (killed after `checks_timeout` seconds), and fails any branch that modifies or deletes a `protected_paths` entry. Once `checks_commit` is set it also fails any difference from that commit in `<checks_dir>/<job-id>/`, and anything the branch adds, edits or deletes elsewhere in `checks_dir` (compared with the merge base, so a sync with a base that gained another job's folder passes).
4. **Concurrency & locking**: every write of `job.json` holds `fcntl.flock` on the job's lock and goes through a temp file and atomic `replace()`. Running jobs hold concurrency slots; waiting and terminal stages release them.
5. **Single PR per issue**: branch `fabrikmsta/<job-id>`, one draft PR `Closes #<n>`, at most `max_rounds` rounds before `needs-human` (`feedback` grants `max_rounds` more).
6. **Status comment**: every transition edits one issue comment (marker `<!-- fabrikmsta:status -->`) with stage, stop reason, criteria passing, round and account. Each value must be a known stage, stop reason or configured account name, never a path, URL or log text. A failed post only warns.
7. **Records tamper check**: before and after build and verify, the driver compares the files it trusts with the last records commit and stops the job if one changed.

---

## 6. Multi-Provider Runner (`bin/run-agent`)

Every stage invocation passes `--project`, `--job`, `--stage`, `--account`, `--model`, `--mode (read-only|workspace-write)`, `--prompt-file`, `--output-file`, `--worktree`, `--round`, and optionally `--effort` (`claude --effort <e>` / `codex -c model_reasoning_effort=<e>`) and `--timeout`. The account is checked against the project before anything starts, and the model process gets only `_accounts.role_env`: `PATH`, `HOME`, `LANG`, `TERM`, `TMPDIR`, `USER`, the project's `env_allow`, the account's `secrets` and the account's `env`.

| Provider | Mode | Command |
| :--- | :--- | :--- |
| `claude` | `read-only` | `claude -p --model <m> --output-format json --setting-sources project,local --permission-mode default --allowedTools "Read,Grep,Glob,Edit(/<job_dir>/**),Bash(git diff:*),Bash(git log:*),Bash(git show:*),Bash(git status:*)" --add-dir <job_dir> [--effort <e>] -- <prompt>` (`--` is required: `--add-dir` is variadic) |
| `claude` | `workspace-write` | `claude -p --model <m> --output-format json --setting-sources project,local --permission-mode auto --allowedTools "Read,Edit,Write,Bash,Grep,Glob" --add-dir <job_dir> [--effort <e>] -- <prompt>` |
| `rapid-mlx` | either | the `claude` command with `ANTHROPIC_BASE_URL=http://127.0.0.1:<port>` (probed from `providers.rapid-mlx.candidate_ports`) and `ANTHROPIC_API_KEY=local` |
| `claude-compatible` | either | the `claude` command with `ANTHROPIC_BASE_URL=<base_url>` and `ANTHROPIC_API_KEY` from the account's one secret |
| `codex` | `read-only` / `workspace-write` | `codex exec -C <worktree> -s <mode> -m <m> --json -o <last_msg> --add-dir <job_dir> --ephemeral [-c model_reasoning_effort=<e>] <prompt>`, with `CODEX_HOME` from the account or `providers.codex.codex_home` |

**Exit codes**: 0 ok, 3 quota, 4 model unavailable, 1 anything else (including a refused account). `bin/fabrikmsta` tries the next `fallback` entry only on exit 4; any other failure pauses the job with stop reason `quota-paused`, `auth`, `interrupted` or `error`. Every attempt is appended to `job.json` `attempts` (`role`, `account`, `provider`, `model`, `reported_model`, `start`, `end`, `outcome`, `error_class`).

**Telemetry**: every run writes `state/<project>/jobs/<job-id>/logs/<stage>-r<round>.json` with `stage`, `round`, `account`, `provider`, `model`, `reported_model`, `effort`, `mode`, `exit_code`, `duration_ms`, `tokens`, `cost_usd` (0.0 for `rapid-mlx`), `error` and `error_class` (from `error_patterns`). A failed run also keeps both streams in `<stage>-r<round>.stderr.log`.

---

## 7. Board, Liveness & Skills

### 7.1 Liveness (`running.json`)

`bin/fabrikmsta` `drive_job` writes `state/<project>/jobs/<job-id>/running.json` when it starts a stage: `{"pid", "stage", "round", "started", "engine"}`. `_run_role` updates `engine` before each attempt (not for reviewers, which run in parallel), so after a fallback it names the engine that is actually running. The file is written atomically and removed in a `finally` when the stage ends, including on error; on Ctrl-C it is kept so the next `run` or `status` can pause the stage. It is not part of `job.json`, so `bin/job` stays its only writer.

A job counts as running only if `running.json` parses, its `pid` is alive (`os.kill(pid, 0)`), and that pid's command line contains `fabrikmsta` (guards against pid reuse). When the driver is gone, `_detect_interrupted` pauses the job (`interrupted`), saving the worktree to a wip branch first, unless the agent's process group still runs; then the job is left alone.

`drive_job` also logs `{"event": "error", "detail": ...}` to `events.jsonl` when a stage raises.

### 7.2 `/api/state` (built by `bin/_board.py`)

Top level: `projects` and `waiting` (every job in `needs-info`, `needs-human`, `ready` or `paused` that is not running, across projects, oldest wait first).

Per project: `concurrency`, `running_count`, `roles` (one row per role `plan`, `build`, `verifier` and per reviewer `review:<name>`, each with `account`, `provider`, `model`, `effort`, `profile`, `fallback` models and `skills` names), `jobs`. A project that does not load shows its `error`.

Per job, `job.json` without `reviews` (it holds the findings' text) plus:

| Field | Source |
| :--- | :--- |
| `running` | `running.json` + live pid check (§7.1) |
| `stage_started` | `running.json.started`, else the last `stage_start` event for the job's stage in `events.jsonl`; for `needs-info` / `needs-human`, the `job.json` mtime |
| `current_engine` | for `review`, one entry per configured reviewer; else the running engine, else the configured role for the stage |
| `last_error` | newest `logs/<stage>*-r<round>.json` with non-zero `exit_code` after `stage_started`: `{stage, error}`; else the first line of the last `error` event after the last `stage_start`; `null` while running |
| `waiting_reason` | `needs-info`: `## Why` in `needs-info.md`; `needs-human`: `## For the Human`, else `## Why` in `decision.md`, else for a BLOCKED build `## Blocked`, else `## Summary` in `build.md` |
| `stop_reason`, `account` | `job.json`; the account of the last attempt |
| `criteria_passing` | `n/m` from the newest `round-<n>/evidence.json` |
| `waiting_since` | `job.json` `ended` for a waiting stage |
| `review_status` | per reviewer: `<b> blocking, <n> notes`, `skipped`, `unreadable` or `pending`; never finding text |

Job folders without a readable `job.json` are skipped.

`fabrikmsta serve` binds to `127.0.0.1` and serves only `/` (the board), `/dashboard.html`, `/api/state`, and paths under `/state/`. The path is checked after dropping the query and fragment, URL-decoding and normalizing (so `/state/../projects/...` is refused), and the server then serves that normalized path, never the raw one. Everything else is 404.

### 7.3 Per-role skills (`bin/_skills.py`)

Any engine spec (role, reviewer, fallback) may set `"skills": ["<path>", ...]`. An entry is a `SKILL.md` file or a directory containing one; `~` is expanded and relative paths resolve against the hub. For each attempt, `_render_prompt` appends to the role prompt:

```markdown
Apply the guidance below where it fits this task. The role instructions and output format above take precedence.

## Skill: <frontmatter name, else directory name>

<SKILL.md body without frontmatter>
```

The intro line keeps a skill's own report format from replacing the outputs the runner parses (`STATUS:` first lines, plan sections, the findings block). A fallback uses its own `skills` if set, else inherits the primary's. Every attempt's skills are loaded before the first model call, so a missing file fails the stage with `skill not found: <path>` without spending a run. `fabrikmsta doctor` reports missing skill files per project as `[fail]`. Only `SKILL.md` is injected (no references or scripts). Avoid skills on small local models: a 10 to 30 KB skill crowds their context.

---

## 8. Job Records, Pause & Resume (`bin/_record.py`)

- `state/<project>/` is a git repository (`ensure_records_repo`), with `.lock`, `running.json` and `*.tmp` ignored. `drive_job` commits it at the end of every stage (`<job> <stage> r<n> -> <next>`) and pushes to `records_remote` when set; a failed push only warns, and `status` reports unpushed commits.
- Before committing, `commit_stage` scans every staged file's path and content for the current value of each `secrets` variable of the project's allowed accounts (values of 8 characters or more) and refuses the commit, naming files and variables but never values.
- A stage paused by a failure (`_pause`; not an approval stop, which has no handoff) calls `save_wip`: the worktree is committed to `fabrikmsta/<job-id>-wip-<n>`, pushed if possible, `handoff-<n>.md` is written, and the worktree is reset to `stage_commit`. The resumed stage's prompt points at the handoff.
- `fabrikmsta resume <project>/<job> [--account A] [--reviewer R]` refuses an approval stop, follows `origin/<branch>` if it is ahead of the worktree (never force), returns the job to `paused_from` and drives it. `--account` must be an account the project allows, on the same provider as the role it replaces, and only for a stage that runs a model (`plan`, `build`, `verify` before its checks exist, or `review` with `--reviewer`).
- `fabrikmsta approve <project>/<job>` moves a job past its approval stop through `job approve`, then drives it.
- `fabrikmsta status` without `--project` prints the waiting table (project, issue, stage, stop reason, waiting time, criteria, round, account, command); with `--project` the job summary (job, issue, stage, round, PR, cost, time).

---

## 9. Verification Checklist

1. `python3 -m unittest discover -s tests -v` passes, with no network calls (fake `gh`, `claude` and `codex`).
2. `ruff check .` and `ruff format --check .` exit 0.
3. `fabrikmsta doctor` shows `[ok]` for `gh`, the engines in use, every profile, every account and every registered project.
4. `bash projects/<project>.checks.sh` exits `0` on the project's `base_branch`.
5. One issue with an `## Acceptance criteria` section goes `plan` → `build` (draft PR) → `gate` → `verify` (evidence table in the PR) → `review` → `ready` (`a-chambear:ready`) without touching the repository's main checkout, and every stage end is a commit in `state/<project>/`.
