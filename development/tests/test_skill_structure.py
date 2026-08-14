from __future__ import annotations

import re
import unittest
from pathlib import Path


REPOSITORY = Path(__file__).resolve().parents[2]
SKILL = REPOSITORY / "skill"
SKILL_MD = SKILL / "SKILL.md"


class SkillStructureTests(unittest.TestCase):
    def test_core_stays_concise(self) -> None:
        text = SKILL_MD.read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 180)
        self.assertLessEqual(len(text.split()), 1_500)

    def test_every_runtime_reference_is_linked_directly_from_skill(self) -> None:
        text = SKILL_MD.read_text(encoding="utf-8")
        linked = {
            match
            for match in re.findall(r"\[[^]]+\]\((references/[^)#]+\.md)\)", text)
        }
        actual = {
            path.relative_to(SKILL).as_posix()
            for path in (SKILL / "references").glob("*.md")
        }
        self.assertEqual(linked, actual)
        for relative in linked:
            self.assertTrue((SKILL / relative).is_file(), relative)

    def test_core_contract_is_general_and_keeps_mutation_boundaries(self) -> None:
        text = SKILL_MD.read_text(encoding="utf-8")
        lower = text.lower()
        self.assertNotIn("test-point synchronization", lower)
        self.assertNotIn("synchronize test points", lower)
        self.assertNotIn("3v3", lower)
        self.assertNotIn("list_schematic_nets", text)
        self.assertIn("Do not hand-edit `.kicad_sch` text", text)
        self.assertIn("before/after KiCad CLI netlist comparison", text)
        self.assertIn("Do not load every reference by default", text)


if __name__ == "__main__":
    unittest.main()
