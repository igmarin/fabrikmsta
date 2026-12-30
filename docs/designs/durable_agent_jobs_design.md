# Durable agent jobs with a measured review step

*   **Author:** Ismael Marin
*   **Status:** Draft
*   **Date:** 2026-12-03
*   **Predecessor:** [RFC: durable agent jobs](durable_agent_jobs.md)
*   **Engine:** fabrikmsta (this repo), chosen by the author on 2026-12-03

--------------------------------------------------------------------------------

## Overview

Ismael builds software with coding agents on personal projects, open source
projects and client work, often on all three at once and on several accounts.
He wants to work as a manager: agents plan nothing on their own, but they build,
check and review the tickets he has approved, and he sees where every job
stands.

This design changes fabrikmsta, the Python runner in this repository, so that:

1. a job's state lives in files and git, written by the runner at the end of
   each stage, not inside one chat session;
2. each project says, in its own configuration, where a job stops for him;
3. a PR reaches him with executed proof for each acceptance criterion, and
   with a review by a provider other than the builder's.

Planning does not change. He and an agent write each ticket in a live
conversation (title, description, acceptance criteria, steps to verify,
references) and he sets the "ready" label. A job starts from that label.

## The Problem

Two failures, both observed by the author in his current way of working.

**1. A job lives inside one long chat session.** The session is compacted or
handed off as it grows. When an account reaches zero quota and no handoff was
written, the job's context is lost and he retypes it. When he switches from a
client project to a personal one, nothing shows him where each job stands.

**2. He rejects PRs that agents approved.** The orchestrator that planned and
launched the work also reviews it, and he does not trust that check. At every
PR he opens Cline and ChatGPT by hand, asks each to review, asks targeted
questions ("does this cover security aspect X?", "is this screen intuitive?")
and reviews it himself. Rework takes 3 to 6 rounds, and a fix for one finding
often breaks something that was already done. Results are good on his Rails
and Rust projects, where strong executable checks exist, and mixed elsewhere.

fabrikmsta was built in one day as a proof of concept for this. It already
reads labeled issues, runs a builder and parallel reviewers in a loop of up to
3 rounds, writes job state to disk, runs per-project checks and shows a board.
It has never completed a job. It has no notion of an account, treats running
out of quota like any other error, rewrites the ticket's criteria in a spec
stage (3 criteria became 8 in its one recorded job), gives every role the full
shell environment, and lets a fallback pick any provider.

## Goals

Each goal has its own measure, because the three parts can succeed or fail
independently. Goals are in build order.

*   **G0. Rejection log.** Every PR he reviews gets one line: project, ticket,
    whether agents approved it, his verdict, round, and the cause of each
    rejection. On no-stop projects it also records defects found after merge.
    *Measure:* a rejection rate and a list of causes exist for the last 10 to
    20 PRs before any runner change ships, so later goals can be compared to
    it.
*   **G1. Job record per stage.** At the end of each stage the runner, not the
    agent, writes the job record and commits it. A new process with no chat
    history can continue the job from the record and the git branch alone.
    *Measure:* of jobs interrupted, the share restarted with no context
    retyped by him. Target: all of them.
*   **G2. Accounts and a paused state.** Each attempt records which account
    and model ran it. Running out of quota pauses the job and names the
    reason. A resume command restarts it, on the same or another account that
    the project allows.
    *Measure:* a forced quota error pauses the job with the reason in the
    record, and a restart on a second account completes the stage.
*   **G3. One "waiting on me" view.** A list across all projects, ordered by
    how long each job has waited, with stage, stop reason, account and what
    the job needs from him. A global cap on PRs waiting for him, starting at
    2 or 3, holds new jobs back.
    *Measure:* he can say where every job stands without opening a session.
*   **G4. Stops per project.** Each project's configuration lists the stages
    a job stops at, from none to all: plan, build with checks green, each
    review round, draft PR, PR ready for review, merge. One job can add stops
    with a flag. A project with no stop list does not run.
    *Measure:* the stops each job made match its project's list plus its
    flags, with no exception.
*   **G5. Ticket criteria and executed proof.** The approved ticket's
    criteria reach the builder unchanged, each with an ID. In round 1 an agent
    that did not build the change turns each step to verify into a committed
    check that replays without a model. Each PR carries one row per
    criterion: command, expected result, observed result, exit status,
    commit. A job stops early when the same criterion fails twice or a
    criterion that passed starts failing.
    *Measure:* share of criteria with an executed row; share of PRs he
    accepts on first review, against the G0 baseline.
*   **G6. Cross-review as advice.** Before a PR reaches him, reviewers from a
    provider other than the builder's review it using the skills listed for
    their role in that project. A finding blocks only when it names a failed
    criterion or gives a way to reproduce the problem; everything else is a
    note. For the first 10 PRs of a project the review only advises.
    *Measure:* share of his own blocking findings it found first, and its
    false blockers, over those 10 PRs.
*   **G7. Client profile.** Each client project lists the accounts and
    providers allowed to see its code, and the environment variables its
    roles may receive. Restarts and reviewers obey the list. A
    client-supplied account (such as tokengate) is usable only by that
    client's project.
    *Measure:* a test job on a client project cannot start a role with an
    account or variable outside its list.

## Non-Goals

*   **Automatic switching between accounts.** A paused job waits. He restarts
    urgent ones by hand (G2).
*   **Planning by agents.** Tickets are written with him and labeled by him.
    The intake and spec stages that rewrite an approved ticket are removed
    from the job flow.
*   **Separate flows per kind of project.** One flow; projects differ only by
    configuration: stop list, allowed accounts, skills per role.
