"""Tests for bin/_skills.py: loading SKILL.md files and building the prompt block."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import REAL_HUB

sys.path.insert(0, str(REAL_HUB / "bin"))
import _skills

INTRO = "Apply the guidance below where it fits this task. The role instructions and output format above take precedence."


class TestSkills(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)
        self.hub = self.tmp / "hub"
        self.hub.mkdir()

    def tearDown(self) -> None:
        self._td.cleanup()

    def _skill(self, dirname: str, text: str) -> Path:
        d = self.tmp / dirname
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(text)
        return d

    def test_load_skill_strips_frontmatter_and_reads_name(self) -> None:
        d = self._skill(
            "rr",
            "---\nname: rust-review\ndescription: x\n---\n# Review\nCheck unwraps.\n",
        )
        self.assertEqual(
            _skills.load_skill(str(d), self.hub),
            ("rust-review", "# Review\nCheck unwraps."),
        )

    def test_load_skill_without_frontmatter_uses_directory_name(self) -> None:
        d = self._skill("plain-skill", "Just text\n")
        self.assertEqual(
            _skills.load_skill(str(d / "SKILL.md"), self.hub),
            ("plain-skill", "Just text"),
        )

    def test_relative_entry_resolves_against_hub(self) -> None:
        d = self.hub / "skills" / "local"
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text("Local rule.\n")
        self.assertEqual(
            _skills.resolve_skill_path("skills/local", self.hub), d / "SKILL.md"
        )

    def test_skills_block_order_and_intro(self) -> None:
        a = self._skill("a", "---\nname: a\n---\nRule A.\n")
        b = self._skill("b", "---\nname: b\n---\nRule B.\n")
        block = _skills.skills_block([str(a), str(b)], self.hub)
        self.assertIn(INTRO, block)
        self.assertLess(block.index(INTRO), block.index("## Skill: a"))
        self.assertLess(block.index("## Skill: a"), block.index("## Skill: b"))
        self.assertIn("Rule A.", block)
        self.assertEqual(_skills.skills_block([], self.hub), "")

    def test_missing_skill_raises_with_path(self) -> None:
        with self.assertRaisesRegex(
            _skills.FabrikmstaError, r"skill not found: .*nope/SKILL\.md"
        ):
            _skills.load_skill(str(self.tmp / "nope"), self.hub)

    def test_attempt_skills_inherits_unless_overridden(self) -> None:
        primary = {"model": "fable", "skills": ["s1"]}
        self.assertEqual(_skills.attempt_skills({"model": "opus"}, primary), ["s1"])
        self.assertEqual(
            _skills.attempt_skills({"model": "opus", "skills": []}, primary), []
        )
        self.assertEqual(_skills.attempt_skills(primary, primary), ["s1"])

    def test_missing_skills_walks_nested_fallbacks(self) -> None:
        pcfg = {
            "roles": {
                "verifier": {
                    "provider": "claude",
                    "model": "fable",
                    "fallback": [
                        {
                            "provider": "claude",
                            "model": "opus",
                            "skills": [str(self.tmp / "gone")],
                        }
                    ],
                }
            }
        }
        self.assertEqual(
            _skills.missing_skills(pcfg, self.hub),
            [str(self.tmp / "gone" / "SKILL.md")],
        )

    def test_missing_skills_reports_a_reviewers_skill(self) -> None:  # AC-3
        pcfg = {
            "roles": {"build": {"account": "a"}},
            "reviewers": {
                "code": {
                    "account": "b",
                    "skills": [str(self.tmp / "gone-reviewer")],
                    "fallback": [{"skills": [str(self.tmp / "gone-fallback")]}],
                }
            },
        }
        self.assertEqual(
            _skills.missing_skills(pcfg, self.hub),
            [
                str(self.tmp / "gone-reviewer" / "SKILL.md"),
                str(self.tmp / "gone-fallback" / "SKILL.md"),
            ],
        )

    def test_missing_skills_ignores_the_removed_routing_sections(self) -> None:
        gone = [str(self.tmp / "gone")]
        pcfg = {
            "routing": {"x": {"skills": gone}},
            "surface_reviewers": {"y": {"skills": gone}},
        }
        self.assertEqual(_skills.missing_skills(pcfg, self.hub), [])


if __name__ == "__main__":
    unittest.main()
