# fabrikmsta

Turn GitHub issues labeled `a-chambear` into tested, reviewed pull requests, for any local repository, from one central hub on your Mac.

fabrikmsta runs a fixed pipeline (intake → spec → build → gate → review → approve) where each role is an AI coding CLI you choose per project: Claude Code, OpenAI Codex, or a local Apple Silicon model through `rapid-mlx`. All job state, worktrees, prompts and check scripts live in this hub, so your target repositories stay clean.

- **Orchestrator:** Fable 5.2 at `medium` effort; falls back to Opus 5.5 at `high` effort when Fable is unavailable.
- **Safety default:** nothing merges without you. Approved PRs stop at the `a-chambear:ready` label.
- **No dependencies:** Python 3.10+ standard library only.

Design and contracts: [`docs/plan.md`](docs/plan.md). The state machine and safety model are a clean-room adaptation of [zazencodes/software-factory-claude-code-v2](https://github.com/zazencodes/zazencodes-season-3/tree/main/src/software-factory-claude-code-v2).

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
| `fabrikmsta serve [--port 8080]` | Local job board at `http://127.0.0.1:8080/dashboard.html` |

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
```

The suite uses temporary bare git repos and fake `gh`, `claude` and `codex` binaries. It makes no network calls and spends nothing.

```text
fabrikmsta/
├── bin/          fabrikmsta (CLI), job, gate, route, run-agent, doctor
├── prompts/      Role prompt templates
├── projects/     _template.json, plus <name>.json and <name>.checks.sh per registered repo
├── docs/plan.md  Architecture, contracts, verification checklist
├── tests/        Unit and integration tests
├── dashboard.html
├── state/        Runtime job state and logs (gitignored)
└── worktrees/    Job worktrees (gitignored)
```

## License

MIT