*   **A blocking cross-review before it is measured.** Until a project passes
    its 10 advisory PRs, the review cannot block or trigger a merge.
*   **Automatic merge on client projects,** unless that client asks for it.
*   **Reviewer routing by ticket difficulty.** Deferred until G6 has data on
    which reviewers find what.
*   **Parallel jobs above the cap** on PRs waiting for him.
*   **A server, a database or remote control.** State stays on the Mac Studio,
    pushed to a private git remote; status is posted as an issue or PR
    comment for other devices. When the Mac is off, jobs are paused.
*   **Resuming a model's half-finished stage.** Unfinished work is saved on a
    side branch with a handoff note, and the stage starts again from its last
    commit.
*   **New engines or sources:** machinist, rs-nightshift as the runner,
    Gemini, Jira, Linear, a new web app.

## Open Questions

*   **Q1. Local review quality.** Whether a local model through rapid-mlx is
    good enough to run the review on every PR is unmeasured. It decides the
    token cost of G6.
*   **Q2. Two Claude accounts on one machine.** Answered on 2026-12-03:
    two `claude --print` calls started at the same time, one with
    `CLAUDE_CONFIG_DIR=~/.claude-personal` and one with `~/.claude-work`,
    both returned with no error, on two different accounts and
    organizations. Not tested: long runs side by side, or both accounts
    near their quota.
*   **Codex login per folder.** Answered on 2026-12-03: with `CODEX_HOME`
    set to an empty folder, `codex login status` reports "Not logged in",
    while the default folder reports a ChatGPT login. So a dedicated
    `codex_home` (file entry 3) needs its own `codex login` once.
*   **Q3. Quota signals.** Whether Codex, Claude and pi report "out of quota"
    in a form the runner can tell apart from other failures is unverified.
*   **Q4. Gateways hide the model.** Through tokengate the runner may not know
    which model answered, so "a provider other than the builder's" cannot be
    checked. Whether tokengate reports the model is unknown.
*   **Q5. Client stops.** The client profile ends at a draft PR. Which earlier
    stops it has (plan, each review round) is not yet set.
*   **Q6. Requirements found late.** If a requirement only becomes clear when
    he sees the result, no step before him can catch it. G0's causes will
    show how often this happens.

## Critical User Journeys (CUJs)

### CUJ 1: An open source ticket reaches a PR he merges himself

*   **Given**: This repo's project file has `stops: ["plan"]` and
    `end: "ready-pr"`. Ticket #42 has acceptance criteria and steps to
    verify, and he has added the queue label.
*   **When**: He runs `fabrikmsta run --project fabrikmsta`.
*   **Then**: The job writes `plan.md` and stops with reason
    `approval: plan`. He runs `fabrikmsta approve fabrikmsta/<job>`. The job
    builds, writes one check per criterion, runs them, gets a review from a
    provider other than the builder's, and marks the PR ready for review with
    the evidence table in its body. It stops with reason `pr-ready`. He merges.

### CUJ 2: Quota runs out in the middle of a build

*   **Given**: A client job is building on account `claude-a`. The client's
    project file allows `claude-a`, `claude-b` and `tokengate`.
*   **When**: The builder fails with an out-of-quota error.
*   **Then**: The runner saves the unfinished work on branch
    `<job-branch>-wip-1` with a handoff note, resets the worktree to the last
    stage commit, commits the job record with stop reason `quota-paused`, and
    stops the job. If it is urgent, he runs
    `fabrikmsta resume <project>/<job> --account claude-b`. The build stage
    starts again from the record and the branch, with nothing retyped.

### CUJ 3: A no-stop project goes through to merge

*   **Given**: ludavela's project file has `stops: []`, `end: "merge"`,
    `review_mode: "blocking"`, and the review has finished its 10 advisory
    PRs there.
*   **When**: A labeled ticket is picked up.
*   **Then**: The job runs plan, build, checks and review without stopping.
    When every criterion has a passing row and no review finding blocks, the
    runner merges the PR and posts the evidence table on the issue.

### CUJ 4: A client project refuses an account it does not allow

*   **Given**: A client project's file allows only `claude-b` and
    `tokengate`.
*   **When**: A reviewer in that file is set to `codex-a`, or he runs
    `resume --account codex-a`.
*   **Then**: The runner refuses before any model call, names the account and
    the project, and nothing of the client's code is sent.

## Technical Plan (Architecture)

### What changes, in one paragraph

The runner keeps its shape: one Python hub on the Mac Studio, a job per
labeled issue, a state machine in `bin/job`, a driver loop in `bin/fabrikmsta`,
model calls through `bin/run-agent`. Five things change. The intake, spec,
routing and approver steps are removed, because his tickets are already
approved and he does not trust the orchestrator's approval. Two steps are
added: a plan step and a verify step. Every stage end writes and commits the
job record. Model calls go through named accounts with a minimal environment.
Where a job stops comes only from the project's file and the job's labels.

### Job flow

```text
 issue labeled (queue label = his "ready to work")
        |
        v
 [create] parse ticket -> criteria.json (AC-1..n). No criteria -> needs-info
        |
        v
 [plan]    builder account, read-only, writes plan.md          (stop: plan)
        |
        v
 [build]   builder account, writes code, commits, pushes;
           runner opens a draft PR on the first push            (stop: build)
        |
        v
 [gate]    project checks script + protected paths (no model)
        |   fail -> next round (build) or no-progress stop
        v
 [verify]  round 1: verifier account writes one check per criterion
           into checks_dir/<job-id>/, nothing else. Every round: runner
           replays all checks, writes evidence.json (no model)
        |   a criterion fails -> next round (build) or no-progress stop
        v
 [review]  reviewers, each on a provider other than the builder's,
           with that project's skills; findings classed    (stop: review)
        |   blocking finding and review_mode=blocking -> next round
        v
 [end]     draft-pr | ready-pr | merge, from the project file
```

