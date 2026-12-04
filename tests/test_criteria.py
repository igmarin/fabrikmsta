"""Tests for bin/_criteria.py: criteria and steps read from an issue body."""

from __future__ import annotations

import sys
import unittest

from tests.helpers import REAL_HUB

sys.path.insert(0, str(REAL_HUB / "bin"))
import _common
import _criteria

# Bodies copied from this repository's own issues (not fetched at test time).
ISSUE_23 = r"""## Context
G5: the approved ticket's acceptance criteria must reach the builder unchanged, each with an ID. Today an intake model and a spec writer rewrite them (3 criteria became 8 in the one recorded job). This ticket adds the parser that reads the criteria and steps to verify straight from the issue body. Nothing calls it yet; #25 does.
Design: [Criteria and evidence](https://github.com/igmarin/fabrikmsta/blob/docs/factory-design/docs/designs/durable_agent_jobs_design.md#criteria-and-evidence), [Phase 4, entry 21](https://github.com/igmarin/fabrikmsta/blob/docs/factory-design/docs/designs/durable_agent_jobs_design.md#phase-4-criteria-plan-verify-and-evidence-about-2-days).

## Scope
- **Create** `bin/_criteria.py` with `parse_ticket(body, sections)`: `sections` is a dict with the heading names for criteria and steps (defaults `"Acceptance criteria"` and `"Steps to verify"`, matched case-insensitively as a substring of any Markdown heading level). Returns a list of criteria, each `{"id": "AC-<n>", "text": <item text, unchanged>, "steps": <see open question>}`, numbered from `AC-1` in order of the list items under the criteria heading. Raises `FabrikmstaError` naming the missing heading when there is no criteria heading or it has no list items.
- **Create** `tests/test_criteria.py`.

Out of scope: writing `criteria.json`, `needs-info` (#25); `ticket_sections` in project files (#25).

## Acceptance criteria
- **AC-1** `python3 -m unittest tests.test_criteria -v` passes, with tests for: a body with three criteria returns `AC-1`..`AC-3` with text byte-identical to the items; numbered (`1.`) and bulleted (`-`, `*`) items both work; a body with no criteria heading raises and the message contains `Acceptance criteria`; custom section names work.
- **AC-2** Real-world input: a test feeds the body of this very issue (saved as a fixture string) and gets one criterion per `AC-n` bullet above, in order.
- **AC-3** Text inside the criteria is not altered: a test with an item containing backticks, a `|` and a trailing period asserts it is returned unchanged (only the list marker and surrounding whitespace removed).
- **AC-4** `python3 -m unittest discover -s tests` ends with `OK`; `python3 -m py_compile bin/_criteria.py` exits 0; only the two new files changed.

## Steps to verify
1. `python3 -m unittest tests.test_criteria -v`
2. `python3 -m unittest discover -s tests`

## Depends on
none (can start immediately)

## Open question for the owner
- **How do steps match criteria?** Entry 21 says `parse_ticket` returns each criterion "with text and the matching steps", and G5 says the verifier "turns each step to verify into a committed check", while "Criteria and evidence" says one script per **criterion**. Tickets (including these) have one "Steps to verify" list for the whole ticket, not one per criterion. Options: (a) every criterion gets the whole steps list; (b) a step belongs to a criterion only if it names its ID (`AC-2`); (c) steps are matched by position. Until answered, this ticket implements (a) and stores the steps once per criterion.
- If a ticket already numbers its own criteria (`AC-1`, `AC-2`, as these tickets do) and skips a number, should the parser keep the ticket's IDs or renumber? Renumbering would make the owner's IDs and the runner's IDs disagree.

## References
- Design: Criteria and evidence; G5; Alternative E; Phase 4 entries 21, 30
- Code: `bin/_common.py` (`parse_section` handles only `## ` headings; this parser must accept any level)
"""

