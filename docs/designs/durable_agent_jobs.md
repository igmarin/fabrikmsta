# Durable agent jobs with a measured review step

* **Author:** Ismael Marin
* **Date:** 2026-12-03
* **Status:** Final RFC, after two rounds of seven fresh reviewers. All six
  decisions are answered in the last section. The design that follows it is
  [durable_agent_jobs_design.md](durable_agent_jobs_design.md).
* **Raw findings:**
  [round 1](../reviews/2026-12-03-goals-brainstorm/brainstorm_findings.md) and
  [round 2](../reviews/2026-12-03-goals-brainstorm/brainstorm_findings_round2.md).

## Overview

Ismael builds software with coding agents for personal projects, open source
projects and client work, often all three at once, on several accounts. He
wants to work as a manager: agent teams do the work, he directs and checks.

Planning works and stays as it is. He and an agent write tickets in a live
conversation. Each ticket has a title, description, acceptance criteria, steps
to verify and references, and he sets a "ready" label on it.

Two things do not work today:

1. **A job lives inside one long chat session.** The session has to be
   compacted or handed off. If an account reaches zero quota and no handoff
   was written, the job's context is lost. Nothing shows where every job
   stands when he switches project.
2. **He rejects PRs that agents approved.** He does not trust the
   orchestrator checking its own workers, so at every PR he opens Cline and
   ChatGPT by hand, asks each to review, reviews it himself, and asks
   targeted questions ("does this cover security aspect X?", "is this UI
   intuitive?"). Rework takes 3 to 6 rounds, and a fix for one finding often
   breaks something else. Results are good on his Rails and Rust projects and
   mixed on others.

This brief covers three features that share one runner. They are kept
separate because each needs its own measure:

- **Durable jobs:** job state outside any session, continuation on another
  account, one view across projects, a per-project choice of where a job
  stops for him.
- **Definition of done:** criteria passed through unchanged, executed proof
  per criterion, checks that replay at no token cost, a stop rule.
- **Automated cross-review:** the review he runs by hand at each PR, done
  before the PR reaches him by a provider other than the builder's, against a
  written question list.

## Analysis

### The strongest objection (round 2)

His time is the fixed resource. Three teams raise the rate at which PRs arrive
and do nothing to the rate at which he reviews them, and the 3 to 6 round
rejection loop is still downstream. A durable, visible queue of PRs he still
rejects is a longer queue.

The two real pains have small answers: a job record written at each stage
boundary by something outside the session, and a written question list he can
run with one command. Neither needs teams, reviewer routing or three flows.
So durable jobs come first, parallel work comes last, and the cross-review
runs as advice until it is measured.

One ceiling from round 1 is not answered: if he discovers requirements when
he sees the result, no step placed before him can pass his review.

### How the brief got here

- Round 1 reviewed review quality only and said "no engine first": per-project
  checks, a rejection log and a verify step.
- The author replied with needs round 1 never saw: job state outside the
  session, continuation when quota runs out, one view, the manager role, a
  per-project oversight level, and the manual cross-review as the step to
  automate.
- Round 2 accepted that the reply cancels "no engine first". A runner outside
  the session is justified for one reason: only it can guarantee the job
  record is written before quota runs out. Labels and PR comments alone fail,
  because nothing forces an agent to write the record in time and a label
  cannot tell "running" from "died".

### Durable jobs

- **State outside the session and continuing on another account are one
  design.** If every stage starts cold from a job record plus the git branch,
  then continuing on another account is the normal path, not a special case.
  All three candidate engines already run each stage as a fresh process. The
  record should be defined first, as plain files plus git, before any engine
  work.
- **No candidate engine has the notion of an account.** In fabrikmsta the
  account is whichever one the launching shell had. In machinist the harness
  and model are fixed per job. rs-nightshift rejects the Anthropic backend,
  so the subscriptions cannot be used with it.
- **Running out of quota is not a state in any engine.** Needed: error
  classes, and a paused state with a resume time that holds no slot.
- **A model change in the middle of a stage** leaves half-finished edits in
  the worktree and tells the next model nothing. Chosen (decision 6): the
  runner saves the unfinished work on a side branch with a handoff note, and
  the stage starts again from the last stage-boundary commit.
- **Restarting on another account can break "reviewer from another
  provider".** The record lists every provider that committed. Since
  2026-12-03 a restart on another account is a manual command (decision 2),
  and the runner warns when the chosen account's provider matches a
  reviewer's.
- **Two Claude accounts on one machine is unproven.** It is inferred to work
  with one configuration directory per account. Test it with two concurrent
  calls.
- **Nothing limits the work waiting for him.** fabrikmsta's concurrency limit
  is per project and does not count finished PRs. Needed: a global cap on PRs
  waiting for him, starting at 2 or 3, and a limit per account.

### Seeing what a job did and why it stopped

- The view he needs is a "waiting on me" queue ordered by age, across
  projects.
- One line per job: project, kind, ticket, stage, stop reason, time waiting,
  criteria proven (n of m), round, account, and what it asks of him. The same
  record is the handoff for the next model.
- A fixed list of stop reasons: stage approval, PR ready, ticket defect, no
  progress, quota paused, environment broken, budget exceeded.
- "Close" oversight needs a list of stages. Proposed: a stage ends with one
  thing he can approve (plan, build with checks green, review answers, PR).
  Per project he picks which of those stop the job.
- For close oversight, one screen: what changed since his last approval, the
  criteria table, blocking findings first, the next stage, one question.

### Definition of done (round 1, still holding)

- The approved ticket is the only source of criteria, each with an ID.
  fabrikmsta's spec stage rewrites them: in its one recorded job the ticket
  has 3 criteria and the generated spec has 8.
- Proof is one row per criterion: command or scripted interaction, expected,
  observed, exit status, commit. A screenshot is a by-product, not proof.
- In round 1 of a job, an agent that did not build the change turns each step
  to verify into a committed, replayable check. Later rounds replay the checks
  with no model. The checks stay as the project's regression suite.
- Stop on no progress: the same criterion fails twice, or one that passed now
  fails. The builder gets the full list of earlier findings.
- Supported by the code: the Rust project's check script was strengthened by
  hand, and the other stacks get one test command. That matches where his
  results are good and where they are mixed. Confound: models may simply be
  better at Rails and Rust.

### Automated cross-review

- **No question list exists.** Every engine reduces a review to one verdict.
  Build the list from evidence: log the questions he types into Cline and
  ChatGPT for two weeks. A question that blocks twice becomes an executed
  check. One with no hit in N PRs is retired.
- **A finding blocks only with a criterion ID or a way to reproduce it.**
  Criterion failure, behaviour regression and security block. Everything else
  is a note. "Is this UI intuitive?" has no evidence form, so it will produce
  notes he still has to read.
- **The different-provider rule is enforced nowhere today.** In fabrikmsta
  the medium-risk reviewer is the same Codex model as the builder, and
  reviewers are chosen from a model's guess before any diff exists. Proposed:
  he sets difficulty with the "ready" label, and the surfaces touched come
  from the changed paths.
- **Cost.** Estimated from two logged calls, so inferred: about 1 to 1.2
  million cached tokens per PR. Codex and cline-pass are single accounts and
  are also the fallback for continuation, so review and continuation compete
  for the same quota. Proposed: review once per PR, on the final green commit;
  skip when checks are red and on docs-only or small diffs; a local model
  answers the list on every PR and a paid reviewer only for high difficulty
  or a security surface. Local review quality is unmeasured.
- **Run it as advice first.** For 10 PRs it runs beside his manual review.
  Measure the share of his blocking findings it finds, and its false
  blockers. It may block only after that.

### Client confidentiality (Blocker)

Nothing limits which provider sees client code. In fabrikmsta every role gets
the full shell environment, there is no provider allow-list, and a fallback
can name any provider. Needed per project: a provider allow-list and an
environment allow-list that fallbacks obey. Whether his subscription plans
and client contracts allow automated client work is unverified and is his
decision.

Author's answer on 2026-12-03: the rule differs per client. His current
client allows all of his own accounts and also supplies a provider of its
own, tokengate, a gateway that switches between model providers (similar to
OpenRouter). Other clients may supply other accounts. Consequences:

- The allow-list is written per client project, not once for "client work".
  A new client project starts with an empty list and runs nothing until he
  fills it in.
- A client-supplied account is a credential that belongs to one project. No
  other project's job may use it, and it is not in the shared shell
  environment.
- Behind a gateway the runner cannot tell which model answered. That weakens
  "review comes from a provider other than the builder's": two gateway calls
  may reach the same model. The job record stores the model name the gateway
  reports, when it reports one.

### Not verified

- No reviewer ran anything in either round. Engine claims were read in code
  or docs.
- Token figures beyond two logged calls, and all day estimates, are inferred.
- machinist's web app and Linear source were read in docs only.
- Quota signals from Codex and pi, two Claude accounts on one machine, and
  local review quality are unverified.
- Reviewers disagree on why fabrikmsta's one recorded build failed.

## Goals vs. Non-Goals

* **In-Scope Goals, in order, each with its own measure:**
  0. **Rejection log.** One line per PR he reviews: project, ticket, whether
     agents approved, verdict, rounds, cause. Measure: a rate and causes
     exist. Needs no engine and has not started.
  1. **Job record written by the runner at each stage boundary.** Measure:
     jobs resumed after a killed session with no context retyped, out of jobs
     interrupted.
  2. **Account per attempt, a paused state, and a manual resume command that
     takes an account.** Measure: jobs restarted on a second account with no
     context retyped. Automatic switching is a non-goal for now.
  3. **A "waiting on me" queue across projects, with a global cap.** Measure:
     queue length and age. A limit per account is deferred; quota already
     pauses jobs.
  4. **A stop list per project, written in the project's configuration, with
     an override per job.** Measure: stops per job against the setting.
  5. **Ticket contract, replayable checks and an evidence table on the PR.**
     Measure: share of criteria with an executed row; share of PRs he accepts
     on first pass.
  6. **Question-list review, as advice, on one kind of project.** Measure:
     share of his blocking findings it finds; false blockers.
  7. **Client profile** (provider and environment allow-lists), then reviewer
     routing, then parallel work under the cap. The design builds the
     allow-lists together with accounts (its phase 2), because both change
     the same code.

* **Out-of-Scope Non-Goals, for now:**
  - Cross-review that blocks a PR, before it has been measured as advice.
  - Reviewer routing by difficulty, before the question list exists.
  - Separate flows per kind of project. One flow with three profiles
    (question list, provider allow-list, stop list) replaces them.
  - The personal "copilot" as its own product. It is the queue plus a digest
    of notes, or it is dropped.
  - Parallel work above the cap on PRs waiting for him.
  - Intake and spec stages that rewrite an approved ticket.
  - Resuming a model's session in the middle of a stage.
  - Agent re-verification on every round, and uncapped rounds.
  - A client question list with no end.
  - Gemini, a web app, Jira and Linear sources.
  - Replacing the client's reviewers. Automatic merge on a project before its
    cross-review has passed the advisory period, and on client projects unless
    the client asks for it (decision 5).

## Alternatives Weighed

Evidence level: R = read in code, D = read in docs only. Nothing was run.

| Goal | fabrikmsta | rs-nightshift | machinist |
| :--- | :--- | :--- | :--- |
| State outside the session | Partial (R): files, weak re-entry | Yes (R): checkpoint with config hash and tree fingerprint | Yes (R): SQL and checkpoints; a lost runner restarts from step one (D) |
| One view | Partial (R): board across projects, no account or stop reason | No (R) | Yes (D): web board across repos |
| Continue on another account or model | Partial (R): provider fallback on any error, no account | No (R): no subscription providers | No (R): fixed per job |
| Oversight level per project | No (R): only `auto_merge` | No (R) | Yes (D, R): `gate:` steps |
| Reviewer routing | Yes (R): from a model's guess before the diff | No (R) | No (R): static per pipeline |
| Cross-provider review with a question list | Partial (R): parallel reviewers and a loop, rule not enforced, verdict only | No (R) | Partial (R): one fixed step, no loop |
| Fix loop with a stop rule | Yes (R): round cap | Yes (R): `max_loop` | No (R) |
| A non-builder that executes but cannot edit | No (R) | Partial (R): one test command | No (R): full permissions for all |
| Ticket passed through unchanged | No (R): spec rewrites criteria | Free text goal (R) | Yes (R) |
| Maturity | 2.3k lines, one day old, no completed job (R) | 54 source files with tests (R) | v0.5.0, never run on this machine (R) |

| Option | Position | Reason |
| :--- | :--- | :--- |
| fabrikmsta, cut down | Preferred by six of seven round 2 reviewers | Least work to a first measured result. It already has the commit-bound gate, the round loop, parallel reviewers and a board. It needs: account per role, error classes, a paused state, the ticket passed through unchanged, a stop list |
| machinist | Fallback, and a source of ideas | It has gates per pipeline and a web board, which fabrikmsta lacks. Against: no fix loop, fixed harness per job, full permissions for every agent, never run here. Borrow its environment allow-list |
| rs-nightshift | Local reviewer worker only | Cannot use the subscription accounts. It has the best resume checks; borrow them |
| No engine: labels, PR comments, per-project checks | Rejected by author on 2026-12-03 | It cannot guarantee the job record is written before quota runs out, and gives no view across projects. Its checks and rejection log are kept as goals 0 and 5 |
| More reviewers as the main fix | Rejected in round 1 and by the author | There is always one more finding, so it does not converge. Kept only as measured advice (goal 6) |
| A spike before choosing an engine | Raised by one reviewer (structural) | Pass or fail on one real ticket: state resumable per stage, a stage re-run on another account, a loop with a stop rule, a role that executes but cannot edit. Adopted as the deciding test below |

**Deciding test for the engine:** kill the builder in the middle of a stage,
switch account, resume, and measure minutes and work lost. If fabrikmsta
cannot finish its first job (a PR exists) within 2 days of work, run
machinist's default pipeline once and compare.

## Key Decisions & Staging for Next Steps

Decided during ideation:

1. Planning stays a live conversation that ends with his "ready" label.
2. The role is manager. Job state lives outside any session.
3. The orchestrator does not review its own workers. Review comes from a
   provider other than the builder's.
4. Done means: the task meets its criteria, the behaviour was verified by
   running it, and the named security checks passed.
5. Rounds are not the thing to minimise. The loop of wrong implementations
   is. Opinion findings do not block.
6. No engine is ruled out, and none is chosen yet. fabrikmsta is the first
   candidate to test.
7. No fixed constraint on models or effort. Provider limits apply per
   project for client work (open decision 1).

Resources: 1 ChatGPT account (Codex), 2 Claude accounts, 1 cline-pass, Gemini
later, local models through rapid-mlx on a Mac Studio M2 Ultra with 128 GB of
RAM.

Decisions that were open after round 2, with his answers:

1. Answered on 2026-12-03: set per client. The current client allows all of
   his accounts plus its own gateway, tokengate. See Client confidentiality.
2. Answered on 2026-12-03: a job that runs out of quota pauses and waits, for
   every kind of project. When a job is urgent, he restarts it by hand on
   another account that the project's allow-list permits. Automatic switching
   to another account is out of scope for now. This shrinks the new work to
   two things: a paused state that names the reason, and a resume command
   that takes an account.
3. Answered on 2026-12-03: job state on the Mac Studio is accepted, with
   three conditions recommended and to be confirmed by him. (a) Job records
   are committed and pushed to a private git remote at each stage boundary,
   so a disk failure loses at most one stage. (b) The job posts its status
   as a comment on the issue or PR, which is the view from any other device.
   (c) Records of a client job go only to a remote that client allows, and
   no record ever holds a credential. No server and no remote control are
   built. When the Mac is off, jobs are paused.
4. Answered on 2026-12-03: no new lists are written. Each project already
   has its standing instructions: `AGENTS.md` and similar files, graphify and
   codegraph output as reference, and skills per role (his own, other
   people's, and client-specific ones). A reviewer's instructions are the
   skills listed for its role in that project, added to its prompt as plain
   text, which is what `bin/_skills.py` does today and works for every
   engine. Recommended addition, to be confirmed by him: the questions he
   asks by hand at PR time are logged, and a question asked twice is added
   to that project's reviewer skill. Client-specific skills stay with their
   project. Skills produce opinions, so the blocking rule still applies: a
   finding blocks only with a criterion ID or a reproducer.
5. Answered on 2026-12-03: stops are set per project and never inferred.
   - The stages a job can stop at: plan, build with checks green, each
     review round, draft PR, PR ready for review, merge. A project's
     configuration lists which of them stop the job, from none to all. One
     job can add stops with a flag.
   - The runner reads the list from the project's configuration only. It
     does not carry a rule over from another project, and an agent does not
     decide it. A project with no stop list does not run. Each job record
     starts with the stops in force.
   - Three starting profiles from his examples. Open source (such as this
     repo): he plans and defines each ticket in conversation, reviews the PR
     and merges himself, so the job ends at a PR ready for review. Own
     projects in a field new to him (such as ludavela, in Swift): he trusts
     the builder and reviewers, so no stops, through to merge. Client work:
     the most stops and the widest set of validations, ending at a draft PR.
   - Limits he confirmed: automatic merge is off for client projects unless
     the client asks for it, and on other projects it follows the
     cross-review's 10 advisory PRs.
   - Open risk, his to accept: the no-stop profile is used where he knows
     the language least, so it has the weakest human check and the weakest
     stop together. Those projects depend most on executed checks, and the
     rejection log there must also record defects found after merge.
6. Recommended default, accepted by him on 2026-12-03: when a stage is interrupted,
   the unfinished work is saved on a side branch with a short handoff note,
   and the stage starts again from the last stage-boundary commit. Restarts
   are manual and rare (decision 2), so a repeatable restart is worth more
   than the tokens saved by continuing half-done work.

Staged order suggested by the reviewers, with inferred estimates:

1. Now, no engine: start the rejection log and classify the last 10 to 20
   rejected PRs.
2. About 0.5 day: isolate the Codex configuration and finish fabrikmsta's
   first job. Test: a PR exists.
3. About 1 day: account per role, a file of attempts, error classes, a
   paused state, a resume command that takes an account. Test: a forced
   quota error pauses the job with the reason logged; a killed build is
   restarted by hand on another account.
4. About 1 day: limits per account, and the queue with account and stop
   reason.
5. About 1 day: a stop list per project.
6. About 2 days: question-list review with finding classes, as advice.
7. About 1 to 2 days: client profile with provider and environment
   allow-lists.
