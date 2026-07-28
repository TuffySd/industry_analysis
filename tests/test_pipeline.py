import json
import tempfile
import unittest
from pathlib import Path

from industry_skill_distiller.compile import validate_portable_skill
from industry_skill_distiller.demo import run_demo


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class PipelineTests(unittest.TestCase):
    def test_end_to_end_demo_generates_skill(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            run = run_demo(workspace, PROJECT_ROOT)
            self.assertEqual(run["status"], "passed")
            skill_root = (
                workspace / "dist/generate-storage-industry-report"
            )
            self.assertTrue((skill_root / "SKILL.md").is_file())
            self.assertEqual(validate_portable_skill(skill_root)["status"], "passed")
            self.assertEqual(run["stages"]["mock_mcp"]["status"], "passed")
            self.assertGreater(run["stages"]["distill"]["method_card_count"], 0)
            self.assertGreaterEqual(
                run["stages"]["distill"]["report_theme_count"], 2
            )
            blueprints = json.loads(
                (
                    workspace
                    / "work"
                    / "cross-report"
                    / "report-blueprints.json"
                ).read_text(encoding="utf-8")
            )
            for theme in blueprints["themes"]:
                gates = theme["quality_gates"]
                self.assertGreaterEqual(gates["target_length_min_chars"], 12000)
                self.assertGreater(
                    gates["target_length_max_chars"],
                    gates["target_length_min_chars"],
                )
                self.assertEqual(
                    gates["reference_length_stats"]["source_count"],
                    len(theme["source_document_ids"]),
                )
            self.assertTrue(
                (skill_root / "references/report-blueprints.json").is_file()
            )
            self.assertGreater(
                run["stages"]["distill"]["executed_llm_call_count"], 0
            )
            self.assertEqual(
                run["stages"]["distill"]["cached_llm_call_count"], 0
            )


if __name__ == "__main__":
    unittest.main()