# Steps that name IDs ("Run AC-5 and AC-6.") next to steps that name none.
ISSUE_25 = r"""## Context
The owner's tickets are already approved when he labels them, so the intake, spec, routing and approver steps that rewrite or re-approve them are removed (Alternative E). The job now starts from `criteria.json` parsed from the issue body by `bin/_criteria.py` (#23); a ticket with no criteria waits at `needs-info`. This ticket removes the old stages and makes the criteria the builder's input. The plan stage and the runner-opened PR follow in #26.
Design: [What changes](https://github.com/igmarin/fabrikmsta/blob/docs/factory-design/docs/designs/durable_agent_jobs_design.md#what-changes-in-one-paragraph), [Removed](https://github.com/igmarin/fabrikmsta/blob/docs/factory-design/docs/designs/durable_agent_jobs_design.md#removed), [Phase 4, entries 23, 24, 27, 28, 29](https://github.com/igmarin/fabrikmsta/blob/docs/factory-design/docs/designs/durable_agent_jobs_design.md#phase-4-criteria-plan-verify-and-evidence-about-2-days).

## Scope
- **Modify** `bin/job`: `create` calls `parse_ticket` with the project's `ticket_sections` and writes `criteria.json`, or moves the job to `needs-info` with an issue comment naming the missing section; a job in `needs-info` is retried by re-parsing the issue body on the next run (the owner edits the ticket). The worktree is created when the job leaves `create` with criteria. Remove the `intake`, `spec` and `approve` stages and transitions, the `agents` command, and the `intake`, `risk`, `surfaces` fields. After `review`, the job goes to its `end` (from #18).
- **Modify** `bin/fabrikmsta`: remove the `intake`, `spec` and `approve` branches of `drive_job`; the builder prompt variables include the paths of every earlier round's `checks.md` and `review-*.md` (not only the previous round's).
- **Modify** `prompts/builder.md`: read `criteria.json` instead of `spec.md` and `intake.md`; read every earlier round's results; do not edit `checks_dir`, report `STATUS: BLOCKED` if a check looks wrong. (The "do not open a PR" change is in #26, together with the runner opening it.)
- **Delete** `prompts/intake.md`, `prompts/spec-writer.md`, `prompts/approver.md`, `bin/route`, `tests/test_route.py`.
- **Modify** `projects/_template.json`, `projects/rs-nightshift.json` (entry 29, all of it, so #27 and #28 need not touch these files): remove `intake`, `spec`, `approver`, `routing`, `surface_reviewers`; add roles `plan` and `verifier`, and `checks_dir`, `ticket_sections`, optional `security_checks` (absent by default).
- **Modify** for the removed fields only: `bin/_board.py` (`STAGE_ROLE`, `roles_summary`), `tests/helpers.py` (stop copying `route`; `set_issue` default body has an acceptance-criteria section).
- **Modify tests**: `tests/test_job.py`, `tests/test_fabrikmsta_loop.py`, `tests/test_board.py`. Tests of intake, spec, approver and routing are removed with their stages; list each removed test in the PR.

Out of scope: the `plan` stage and runner-opened draft PR (#26); `verify` and the verifier (#28); gate changes (#27); reviewer findings and `when_paths` (phase 5); docs (#34).

## Acceptance criteria
- **AC-1** An issue whose body has an "Acceptance criteria" section with 3 items: after `job create`, `criteria.json` has `AC-1`..`AC-3` with text identical to the issue items (asserted in `tests/test_job.py`).
- **AC-2** An issue with no such section: the job is at `needs-info`, and the fake gh log has an issue comment containing `Acceptance criteria`. After the fake issue body is edited to add the section, `fabrikmsta run` moves the job on (asserted).
- **AC-3** The builder prompt for round 1 contains every criterion text unchanged: a loop test greps the rendered `logs/build-r1.prompt.md` (or the file it references) for each item.
- **AC-4** In round 3, the builder prompt references `round-1` and `round-2` results (asserted).
- **AC-5** `test ! -e bin/route && test ! -e prompts/intake.md && test ! -e prompts/spec-writer.md && test ! -e prompts/approver.md && test ! -e tests/test_route.py && echo gone` prints `gone`.
- **AC-6** `grep -rnE 'intake|spec-writer|approver|routing|surface_reviewers|"risk"|surfaces' bin/ prompts/ projects/ tests/` prints nothing (or only lines explained in the PR).
- **AC-7** A loop test drives a labeled issue with criteria to the project's `end` with no intake/spec/approver model call (the fake provider log shows only build and review calls).
- **AC-8** `python3 -m unittest discover -s tests` ends with `OK`; `python3 -m py_compile bin/*.py bin/fabrikmsta bin/job bin/run-agent bin/gate bin/doctor` exits 0.

## Steps to verify
1. `python3 -m unittest discover -s tests -v`
2. Run AC-5 and AC-6.
3. `git diff --stat origin/main`

## Depends on
#18, #20, #21, #23

## Open question for the owner
- **Who reviews between phase 4 and phase 5?** Today reviewers come from `routing[risk]` plus `surface_reviewers[surface]`, chosen by `bin/route` from the intake's risk and surfaces. This ticket removes intake, so `route` cannot work, and entry 29 removes `routing`/`surface_reviewers` in phase 4, but the `reviewers` map that replaces them only arrives in phase 5 (entry 35). Between the two, no reviewer is configured and the `review` stage would pass with zero reviews. The phase 4 test (#29) would then produce a PR no model reviewed. Options: (a) pull the `reviewers` map (name, account, model, effort, skills; no `when_paths`) into this ticket and keep `VERDICT:` parsing until #30; (b) accept no review in phase 4; (c) keep `routing` with a fixed risk. Recommended: (a). This ticket cannot be finished until answered.
- **Steps to verify:** see the open question on #23 about how steps attach to criteria.

## References
- Design: What changes; Removed; Alternative E; Job flow; Phase 4 entries 23, 24, 27, 28, 29, 30
- Code: `bin/job` (`TRANSITIONS`, `advance` intake/needs-info/spec branches, `sync`, `cmd_agents`, `cmd_queue`, `replied_since_question`), `bin/fabrikmsta` (`drive_job`), `bin/route`, `bin/_board.py`, `tests/helpers.py`
"""