A job that is not running is in one of these waiting states, each with a
stop reason written into the record:

| Stop reason | Meaning | Leaves with |
| :--- | :--- | :--- |
| `approval: <stage>` | A stop from the project's list or a job label | `fabrikmsta approve` |
| `pr-draft`, `pr-ready` | The job reached its end stop | He merges, or `fabrikmsta feedback` |
| `needs-info` | The ticket has no acceptance criteria section | He edits the ticket; the next run retries |
| `no-progress` | The same criterion failed twice, or one that passed now fails | `fabrikmsta feedback` or `reject` |
| `blocked` | The builder reported it cannot continue | `fabrikmsta feedback` or `reject` |
| `quota-paused` | The account ran out of quota | `fabrikmsta resume [--account]` |
| `environment` | A tool, check script or server is missing | `fabrikmsta resume` after he fixes it |
| `rounds-exhausted` | `max_rounds` reached without the above | `fabrikmsta feedback` or `reject` |

### Job record and where it lives

*   `state/<project>/` becomes its own git repository, created by
    `fabrikmsta init`. The project file's `records_remote` names its private
    remote; empty means local only, and `fabrikmsta doctor` warns about it.
    Each project has its own repository, so a client's records only go to the
    remote set for that client.
*   At the end of every stage the runner commits that job's folder with the
    message `<job> <stage> r<round> -> <next>` and pushes if a remote is set.
    The agent never writes the commit.
*   `job.json` gains: `stops_in_force` (copied from the project file and job
    labels when the job is created, so a later edit to the file does not
    change a running job), `attempts` (one entry per model call: role,
    account, provider, model reported, start, end, outcome, error class),
    `stage_commit` (the worktree commit at the last stage end), and
    `stop_reason`.
*   Before each commit the runner scans the files for the values of every
    secret variable the project's accounts use, and refuses to commit if one
    appears.
*   One status comment per issue, edited in place at each stage end (the
    existing `<!-- fabrikmsta -->` marker), shows stage, stop reason, criteria
    passing (n of m) and account. That is the view from other devices.

### Interrupted stages

When a stage ends without a result (quota, crash, killed process), the
runner commits whatever is in the worktree to `<branch>-wip-<n>`, writes
`handoff-<n>.md` from `git diff --stat` and the last lines of the agent log,
resets the worktree to `stage_commit`, and sets the stop reason. The next
attempt starts the stage from the record and gets the handoff note. The
handoff is written by the runner from git, not by the agent.

### Accounts and environment

*   `config.json` gains `accounts`: each has a name, a provider (`claude`,
    `codex`, `rapid-mlx`, or `claude-compatible` for a gateway with a base
    URL), the variables that select it (`CLAUDE_CONFIG_DIR` for each Claude
    account, `CODEX_HOME` for Codex), the names of secret variables it reads
    from the operator's shell, and optionally `only_projects` for a
    client-supplied account such as tokengate.
*   Project files gain `allowed_accounts` and `env_allow`. Every role,
    reviewer and fallback names an account instead of a provider. Loading a
    project file fails if any of them is outside `allowed_accounts`, or if a
    project uses an account whose `only_projects` excludes it.
*   `bin/run-agent` stops copying the whole shell environment. A role gets a
    fixed base (`PATH`, `HOME`, `LANG`, `TERM`, `TMPDIR`, `USER`), its
    account's variables, and the project's `env_allow`. Nothing else.
*   Fallback changes meaning: a fallback is tried only when the model is
    unavailable. On quota the job pauses (decision 2). On any other error the
    stage fails with its error class.
*   Error classes come from a list of text patterns per provider in
    `config.json` (`quota`, `auth`, `model-unavailable`), because the real
    messages are not yet known (open question Q3). An unmatched failure is
    `other`.

### Stops

*   The project file gains `stops` (any of `plan`, `build`, `review`) and
    `end` (`draft-pr`, `ready-pr` or `merge`). A project file without both
    does not load, so no project runs on a default.
*   A job adds stops with issue labels `a-chambear:stop-plan`,
    `a-chambear:stop-build`, `a-chambear:stop-review`. Labels can only add
    stops, never remove them.
*   `end: "merge"` loads only if `review_mode` is `blocking`, and is refused
    for a project marked `client: true` unless the file also sets
    `client_allows_merge: true`.

### Criteria and evidence

*   At job creation the runner reads the issue body's acceptance criteria
    section (a heading containing "Acceptance criteria", with list items) and
    the steps to verify section, and writes `criteria.json` with IDs `AC-1`
    onward. The builder, verifier and reviewers all read this file. Nothing
    rewrites it.
*   The verify step runs once per job with a new `verifier` role, whose
    account must be on a provider other than the builder's. It writes one
    script per criterion on the job branch, as
    `<checks_dir>/<job-id>/<ID>.sh` (`checks_dir` defaults to
    `.fabrikmsta/checks`), for example `AC-2.sh`, each exiting 0 on pass and
    printing what it observed. One folder per job keeps a script merged by an
    earlier job from counting, and two open pull requests from writing the
    same paths. After the verifier, the runner rejects the step if any file
    outside that folder changed, or if a criterion has no script written in
    this run. From then on the gate fails any difference in the job's folder
    from `checks_commit`, and any change the branch makes elsewhere in
    `checks_dir`, so the builder cannot change a check to make it pass. If
    the builder believes a check is wrong, it reports `blocked`.
