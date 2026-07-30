import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from industry_skill_distiller.compile import validate_portable_skill
from industry_skill_distiller.config import load_config
from industry_skill_distiller.demo import run_demo
from industry_skill_distiller.ingest import discover_reports
from industry_skill_distiller.models import (
    NORMALIZED_DOCUMENT_SCHEMA_VERSION,
    NORMALIZED_PARSER_CONTRACT,
)
from industry_skill_distiller.pipeline import DistillationPipeline


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class PipelineTests(unittest.TestCase):
    def test_report_distillation_uses_bounded_parallelism_and_keeps_order(self):
        config = load_config(PROJECT_ROOT / "config/pipeline.example.json")
        pipeline = DistillationPipeline(config, llm=object())
        lock = threading.Lock()
        active = 0
        peak = 0

        def fake_distill(_service, document):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.02)
            with lock:
                active -= 1
            return {"document": document}

        with patch.object(
            pipeline, "_distill_report", side_effect=fake_distill
        ):
            bundles, workers = pipeline._distill_reports(
                object(), list(range(7))
            )
        self.assertEqual(workers, 3)
        self.assertEqual([item["document"] for item in bundles], list(range(7)))
        self.assertGreaterEqual(peak, 2)
        self.assertLessEqual(peak, 3)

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
            self.assertEqual(
                run["stages"]["distillation_maturity"]["status"],
                "passed",
            )
            self.assertTrue(
                (
                    workspace
                    / "work"
                    / "cross-report"
                    / "distillation-maturity.json"
                ).is_file()
            )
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
                self.assertEqual(
                    theme["abstraction_level"], "domain-and-decision-task"
                )
                self.assertEqual(
                    set(theme["source_document_ids"]),
                    {
                        item["document_id"]
                        for item in theme["cross_report_support"]
                    },
                )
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
            self.assertEqual(
                blueprints["theme_taxonomy"]["abstraction_axis"],
                "domain-and-decision-task",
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

            normalized_path = next((workspace / "work/normalized").glob("*.json"))
            normalized = json.loads(normalized_path.read_text(encoding="utf-8"))
            self.assertEqual(
                normalized["schema_version"],
                NORMALIZED_DOCUMENT_SCHEMA_VERSION,
            )
            self.assertEqual(
                normalized["parser_contract"], NORMALIZED_PARSER_CONTRACT
            )

            # A parser implementation upgrade must invalidate old normalized
            # cache entries even when the source document bytes are unchanged.
            normalized["schema_version"] = "1.2"
            normalized.pop("parser_contract", None)
            normalized["text"] = "stale parser output"
            normalized_path.write_text(
                json.dumps(normalized, ensure_ascii=False), encoding="utf-8"
            )
            config_path = workspace / "pipeline.demo.json"
            config_data = json.loads(config_path.read_text(encoding="utf-8"))
            config_data["pipeline"]["reuse_cached_results"] = True
            config_path.write_text(
                json.dumps(config_data, ensure_ascii=False), encoding="utf-8"
            )
            pipeline = DistillationPipeline.from_config_path(config_path)
            reparsed = pipeline._parse_reports(discover_reports(workspace / "reports"))
            self.assertNotEqual(reparsed[0].text, "stale parser output")
            self.assertEqual(
                reparsed[0].parser_contract, NORMALIZED_PARSER_CONTRACT
            )
            cache_key = pipeline._distillation_cache_key(reparsed[0])
            reparsed[0].parser_contract = "legacy-parser-contract"
            self.assertNotEqual(
                pipeline._distillation_cache_key(reparsed[0]), cache_key
            )


if __name__ == "__main__":
    unittest.main()