# "Steps to verify" is prose, not a list.
ISSUE_33 = r"""## Context
G6's measure: over a project's first 10 PRs, the share of the owner's own blocking findings that the advisory review found first, and its false blockers. This is the phase 5 test and needs the owner's own review of each PR.
Design: [Phase 5 test](https://github.com/igmarin/fabrikmsta/blob/docs/factory-design/docs/designs/durable_agent_jobs_design.md#phase-5-review-as-advice-about-15-days), G6, design open question Q1.

## Scope (owner)
1. Run jobs until 10 PRs on one project have had the advisory review.
2. Review each PR himself as usual; for each of his blocking findings, mark in `state/<project>/rejections.md` whether the review found it first; note each review finding he judged a false blocker.
3. After the 10th, decide whether to switch the project to `review_mode: "blocking"`.
4. Optional (Q1): run one of the reviewers on `mlx-local` for some of the 10 and compare.

## Acceptance criteria
- **AC-1** `state/<project>/rejections.md` has one row per PR for 10 PRs reviewed in advice mode, and each of his blocking findings is marked `review found first: yes` or `no`: `grep -cE 'review found first: (yes|no)' state/<project>/rejections.md` equals the number of his blocking findings.
- **AC-2** The advice count from #32 for the project reads >= 10.
- **AC-3** A comment here gives: his blocking findings, how many the review found first, false blockers, and the decision on `blocking`.

## Steps to verify
Commands in AC-1, AC-2; read the AC-3 comment.

## Open question for the owner
- The rejection log template (#8, from the design's column list) has no column for "found by the review first" or for false blockers, though this test records both there. Add columns to the template, or record them in the `cause`/`question asked` cells?

## Depends on
#32, #9 (the rejection log exists)

## References
- Design: Phase 5 test; G6; Q1; Rejection log
"""