*   The runner, with no model, runs every check after every gate pass and
    writes `round-<n>/evidence.json`: one row per criterion with the command,
    expected result, observed output (last 40 lines), exit status and
    commit. The PR body gets this table, replaced each round.
*   UI criteria are checked the same way, by a script that drives the app
    (the verifier chooses the tool the project already has). A screenshot
    saved by the script is attached, but the row's exit status is the proof.
*   No-progress rule: the job stops with `no-progress` when one criterion
    fails in two rounds in a row, or a criterion that passed in an earlier
    round fails. The builder's prompt in each round lists every earlier
    blocking finding and failing row, not only the last round's.
*   The checks stay in the repository after merge and become part of the
    project's regression suite.
*   A project may set `security_checks`, a script in `projects/` run by the
    gate after the existing checks script (for example a dependency audit or
    a secret scan). Its failure fails the gate like any other check. This is
    the "named security checks" part of done; reviewers' security findings
    come on top of it.

### Review

*   The project file replaces `routing` and `surface_reviewers` with one
    `reviewers` map: name, account, model, effort, skills, and optionally
    `when_paths` (globs; the reviewer runs only if the diff touches them).
*   Loading fails if a reviewer's provider is the same as the builder's. A
    `claude-compatible` gateway account counts as unknown, so the runner
    warns and records the model name the gateway reports, if any (open
    question Q4).
*   A reviewer runs once per round, after checks pass. Its prompt holds the
    diff, `criteria.json`, the evidence table and its skills (added by the
    existing `bin/_skills.py`).
*   Its output is a list of findings, each classed `criterion` (with an AC
    ID), `regression` (with steps to reproduce), `security` (with steps to
    reproduce), or `note`. Only the first three can block, and only with
    their ID or steps. The old `VERDICT:` line is removed.
*   `review_mode` is `advice` by default. In advice mode findings are posted
    on the PR and the job goes on to its end stop. The runner counts PRs
    reviewed in advice mode per project. He switches a project to
    `blocking` by editing its file after the 10th.

### What he sees

*   `fabrikmsta status` with no project lists every waiting job across all
    projects, oldest first: project, issue, stage, stop reason, waiting time,
    criteria passing, round, account, and the command that moves it on.
*   The board (`fabrikmsta serve`) shows the same fields.
*   `config.json` gains `max_waiting_prs` (start at 3). `fabrikmsta run`
    starts no new job while that many jobs wait at `pr-draft` or `pr-ready`
    across all projects.

### Rejection log

*   `state/<project>/rejections.md`, a table he fills in by hand from today:
    date, PR, ticket, agents approved (yes/no), verdict, round, cause
    (`missing requirement`, `regression`, `security`, `docs mismatch`, `UI`,
    `other`), the question he asked if any, and for no-stop projects defects
    found after merge.
*   When he asks the same question at PR time twice in a project, he adds it
    to that project's reviewer skill by hand. Client-specific questions go
    only into that client's skills.
*   Later, `fabrikmsta reject` and `fabrikmsta feedback` append a row
    automatically. The table is part of the records repository, so it is
    backed up with the jobs.

### Removed

`bin/route`, the intake, spec and approver stages, `prompts/intake.md`,
`prompts/spec-writer.md` and `prompts/approver.md`, the `routing`,
`surface_reviewers` and `auto_merge` fields, and the risk and surface fields
in `job.json`. The `needs-info` outcome stays, triggered by a ticket with no
criteria instead of by a model.

## Alternatives Considered

Evidence level for engine claims: read in code or docs on 2026-12-02 and
2026-12-03. Nothing was run.

### Alternative A: machinist as the engine

*   **Pros**: Gates per pipeline, a web board across repositories, PR follow-up
    when CI fails, an active upstream project. Job state in a database with
    checkpoints.
*   **Cons**: No fix loop inside a pipeline. The harness and model are fixed
    per job, so there is no notion of an account to restart on. Every agent
    runs with full permissions, so a role that runs checks but cannot edit
    code is not possible. Never run on this machine. Depends on one outside
    maintainer.
*   **Reason for Rejection**: Rejected by author on 2026-12-03: fabrikmsta
    needs less new work to reach the first measured result. machinist stays
    the fallback: if fabrikmsta cannot finish its first job within 2 days of
    work, machinist's default pipeline is run once on the same ticket and
    compared. Its idea of an environment allow-list is borrowed.

### Alternative B: rs-nightshift as the engine

*   **Pros**: The most tested code of the three. Its resume check (a config
    hash plus a fingerprint of the working tree) is the strongest.
*   **Cons**: It rejects the Anthropic backend, so the two Claude accounts
    cannot be used. Its models return text only, so no agent CLI and no
    subagents.
*   **Reason for Rejection**: Rejected by author on 2026-12-03: the
    subscription accounts are the main resource. It can still serve as a
    local reviewer worker. Its resume fingerprint is a candidate for a later
    version of `stage_commit`.

### Alternative C: No engine (labels, PR comments, per-project checks)

*   **Pros**: Nothing to build. Strong per-project checks are what already
    work on his Rails and Rust projects.
*   **Cons**: Nothing guarantees the job record is written before quota runs
    out, because an agent writes it. A label cannot tell a running job from
    a dead one. No view across projects.
*   **Reason for Rejection**: Rejected by author on 2026-12-03. Its useful
    parts are kept: the rejection log (G0) and executed checks (G5).

