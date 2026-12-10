# Install and use fabrikmsta

This guide takes you from a fresh checkout to your first pull request. For the full requirements list and configuration reference, see the [README](../README.md).

The short version: install the command, register a repository, write an issue with acceptance criteria, label it `a-chambear`, run it, then review the PR when it reaches `ready`.

## 0. Install fabrikmsta

1. **Install the prerequisites.** Use Python 3.10 or newer, Git, and GitHub CLI (`gh`). Authenticate `gh` with permission to read issues and create labels and pull requests in the repository you will register. Install the provider CLIs used by your project (`claude`, `codex`, and optionally `rapid-mlx`); the [README requirements](../README.md#requirements) explain what each one is for.

   ```bash
   python3 --version
   git --version
   gh auth status
   ```

2. **Get the hub checkout.** Skip this if you already have this repository on disk.

   ```bash
   git clone git@github.com:igmarin/fabrikmsta.git
   cd fabrikmsta
   ```

3. **Put the command on your PATH.** Run these commands from the hub's root directory:

   ```bash
   mkdir -p "$HOME/.local/bin"
   ln -sf "$PWD/bin/fabrikmsta" "$HOME/.local/bin/fabrikmsta"
   export PATH="$HOME/.local/bin:$PATH"
   fabrikmsta --help
   ```

   To keep the command available in new zsh terminals, add `export PATH="$HOME/.local/bin:$PATH"` to `~/.zshrc` if that directory is not already on your `PATH`.

4. **Configure your accounts.** Edit `config.json` so account login folders, provider settings, and secret variable names match your machine. Export any required secret values in your shell; store only variable names in the config. After you register a project, run `fabrikmsta doctor` and resolve `[fail]` lines for its accounts and engines. The [Accounts section](../README.md#accounts) has the field details.

The setup path is:

```mermaid
flowchart TD
    prereqs["Install Python, Git, gh, and the provider CLIs you use"] --> checkout["Clone or open the fabrikmsta checkout"]
    checkout --> link["Link bin/fabrikmsta into ~/.local/bin"]
    link --> config["Configure accounts and export required secrets"]
    config --> register["Register your repository"]
    register --> doctor["Run fabrikmsta doctor"]
    doctor -->|all required checks pass| first["Queue your first issue"]
    doctor -->|a check fails| fix["Fix the named config, login, or PATH issue"]
    fix --> doctor
```

## Use it

After setup, register a repository and drive a job from a labeled issue to a reviewed pull request. The `fabrikmsta` command runs the pipeline; you provide the ticket, approve any configured stops, and make the merge decision.

---

## 1. Register a repository

```bash
fabrikmsta init ~/path/to/your-repo
```

`init` writes `projects/<name>.json` and `projects/<name>.checks.sh`, and creates the `a-chambear*` labels on GitHub (the queue, waiting and stop labels). `<name>` defaults to the folder name, lowercased — override with `--name <name>`, skip labels with `--no-labels`.

Then check the accounts. Every role runs on a named account from `config.json`; the template lets the project use `claude-a`, `codex-a` and `mlx-local`, but you must point their login folders at your own and run `fabrikmsta doctor` until no `acct:` line is `[fail]`.

Make the checks script pass on the base branch before queuing anything:

```bash
(cd ~/path/to/your-repo && bash "$OLDPWD/projects/<name>.checks.sh")
```

Every job must pass this script, so a failing base branch means every job fails at the gate.

Start small: `"concurrency": 1` and `"end": "ready-pr"`, and leave `"stops"` empty unless you want a pause after plan or the gate.

---

## 2. Write the ticket

The ticket is the spec. A job is created from an open issue labeled `a-chambear`, and the body must contain:

```markdown
## Acceptance criteria

- AC-1: what must be true when the PR is ready
- AC-2: ...

## Steps to verify

- how a human checks each criterion
```

The criteria are copied **unchanged** into `criteria.json` — the runner never rewrites or rescopes them. If the body has no usable `## Acceptance criteria` section, the job stops at `needs-info` and says what is missing. A comment does not count; only an edit to the body does.

Add the label `a-chambear` to the issue on GitHub. You can also add `a-chambear:stop-plan`, `a-chambear:stop-build` or `a-chambear:stop-review` to add an approval stop for that job — nothing removes a stop.

---

## 3. Run it

```bash
fabrikmsta run --project <name> --issue <number>
```

Or, to process every open `a-chambear` issue (up to `concurrency` at a time), drop `--issue`:

```bash
fabrikmsta run --project <name>
```

`run` prints one line per job and finishes at `ready`, `paused`, `needs-info`, `needs-human` or `merged`. While `max_waiting_prs` PRs wait for you (default 3), no new job starts — merge or reject one first.

The normal path from issue to pull request looks like this. Missing criteria stop at `needs-info`; failed checks or criteria go back to `build`; errors and approval stops wait at `paused` for you to act.

```mermaid
flowchart LR
    issue["Issue has acceptance criteria and a-chambear label"] --> run["fabrikmsta run"]
    run --> plan["Plan"] --> build["Build and open draft PR"] --> gate["Run project checks"]
    gate -->|pass| verify["Verify each criterion"]
    gate -->|fail| build
    verify -->|all pass| review["Cross-provider review"]
    verify -->|criterion fails| build
    review -->|ready| human["Review PR and merge on GitHub"]
    issue -->|criteria missing| info["needs-info: edit issue body"]
    run -->|error or approval stop| paused["paused: fix cause, resume or approve"]
```

---

## 4. Where the job stands

```bash
fabrikmsta status                  # every project, waiting jobs oldest first
fabrikmsta status --project <name> # the job table for one project
fabrikmsta serve                   # the kanban board at http://127.0.0.1:8080/
```

The board shows each job in its column with a status line: `● running 4m12s` while a worker is alive, `stopped: build failed` plus the provider's error when a run failed, `idle · run fabrikmsta run to continue` otherwise. Under it, the stop reason, the last account and how many criteria pass. In Review, one chip per reviewer with its counts.

Click a card to read the job's files. The roles panel above the board lists each role's account, engine, fallbacks and skills, and the project's `concurrency` with how many jobs are running.

---

## 5. Act on a waiting job

| What you see | What it means | What to do |
| :--- | :--- | :--- |
| `ready` | Checks and criteria pass, review let the job end | Read the PR body (the evidence table) and merge on GitHub, or `feedback` |
| `needs-human` | The builder was blocked, verify saw no progress, `max_rounds` ran out, or a merge failed | Read `state/<name>/jobs/<job-id>/decision.md`, then `feedback` or `reject` |
| `needs-info` | The issue body has no usable criteria | Edit the issue body, then run again |
| `paused` | An approval stop, or a quota/auth failure/error/kill stopped a stage | Approval stop: `approve`. Otherwise: read `handoff-<n>.md`, fix the cause, `resume` |
| `rejected` | You rejected it | Nothing |

### Approval stops

A job stops `paused` with stop reason `approval: <stage>` after plan, after the gate passes, or after a review round, if the project's `stops` list includes that stage (or the issue carries `a-chambear:stop-<stage>`).

```bash
fabrikmsta approve <name>/<job-id>
```

### Paused jobs

Read `state/<name>/jobs/<job-id>/handoff-<n>.md` first — it names the wip branch (`fabrikmsta/<job-id>-wip-<n>`) that holds the interrupted work. For a failed model run, also read `logs/<stage>-r<round>.stderr.log`. Fix the cause (quota, auth, a killed worker), then:

```bash
fabrikmsta resume <name>/<job-id>
# or move it to another account of the same provider the project allows:
fabrikmsta resume <name>/<job-id> --account <account>
# or, for a review pause, whose account changes:
fabrikmsta resume <name>/<job-id> --account <account> --reviewer <name>
```

### Send feedback to a `ready` or `needs-human` job

```bash
fabrikmsta feedback --project <name> <job-id> "<what should change>"
fabrikmsta run --project <name> --issue <number>
```

### Reject a job

```bash
fabrikmsta reject --project <name> <job-id> "<reason>"
```

This closes the PR, removes the labels and marks the job `rejected`.

---

## 6. The board and the API

`fabrikmsta serve` binds `127.0.0.1` and serves only the board, `/api/state`, and files under `state/`. `/api/state` returns the full board payload — every project with its jobs, roles and the waiting list. The board refreshes every 3 seconds.

`/api/state` is also what a script can read: each job carries `stage`, `round`, `running`, `current_engine`, `last_error`, `waiting_reason`, `stop_reason`, `account`, `criteria_passing`, `waiting_since` and `review_status`. The findings' text is never in the payload — only counts.

---

## 7. Records and backups

Every project keeps a git repository under `state/<name>/`. The runner commits the job folders at the end of every stage, so the records are always at the last stage boundary. If `records_remote` is set, the records push there; `fabrikmsta status` says when they are not pushed.

The wip branch (`fabrikmsta/<job-id>-wip-<n>`) holds the worktree when a stage pauses. `save_wip` resets the worktree to `stage_commit` only after verifying the wip commit holds the whole worktree — a failed check leaves the worktree untouched.

---

## 8. Checks

| What | Command |
| :--- | :--- |
| Config and engines | `fabrikmsta doctor` |
| Full test suite | `python3 -m unittest discover -s tests -v` |
| Lint | `ruff check .` and `ruff format --check .` |
| One job's state | `fabrikmsta status --project <name>` |
| One job's files | `ls state/<name>/jobs/<job-id>/` |

---

## 9. Troubleshooting

| Symptom | Fix |
| :--- | :--- |
| Every job fails at `gate` | Run the checks script on the base branch (step 1) until it exits 0. If `checks.md` says `timed out`, raise `checks_timeout` |
| `run` prints `no runnable a-chambear issues` | The issue needs the exact label `a-chambear` and must be open |
| `run` prints `no new job, ... max_waiting_prs` | Merge or reject a `ready` PR, or raise `max_waiting_prs` in `config.json` |
| A job is in `needs-info` | The `fabrikmsta: needs info` comment on the issue says what is missing. Add an `## Acceptance criteria` list to the body, then run again |
| A job stopped with an `ERROR:` line | The line names the cause. After fixing it, run `fabrikmsta run --project <name> --issue <n>` again to resume from the same stage |
| A job is `paused` | `fabrikmsta status` shows why and the command to run. Approval stop: `approve`. Otherwise: fix the cause, then `resume` |
| A project does not load | The error names the key. Common causes: a role or reviewer on the builder's provider, an account missing from `allowed_accounts`, or `"end": "merge"` without `"review_mode": "blocking"` |
| `rapid-mlx` model or port errors | Run `fabrikmsta doctor`. The model names it lists must match `projects/<name>.json` exactly |