ISSUE_8 = r"""## Context
G0 needs a baseline: a rejection rate and a list of causes for the last 10 to 20 PRs the owner reviewed, recorded before any runner change ships. Today there is no template for that log. This ticket adds the template only; filling it in is the owner's work in a separate ticket.
Design: [Rejection log](https://github.com/igmarin/fabrikmsta/blob/docs/factory-design/docs/designs/durable_agent_jobs_design.md#rejection-log), [Phase 0, entry 1](https://github.com/igmarin/fabrikmsta/blob/docs/factory-design/docs/designs/durable_agent_jobs_design.md#phase-0-rejection-log-no-code-start-now).

## Scope
- **Create** `projects/_template.rejections.md`: a Markdown table with exactly these columns, in this order: `date`, `PR`, `ticket`, `agents approved`, `verdict`, `round`, `cause`, `question asked`, `defects after merge`. One example row. Below the table, the allowed `cause` values as a list: `missing requirement`, `regression`, `security`, `docs mismatch`, `UI`, `other`. One sentence saying `defects after merge` is filled only for no-stop projects, and one saying when the same question is asked twice in a project it goes into that project's reviewer skill by hand.

Out of scope: any code; moving the file into a records repository (phase 2 has no ticket for that yet, see the open question); `fabrikmsta reject`/`feedback` appending rows (the design says "later" and gives it no phase).

## Acceptance criteria
- **AC-1** The file has exactly one table header row with the nine columns in order: `grep -cE '^\| *date *\| *PR *\| *ticket *\| *agents approved *\| *verdict *\| *round *\| *cause *\| *question asked *\| *defects after merge *\|' projects/_template.rejections.md` prints `1`.
- **AC-2** All six causes are listed: `for c in 'missing requirement' regression security 'docs mismatch' UI other; do grep -qF "$c" projects/_template.rejections.md || echo MISSING $c; done` prints nothing.
- **AC-3** `projects/_template.rejections.md` is the only file changed: `git diff --name-only origin/main` prints exactly that path.
- **AC-4** Nothing else broke: `python3 -m unittest discover -s tests` ends with `OK`. (`list_projects` only globs `*.json`, so the new `.md` file must not appear as a project: `FABRIKMSTA_HOME=$PWD python3 bin/fabrikmsta status` lists the same projects as before.)

## Steps to verify
1. `git fetch origin && git checkout <PR branch>`
2. Run the commands in AC-1, AC-2, AC-3, AC-4 in order.
3. Open the file and check the example row fills every column.

## Depends on
none

## Open question for the owner
- The design says "Phase 2 moves it into the records repository", but no phase 2 file entry does this, and `fabrikmsta reject`/`feedback` appending rows has no phase. Should those become tickets, and in which phase?

## References
- Design: [Rejection log](https://github.com/igmarin/fabrikmsta/blob/docs/factory-design/docs/designs/durable_agent_jobs_design.md#rejection-log), goal G0
- [ADR-002](https://github.com/igmarin/fabrikmsta/blob/docs/factory-design/docs/decisions.md)
- [AGENTS.md](https://github.com/igmarin/fabrikmsta/blob/docs/factory-design/AGENTS.md)
"""

# A pull request body: no criteria at all.
ISSUE_35 = r"""## What this adds

- **Design:** `docs/designs/durable_agent_jobs_design.md` and its RFC, the plan the new issues are written from.
- **Decision log:** `docs/decisions.md` with ADR-002 (grow fabrikmsta) and ADR-001 marked superseded.
- **AGENTS.md** and `CLAUDE.md`: rules, workflow, definition of done, tools and ocr review commands for agents.
- **Docs layout:** reviewer reports moved to `docs/reviews/`, the kanban spec and plan moved to `docs/designs/`, with an index.
- **README:** project description, status table and documentation map.

No code changes. The test suite is untouched (47 tests pass).

## Why it should merge before any build work

Builder agents branch from `origin/main` and read `AGENTS.md` and the design from there.

## Note for review

ocr skips Markdown, so the automatic review will report nothing on this PR. It is still the first run of the workflow added in #7.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
"""


def ids(result):
    return [c["id"] for c in result]


def texts(result):
    return [c["text"] for c in result]