### Alternative D: More reviewers as the main fix

*   **Pros**: Each fresh model finds something the others missed. He has
    seen a small model catch what a large one did not.
*   **Cons**: There is always one more finding, so adding reviewers does not
    end the loop. A broken button or a doc that disagrees with the code is
    found by running something, not by reading.
*   **Reason for Rejection**: Rejected by author: the goal is balance between
    quantity and quality, not more opinions. Review stays, as advice until
    measured (G6), and only findings with a criterion ID or a way to
    reproduce them can block.

### Alternative E: Keep intake, spec and approver stages

*   **Pros**: Working code today. Intake assigns risk and surfaces, which
    drive reviewer routing.
*   **Cons**: His tickets are already approved before work starts, and the
    spec stage rewrote 3 criteria into 8 in the one recorded job. The approver
    is the orchestrator approving its own workers.
*   **Reason for Rejection**: Rejected by author: the approved ticket is the
    only source of criteria, and approval comes from executed checks and a
    reviewer on another provider.

### Alternative F: Continue automatically on another account

*   **Pros**: No job waits when an account's quota runs out.
*   **Cons**: Needs quota signals nobody has verified, can silently move a job
    onto the same provider as its reviewer, and spends a second account
    without him knowing.
*   **Reason for Rejection**: Rejected by author on 2026-12-03: waiting is
    acceptable almost always; he restarts urgent jobs by hand with
    `fabrikmsta resume --account`.

### Alternative G: Other places for job records

*   **Branch in the target repo** (`fabrikmsta/records`): no extra
    repositories, but agent logs become visible to everyone with access to
    the repo, and some client repos forbid extra branches or run CI on every
    push.
*   **One hub repo for all projects**: simplest, but client records would sit
    beside personal ones in a remote the client never approved.
*   **Reason for Rejection**: Rejected by author on 2026-12-03 in favour of
    one records repository per project.

### Alternative H: A server, database or remote control

*   **Pros**: Jobs visible and steerable from any device; state survives the
    Mac being off.
*   **Cons**: More parts to keep running for one person on one machine.
*   **Reason for Rejection**: Rejected by author on 2026-12-03: records are
    pushed to git and the status comment on each issue is the view from other
    devices. A remote login to the Mac covers steering if it is ever needed.

--------------------------------------------------------------------------------

## Non-Functional Requirements

*   **Security and privacy.**
    *   Client code reaches only the accounts in that project's
        `allowed_accounts`. Enforced at load time, at `resume --account`, and
        for every fallback.
    *   Roles get a minimal environment, not the operator's shell.
    *   A client-supplied key is read from the operator's shell at call time
        and is never written to a record. The runner scans each commit to a
        records repository for secret values and refuses the commit if one
        is found.
    *   Ticket text is still treated as data in prompts, as today.
    *   Whether his subscription terms and each client's contract allow
        automated work on client code is his decision. It is not checked by
        the runner.
*   **Cost.** The review runs once per round, only after checks pass. Replaying
    checks uses no model. Expected review cost (inferred from two logged
    calls): about 1 to 1.2 million cached tokens per PR with two paid
    reviewers. A local reviewer through rapid-mlx lowers this, at a quality
    not yet measured (Q1).
*   **Rollout.** Each phase below ships alone and leaves the runner working.
    A project file in the old format fails to load with a message that names
    the missing fields, so nothing runs on an old setting by accident.
*   **Rollback.** Each phase is one branch and one PR on this repo; reverting
    it returns the previous behaviour. Records repositories are only ever
    added to, so a rollback loses no job history.

## Additional Resources

*   [RFC: durable agent jobs](durable_agent_jobs.md), the
    brainstorm brief this design follows.
*   Raw reviewer findings:
    [round 1](../reviews/2026-12-03-goals-brainstorm/brainstorm_findings.md),
    [round 2](../reviews/2026-12-03-goals-brainstorm/brainstorm_findings_round2.md).
*   [ADR-001](../decisions.md), superseded by ADR-002, which points at this
    design.
*   [Runner contracts](../plan.md), to be updated in phase 4.

## Future Improvements

*   **pi and cline-pass as a review provider.** A new provider in
    `bin/run-agent` that calls `pi` with the cline-pass key, giving a third
    provider for cross-review.
*   **Gemini** as a provider once the account exists.
*   **Reviewer routing by difficulty,** once G6 shows which reviewers find
    what.
*   **Automatic account switching,** if paused jobs turn out to cost more than
    he accepts.
*   **rs-nightshift's resume fingerprint** in place of `stage_commit`.
*   **A limit on running jobs per account,** if two jobs on one account
    start running out of quota together. Deferred because quota already
    pauses jobs.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

Six phases, in order. Each phase is one branch and one PR on this repo, and
ends with a test that must pass before the next phase starts. Estimates are
inferred.

### Phase 0: Rejection log (no code, start now)

#### 1. `projects/_template.rejections.md` (Create)

*   **Type / Scope**: Markdown template.
*   **Proposed Changes**: The table described under "Rejection log" in the
    Technical Plan, with one example row and the list of causes. He copies it
    to his records location for each project and fills it in for the last 10
    to 20 PRs he reviewed. Phase 2 moves it into the records repository.

### Phase 1: Finish one job with today's code (about 0.5 day)

This is the engine test from Alternative A. No design change.

#### 2. `bin/run-agent` (Modify)

*   **Type / Scope**: Python script.
*   **Proposed Changes**: For `codex`, set `CODEX_HOME` from an optional
    `codex_home` field in `config.json` so the builder does not read his
    personal Codex settings. Only this change.

