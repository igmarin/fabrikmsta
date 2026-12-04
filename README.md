# fabrikmsta

[![CI](https://github.com/igmarin/fabrikmsta/actions/workflows/ci.yml/badge.svg)](https://github.com/igmarin/fabrikmsta/actions/workflows/ci.yml)

A personal software factory: it turns GitHub issues labeled `a-chambear` into tested, reviewed pull requests, for any local repository, from one hub on your Mac.

It is built for one person who runs agent teams across personal, open source and client projects at the same time, on several accounts (Claude, ChatGPT/Codex, local models through `rapid-mlx`). Planning stays with you: you and an agent write each ticket (description, acceptance criteria, steps to verify) and you set the label. fabrikmsta does the building, checking and reviewing, and shows where every job stands.

## Status

| | |
| :--- | :--- |
| **Works today** | A fixed pipeline (intake → spec → build → gate → review → approve), roles on Claude Code, Codex or `rapid-mlx` chosen per project, a kanban board. Documented below. Proof of concept: its only real job so far (rs-nightshift) stopped in `build` |
| **Being designed** | Jobs whose state lives in files and git instead of a chat session, so they survive a crash or an empty quota and resume on another account; per-project stops (plan, build, review; end at draft PR, ready PR or merge); executed proof for each acceptance criterion; review by a provider other than the builder's. See [the design](docs/designs/durable_agent_jobs_design.md), under review |
| **Decision** | [ADR-002](docs/decisions.md): grow this runner. machinist is the fallback engine |

- **Orchestrator:** Fable 5.2 at `medium` effort; falls back to Opus 5.5 at `high` effort when Fable is unavailable.
- **Safety default:** nothing merges without you. Approved PRs stop at the `a-chambear:ready` label.
- **No dependencies:** Python 3.10+ standard library only.

The state machine and safety model are a clean-room adaptation of [zazencodes/software-factory-claude-code-v2](https://github.com/zazencodes/zazencodes-season-3/tree/main/src/software-factory-claude-code-v2).

## Documentation

| Document | What it holds |
| :--- | :--- |
| [docs/plan.md](docs/plan.md) | Architecture and contracts of the runner as it works today |
| [docs/decisions.md](docs/decisions.md) | Decision log (ADRs) |
| [docs/designs/](docs/designs/) | Designs: [durable agent jobs RFC](docs/designs/durable_agent_jobs.md) and [design](docs/designs/durable_agent_jobs_design.md); [kanban board and roles](docs/designs/kanban_dashboard_and_roles.md) (built) |
| [docs/reviews/](docs/reviews/) | Reviewer reports behind those decisions, one folder per review |

---

## Requirements

| Tool | Needed for | Check it works |
| :--- | :--- | :--- |
| `python3` 3.10+ | Everything | `python3 --version` |
| `git` | Worktrees, branches | `git --version` |
| [`gh`](https://cli.github.com/) | Issues, labels, PRs | `gh auth status` (needs push and label rights on the target repo) |
| `claude` (Claude Code) | Orchestrator roles (`intake`, `approver`), spec, Claude reviewers | `claude --version` |
| `codex` (OpenAI Codex CLI) | Default `build` role and `medium`-risk reviews | `codex --version` |
| `rapid-mlx` | Optional. Local `low`-risk and UI reviews | `curl -s 127.0.0.1:8000/v1/models` (or port `8101`) |

You only need the engines your `projects/<name>.json` files use. `fabrikmsta doctor` checks just those (and all of them before any project is registered).

---

## Install

Run from the root of this repository:

```bash
mkdir -p ~/.local/bin
ln -sf "$PWD/bin/fabrikmsta" ~/.local/bin/fabrikmsta
fabrikmsta doctor
```

Expected output: one `[ok]` line per installed engine, plus `[warn] projects none registered yet` until you register a repo. If `fabrikmsta` is not found, add `~/.local/bin` to your `PATH`.

---

## Quick start: your first repository

Takes about 10 minutes, plus one pipeline run (usually 5 to 30 minutes, depending on the issue).

1. **Register the repo.** This writes `projects/<name>.json` and `projects/<name>.checks.sh`, and creates the four `a-chambear*` labels on GitHub.

   ```bash
   fabrikmsta init ~/path/to/your-repo
   ```

   `<name>` defaults to the folder name, lowercased. Override it with `--name <name>`. Skip label creation with `--no-labels`.

2. **Make the checks script pass on your base branch.** `init` guesses a test command from `Cargo.toml`, `Gemfile`, `package.json` or `pyproject.toml`. Every job must pass this script, so if it fails on `main`, every job fails.

   ```bash
   $EDITOR projects/<name>.checks.sh
   (cd ~/path/to/your-repo && bash "$OLDPWD/projects/<name>.checks.sh")
   ```

   Expected: exit code `0`.

3. **Start small.** In `projects/<name>.json`, set `"concurrency": 1` for the first runs and leave `"auto_merge": false`.

4. **Queue one issue.** On GitHub, add the label `a-chambear` to one small, well-described issue.

5. **Run it.**

   ```bash
   fabrikmsta run --project <name> --issue <number>
   ```

   Expected: the last line reads `<name>/<job-id>: finished at ready` (or `needs-human` / `needs-info`, see [Job outcomes](#job-outcomes)).

6. **Review and merge the PR on GitHub.** `fabrikmsta status --project <name>` shows the PR number, rounds, cost and elapsed time.

To process every open `a-chambear` issue (up to `concurrency` at a time), drop `--issue`:

```bash
fabrikmsta run --project <name>
```

---

## Running from Claude Code

Open Claude Code in this hub directory with the orchestrator model:

```bash
claude --model fable --effort medium
# If Fable 5.2 is unavailable on your account:
claude --model opus --effort high
```

The [`fabrikmsta` skill](.claude/skills/fabrikmsta/SKILL.md) adds these commands. Each one calls the CLI, so behavior is identical to the terminal:

| In Claude Code | Runs |
| :--- | :--- |
| `/fabrikmsta run <project> [<issue>]` | `fabrikmsta run --project <project> [--issue <issue>]` |
| `/fabrikmsta status [<project>]` | `fabrikmsta status [--project <project>]` |
| `/fabrikmsta feedback <project> <job> <text>` | `fabrikmsta feedback ...`, then re-runs the issue |
| `/fabrikmsta reject <project> <job> <reason>` | `fabrikmsta reject ...` |
| `/fabrikmsta init <repo_path>` | `fabrikmsta init <repo_path>` |
| `/fabrikmsta doctor` | `fabrikmsta doctor` |

Ask "why did job X stop?" and the skill reads the job's `decision.md` or `intake.md` and tells you the exact question, PR link, and next action.

---

## Pipeline

```text
GitHub issue (label: a-chambear)
  │
  ▼
intake    (orchestrator) ── NEEDS-INFO → comments on the issue, label a-chambear:needs-info
  │                        REJECT     → comments the reason, removes the a-chambear label
  ▼ ACCEPT (rescopes oversized asks, rates risk and surfaces)
route     (script)       picks reviewers from risk + surfaces
  │
  ▼
worktree  (script)       branch fabrikmsta/<job-id> from origin/<base_branch>
  │
  ▼
spec      (configured)   writes spec.md
  │
  ▼
build     (configured)   commits, pushes, opens a Draft PR ("Closes #<n>")
  │          ▲
  ▼          │ FAIL
gate      (script) ──────┘  runs projects/<name>.checks.sh, blocks protected_paths changes
  │ PASS
  ▼
review    (parallel)     ── CHANGES → back to build (up to max_rounds)
  │ all PASS
  ▼
approver  (orchestrator) ─┬─ ESCALATE → PR ready + label a-chambear:needs-human
                          └─ APPROVE  → PR ready + label a-chambear:ready
                                        (merged automatically only if auto_merge: true)
```

### Job outcomes

| Stage | Meaning | What you do |
| :--- | :--- | :--- |
| `ready` | All checks, reviews and the approver passed | Review and merge the PR on GitHub |
| `needs-human` | Approver escalated, the builder was blocked, or `max_rounds` ran out | Read `state/<name>/jobs/<job-id>/decision.md`, then `feedback` or `reject` |
| `needs-info` | Intake needs an answer from the issue author | Reply on the issue, then run again |
| `rejected` | Intake or you rejected it | Nothing |
| `merged` | Merged (only with `auto_merge: true`, or you merged a `ready` PR) | Nothing |

## Roles

Each stage is one role. Prompts live in `prompts/`; engines come from `roles`, `routing` and `surface_reviewers` in `projects/<name>.json`. Every role writes its result to the job folder, `state/<name>/jobs/<job-id>/`. The first line of that file is what moves the job on.

| Role | What it does | Reads | Writes | Results | Default engine |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `intake` | Decides whether the issue is buildable, sets scope, risk and surfaces | `issue.md`, repo conventions | `intake.md` | `DECISION: ACCEPT`, `NEEDS-INFO` or `REJECT` | claude · fable · medium, fallback opus · high |
| `spec` | Turns the accepted scope into a buildable spec | `issue.md`, `intake.md`, repo | `spec.md` | (no verdict) | claude · sonnet |
| `build` | Implements the spec, commits, pushes, opens the Draft PR | `spec.md`, `intake.md`; on later rounds the failed checks, reviews and your feedback | code commits, `build.md` | `STATUS: READY` or `BLOCKED` | codex · gpt-6.1-terra · medium |
| `gate` (script) | Runs `projects/<name>.checks.sh`, blocks changes to `protected_paths` | the worktree | `round-<n>/checks.md`, `checks.log` | pass, or fail (back to `build`) | no model |
| `review` | Reviews the diff in parallel: one `code` reviewer picked by risk, plus `ux` / `ui` for UI changes and `security` for security changes | diff, `spec.md` | `round-<n>/review-<reviewer>.md` | `VERDICT: PASS` or `CHANGES` | code: low rapid-mlx · qwen3.6, medium codex · gpt-6.1-terra, high claude · opus. ux: claude · sonnet, ui: rapid-mlx · gemma-4, security: claude · opus |
| `approver` | Final check of every artifact and the diff | everything above | `decision.md` | `APPROVE` or `ESCALATE` | claude · fable · medium, fallback opus · high |

The board's roles panel shows the same table for each project as it is configured, including fallbacks and skills.

---

## The board

`fabrikmsta serve` starts a read-only board at `http://127.0.0.1:8080/`. It refreshes every 3 seconds. Each job is a card in the column for its stage; the card's left stripe has the stage color.

| Column | Stages | Color |
| :--- | :--- | :--- |
| Intake | `intake` | purple |
| Spec | `spec` | blue |
| Build | `build` | orange |
| Gate | `gate` | yellow |
| Review | `review` | teal |
| Approve | `approve`, `merging` | pink |
| Needs you | `needs-info`, `needs-human` | red |
| Ready to merge | `ready` | green |
| Done | `merged`, `rejected` | grey |

Each card's status line tells you whether work is happening:

- **● running 4m12s** (pulsing green): a worker process is alive for this job. The timer is the time in the current stage.
- **stopped: build failed** (red), plus the provider's error: the last run failed. Fix the cause, then run `fabrikmsta run` again to resume.
- **idle · run fabrikmsta run to continue** (grey): nothing is running and nothing failed, for example after you pressed Ctrl-C.
- In **Needs you**: why the job is waiting (the intake question, the approver's reason, or the build blocker) and for how long.

The engine line shows the engine of the current role; in Review, one chip per reviewer: ✓ pass, ✗ changes, … still reviewing, – no verdict (the run stopped first). Click a card to read the job's files. The roles panel above the board lists each role's engine, fallbacks and skills, and the project's `concurrency` with how many jobs are running.

The server binds to `127.0.0.1` and serves only the board, `/api/state`, and files under `state/`.

---

## Commands

| Command | What it does |
| :--- | :--- |
| `fabrikmsta doctor` | Checks `gh`, the engines your projects use, and every registered project |
| `fabrikmsta init <repo_path> [--name N] [--no-labels]` | Registers a repo and creates the `a-chambear*` labels |
| `fabrikmsta run --project P [--issue N]` | Runs one issue, or every queued issue, until each job reaches a waiting or final stage |
| `fabrikmsta status [--project P]` | Job table: stage, round, PR, cost, elapsed time |
| `fabrikmsta feedback --project P <job> "<text>"` | Sends your instructions to a `ready` or `needs-human` job and queues another build round. Run `fabrikmsta run` afterwards |
| `fabrikmsta reject --project P <job> "<reason>"` | Closes the PR, removes the labels, marks the job `rejected` |
| `fabrikmsta serve [--port 8080]` | Read-only kanban board at `http://127.0.0.1:8080/` (see [The board](#the-board)) |

---

## Project configuration (`projects/<name>.json`)

`fabrikmsta init` copies [`projects/_template.json`](projects/_template.json). Keys:

| Key | Default | Meaning |
| :--- | :--- | :--- |
| `repo_path` | set by `init` | Absolute path to the local clone |
| `base_branch` | current branch at `init` | Branch that job branches start from and PRs target |
| `auto_merge` | `false` | `true` lets an approved job run `gh pr merge`. Enable only once you trust a repo's checks and reviewers |
| `merge_method` | `squash` | Passed to `gh pr merge` |
| `concurrency` | `2` | Jobs running at the same time |
| `max_rounds` | `3` | Build rounds before a job escalates to `needs-human` |
| `checks_timeout` | `1800` | Seconds the checks script may run before the gate kills it and fails the round |
| `worktree_mode` | `hub` | `hub`: worktrees in `worktrees/<name>/<job-id>`. `repo`: `<repo>/.worktrees/<job-id>`, for toolchains that need checkouts inside the repo (add `.worktrees/` to that repo's `.gitignore`) |
| `protected_paths` | `[".github/**"]` | fnmatch patterns. The gate fails any branch that modifies or deletes a match |
| `roles` | see below | Engine for `intake`, `spec`, `build`, `approver` |
| `routing` | see template | Code reviewer per intake risk: `low`, `medium`, `high` |
| `surface_reviewers` | see template | Extra reviewers when intake flags `ui` (adds `ux`, `ui`) or `security` (adds `security`) |

### Engine specs

Every role and reviewer is an engine spec:

```json
{
  "provider": "claude",
  "model": "fable",
  "effort": "medium",
  "fallback": [{ "provider": "claude", "model": "opus", "effort": "high" }]
}
```

| Field | Required | Values |
| :--- | :--- | :--- |
| `provider` | yes | `claude`, `codex`, `rapid-mlx` |
| `model` | yes | A model name the provider's CLI accepts (`fable`, `opus`, `sonnet`, `haiku`, `gpt-6.1-terra`, or a loaded `rapid-mlx` model) |
| `effort` | no | `low`, `medium`, `high`, `xhigh`, `max`. Passed as `claude --effort` or `codex -c model_reasoning_effort=` |
| `fallback` | no | Engine specs tried in order if the previous one exits with an error |
| `skills` | no | Paths to `SKILL.md` files or skill directories (`~` expanded, relative paths resolve against this hub). Each one is appended to that role's prompt. A fallback inherits the primary's skills unless it sets its own. A missing file fails the stage before any model call, and `doctor` reports it |

The template uses this exact spec for `intake` and `approver`, so the orchestrator is Fable 5.2 (medium) with Opus 5.5 (high) as fallback. A fallback also runs when the primary fails for reasons other than availability, so put fallbacks on read-only roles (intake, approver, reviewers), where a retry cannot leave half-written code behind.

Skills give a role your existing expertise. rs-nightshift's builder, for example:

```json
"build": {
  "provider": "codex",
  "model": "gpt-6.1-terra",
  "effort": "medium",
  "skills": ["~/.agents/skills/rust-best-practices"]
}
```

The role's own instructions and output format always win over a skill's (a reviewer still starts with `VERDICT:`). Skip skills on small local models: a 10 to 30 KB skill crowds their context. Only `SKILL.md` is added, not the skill's other files.

### Profiles

Model names change often, so `config.json` has a `profiles` object: each profile is a name for one account, model and optional effort.

```json
"profiles": {
  "builder": { "account": "codex-a", "model": "gpt-6.1-terra", "effort": "medium" },
  "reviewer-cross": { "account": "claude-a", "model": "opus" }
}
```

Anywhere a project file takes an engine spec (a role, a reviewer, a `fallback` item) you can write it three ways:

| Form | Example | Result |
| :--- | :--- | :--- |
| Profile name | `"build": "builder"` | A copy of the profile |
| Full spec | `"build": { "account": "codex-a", "model": "gpt-6.1-terra" }` | Used as written. Use it for an account only one project has (a client's own) |
| Profile plus overrides | `"build": { "profile": "builder", "effort": "low", "skills": ["..."] }` | The profile, with your keys replacing its own |

Change the model in one profile and every project that names it follows. Profiles are expanded each time a project file is loaded, then checked like any other entry: the account must be in the project's `allowed_accounts` and not reserved by `only_projects` for another project. A profile cannot give a project an account the project could not name itself. An unknown profile name stops the load and lists the defined ones. A profile holds only `account`, `model` and `effort` (no `fallback`, no other profile). `fabrikmsta doctor` lists every profile and flags one whose account is not defined.

### How each provider is called

| Provider | Command | Read-only roles | Write roles |
| :--- | :--- | :--- | :--- |
| `claude` | `claude -p --output-format json` | Read and search anywhere; write only inside the job's state dir; `git diff/log/show/status` only | Adds `Edit`, `Write` and `Bash` |
| `codex` | `codex exec --json` | `-s read-only` | `-s workspace-write` |
| `rapid-mlx` | `claude -p` with `ANTHROPIC_BASE_URL` set to the local server (port `8101` or `8000`) | Same as `claude` | Same as `claude`. Cost is recorded as `$0` |

Claude workers start clean: they skip your personal `~/.claude` setup (global `CLAUDE.md`, hooks, plugins, MCP servers) and any variables from a Claude Code session you launched them from. Repo conventions reach them because each prompt tells the agent to read the repo's `AGENTS.md` / `CLAUDE.md`.

To change a role's prompt for one project only, copy it from `prompts/` to `projects/<name>/prompts/` and edit the copy.

---

## Safety model

1. **Label gate.** Only open issues labeled `a-chambear` become jobs. `bin/job create` refuses anything else.
2. **Prompt-injection barrier.** `issue.md` keeps only comments from the issue author and your `gh` account, quoted under a "data, not instructions" banner.
3. **Checks a branch cannot weaken.** The gate runs `projects/<name>.checks.sh` from this hub, never from the job branch.
4. **One writer for job state.** `bin/job` is the only code that writes `job.json`. It takes a file lock and validates every stage transition.
5. **Isolated branches.** Each job works in its own worktree on `fabrikmsta/<job-id>`. Your main checkout is never touched.

---

## Troubleshooting

| Symptom | Fix |
| :--- | :--- |
| Every job fails at `gate` | Run the checks script on the base branch (Quick start, step 2) until it exits `0`. If `checks.md` says `timed out`, raise `checks_timeout` |
| `fabrikmsta run` prints `no runnable a-chambear issues` | The issue needs the exact label `a-chambear` and must be open |
| A job stopped with an `ERROR:` line | Read `state/<name>/jobs/<job-id>/logs/<stage>-r<round>.stderr.log`. After fixing the cause, run `fabrikmsta run --project <name> --issue <n>` again to resume from the same stage |
| `rapid-mlx` model or port errors | Run `fabrikmsta doctor`. The model names it lists must match `projects/<name>.json` exactly |
| Fable 5.2 unavailable | Nothing to do: roles with a `fallback` retry on Opus 5.5. You'll see `falling back to claude:opus` in the output |

---

## Development

```bash
python3 -m unittest discover -s tests -v
ruff check .
ruff format --check .
```

Install Ruff once with `pipx install ruff` (or `uv tool install ruff`). It is a development tool only; the project itself stays standard library only. CI runs the same two commands and the tests on Python 3.10 and the newest 3.x for every pull request.

The suite uses temporary bare git repos and fake `gh`, `claude` and `codex` binaries. It makes no network calls and spends nothing.

```text
fabrikmsta/
├── bin/          fabrikmsta (CLI), job, gate, route, run-agent, doctor; _common, _skills, _board helpers
├── prompts/      Role prompt templates
├── projects/     _template.json, plus <name>.json and <name>.checks.sh per registered repo
├── docs/        plan.md (contracts), decisions.md (ADRs), designs/, reviews/
├── tests/        Unit and integration tests
├── dashboard.html  The board served by fabrikmsta serve
├── state/        Runtime job state and logs (gitignored)
└── worktrees/    Job worktrees (gitignored)
```

## License

MIT