class TestBasics(unittest.TestCase):
    def test_three_criteria_get_ids_and_exact_text(self):
        body = "## Acceptance criteria\n- first thing\n- second thing\n- third thing\n"
        got = _criteria.parse_ticket(body)
        self.assertEqual(ids(got), ["AC-1", "AC-2", "AC-3"])
        self.assertEqual(texts(got), ["first thing", "second thing", "third thing"])
        self.assertEqual(set(got[0]), {"id", "text", "steps"})

    def test_numbered_and_both_bullet_markers(self):
        for marker in ("1.", "2)", "-", "*", "+"):
            with self.subTest(marker=marker):
                body = f"## Acceptance criteria\n{marker} alpha\n{marker} beta\n"
                self.assertEqual(texts(_criteria.parse_ticket(body)), ["alpha", "beta"])

    def test_missing_heading_raises_and_names_it(self):
        with self.assertRaises(_common.FabrikmstaError) as cm:
            _criteria.parse_ticket("## Context\n- not a criterion\n")
        self.assertIn("Acceptance criteria", str(cm.exception))

    def test_empty_and_none_body_raise(self):
        for body in ("", None):
            with self.assertRaises(_common.FabrikmstaError):
                _criteria.parse_ticket(body)

    def test_heading_without_list_items_raises(self):
        body = "## Acceptance criteria\nJust a paragraph.\n\n## Steps to verify\n1. x\n"
        with self.assertRaises(_common.FabrikmstaError) as cm:
            _criteria.parse_ticket(body)
        self.assertIn("Acceptance criteria", str(cm.exception))

    def test_custom_section_names(self):
        body = "## Done when\n- one\n- two\n\n## How to check\n1. run it\n"
        got = _criteria.parse_ticket(
            body, {"criteria": "done when", "steps": "how to check"}
        )
        self.assertEqual(texts(got), ["one", "two"])
        self.assertEqual(got[0]["steps"], ["run it"])
        with self.assertRaises(_common.FabrikmstaError) as cm:
            _criteria.parse_ticket(body, {"criteria": "Definition of done"})
        self.assertIn("Definition of done", str(cm.exception))

    def test_headings_any_level_case_and_substring(self):
        for head in ("# acceptance CRITERIA", "#### **Acceptance criteria** (draft)"):
            with self.subTest(head=head):
                got = _criteria.parse_ticket(f"{head}\n- a\n")
                self.assertEqual(texts(got), ["a"])

    def test_no_steps_section_gives_empty_steps(self):
        got = _criteria.parse_ticket("## Acceptance criteria\n- a\n")
        self.assertEqual(got[0]["steps"], [])


class TestTextUnchanged(unittest.TestCase):
    def test_backticks_pipe_and_trailing_period_survive(self):
        item = "`a | b` returns `x`, and `c` is untouched."
        got = _criteria.parse_ticket(f"## Acceptance criteria\n- {item}\n")
        self.assertEqual(texts(got), [item])

    def test_markdown_inside_text_is_kept(self):
        item = '**AC-1** Output is `{"a": [1, 2]}` <b>x</b> *y* [link](http://x)'
        got = _criteria.parse_ticket(f"## Acceptance criteria\n* {item}  \n")
        self.assertEqual(texts(got), [item])

    def test_crlf_body(self):
        body = "## Acceptance criteria\r\n- one\r\n- two\r\n\r\n## Steps to verify\r\n1. go\r\n"
        got = _criteria.parse_ticket(body)
        self.assertEqual(texts(got), ["one", "two"])
        self.assertEqual(got[0]["steps"], ["go"])

    def test_wrapped_item_and_nested_bullets_stay_in_one_criterion(self):
        body = (
            "## Acceptance criteria\n"
            "1. First line\n"
            "   continues here\n"
            "   - nested a\n"
            "   - nested b\n"
            "2. Second\n"
        )
        got = _criteria.parse_ticket(body)
        self.assertEqual(
            texts(got), ["First line\ncontinues here\n- nested a\n- nested b", "Second"]
        )

    def test_fenced_block_inside_item_keeps_headings_and_markers_inside(self):
        body = (
            "## Acceptance criteria\n"
            "- **AC-1** Run:\n"
            "  ```bash\n"
            "  # Steps to verify\n"
            "  - not an item\n"
            "  ```\n"
            "- **AC-2** Next\n"
        )
        got = _criteria.parse_ticket(body)
        self.assertEqual(ids(got), ["AC-1", "AC-2"])
        self.assertIn("- not an item", got[0]["text"])

    def test_paragraph_after_list_is_not_a_criterion(self):
        body = "## Acceptance criteria\n- a\n- b\n\nNote: see below.\n- stray\n"
        self.assertEqual(texts(_criteria.parse_ticket(body)), ["a", "b"])

    def test_longer_fence_is_not_closed_by_a_shorter_one(self):
        body = (
            "## Acceptance criteria\n"
            "- **AC-1** Example:\n"
            "  ````md\n"
            "  ```\n"
            "  ## Steps to verify\n"
            "  ```\n"
            "  ````\n"
            "- **AC-2** Real\n"
        )
        got = _criteria.parse_ticket(body)
        self.assertEqual(ids(got), ["AC-1", "AC-2"])
        self.assertIn("## Steps to verify", got[0]["text"])

    def test_fenced_example_before_first_item_is_skipped(self):
        body = "## Acceptance criteria\n```text\n- example\n```\n- real criterion\n"
        self.assertEqual(texts(_criteria.parse_ticket(body)), ["real criterion"])

    def test_section_ends_at_same_level_heading_but_not_at_deeper_one(self):
        body = "## Acceptance criteria\n- a\n### Notes\n- b\n## Other\n- c\n"
        self.assertEqual(texts(_criteria.parse_ticket(body)), ["a", "b"])