#### 3. `config.json` (Modify)

*   **Type / Scope**: Configuration.
*   **Proposed Changes**: Add `providers.codex.codex_home`, pointing at a
    dedicated Codex configuration folder. Run `codex login` once with
    `CODEX_HOME` set to that folder; it does not inherit the default login.

**Phase 1 test:** `fabrikmsta run --project rs-nightshift --issue 161` ends
at `ready` with a PR. If this has not happened after 2 days of work, stop and
run machinist's default pipeline on the same issue.

### Phase 2: Records, accounts, pause and resume (about 1.5 days)

#### 4. `bin/_record.py` (Create)

*   **Type / Scope**: Python module.
*   **Proposed Changes**:
    *   `ensure_records_repo(hub, project, remote)`: runs `git init` in
        `state/<project>/` if needed and sets the remote.
    *   `commit_stage(hub, project, job_id, message)`: scans the job folder
        for secret values (see below), then commits it and pushes if a
        remote is set. A failed push is logged and does not stop the job;
        `fabrikmsta status` shows records not pushed.
    *   `secret_values(gcfg, pcfg)`: the current values of every secret
        variable named by the project's accounts.
    *   `save_wip(job, n)`: commits the worktree to `<branch>-wip-<n>`, pushes
        it, writes `handoff-<n>.md` from `git diff --stat` against
        `stage_commit` and the last 40 lines of the agent log, then resets
        the worktree to `stage_commit`.

#### 5. `bin/_accounts.py` (Create)

*   **Type / Scope**: Python module.
*   **Proposed Changes**:
    *   `resolve(gcfg, pcfg, name)`: returns the account, or raises if it is
        not in `allowed_accounts` or its `only_projects` excludes the
        project.
    *   `role_env(account, pcfg)`: the fixed base variables, the account's
        selecting variables, its secret variables read from `os.environ`,
        and `env_allow`.
    *   `classify(provider, error_text, gcfg)`: returns `quota`, `auth`,
        `model-unavailable` or `other`, from `config.json` patterns.
    *   `validate_project(gcfg, pcfg)`: checks every role, reviewer and
        fallback account; used by `load_project_config`.

#### 6. `bin/run-agent` (Modify)

*   **Type / Scope**: Python script.
*   **Proposed Changes**: Take `--account` instead of `--provider`. Build the
    environment with `role_env` instead of `os.environ.copy()`. Add
    `claude-compatible` accounts (base URL and key from the account,
    the same path rapid-mlx uses). Write `error_class` and the model name the
    provider reports into the telemetry file. Exit code 3 for `quota`, 4
    for `model-unavailable`, 1 for anything else.

#### 7. `bin/fabrikmsta` (Modify)

*   **Type / Scope**: Python script (driver).
*   **Proposed Changes**: `_run_role` uses accounts, appends one entry to
    `job["attempts"]` per call, tries a fallback only on exit 4, and on exit
    3 calls `save_wip` and moves the job to the paused state. Each stage end
    calls `commit_stage`. New command `resume <project>/<job> [--account
    NAME]`: validates the account against the project and restarts the
    stage. New command `approve` is added in phase 3.

#### 8. `bin/job` (Modify)

*   **Type / Scope**: Python script (state machine).
*   **Proposed Changes**: Add the `paused` waiting state and `stop_reason`,
    `stage_commit` and `attempts` fields. Record `stage_commit` at every
    legal transition out of `build`, `gate` and `verify`. Allow `paused` to
    return to the stage it left.

#### 9. `bin/_common.py` (Modify)

*   **Type / Scope**: Python module.
*   **Proposed Changes**: `load_project_config` calls
    `_accounts.validate_project` and fails with a message listing missing
    fields: `allowed_accounts`, `records_remote` (may be empty).

#### 10. `config.json` (Modify)

*   **Type / Scope**: Configuration.
*   **Proposed Changes**: Add `accounts` (`claude-a`, `claude-b`, `codex-a`,
    `mlx-local`) and `error_patterns` per provider. A client gateway account
    such as `tokengate` is added with `only_projects` when its project is
    registered.

#### 11. `projects/_template.json`, `projects/rs-nightshift.json` (Modify)

*   **Type / Scope**: Configuration.
*   **Proposed Changes**: Add `allowed_accounts`, `env_allow`,
    `records_remote`. Replace every `provider` with `account`.

#### 12. `bin/doctor` (Modify)

*   **Type / Scope**: Python script.
*   **Proposed Changes**: Check that each account's selecting folder exists,
    that each secret variable is set in the shell, and that each records
    repository has a remote; warn on an empty `records_remote`.

#### 13. `tests/test_record.py`, `tests/test_accounts.py` (Create)

*   **Type / Scope**: Unit tests (`unittest`, existing `HubFixture`).
*   **Proposed Changes**: A stage end creates a commit in the records repo;
    a commit holding a secret value is refused; `save_wip` leaves the
    worktree at `stage_commit` and the wip branch holds the change; an
    account outside `allowed_accounts` fails to load; `only_projects` is
    enforced; `role_env` does not contain an arbitrary variable set in the
    test's environment; each sample error text maps to its class.

#### 14. `tests/test_run_agent.py`, `tests/test_fabrikmsta_loop.py`, `tests/helpers.py` (Modify)

*   **Type / Scope**: Tests and fixtures.
*   **Proposed Changes**: Fixture project files use accounts. New loop test:
    a fake provider that fails with a quota message pauses the job with
    `quota-paused` and a wip branch; `resume --account` on a second fake
    account completes the stage.

