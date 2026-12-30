# fabrikmsta

[![CI](https://github.com/igmarin/fabrikmsta/actions/workflows/ci.yml/badge.svg)](https://github.com/igmarin/fabrikmsta/actions/workflows/ci.yml)

A multi-provider software factory: it turns a GitHub issue labeled `a-chambear` into a tested, reviewed pull request, for any local repository, from one hub on your Mac.

It is built for one person who runs agent teams across personal, open source and client projects at the same time, on several accounts (Claude, ChatGPT/Codex, local models through `rapid-mlx`). Planning stays with you: you and an agent write each ticket (description, acceptance criteria, steps to verify) and you set the label. fabrikmsta does the building, checking, verifying and reviewing, and shows where every job stands.

## Status

**Works today.** A fixed pipeline (plan → build → gate → verify → review → end), roles on named Claude Code, Codex, `rapid-mlx` or Claude-compatible accounts chosen per project, and a read-only kanban board. Job state lives in files and in a git records repository per project, so a job survives a crash or an empty quota and resumes, on another account if you want. Per-project stops and ends, executed proof for each acceptance criterion, and review by a provider other than the builder's.

**Design.** The source of truth for how the runner is changing is [the design](docs/designs/durable_agent_jobs_design.md).

**By design.** Nothing merges without you. A job stops at the `a-chambear:ready` label unless you set `"end": "merge"` and `"review_mode": "blocking"`. No third-party dependencies: Python 3.10+ standard library only.

The state machine and safety model are a clean-room adaptation of [zazencodes/software-factory-claude-code-v2](https://github.com/zazencodes/zazencodes-season-3/tree/main/src/software-factory-claude-code-v2).

## Documentation

| Document | What it holds |
| :--- | :--- |
| [docs/how-to.md](docs/how-to.md) | How to use the runner: register, queue, drive and act on jobs |
| [docs/plan.md](docs/plan.md) | Architecture and contracts of the runner as it works today |
| [docs/decisions.md](docs/decisions.md) | Decision log (ADRs) |
| [docs/designs/](docs/designs/) | Designs: [durable agent jobs RFC](docs/designs/durable_agent_jobs.md) and [design](docs/designs/durable_agent_jobs_design.md); [kanban board and roles](docs/designs/kanban_dashboard_and_roles.md) (built) |
| [docs/reviews/](docs/reviews/) | Reviewer reports behind those decisions, one folder per review |

---

## Requirements

| Tool | Needed for | Check it works |
| :--- | :--- | :--- |
| `python3` 3.10+ | Everything | `python3 --version` |
| `git` | Worktrees, branches, job records | `git --version` |
| [`gh`](https://cli.github.com/) | Issues, labels, PRs | `gh auth status` (needs push and label rights on the target repo) |
| `claude` (Claude Code) | The verifier and the reviewers in the template, any `rapid-mlx` or Claude-compatible account, and the `/fabrikmsta` skill | `claude --version` |
| `codex` (OpenAI Codex CLI) | The planner and the builder in the template | `codex --version` |
| `rapid-mlx` | Optional. Local models for any role or reviewer | `curl -s 127.0.0.1:8101/v1/models` (or port `8000`) |

You only need the engines your `projects/<name>.json` files use. `fabrikmsta doctor` checks just those (and all of them before any project is registered).

---

## Install

Run from the root of this repository:

```bash
mkdir -p ~/.local/bin
ln -sf "$PWD/bin/fabrikmsta" ~/.local/bin/fabrikmsta
fabrikmsta doctor
```

Expected output: one `[ok]` line per installed engine and per profile in `config.json`, plus `[warn] projects none registered yet` until you register a repo. If `fabrikmsta` is not found, add `~/.local/bin` to your `PATH`.

---

## Quick start: your first repository

Takes about 10 minutes, plus one pipeline run (usually 5 to 30 minutes, depending on the issue).

1. **Register the repo.** This writes `projects/<name>.json` and `projects/<name>.checks.sh`, and creates the `a-chambear*` labels from `config.json` on GitHub (the queue, waiting and stop labels).

   ```bash
   fabrikmsta init ~/path/to/your-repo
   ```

   `<name>` defaults to the folder name, lowercased. Override it with `--name <name>`. Skip label creation with `--no-labels`.

2. **Check the accounts.** Every role runs on a named account from `config.json` (see [Accounts](#accounts)). The template lets the project use `claude-a`, `codex-a` and `mlx-local`; point their login folders at your own and run `fabrikmsta doctor` until no `acct:` line is `[fail]` (a `[warn]` names a setting worth fixing, such as a codex account without its own `CODEX_HOME`).

3. **Make the checks script pass on your base branch.** `init` guesses a test command from `Cargo.toml`, `Gemfile`, `package.json` or `pyproject.toml`. Every job must pass this script, so if it fails on `main`, every job fails.

   ```bash
   $EDITOR projects/<name>.checks.sh
   (cd ~/path/to/your-repo && bash "$OLDPWD/projects/<name>.checks.sh")
   ```

   Expected: exit code `0`.

4. **Start small.** In `projects/<name>.json`, set `"concurrency": 1` for the first runs and leave `"end": "ready-pr"`. To read the plan before anything is built, set `"stops": ["plan"]`.

5. **Write and queue one issue.** The issue body needs an `## Acceptance criteria` heading with one list item per criterion (`AC-1`, `AC-2`, ... are kept if you write them, numbered by position if not), and may have `## Steps to verify`. On GitHub, add the label `a-chambear` to one small issue written that way.

6. **Run it.**

   ```bash
   fabrikmsta run --project <name> --issue <number>
   ```

   Expected: the last lines read `<name>/<job-id>: finished at ready` and the job table (or `paused`, `needs-info` / `needs-human`, see [Job outcomes](#job-outcomes)).

7. **Review and merge the PR on GitHub.** The PR body holds the evidence table: each criterion, the check that proves it and what the check printed. `fabrikmsta status --project <name>` shows the PR number, rounds, cost and elapsed time.

To process every open `a-chambear` issue (up to `concurrency` at a time), drop `--issue`:

```bash
fabrikmsta run --project <name>
```

---

## Pipeline

Each job moves through fixed stages. A failed check or a failed criterion sends the job back to `build`, and so does a blocking review finding when `review_mode` is `blocking`. The waiting states (`needs-info`, `needs-human`, `paused`, `ready`) stop it until you act.

```mermaid
stateDiagram-v2
    state "needs-info" as needs_info
    state "needs-human" as needs_human
    [*] --> needs_info : criteria missing or unreadable
    [*] --> plan : criteria.json read
    needs_info --> plan : owner edits the issue body
    plan --> build : plan.md written
    build --> gate : builder pushed, draft PR opened
    gate --> verify : GATE: PASS
    gate --> build : GATE: FAIL
    gate --> needs_human : last round failed
    verify --> review : every criterion passes
    verify --> build : a criterion fails
    verify --> needs_human : no progress or rounds exhausted
    review --> ready : advice mode, or no blocking finding
    review --> merging : end is merge, blocking mode, no blocking finding
    review --> build : a blocking finding
    review --> needs_human : last round failed (blocking finding)
    review --> paused : a reviewer unreadable twice (non-advice)
    ready --> merged : you merge on GitHub
    merging --> merged : the runner merges
    ready --> build : you give feedback
    ready --> rejected : you reject the job
    merging --> needs_human : the merge failed
    needs_human --> build : you send it back
    needs_human --> rejected : you reject the job
    needs_info --> rejected : you reject the job
    plan --> paused : quota / auth / error / kill
    build --> paused : quota / auth / error / kill
    gate --> paused : quota / auth / error / kill
    verify --> paused : quota / auth / error / kill
    review --> paused : quota / auth / error / kill
    paused --> plan : resume (stage it left)
    paused --> build : resume
    paused --> gate : resume
    paused --> verify : resume
    paused --> review : resume
    paused --> ready : resume
    paused --> merging : resume
```

The approval stops are the one exception to the paused-at-end rule: a job stops `paused` with stop reason `approval: <stage>` after plan, after the gate passes, or after a review round, and waits for your `fabrikmsta approve`. See [Stops and ends](#stops-and-ends).

The end values (`draft-pr`, `ready-pr`, `merge`) decide where a `ready` job ends:

```mermaid
flowchart LR
    review["review stage<br/>blocking or advice"] --> pick{"the end<br/>(most cautious wins)"}
    pick -->|draft-pr| ready["ready<br/>PR stays a draft"]
    pick -->|ready-pr| ready2["ready<br/>PR marked ready"]
    pick -->|merge| merging["merging<br/>the runner merges"]
    ready -->|you merge| merged(["merged"])
    ready2 -->|you merge| merged
    merging --> merged
```

When `max_rounds` runs out, or verify sees no progress (a criterion that also failed the last time verify ran, or that passed before and fails now), the job goes to `needs-human` instead of back to `build`.

### Stops and ends

The two things that can stop a job for you are an approval stop and a waiting state.

- **`stops`** lists the stages after which a job waits, `paused` with stop reason `approval: <stage>`, for your `fabrikmsta approve <project>/<job>`:
  - `plan`: after `plan.md` is written, before the build.
  - `build`: after the gate passes, before the verifier spends a model call.
  - `review`: after every review round.

  An issue label `a-chambear:stop-<stage>` adds that stop for one job; nothing removes one. A job copies its stops when it is created, so a later edit to the project file does not change them.
- **`end`** is where a job finishes, most cautious first: `draft-pr` (the PR stays a draft), `ready-pr` (the PR is marked ready for review) or `merge` (the runner syncs with the base branch, runs the gate again and merges). A job keeps the end it was created with, but an edit to the project file can make it more cautious, never less. `merge` needs `"review_mode": "blocking"`, and on a client project also `"client_allows_merge": true`.
- **`max_waiting_prs`** in `config.json` (default `3`) caps the PRs that wait for you. When that many jobs across all projects are `ready`, `fabrikmsta run` starts no new job and says which PRs to merge or reject first. Jobs already running go on.

### Review: advice or blocking

Every reviewer in `reviewers` runs in parallel each review round and writes `round-<n>/review-<name>.md`: a `## Summary`, then exactly one fenced `json` block with its list of findings. Each finding has a `class` (`criterion`, `regression`, `security` or `note`), an `ac`, `steps` and `text`. A `criterion` finding blocks only if its `ac` is an ID in `criteria.json`; a `regression` or `security` finding blocks only with steps to reproduce. Anything else is kept as a `note`. A review without exactly one readable block did not run: the runner runs that reviewer once more, then stops the job for you (in `advice` mode it goes on and the PR comment says so).

- **`advice`** (default): findings never send the job back. They are posted as one PR comment (security findings as a count only), and the job goes on to its end. `state/<project>/review_stats.json` lists the PRs reviewed this way.
- **`blocking`**: a blocking finding sends the job to the next build round, or to `needs-human` on the last round.

A reviewer with `when_paths` (a list of globs, such as `["docs/**"]`) runs only when the branch changes a matching file; otherwise it is recorded as skipped. Leave `when_paths` off the security reviewer.

### Job outcomes

| Stage | Meaning | What you do |
| :--- | :--- | :--- |
| `ready` | Checks and criterion scripts passed, and review let the job end (in `advice` mode, read the advice comment) | Review and merge the PR on GitHub, or `feedback` |
| `needs-human` | The builder was blocked, verify saw no progress, `max_rounds` ran out, or a merge failed | Read `state/<name>/jobs/<job-id>/decision.md`, then `feedback` or `reject` |
| `needs-info` | The issue body has no usable acceptance criteria | Edit the issue body (a comment does not count), then run again |
| `paused` | An approval stop (`approval: <stage>`), or a quota, auth failure, error or kill stopped a stage | `fabrikmsta approve` for an approval stop; otherwise fix the cause, then `fabrikmsta resume` |
| `rejected` | You rejected it | Nothing |
| `merged` | Merged (only with `"end": "merge"`, or you merged a `ready` PR) | Nothing |

### What you see on GitHub

- **The status comment.** The issue has one fabrikmsta status comment, edited on every stage change: stage, stop reason, criteria passing, round and account. It shows only known stage names, stop reasons and account names, never paths or log text, because clients can read the issue.
- **The evidence table.** After every verify, the PR body lists each criterion, the command that checked it, what it printed and its exit status.
- **The advice comment.** In `advice` mode, one PR comment holds each reviewer's findings for the last round.

## Roles

Each stage is one role. Prompts live in `prompts/`; engines come from `roles` and `reviewers` in `projects/<name>.json`. Every role writes its result to the job folder, `state/<name>/jobs/<job-id>/`.

| Role | What it does | Writes | What moves the job on |
| :--- | :--- | :--- | :--- |
| `planner` | Turns the ticket's acceptance criteria into a plan; writes no code. Uses `roles.plan`, or `roles.build` if there is none | `plan.md` | One `## <ID>` section per criterion in `criteria.json` |
| `builder` | Implements the plan, commits, pushes. The runner opens the draft PR (`Closes #<n>`) after the first push | code commits, `build.md` | First line `STATUS: READY` or `STATUS: BLOCKED` |
| `gate` (script) | Runs `projects/<name>.checks.sh` and the optional `security_checks` script, blocks changes to `protected_paths` and, once the check scripts are committed, to this job's scripts and to anything else in `checks_dir` | `round-<n>/checks.md`, `checks.log` | `GATE: PASS` or `GATE: FAIL` (back to `build`) |
| `verifier` | Once per job, turns each acceptance criterion into a check script; `bin/verify` replays the scripts every round, with no model. Must run on a provider other than the builder's | check scripts `<checks_dir>/<job-id>/<ID>.sh`, `round-<n>/verifier.md`; `bin/verify` writes `round-<n>/evidence.json` | Every script exits `0` |
| `reviewer` | Reviews the diff in parallel: every reviewer in the `reviewers` map runs each round (unless `when_paths` skips it), in a read-only mode, on a provider other than the builder's | `round-<n>/review-<name>.md` | The findings block (see [Review](#review-advice-or-blocking)) |

The board's roles panel shows the same table for each project as it is configured, including fallbacks and skills.

---

## Architecture

One CLI (`fabrikmsta`) drives a fixed pipeline; a small set of helper modules owns every piece of it. The only code that writes `job.json` is `bin/job`, and the only code that writes the records repo is `bin/fabrikmsta` — that split is what makes a crash resumable.

```mermaid
flowchart TD
    issue(["issue labeled<br/>`a-chambear`"]) --> cli["fabrikmsta<br/>(bin/fabrikmsta)<br/>the CLI and driver"]
    cli --> job["job<br/>(bin/job)<br/>the state machine<br/>only writer of job.json"]
    cli --> gate["gate<br/>(bin/gate)<br/>checks + protected paths"]
    cli --> verify["verify<br/>(bin/verify)<br/>replays check scripts"]
    cli --> runagent["run-agent<br/>(bin/run-agent)<br/>provider calls"]
    cli --> doctor["doctor<br/>(bin/doctor)<br/>config checks"]

    cli --> accts["_accounts<br/>profiles, env, secrets"]
    cli --> board["_board<br/>the board's state"]
    cli --> common["_common<br/>config, lock, worktree"]
    cli --> criteria["_criteria<br/>criteria.json parsing"]
    cli --> record["_record<br/>records repo, wip branches"]
    cli --> skills["_skills<br/>SKILL.md loading"]

    runagent --> providers["claude / codex /<br/>rapid-mlx / gateways"]
    gate --> checks["projects/<name>.checks.sh"]
    verify --> scripts["checks_dir/<job-id>/<ID>.sh"]
    record --> records["state/<name>/<br/>git records repo"]
    job --> records
    board --> api["/api/state<br/>(dashboard.html)"]
```

### The state machine

```mermaid
stateDiagram-v2
    state "needs-info" as needs_info
    state "needs-human" as needs_human
    [*] --> needs_info
    [*] --> plan
    needs_info --> plan : body edited
    plan --> build
    build --> gate
    gate --> verify
    gate --> build
    verify --> review
    verify --> build
    review --> ready
    review --> merging
    review --> build
    ready --> merged
    merging --> merged
    needs_human --> build
    paused --> plan
    paused --> build
    paused --> gate
    paused --> verify
    paused --> review
    paused --> ready
    paused --> merging
    note right of plan
        Any of plan, build, gate, verify, review
        can pause on quota / auth / error / kill
    end note
```

### The board's data flow

The dashboard is read-only: it renders `/api/state` and nothing else. Every number on a card comes from a small set of files in `state/<name>/jobs/<job-id>/`.

```mermaid
flowchart LR
    jobjson["job.json<br/>stage, round, attempts"] --> view["job_view()<br/>bin/_board.py"]
    runjson["running.json<br/>pid, engine, groups"] --> view
    events["events.jsonl<br/>stage_start, error, paused"] --> view
    evidence["round-*/evidence.json<br/>exit codes"] --> view
    review["round-*/review-*.md<br/>findings"] --> view
    view --> state["build_state()<br/>/api/state"]
    state --> dash["dashboard.html<br/>the kanban board"]
```

### Job records

Every project keeps a git repository under `state/<name>/`. The runner commits the job folders at the end of every stage, so a crash leaves the records exactly at the last stage boundary.

```mermaid
flowchart TD
    subgraph hub["hub"]
        jobs["state/<name>/jobs/<job-id>/<br/>job.json, build.md,<br/>round-*/evidence.json"]
        logs["logs/<stage>-r<round>.json<br/>+ .log"]
        handoff["handoff-<n>.md<br/>on a pause"]
    end
    subgraph remote["records_remote"]
        repo["git records repo<br/>one branch per project"]
    end
    jobs --> repo
    logs --> repo
    handoff --> repo
    repo -->|pushed by _commit_stage| remote
```

The wip branch (`fabrikmsta/<job-id>-wip-<n>`) holds the worktree when a stage pauses; `save_wip` resets the worktree to `stage_commit` after verifying the wip commit holds the whole worktree.

---

## The board

`fabrikmsta serve` starts a read-only board at `http://127.0.0.1:8080/`. It refreshes every 3 seconds. Each job is a card in the column for its stage; the column header's dot has the stage color. A **Waiting on me** column first lists every job, across projects, that waits for an answer from you (`needs-info`, `needs-human`, `paused`), oldest first, with the command that moves it on. Those stages have no column of their own, so each waiting job shows once.

| Column | Stages | Color |
| :--- | :--- | :--- |
| Plan | `plan` | purple |
| Build | `build` | orange |
| Gate | `gate` | yellow |
| Verify | `verify` | blue |
| Review | `review` | teal |
| Merging | `merging` | pink |
| Ready to merge | `ready` | green |
| Done | `merged`, `rejected` | grey |

Each card's status line tells you whether work is happening:

- **● running 4m12s** (pulsing green): a worker process is alive for this job. The timer is the time in the current stage.
- **stopped: build failed** (red), plus the provider's error: the last run failed. Fix the cause, then run `fabrikmsta run` again to resume.
- **idle · run fabrikmsta run to continue** (grey): nothing is running and nothing failed, for example after you pressed Ctrl-C.
- In **Waiting on me**: why the job is waiting (the missing criteria, the escalation reason, or the stop reason) and for how long.

Under it, a line shows the stop reason, the last account and how many criteria pass; a field with no value is left out. The engine line shows the engine of the current role; in Review, one chip per reviewer with its counts (`1 blocking, 2 notes`), `skipped`, `unreadable`, `…` while reviewing, or `–` when there is nothing yet. The board never shows the findings' text. Click a card to read the job's files. The roles panel above the board lists each role's account, engine, fallbacks and skills, and the project's `concurrency` with how many jobs are running.

The server binds to `127.0.0.1` and serves only the board, `/api/state`, and files under `state/`.

---

## Commands

| Command | What it does |
| :--- | :--- |
| `fabrikmsta doctor` | Checks `gh`, the engines your projects use, profiles, accounts and every registered project (including its records remote) |
| `fabrikmsta init <repo_path> [--name N] [--no-labels]` | Registers a repo and creates the `a-chambear*` labels |
| `fabrikmsta run --project P [--issue N]` | Runs one issue, or every queued issue, until each job reaches a waiting or final stage. Starts no new job while `max_waiting_prs` PRs wait for you |
| `fabrikmsta resume P/<job> [--account A] [--reviewer R]` | Continues a `paused` job at the stage it left, optionally on another account of the same provider that the project allows. For a job paused in review, `--reviewer` names whose account changes |
| `fabrikmsta approve P/<job>` | Continues a job stopped at an approval stop |
| `fabrikmsta status` | The waiting view: one table of every job waiting for you across projects, oldest first, with stage, stop reason, time waiting, criteria passing, round, account and the command that moves it on |
| `fabrikmsta status --project P` | Job table for one project: stage, round, PR, cost, elapsed time |
| `fabrikmsta feedback --project P <job> "<text>"` | Sends your instructions to a `ready` or `needs-human` job and queues another build round. Run `fabrikmsta run` afterwards |
| `fabrikmsta reject --project P <job> "<reason>"` | For a `needs-info`, `needs-human` or `ready` job: closes the PR, removes the labels, marks the job `rejected` |
| `fabrikmsta serve [--port 8080]` | Read-only kanban board at `http://127.0.0.1:8080/` (see [The board](#the-board)) |

Both `status` forms also say when a project's job records are not pushed.

---

## Project configuration (`projects/<name>.json`)

`fabrikmsta init` copies [`projects/_template.json`](projects/_template.json). Keys:

| Key | Default | Meaning |
| :--- | :--- | :--- |
| `repo_path` | set by `init` | Absolute path to the local clone |
| `base_branch` | `main` | Branch that job branches start from and PRs target |
| `merge_method` | `squash` | Passed to `gh pr merge` |
| `concurrency` | `2` | Jobs running at the same time |
| `max_rounds` | `3` | Build rounds before a job escalates to `needs-human` |
| `checks_timeout` | `1800` | Seconds the checks script, or one criterion script, may run before it is killed and fails |
| `worktree_mode` | `hub` | `hub`: worktrees in `worktrees/<name>/<job-id>`. `repo`: `<repo>/.worktrees/<job-id>`, for toolchains that need checkouts inside the repo (add `.worktrees/` to that repo's `.gitignore`) |
| `protected_paths` | `[]` | fnmatch patterns. The gate fails any branch that modifies or deletes a match |
| `security_checks` | — | Optional. A second script under `projects/` that the gate also runs |
| `stops` | `[]` | Stages after which a job waits for your approval: any of `plan`, `build`, `review` |
| `end` | `ready-pr` | Where a job ends: `draft-pr`, `ready-pr` or `merge`, most cautious first |
| `review_mode` | `advice` | `advice` posts findings as a PR comment and goes on; `blocking` lets findings send the job back. `end: "merge"` requires `blocking` |
| `client` | `false` | Marks a client project. `end: "merge"` on one also needs `client_allows_merge: true`, and `doctor` warns if `checks_fresh_checkout` is not `true` |
| `allowed_accounts` | — | Required. The `config.json` accounts this project may use |
| `env_allow` | `[]` | Non-secret shell variables passed to every role. Keys starting with `ANTHROPIC_`, `CLAUDE_`, `CODEX_` or `OPENAI_` are refused: they select an account |
| `records_remote` | `""` | Required. Git remote that job records are pushed to. `""` keeps them local |
| `checks_dir` | `.fabrikmsta/checks` | Where the verifier's per-criterion check scripts live, one folder per job: `<checks_dir>/<job-id>/<ID>.sh`. Only a script the verifier wrote for that job counts |
| `checks_fresh_checkout` | `false` | Run every acceptance check in a fresh checkout of the recorded commit, so ignored or uncommitted files cannot make a check pass. The scripts must then install what they need |
| `ticket_sections` | `{criteria, steps}` | Which `##` headings in the issue hold the acceptance criteria and the steps to verify |
| `roles` | see below | Engines for `plan`, `build` and `verifier`. The verifier must be on a provider other than the builder's |
| `reviewers` | see below | Reviewers that run on every review round, in parallel. At least one is required, none on the builder's provider. Each may add `when_paths` |

### Engine specs

Every role and reviewer is an engine spec. Written out in full:

```json
{
  "account": "claude-a",
  "model": "fable",
  "effort": "medium",
  "fallback": [{ "account": "claude-a", "model": "opus", "effort": "high" }]
}
```

| Field | Required | Values |
| :--- | :--- | :--- |
| `account` | yes | An account from `config.json` that the project lists in `allowed_accounts`. The account decides the provider |
| `model` | yes | A model name the provider's CLI accepts |
| `effort` | no | `low`, `medium`, `high`, `xhigh`, `max`. Passed as `claude --effort` or `codex -c model_reasoning_effort=` |
| `fallback` | no | Engine specs tried in order when the previous one reports the model unavailable. A quota, auth or other failure pauses the job instead |
| `skills` | no | Paths to `SKILL.md` files or skill directories. Each one is appended to that role's prompt. A fallback inherits the primary's skills unless it sets its own. A missing file fails the stage before any model call, and `doctor` reports it |
| `when_paths` | no | Reviewers only. Globs (`*` and `**` both cross `/`); the reviewer runs only when the branch changes a matching file |

A role, a reviewer, a `fallback` item or a whole `roles`/`reviewers` entry can also be a **profile** (a named account, model and optional effort in `config.json`), a **full spec** written as above, or a **profile plus overrides** (`{"profile": "builder", "effort": "low"}`). A profile's account must still be listed in the project's `allowed_accounts`. An unknown profile name stops the load and lists the defined ones.

Skills give a role your existing expertise, but skip them on small local models: a 10 to 30 KB skill crowds their context. Only `SKILL.md` is added, not the skill's other files.

### Accounts

`config.json` has an `accounts` object: each account is a name for one provider login and its environment. A project may use any account listed in its `allowed_accounts`.

```json
"accounts": {
  "claude-a": { "provider": "claude", "env": { "CLAUDE_CONFIG_DIR": "~/.claude-personal" } },
  "codex-a": { "provider": "codex" },
  "mlx-local": { "provider": "rapid-mlx" }
}
```

An account's `provider` is `claude`, `codex`, `rapid-mlx` or `claude-compatible` (a gateway: set `base_url` and name its key in `secrets`). `env` holds that login's variables, such as the login folder (`CLAUDE_CONFIG_DIR`, `CODEX_HOME`). `secrets` names the shell variables that hold its keys, never their values; the records scan refuses any file that contains one. `only_projects` limits an account to the projects it lists.

A role gets only a few base shell variables (`PATH`, `HOME`, `LANG`, `TERM`, `TMPDIR`, `USER`), its account's `env` and `secrets`, and the project's `env_allow`. Claude workers start clean: they skip your personal `~/.claude` setup (global `CLAUDE.md`, hooks, plugins, MCP servers) and any variables from a Claude Code session you launched them from. Repo conventions reach them because each prompt tells the agent to read the repo's `AGENTS.md` / `CLAUDE.md`.

`error_patterns` in `config.json` sorts a failed run into `quota`, `auth` or `model-unavailable` per provider. The patterns shipped are placeholders until real messages are captured.

To change a role's prompt for one project only, copy it from `prompts/` to `projects/<name>/prompts/` and edit the copy.

### Job records

`state/<name>/` is a git repository: the runner commits the job folders at the end of every stage and pushes them to `records_remote` when it is set. A stage paused by a quota, an auth failure, an error or a kill (not an approval stop) first saves the worktree to a `fabrikmsta/<job-id>-wip-<n>` branch and writes `handoff-<n>.md`, so `fabrikmsta resume` can continue where it stopped. `fabrikmsta doctor` checks the records remote; `fabrikmsta status` says when records are not pushed.

---

## Safety model

1. **Label gate.** Only open issues labeled `a-chambear` become jobs. `bin/job create` refuses anything else.
2. **Prompt-injection barrier.** `issue.md` keeps only comments from the issue author and your `gh` account, quoted under a "data, not instructions" banner. The criteria are copied from the issue body unchanged.
3. **Checks a branch cannot weaken.** The gate runs `projects/<name>.checks.sh` from this hub, never from the job branch, and refuses any change to `protected_paths` or, once the job's check scripts are committed, to `<checks_dir>/<job-id>/` or to anything else the branch changed in `checks_dir`.
4. **Proof from another provider.** The verifier and every reviewer must run on a provider other than the builder's; a project file that breaks this does not load. A reviewer on a `claude-compatible` gateway only gets a `doctor` warning, because its real model is unknown. A project with `"cross_provider": false` opts out of this rule (for a hub with one provider); `doctor` then prints a `[warn]` for it.
5. **One writer for job state.** `bin/job` is the only code that writes `job.json`. It takes a file lock and validates every stage transition.
6. **Isolated branches and accounts.** Each job works in its own worktree on `fabrikmsta/<job-id>`. Your main checkout is never touched. Each role runs on a named account with only the variables it is given.
7. **No secrets in records.** A stage commit that would put a `secrets` value into the records repository is refused.
8. **Merge safety.** A job only merges on its own when `end` is `merge`, and that requires `review_mode: "blocking"` so the reviewers can block it. A client project additionally needs `client_allows_merge: true`.

---

## Troubleshooting

| Symptom | Fix |
| :--- | :--- |
| Every job fails at `gate` | Run the checks script on the base branch (Quick start, step 3) until it exits `0`. If `checks.md` says `timed out`, raise `checks_timeout` |
| `fabrikmsta run` prints `no runnable a-chambear issues` | The issue needs the exact label `a-chambear` and must be open |
| `fabrikmsta run` prints `no new job, ... max_waiting_prs` | Merge or reject a `ready` PR, or raise `max_waiting_prs` in `config.json` |
| A job is in `needs-info` | The `fabrikmsta: needs info` comment on the issue says what is missing. Add an `## Acceptance criteria` list to the issue body, then run again |
| A job stopped with an `ERROR:` line (and is not `paused`) | The line names the cause. After fixing it, run `fabrikmsta run --project <name> --issue <n>` again to resume from the same stage |
| A job is `paused` | `fabrikmsta status` shows why and the command to run. `approval: <stage>`: `fabrikmsta approve <project>/<job>`. Otherwise read `handoff-<n>.md` and, for a failed model run, `logs/<stage>-r<round>.stderr.log` in `state/<name>/jobs/<job-id>/`; fix the cause (quota, auth, a killed worker), then `fabrikmsta resume <project>/<job>`, with `--account` to move it to another account |
| A project does not load | The error names the key. Common causes: a role or reviewer on the builder's provider, an account missing from `allowed_accounts`, or `"end": "merge"` without `"review_mode": "blocking"` |
| `rapid-mlx` model or port errors | Run `fabrikmsta doctor`. The model names it lists must match `projects/<name>.json` exactly |
| After updating the runner, `gate` fails a job on `A <checks_dir>/<ID>.sh` | The job recorded its checks before each job got its own folder, and they are not carried over. Merge or reject such jobs before updating. One already stuck ends in `needs-human`: `fabrikmsta reject` it, and to start the issue again remove `state/<name>/jobs/<job-id>/`, its worktree and its branch |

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
├── bin/          fabrikmsta (CLI), job, gate, verify, run-agent, doctor; _accounts, _board, _common, _criteria, _record, _skills helpers
├── prompts/      Role prompt templates
├── projects/     _template.json, plus <name>.json and <name>.checks.sh per registered repo
├── docs/        plan.md (contracts), decisions.md (ADRs), designs/, reviews/
├── tests/        Unit and integration tests
├── dashboard.html  The board served by fabrikmsta serve
├── state/        Runtime job state and logs, one records repository per project (gitignored)
└── worktrees/    Job worktrees (gitignored)
```

## License

MIT