class TestIds(unittest.TestCase):
    def test_own_ids_are_kept_and_skips_stay_skipped(self):
        body = "## Acceptance criteria\n- **AC-1** a\n- **AC-3** c\n- **AC-7** g\n"
        self.assertEqual(ids(_criteria.parse_ticket(body)), ["AC-1", "AC-3", "AC-7"])

    def test_id_forms(self):
        body = (
            "## Acceptance criteria\n"
            "- AC-1: plain\n"
            "- `AC-2` code\n"
            "- [ ] AC-3 checkbox\n"
            "- [x] **AC-4** checked\n"
        )
        self.assertEqual(
            ids(_criteria.parse_ticket(body)), ["AC-1", "AC-2", "AC-3", "AC-4"]
        )

    def test_items_without_ids_are_numbered_by_position(self):
        body = "## Acceptance criteria\n3. c\n9. d\n"
        self.assertEqual(ids(_criteria.parse_ticket(body)), ["AC-1", "AC-2"])

    def test_duplicate_ids_raise(self):
        body = "## Acceptance criteria\n- **AC-1** a\n- **AC-1** b\n"
        with self.assertRaises(_common.FabrikmstaError) as cm:
            _criteria.parse_ticket(body)
        self.assertIn("AC-1", str(cm.exception))

    def test_position_id_colliding_with_own_id_raises(self):
        body = "## Acceptance criteria\n- **AC-2** a\n- b\n"
        with self.assertRaises(_common.FabrikmstaError):
            _criteria.parse_ticket(body)