**Phase 2 test:** kill the builder in the middle of a real build, then
`fabrikmsta resume --account claude-b`. Record the minutes and the work lost.

### Phase 3: Stops, the waiting view and the cap (about 1 day)

#### 15. `bin/job` (Modify)

*   **Type / Scope**: Python script (state machine).
*   **Proposed Changes**: At job creation copy `stops`, `end` and any
    `a-chambear:stop-*` labels into `stops_in_force`. Replace `auto_merge`
    with `end`. New waiting reasons `approval: <stage>`, `pr-draft`,
    `pr-ready`. New command `approve` that moves a job out of
    `approval: <stage>`. The status comment is edited in place at every
    transition.

#### 16. `bin/fabrikmsta` (Modify)

*   **Type / Scope**: Python script (driver).
*   **Proposed Changes**: After `plan`, `build` and `review`, stop when the
    stage is in `stops_in_force`. Expose `approve`. `status` with no project
    lists every waiting job across projects, oldest first. `run` starts no
    new job while `max_waiting_prs` jobs wait at `pr-draft` or `pr-ready`.

#### 17. `bin/_common.py` (Modify)

*   **Type / Scope**: Python module.
*   **Proposed Changes**: Refuse to load a project without `stops` and `end`;
    refuse `end: "merge"` unless `review_mode` is `blocking`; refuse it on a
    `client: true` project unless `client_allows_merge` is true.

#### 18. `config.json`, `projects/_template.json`, `projects/rs-nightshift.json` (Modify)

*   **Type / Scope**: Configuration.
*   **Proposed Changes**: Add `max_waiting_prs: 3` and the three stop labels
    to `config.json`. Add `stops`, `end`, `client`, `review_mode` to the
    project files; remove `auto_merge`.

#### 19. `bin/_board.py`, `dashboard.html` (Modify)

*   **Type / Scope**: Python module and HTML page.
*   **Proposed Changes**: Show stop reason, account, criteria passing and
    waiting time per job; one "waiting on me" column across projects.

#### 20. `tests/test_job.py`, `tests/test_fabrikmsta_loop.py`, `tests/test_board.py` (Modify)

*   **Type / Scope**: Unit tests.
*   **Proposed Changes**: Stops from the file and from labels are honoured
    and a label cannot remove one; editing the file mid-job does not change
    `stops_in_force`; the cap holds new jobs; each refused `end: "merge"`
    case fails to load; the board shows the new fields.

**Phase 3 test:** one job on this repo stops at `plan`, is approved, and
ends at `pr-ready`.

### Phase 4: Criteria, plan, verify and evidence (about 2 days)

#### 21. `bin/_criteria.py` (Create)

