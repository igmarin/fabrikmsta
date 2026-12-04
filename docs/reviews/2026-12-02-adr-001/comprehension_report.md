# Stage 6: Comprehension Test

- **Target:** `docs/decisions.md` (ADR-001)
- **Date:** 2026-12-02
- **Reviewer:** `egm-comprehension`, no document standard, no baseline context
- **Ranges:** FeatureRange lines 1-127, DetailedRange N/A
- **Failed reviewers:** none
- **Totals:** 0 Blockers, 9 Major, 7 Nits. Every section could be paraphrased.

The reviewer read only the persona and the target. No other file was opened.

## FeatureRange (lines 1-127)

**What this proposes**

Ismael wants a single "factory" (which I take to mean an automated system that
turns issues into reviewed pull requests) for his own projects and client work.
The document decides to use machinist, a third-party Go job runner for coding
agents, as the engine, installed from the upstream release and never modified.
The fabrikmsta repo becomes the directory machinist runs from, holding only
configuration, pipelines, agent definitions, prompts and scripts. fabrikmsta's
existing Python pipeline code, board and tests are deleted once a machinist
pipeline has passed on a real issue. rs-nightshift gets no more factory
features and becomes a local-model worker that a pipeline step can call. The
pipeline steps themselves are not decided here; they will be designed later
with EGM and saved under `docs/designs/`.

**How the existing system works, per this document**

Factory work is split across three projects. rs-nightshift (Rust) runs a "role
graph" on local models and by its own rule never commits or pushes. fabrikmsta
(Python, one day old) is a fixed issue-to-PR pipeline with a board, and has
loops, parallel reviewers, risk-based reviewer routing and up to 3 build
rounds. machinist (Go, someone else's very active project, of which Ismael
holds an unmodified fork) offers YAML pipelines, human gates, a "PR Steward"
that requeues fixes for failed CI or merge conflicts, merge and deploy steps,
GitHub Issues and Linear as sources, and a web app. Per the document,
machinist lacks a Jira source, loops and parallel steps, and anything that
answers human review comments. Everything said about machinist was read from
its docs and code; nothing was run, and four integration assumptions are still
unproven.

## DetailedRange

N/A. The document has no implementation plan section, so there is nothing to
paraphrase here.

## Findings

**1. Major: "ocr", "graphify", "codegraph", "xerj", "ponytail" (lines 25, 28, 30, 81, 125)**
None of these is defined or linked. "ocr" reads as optical character
recognition, which makes no sense as a kind of review, so I cannot tell what
requirement 2 asks for. I cannot tell what context graphify, codegraph and xerj
provide, or what "ponytail" is as a skill. These five names carry requirements
2, 4 and 5 and first step 4.

**2. Major: "factory" and "spine" (title, lines 12, 20, 50, 64, 116)**
"Factory" is the central term and is never defined; my paraphrase guesses at
it. "The Python spine" is used as if known. I assume it is fabrikmsta's
pipeline code, but the document never says what it contains or how it differs
from "the board" and "the role prompts, check scripts and skills" that survive.

**3. Major: "board" means three things (lines 17, 24, 33, 50, 78, 80)**
It is fabrikmsta's own visual board, a client's issue tracker ("board to PR"),
and machinist's source trackers ("Boards: GitHub Issues and Linear").
Requirement 7 asks for "a visual board" and decision 3 removes "the board". The
reader has to work out that machinist's web app (line 80) is the replacement;
the document never states it.

**4. Major: how the factory repo acts on other repos (lines 45-46, 121-122)**
The factory is "the directory machinist runs from", yet the first test issue is
rs-nightshift #161, in another repo. Nothing explains how a pipeline run from
fabrikmsta targets another project or a client repo. "Already labeled" does not
say with what label or why that matters.

**5. Major: the coverage table does not cover every stated need (lines 21-33 against 68-82)**
These have no row: Codex, security review, design review, the check against
what the ticket asked, and the "personal" flow. rapid-mlx, the two Claude
accounts and Cline appear only later, under "Gaps" or "Inferred". A reader
cannot tell whether the missing items are covered, are gaps, or were forgotten,
so "Most of the list exists today" (line 63) cannot be checked.

**6. Major: Gap 2 and `revise.sh` (lines 87-88)**
"Review, revise and re-review is one pass (`revise.sh`)" is unclear. I cannot
tell whether `revise.sh` is machinist's existing behaviour (the limitation), an
existing script in this repo, or a script to be written (the bridge). The
file's location is not given.

**7. Major: `resolve`, and pausing against `gate:` (lines 114-115, 55, 73)**
`brainstorm` and `draft` can be matched to `egm-brainstorm` and `egm-draft`,
but `resolve` appears nowhere else, and `egm-review` is missing from this list
without explanation. "machinist steps never [pause]" appears to contradict the
`gate:` step, which waits for human approval. The distinction (presumably
waiting for approval against asking questions mid-step) is not stated.

**8. Major: Cline sentence (lines 92-94, 104-105)**
"Ismael uses it as an API key through pi (or the Cline desktop app)" does not
parse for me. "pi" is undefined and unlinked. The paragraph says Cline "is not
a gap", but item 4 under "Inferred" says it is unproven. One of those needs
softening.

**9. Major: machinist vocabulary with no link to its docs (lines 72-82, 86, 100-105)**
"harness", "runner", `runs_on:`, `login: true`, "PR Steward", "run API",
`merge-gate`, `on_merge` child jobs and the `agy` harness are used without
definition. The only machinist URL is the install script. One link to the
machinist docs or repo, plus a one-line gloss of harness against runner, would
fix this.

**10. Nit: removal timing (lines 50-51 against 121-127)**
Decision 3 removes the spine after the first pipeline passes on a real issue,
which step 1 already achieves. The ordered steps put removal last, after
spikes, design and porting. The document should say which condition governs.

**11. Nit: Gap 3 has no bridge (lines 89-90)**
Gaps 1 and 2 each state a workaround. Gap 3 states none, and does not say
whether answering reviewer comments is required or accepted as missing.

**12. Nit: Jira appears only as a gap (line 86)**
No requirement mentions Jira. The reader must infer that client boards are on
Jira.

**13. Nit: skills row against inferred item 1 (lines 82, 98-99)**
The table states as fact that a step loads the account's plugins and skills.
The inferred list says EGM skills running headless is unproven. The split
(loading read from code, subagent creation unproven) should be explicit.

**14. Nit: unexplained references (lines 53-54, 100-101, 123)**
"v0.1.0, #17" has no link. `bin/run-agent` and "the same trick" are not
explained, nor is rapid-mlx. "The four spikes above" refers to a list headed
"Inferred", not "Spikes".

**15. Nit: "three pipelines" (line 124)**
Presumably the open source, client and personal flows from requirement 1, but
this is not stated. The personal flow is never described, unlike the other two.

**16. Nit: lost features (lines 116-117)**
"Until rebuilt as scripts" implies a plan, but the first steps contain no
rebuild. "Risk-based reviewer routing" and "build rounds" are not explained.
"Upstream stable release" (line 37) sits oddly beside "early-access project"
(line 63).
