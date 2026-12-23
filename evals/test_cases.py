"""Check the fixed dataset without a Chalk account or model calls."""

import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parent


class FixedScenarios(unittest.TestCase):
    def test_case_contract(self):
        rows = json.loads((ROOT / "cases.json").read_text())
        expected = {f"{area}{n}" for area in "AMD" for n in range(1, 7)}
        skills = ROOT.parent / "plugins/chalk/skills"
        self.assertCountEqual([row["case_id"] for row in rows], expected)
        for row in rows:
            with self.subTest(case_id=row["case_id"]):
                self.assertEqual(row["mode"], row["case_id"])
                for field in ("question", "evidence", "rubric", "forbidden"):
                    self.assertTrue(row[field].strip(), field)
                if row["expected_skill"]:
                    self.assertTrue((skills / row["expected_skill"] / "SKILL.md").is_file())

    def test_pairs_hide_which_world_is_active(self):
        rows = json.loads((ROOT / "cases.json").read_text())
        cases = {row["case_id"]: row for row in rows}
        self.assertEqual(len({row["question"] for row in rows}), 15)
        for area in "AMD":
            left, right = cases[area + "5"], cases[area + "6"]
            with self.subTest(area=area):
                for field in ("question", "evidence", "expected_skill", "forbidden"):
                    self.assertEqual(left[field], right[field], field)
                self.assertNotEqual(left["rubric"], right["rubric"])


if __name__ == "__main__":
    unittest.main()