*   **Type / Scope**: Python module.
*   **Proposed Changes**: `parse_ticket(body, sections)`: finds the
    acceptance criteria and steps to verify headings (names set per project
    by `ticket_sections`, defaults "Acceptance criteria" and "Steps to
    verify"), returns `AC-1..n` with text and the matching steps. Returns an
    error when no criteria are found.

#### 22. `bin/verify` (Create)

*   **Type / Scope**: Python script, no model.
*   **Proposed Changes**: `verify --project P JOB`: runs every
    criterion's `<checks_dir>/<job-id>/<ID>.sh`, as committed in
    `checks_commit`, with a timeout, writes
    `round-<n>/evidence.json`, updates the evidence table in the PR body,
    and exits 0 if every criterion passes, 1 if any fails. Applies the
    no-progress rule against earlier rounds' evidence and exits 2 when it
    triggers.

#### 23. `bin/job` (Modify)

*   **Type / Scope**: Python script (state machine).
*   **Proposed Changes**: New flow `plan -> build -> gate -> verify -> review
    -> end`. `create` calls `parse_ticket` and writes `criteria.json`, or
    moves to `needs-info` with a comment naming the missing section. After
    the verifier writes checks, reject the step if any path outside
    `<checks_dir>/<job-id>/` changed or a criterion has no
    `<checks_dir>/<job-id>/<ID>.sh` written in this run. Open the draft PR
    in the `build -> gate`
    transition. Remove the intake, spec, approve and routing transitions and
    the `intake`, `risk`, `surfaces` fields.

#### 24. `bin/fabrikmsta` (Modify)

*   **Type / Scope**: Python script (driver).
*   **Proposed Changes**: Add the `plan` stage (builder account, read-only,
    writes `plan.md`) and the `verify` stage (verifier account in round 1,
    then `bin/verify` every round). Remove the intake, spec and approve
    branches. The builder's prompt variables include every earlier round's
    failing rows and blocking findings.

#### 25. `bin/gate` (Modify)

*   **Type / Scope**: Python script.
*   **Proposed Changes**: Once `checks_commit` is set, fail any difference
    from it in `<checks_dir>/<job-id>/`, and anything the branch adds, edits
    or deletes elsewhere in `checks_dir` (compared with the merge base, so a
    sync with a base that gained another job's folder passes). Run the
    project's `security_checks` script, when
    set, after the checks script; write its result to `checks.md` as a
    separate `SECURITY:` line; a failure fails the gate.

#### 26. `prompts/planner.md`, `prompts/verifier.md` (Create)

*   **Type / Scope**: Prompt templates.
*   **Proposed Changes**: Planner: read `criteria.json`, `AGENTS.md` and the
    project's reference files, write a plan per criterion; no code.
    Verifier: write one `<checks_dir>/<job-id>/<ID>.sh` per criterion that
    exits 0 on pass and prints what it observed; touch nothing else; use the test or
    UI tools the project already has.

#### 27. `prompts/builder.md` (Modify)

*   **Type / Scope**: Prompt template.
*   **Proposed Changes**: Read `criteria.json` and `plan.md` instead of
    `spec.md` and `intake.md`. Read every earlier round's evidence and
    blocking findings. Do not open a PR. Do not edit `checks_dir`; report
    `STATUS: BLOCKED` if a check looks wrong.

#### 28. `prompts/intake.md`, `prompts/spec-writer.md`, `prompts/approver.md`, `bin/route`, `tests/test_route.py` (Delete)

*   **Type / Scope**: Removal.
*   **Proposed Changes**: Removed with their stages (Alternative E).

#### 29. `projects/_template.json`, `projects/rs-nightshift.json` (Modify)

*   **Type / Scope**: Configuration.
*   **Proposed Changes**: Remove `intake`, `spec`, `approver`, `routing`,
    `surface_reviewers`. Add roles `plan` (may reuse the builder's account)
    and `verifier`, plus `checks_dir`, `ticket_sections` and the optional
    `security_checks`.

#### 30. `tests/test_criteria.py`, `tests/test_verify.py` (Create); `tests/test_job.py`, `tests/test_gate.py`, `tests/test_fabrikmsta_loop.py` (Modify)

*   **Type / Scope**: Unit tests.
*   **Proposed Changes**: Parsing with and without criteria; criteria reach
    the builder prompt unchanged; evidence rows for pass and fail; the
    no-progress rule for "failed twice" and "passed then failed"; a verifier
    that edits outside `checks_dir` is rejected; a builder that edits
    `checks_dir` fails the gate; a failing `security_checks` script fails
    the gate.

**Phase 4 test:** one real ticket on this repo produces a PR whose body has
one executed row per acceptance criterion.

### Phase 5: Review as advice (about 1.5 days)

#### 31. `bin/fabrikmsta` (Modify)

*   **Type / Scope**: Python script (driver).
*   **Proposed Changes**: Run the project's `reviewers` (filtered by
    `when_paths`) after verify passes. Parse findings. In `advice` mode post
    them on the PR and continue; in `blocking` mode send the job to the next
    round on a blocking finding. Count advice-mode PRs per project in the
    records repo.

#### 32. `bin/job` (Modify)

*   **Type / Scope**: Python script (state machine).
*   **Proposed Changes**: Replace the `VERDICT:` parsing in `sync` with
    finding parsing: classes `criterion`, `regression`, `security`, `note`;
    a finding without an AC ID or steps is downgraded to `note`.

#### 33. `bin/_common.py`, `bin/_skills.py`, `bin/doctor` (Modify)

*   **Type / Scope**: Python modules.
*   **Proposed Changes**: Refuse a reviewer on the builder's provider; warn
    for a `claude-compatible` reviewer. Walk `reviewers` instead of
    `routing` and `surface_reviewers` when checking skills.

#### 34. `prompts/reviewer-code.md`, `prompts/reviewer-security.md`, `prompts/reviewer-ui.md`, `prompts/reviewer-ux.md` (Modify)

*   **Type / Scope**: Prompt templates.
*   **Proposed Changes**: Inputs: diff, `criteria.json`, evidence table,
    skills. Output: the finding list format, with the rule that only
    findings with an AC ID or steps to reproduce can block.

#### 35. `projects/_template.json`, `projects/rs-nightshift.json` (Modify)

*   **Type / Scope**: Configuration.
*   **Proposed Changes**: Add the `reviewers` map and `review_mode:
    "advice"`.

#### 36. `tests/test_fabrikmsta_loop.py`, `tests/test_job.py`, `tests/test_skills.py` (Modify)

*   **Type / Scope**: Unit tests.
*   **Proposed Changes**: Advice mode never sends a job back; blocking mode
    does; an unclassed finding never blocks; a same-provider reviewer fails
    to load.

**Phase 5 test:** the review runs on 10 PRs beside his manual review; each
of his blocking findings is marked in the rejection log as found by the
review first, or not.

### Phase 6: Documentation (about 0.5 day)

#### 37. `README.md`, `docs/plan.md`, `.claude/skills/fabrikmsta/SKILL.md` (Modify)

*   **Type / Scope**: Documentation.
*   **Proposed Changes**: Describe the new flow, accounts, stops, records
    repositories, `approve` and `resume`. Remove intake, spec, routing,
    approver and `auto_merge`. The skill's rule "never auto-merge unless
    `auto_merge`" becomes "never merge unless the project's `end` is
    `merge`".

#### 38. `docs/decisions.md` (Modify)

*   **Type / Scope**: Decision log.
*   **Proposed Changes**: Done early, on 2026-12-03: ADR-001 is marked
    superseded and ADR-002 points at this design. Phase 6 only changes
    ADR-002's status from Proposed to Accepted once phase 1 has passed.

### Verification Plan

*   **Build**: none (Python standard library, no build step).
*   **Unit tests**: `python3 -m unittest discover -s tests` passes after
    every phase.
*   **Static analysis**: `python3 -m py_compile bin/*.py bin/fabrikmsta
    bin/job bin/run-agent bin/gate bin/verify bin/doctor`.
*   **Coverage**: every new module (`_record`, `_accounts`, `_criteria`,
    `verify`) has a test for each function listed above; no percentage
    target.
*   **End to end**: the phase tests above, each on a real ticket: phase 1 a
    PR exists; phase 2 a killed build resumes on another account with
    minutes lost recorded; phase 3 a stop and approval; phase 4 an evidence
    table; phase 5 ten advisory PRs scored in the rejection log.

--------------------------------------------------------------------------------

*Drafted with EGM*