class TestSteps(unittest.TestCase):
    BODY = (
        "## Acceptance criteria\n"
        "- **AC-1** a\n- **AC-2** b\n- **AC-10** c\n\n"
        "## Steps to verify\n"
        "1. Run everything\n"
        "2. Check AC-2 by hand\n"
        "3. See `AC-1` and AC-10.\n"
    )

    def test_step_naming_an_id_goes_only_to_that_criterion(self):
        got = {c["id"]: c["steps"] for c in _criteria.parse_ticket(self.BODY)}
        self.assertEqual(got["AC-1"], ["Run everything", "See `AC-1` and AC-10."])
        self.assertEqual(got["AC-2"], ["Run everything", "Check AC-2 by hand"])
        self.assertEqual(got["AC-10"], ["Run everything", "See `AC-1` and AC-10."])

    def test_ac_1_does_not_match_ac_10(self):
        body = (
            "## Acceptance criteria\n- **AC-1** a\n- **AC-10** b\n"
            "## Steps to verify\n1. only AC-10\n"
        )
        got = _criteria.parse_ticket(body)
        self.assertEqual(got[0]["steps"], [])
        self.assertEqual(got[1]["steps"], ["only AC-10"])

    def test_step_naming_an_unknown_id_attaches_to_every_criterion(self):
        body = (
            "## Acceptance criteria\n- **AC-1** a\n- **AC-2** b\n"
            "## Steps to verify\n1. see ADR-002 and AC-9\n"
        )
        for c in _criteria.parse_ticket(body):
            self.assertEqual(c["steps"], ["see ADR-002 and AC-9"])

    def test_steps_keep_their_order_and_fenced_commands(self):
        body = (
            "## Acceptance criteria\n- a\n"
            "## Steps to verify\n"
            "1. Run:\n"
            "   ```\n"
            "   make test | tee out.txt\n"
            "   ```\n"
            "2. Then stop.\n"
        )
        steps = _criteria.parse_ticket(body)[0]["steps"]
        self.assertEqual(
            steps, ["Run:\n```\nmake test | tee out.txt\n```", "Then stop."]
        )

    def test_prose_steps_section_is_one_step(self):
        body = "## Acceptance criteria\n- a\n## Steps to verify\nJust run it.\n"
        self.assertEqual(_criteria.parse_ticket(body)[0]["steps"], ["Just run it."])

    def test_criteria_steps_are_independent_lists(self):
        got = _criteria.parse_ticket(
            "## Acceptance criteria\n- a\n- b\n## Steps to verify\n1. go\n"
        )
        got[0]["steps"].append("x")
        self.assertEqual(got[1]["steps"], ["go"])


class TestRealTickets(unittest.TestCase):
    def test_issue_23_one_criterion_per_ac_bullet_in_order(self):
        got = _criteria.parse_ticket(ISSUE_23)
        self.assertEqual(ids(got), ["AC-1", "AC-2", "AC-3", "AC-4"])
        for c in got:
            self.assertTrue(c["text"].startswith(f"**{c['id']}** "))
        self.assertIn(
            "`python3 -m unittest tests.test_criteria -v` passes", got[0]["text"]
        )
        self.assertTrue(got[3]["text"].endswith("only the two new files changed."))
        self.assertEqual(
            got[0]["steps"],
            [
                "`python3 -m unittest tests.test_criteria -v`",
                "`python3 -m unittest discover -s tests`",
            ],
        )

    def test_issue_23_open_question_bullets_are_not_criteria(self):
        for c in _criteria.parse_ticket(ISSUE_23):
            self.assertNotIn("How do steps match", c["text"])

    def test_issue_25_steps_naming_ids(self):
        got = {c["id"]: c["steps"] for c in _criteria.parse_ticket(ISSUE_25)}
        self.assertEqual(len(got), 8)
        self.assertIn("Run AC-5 and AC-6.", got["AC-5"])
        self.assertIn("Run AC-5 and AC-6.", got["AC-6"])
        self.assertNotIn("Run AC-5 and AC-6.", got["AC-1"])
        self.assertIn("`git diff --stat origin/main`", got["AC-1"])

    def test_issue_33_prose_steps_name_two_criteria(self):
        got = {c["id"]: c["steps"] for c in _criteria.parse_ticket(ISSUE_33)}
        step = "Commands in AC-1, AC-2; read the AC-3 comment."
        self.assertEqual(got, {"AC-1": [step], "AC-2": [step], "AC-3": [step]})

    def test_issue_8_long_items_with_pipes_and_shell_unchanged(self):
        got = _criteria.parse_ticket(ISSUE_8)
        self.assertEqual(ids(got), ["AC-1", "AC-2", "AC-3", "AC-4"])
        lines = [
            line[2:]
            for line in ISSUE_8.split("## Acceptance criteria\n")[1]
            .split("\n\n")[0]
            .splitlines()
        ]
        self.assertEqual(texts(got), lines)
        self.assertIn("|", got[0]["text"])

    def test_pull_request_body_without_criteria_raises(self):
        with self.assertRaises(_common.FabrikmstaError) as cm:
            _criteria.parse_ticket(ISSUE_35)
        self.assertIn("Acceptance criteria", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
