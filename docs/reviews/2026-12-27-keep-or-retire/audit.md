# Audit: keep, repair or retire fabrikmsta

- **Date:** 2026-12-27
- **Commit audited:** `91513d4`
- **Question:** the owner finds job status hard to read and has preferred omo
  lately. Is fabrikmsta worth continuing?
- **First draft reviewed by:** `egm-zoom-out` and `egm-codebase-details`, in
  fresh contexts. This version was not reviewed again. The effect of the reviews
  is listed at the end.
- **Status:** recommendation, waiting for the owner's decision. No code, config,
  label or issue was changed.

## Recommendation

Freeze fabrikmsta now and repair nothing. Do daily work in omo, or in the
Claude Code skills workflow (`intake`, `heads-down`, `ship-gate`). With omo, ask
for a branch, a draft PR and a review before merge: its largest session here
committed to `main` and shipped a regression.

Reopen it only when there is a real batch: 5 or more small tickets with
acceptance criteria in one repository, to run unattended. Today there is none.
If none has appeared by 2027-01-31, archive the repository.

## What the project is

A Python runner that takes GitHub issues labeled `a-chambear` through plan,
build, gate (project checks), verify (one executed check per acceptance
criterion), review, and a ready pull request. It has 7,127 lines in `bin/` and
10,299 lines of tests, for one user.

## Evidence

### Real use

Source: `state/*/jobs/*/job.json`, `state/*/events.jsonl`, and GitHub.

| Fact | Value |
| :--- | :--- |
| Job records | 16, in 2 of 4 registered projects. The event log shows a 17th, paused in plan, whose record is gone |
| Jobs with a merged PR | 13, all in rails-ai-bridge |
| Jobs that reached `ready`, or the review stage | 0 |
| Jobs whose verify stage completed | 0 of the 13 that reached it |
| Uses of `resume` on those 13 | 0. The PRs were merged by hand |
| Agent time per merged job (plan and build) | About 2 to 9 minutes |
| Last job started | 2026-12-10, 17 days before this audit |

**What worked:** plan, build and gate. On 2026-12-10 jobs ran back to back.

| The 13 PRs | Count | PRs |
| :--- | :--- | :--- |
| No further commit except merges from `main`, code checks green in CI | 4 | #388, #400, #408, #411 |
| No further commit, but merged with `lint` and `quality` failing in CI | 3 | #387, #409, #410 |
| Needed more commits | 6 | #397, #398, #399, #402 (one each), #412 (two after the run), #389 (five) |

**The gate is weaker than CI.** `projects/rails-ai-bridge.checks.sh` runs only
`bundle exec rspec`, while CI also runs lint and quality checks. The job record
says `gate: PASS` on all 13. #414 was then opened to clear the reek warnings
that failed lint on `main`.

"Verify and review never completed" is about fabrikmsta's own stages. All 13 PRs
also ran CI, and at least #389, #402 and #410 had a CodeRabbit review.

### Why the 13 jobs stopped at verify

The verifier uses the profile `reviewer-cross`: account `claude-b`, model
`fable`. All 13 calls failed in the same way:

> Fable 5.2 requires usage credits. Switch to another model, or manage usage
> credits at https://claude.ai/admin-settings/usage, to continue.

- The profile is unchanged, and all four projects use it for the verifier and
  the code reviewer. The call was not repeated for this audit, so whether
  `claude-b` has credits today is unknown.
- `fallback` exists for this error class. No project and no template sets it.
- `fabrikmsta doctor` prints `[ok] profile:reviewer-cross`. It checks the
  config, not that the account can use the model.
- `max_waiting_prs` counts only `ready` jobs, so 13 paused jobs did not slow
  the runner down.

### Why status is hard to read

The complaint is justified. These are defects, not a matter of habit.

| # | Defect | How it was checked |
| :--- | :--- | :--- |
| S1 | Plain `status` shows two waiting jobs, rails-ai-bridge #405 and #406, as waiting 17 days for an answer. Both issues were closed on 2026-12-10. The view reads local records and does not ask GitHub, so every row it prints today is out of date. | Ran `status`; checked both issues |
| S2 | A paused job shows only `error`. `_stage_events` and `_last_error` in `bin/_board.py` look for the stage `paused`, but logs and events are filed under the stage that failed (`paused_from`). | Reproduced with job 004 in a scratch copy: `last_error` is `None`. Reading `paused_from` returned the full message |
| S3 | Neither the board's waiting card nor the `status` table has a place for the error text. | Read in code |
| S4 | Plain `status` lists only waiting jobs, so running and stranded ones are missing. rs-nightshift #161 failed in build on 2026-12-03 and is absent. `status --project rs-nightshift` shows `build` and `593h06m`, with no failure. The board does show `exit 1`. | Ran both commands; read the board's data |
| S5 | A PR merged by hand turns the job into `merged` at the next run and clears the stop reason. Nothing then says that verify never passed. | All 13 records |

The Fable message was in the job logs, the handoff file and the `run` output,
but not in `status` or on the board. Both suggested `resume`, which would have
called the same account and model again.

### Goals

