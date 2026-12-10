# AGENTS.md

Rules for any agent working in this repository. Read this first, then the
issue you were given.

## What this project is

fabrikmsta is a personal software factory: a Python runner that turns labeled
GitHub issues into tested, reviewed pull requests for registered repositories.
It is being changed according to one design:

- Design (source of truth): `docs/designs/durable_agent_jobs_design.md`
- Why: `docs/decisions.md` (ADR-002) and `docs/designs/durable_agent_jobs.md`
- How the runner works today: `docs/plan.md` and `README.md`

If an issue and the design disagree, stop and report it. Do not pick one.

## Layout

| Path | Holds |
| :--- | :--- |
| `bin/` | `fabrikmsta` (CLI and driver), `job` (state machine), `run-agent` (provider calls), `gate`, `route`, `doctor`, and helpers `_common.py`, `_skills.py`, `_board.py` |
| `prompts/` | Role prompt templates |
| `projects/` | `_template.json`, then `<name>.json` and `<name>.checks.sh` per registered repo |
| `tests/` | `unittest` suite. `helpers.py` has `HubFixture` and a fake `gh`; the fake `claude` and `codex` live in `test_fabrikmsta_loop.py` and `test_run_agent.py` |
| `docs/` | `plan.md`, `decisions.md`, `designs/`, `reviews/` |
| `state/`, `worktrees/` | Runtime data, ignored by git. Never commit or edit by hand |

## Hard rules

1. **Python 3.10+ standard library only.** No third-party packages, no
   `requirements.txt`, no build step.
2. **Tests make no network calls and spend nothing.** Use `HubFixture` and the
   fake binaries. Never call a real `claude`, `codex` or `gh` from a test.
   `HubFixture` and the loop tests copy a fixed list of `bin/` files: add every
   new `bin/` module to those lists, or fixture tests fail on import. The real
   `config.json` and `projects/_template.json` are copied into every test, so
   a change to either affects the whole suite.
3. **Stay inside your issue.** Change only the files the issue names. If you
   need another file, say so in the PR description and explain why.
4. **Never weaken a check to make it pass.** Do not delete, skip or loosen a
   test unless the issue names that test (some issues remove behaviour, and
   its tests go with it). Do not edit `projects/*.checks.sh` unless the issue
   says to.
5. **No secrets in the repo.** Keys stay in the operator's shell. Configuration
   stores the *names* of variables, never their values.
6. **Never merge, never push to `main`, never force-push.** The owner merges.
7. **Do not touch other repositories** or anything under `~/.claude*`,
   `~/.codex`, `~/.agents`.
8. **Never add or remove issue labels.** `a-chambear` means the owner has
   reviewed the ticket; only he sets it.

## Workflow for one issue

1. Branch from `origin/main`: `issue-<number>-<short-slug>`.
2. Write the failing test first when the issue adds behaviour.
3. Make the change. Keep it the smallest one that meets every acceptance
   criterion.
4. Run all three, and paste the real output in the PR:
   ```bash
   python3 -m unittest discover -s tests -v
   for f in bin/*; do [ -f "$f" ] && python3 -m py_compile "$f"; done
   git diff --stat origin/main
   ruff check .
   ruff format --check .
   ```
   Install Ruff once with `pipx install ruff` (or `uv tool install ruff`; CI
   pins the version in `.github/workflows/ci.yml`). It is a development tool,
   not a dependency of the project.
5. Run each "Steps to verify" line from the issue and record what happened.
6. Commit with a conventional message (`feat:`, `fix:`, `docs:`, `test:`,
   `refactor:`, `chore:`), one logical change per commit.
7. Open a **draft** PR with `Closes #<number>`. In the description list each
   acceptance criterion with the command that proves it and its output.
8. Report back: what was done, what was not, what you could not verify.

## Definition of done

- Every acceptance criterion in the issue has executed proof in the PR.
- The full test suite passes (all tests). Expect about 10 minutes:
  `tests/test_fabrikmsta_loop.py` alone takes about 7. A run that is
  slow is not a hang; give it at least 15 minutes before calling it stuck.
- `ruff check .` and `ruff format --check .` both exit 0.
- New modules have a test for each public function.
- Docs: update `README.md` or `docs/plan.md` only when the issue lists them in
  its scope. The full rewrite of both is its own issue (#34).

## Tools for understanding the code

Try these before a plain text search:

- `codegraph explore "<question>"`: symbols, callers and impact (`.codegraph/`
  is built for this repo).
- serena (MCP): symbol-level navigation and edits; activate this project first.
- `xerj search --prefix dev "<words>"`: lexical search across `~/Developer`.
- `graphify-out/GRAPH_REPORT.md`: a map of the repository.
- `gh` for issues and pull requests on `igmarin/fabrikmsta`.

## Code review with ocr

Every PR is reviewed by a provider other than the one that built it. The
default reviewer is ocr (Open Code Review) through Cline,
`cline-pass/glm-5.3-flash`, medium effort, both locally and in the GitHub
workflow. Reviewer agents follow `~/.agents/skills/open-code-review/SKILL.md`.

Cline often fails large reviews with stream errors or rate limits. So:

- Review one commit at a time (`--commit`); it completes more often than a
  whole branch.
- If a run fails, retry once, then report plainly that there is no machine
  review. Do not loop.
- The GitHub `code-review` check is advisory: red with "Not reviewed" means
  the provider failed, not that the code did.

```bash
# The key only exists in interactive shells on this Mac, so wrap the call.
zsh -ic 'ocr review --audience agent --from main --to <branch> --format json --output <file>'
zsh -ic 'ocr review --audience agent --commit <sha> --format json --output <file>'
ocr review --preview --from main --to <branch>   # dry run, no model call
```

- Run from the repo root. Read the whole output file; do not pipe it through
  `head` or `tail`.
- `status` is `complete`, `partial`, `failed` or `skipped`. `comments[]` holds
  the findings. Zero comments with `status: complete` is a clean review.
- Each comment is a claim to check against the code, not a verdict. Report it
  as reproduced (with how) or uncertain.
- ocr skips Markdown and, by default, `tests/`. A docs-only or tests-only diff
  returns nothing, so those need a reviewer agent reading the diff.
- Never print the key, and never write it into a file.
- Model settings: `~/.opencodereview/config.json` (per user). On GitHub:
  `.github/workflows/ocr-review.yml`; comment `/open-code-review` on a PR to
  run it again.

## Code style

- Follow the file you are editing: `argparse` subcommands, small functions,
  `pathlib`, JSON files written through the helpers in `bin/_common.py`.
- Job state has one writer, `bin/job`. Other scripts ask it to change state.
- Error messages say what to do next, not only what failed.
- Comments explain why, not what.

## When to stop and ask

- The issue is unclear, or two acceptance criteria conflict.
- The issue has an "Open question for the owner" that touches what you are
  about to build and it has no answer yet.
- A test fails that your change did not touch.
- The change needs a new dependency, a new top-level directory, or a change to
  the safety model in `README.md`.