Goals are from
[the design](../../designs/durable_agent_jobs_design.md). The five owner tests
that would prove the phases (#11, #17, #22, #29, #33) and the baseline (#9) are
all open.

| Goal | State |
| :--- | :--- |
| G0 rejection log | Not started: only the template exists |
| G1 restart from the record | Seen once: job 005 failed in plan and a later run continued it. `resume` was never used |
| G2 pause and resume on another account | Half shown: jobs paused, none resumed |
| G3 say where every job stands without opening a session | Failed: S1 to S5 |
| G4 stops per project | Not exercised: no job had a stop |
| G5 one executed row per criterion | Failed: 0 rows on 13 PRs |
| G6 review by another provider | Not exercised, and not possible as configured: all four projects set `cross_provider: false` and use only Claude for these roles |
| G7 client profile | Not exercised: no client project |

The design also set an exit rule: if rs-nightshift #161 has not reached `ready`
after 2 days of work on phase 1, stop and use machinist. #161 never reached
`ready`. Days of work are not recorded, but the project went on to build phases
2 to 5 without passing that test. machinist is not proposed here, because the
missing piece is demand, not an engine.

### Demand

- Open tickets on 2026-12-27, leaving out the owner tests: 6 in
  rails-ai-bridge, 4 in rs-nightshift, none in music-to-learn or fabrikmsta.
  By title, most are releases, decisions or large features, and no repository
  has 5 small ones. The owner should confirm this.
- #78 was prepared as fabrikmsta's own phase 3 test ticket. It was done in omo.

### Code health

514 tests pass; `ruff check` and `ruff format --check` are clean. The suite took
80 seconds split into 12 parallel processes, against about 10 minutes in series.
The tests use fake providers, so they could not catch an account without
credits.

## Alternatives

| | fabrikmsta | omo | Skills workflow in Claude Code |
| :--- | :--- | :--- | :--- |
| Evidence | 13 merged PRs; pipeline never completed | Two substantial sessions on this Mac: the 5.7.0 release of rails-ai-bridge (six tickets, about 2.7 active hours) and #78, PR #97 | PR #98 here: criteria table with evidence |
| Status | Separate command or board, with the defects above | Live in the session, with a todo list | Live in the session |
| Quota runs out | Pauses; resume by command | Happened twice in the release session; the owner switched provider and continued in it | Not checked |
| After the session closes | Files and a git record per job | `omo thread list` and `omo daemon status` showed nothing with no host running | Branch and PR body |
| Batch of tickets | 13 PRs, stopped at verify, merged by hand | Six tickets closed from one prompt, with three nudges (two provider switches, one "continue") and an approval for the tag | Not tested |
| Quality control | Branch, project checks and PR per ticket; lint missed | Commits went straight to `main`, with no PR. The published 5.7.0 has a regression from #429, fixed on `main` but still not released (#448) | PR, local review, criteria table |
| Upkeep | The owner's 7,127 lines | Someone else's | A few skill files |

omo did what fabrikmsta was built for, a batch of tickets, and the owner could see
its progress. What it lacked was a PR and a review before the release. That is a
rule to add to an omo prompt or `AGENTS.md`, not a reason to maintain a runner.
fabrikmsta's remaining advantage is a batch with nobody present and a lasting
record per job, and it has not completed one.

## Options

| Option | For | Against |
| :--- | :--- | :--- |
| A. Continue the roadmap | Tested code and a written design | No goal is fully proven; more features do not fix that |
| B. Repair now, then a trial | Would answer whether the pipeline works | There is no batch to run, so it would be repair for its own sake |
| **C. Freeze now, reopen on a real batch (recommended)** | No cost. Reversible: the code and records stay | A frozen tool goes stale as CLIs and models change |

**Strongest objection to C:** 13 usable builds in a day, each from minutes of
agent time and each isolated in its own PR, is safer than what omo did, and one
config line may be all that stood between that and a complete run. That is true, and it is why C is a freeze with a way back. The owner can
overrule it by naming 5 tickets.

## If it is reopened

1. **Before the batch, config only.** Point `reviewer-cross` at a model that
   `claude-b` can use. A `fallback` is not allowed inside a profile; it would
   have to go on both `roles.verifier` and `reviewers.code` in the project file.
   If the model chosen is Opus, the same model builds and verifies. Make the
   project's checks script run what CI runs, lint included.
2. **One ticket first.** Take one real ticket to `ready`. Verify and review have
   never completed, so expect first-run defects.
3. **Then the batch.** Set `max_waiting_prs` to at least the batch size; at 3
   the run stops starting jobs after the third ready PR.
4. **Use different criterion IDs in each ticket,** such as `T405-1`. The
   verifier commits `.fabrikmsta/checks/<ID>.sh` to each branch, so tickets that
   all use `AC-1` should conflict once the first PR merges. This is read from
   the code and has not been seen.
5. **Pass rule:** at least 4 of 5 merged with evidence for every criterion, no
   manual resume, and no more than one follow-up commit each. On a pass, fix S1
   to S5 first and then use it for the next batch. Otherwise archive it.

## Limits of this audit

- omo was judged on 13 session files on this Mac. Only two are substantial, and
  use on another machine would not appear.
- Costs are not compared. fabrikmsta's $23.85 covers only plan and build, and
  omo's figures mix subscription providers.
- The board was checked through its data and code, not in a browser.
- Open tickets were judged by title.

## What the reviews changed

- The first draft recommended five repairs and then a trial. `egm-zoom-out`
  objected that the trial tested the tool and not the need, and that four of the
  repairs were not needed for it. Checking open tickets then showed there is no
  batch, so the recommendation became a freeze.
- `egm-zoom-out` itself preferred a smaller option B (the config change, one
  ticket, then the batch) and option C only if the owner cannot name five
  tickets. That path is kept under "If it is reopened".
- It also found the unmentioned exit rule and the check file
  conflict.
- `egm-codebase-details` corrected G1 and G2, the scope of S4, where a
  `fallback` may go, and the claim that one run spans repositories.
- S1 was found while checking these reviews.
