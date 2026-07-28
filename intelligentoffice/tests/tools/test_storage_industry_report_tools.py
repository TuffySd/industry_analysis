"""存储行业报告 Skill 的本地工具与配置链路测试。"""

from __future__ import annotations

import json
import importlib.util
import sys
import types
import unittest
from pathlib import Path


try:
    import agentscope.message  # type: ignore[import-not-found]  # noqa: F401
except ImportError:
    agentscope_module = types.ModuleType("agentscope")
    message_module = types.ModuleType("agentscope.message")
    tool_module = types.ModuleType("agentscope.tool")

    class TextBlock(dict):
        def __init__(self, type: str, text: str):
            super().__init__(type=type, text=text)
            self.type = type
            self.text = text

    class ToolResponse:
        def __init__(self, content):
            self.content = content

    message_module.TextBlock = TextBlock
    tool_module.ToolResponse = ToolResponse
    agentscope_module.message = message_module
    agentscope_module.tool = tool_module
    sys.modules["agentscope"] = agentscope_module
    sys.modules["agentscope.message"] = message_module
    sys.modules["agentscope.tool"] = tool_module


PROJECT_ROOT = Path(__file__).resolve().parents[2]
TOOLS_DIR = PROJECT_ROOT / "src" / "tools"
SKILL_ROOT = TOOLS_DIR / "skills" / "generate-storage-industry-report"

_tool_spec = importlib.util.spec_from_file_location(
    "storage_industry_report_tools_under_test",
    TOOLS_DIR / "local_tools" / "storage_industry_report_tools.py",
)
assert _tool_spec is not None and _tool_spec.loader is not None
module = importlib.util.module_from_spec(_tool_spec)
_tool_spec.loader.exec_module(module)

_config_spec = importlib.util.spec_from_file_location(
    "storage_report_config_loader_under_test",
    TOOLS_DIR / "service" / "config_loader.py",
)
assert _config_spec is not None and _config_spec.loader is not None
_config_module = importlib.util.module_from_spec(_config_spec)
_config_spec.loader.exec_module(_config_module)
ConfigLoader = _config_module.ConfigLoader

_mapper_spec = importlib.util.spec_from_file_location(
    "storage_report_skill_mapper_under_test",
    PROJECT_ROOT / "src" / "intent" / "strategy" / "skill_mapper.py",
)
assert _mapper_spec is not None and _mapper_spec.loader is not None
_mapper_module = importlib.util.module_from_spec(_mapper_spec)
_mapper_spec.loader.exec_module(_mapper_module)
SkillMapper = _mapper_module.SkillMapper


def response_payload(response) -> dict:
    block = response.content[0]
    text = block["text"] if isinstance(block, dict) else block.text
    return json.loads(text)


class FakeToolkit:
    def __init__(self):
        self.tools = {}

    def register_tool_function(self, tool_func, func_name, func_description):
        self.tools[func_name] = {
            "func": tool_func,
            "description": func_description,
        }

    def get_json_schemas(self):
        return [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": item["description"],
                },
            }
            for name, item in self.tools.items()
        ]


class StorageIndustryReportToolTests(unittest.TestCase):
    def test_reference_catalog_and_reader_are_whitelisted(self):
        catalog = json.loads(
            (SKILL_ROOT / "references" / "index.json").read_text(encoding="utf-8")
        )
        self.assertEqual(catalog["reader_capability_id"], "analysis_reference.get")
        self.assertEqual(len(catalog["references"]), 9)

        payload = response_payload(
            module.storage_analysis_reference_get("analysis-dimensions")
        )
        self.assertEqual(payload["status"], "ok")
        self.assertIn("# 分析维度", payload["content"])
        self.assertNotIn(str(SKILL_ROOT), payload["source_uri"])

        rejected = response_payload(
            module.storage_analysis_reference_get("../../.env")
        )
        self.assertEqual(rejected["status"], "error")
        self.assertIn("../../.env", rejected["reference_id"])

    def test_required_method_pack_is_loaded_through_reference_reader(self):
        catalog = json.loads(
            (SKILL_ROOT / "references" / "index.json").read_text(encoding="utf-8")
        )
        method_pack = module.load_storage_analysis_method_pack()
        self.assertTrue(method_pack)
        for reference_id in module.REQUIRED_REPORT_REFERENCE_IDS:
            entry = next(
                item
                for item in catalog["references"]
                if item["reference_id"] == reference_id
            )
            self.assertIn(entry["title"], method_pack)

    def test_mock_data_tools_preserve_provenance_and_mock_marker(self):
        results = [
            module.industry_news_search(
                "HBM", "2026-01-01", "2026-07-01", limit=5
            ),
            module.market_data_snapshot(
                "dram_contract_price_index", "2026-06-30"
            ),
            module.market_data_series(
                "supplier_inventory_weeks", "2025-01-01", "2026-06-30"
            ),
            module.company_filings_search(
                "Micron", "2026-01-01", "2026-06-30"
            ),
        ]
        for result in results:
            payload = response_payload(result)
            self.assertEqual(payload["status"], "ok")
            self.assertTrue(payload["is_mock"])
            self.assertTrue(payload["source"]["uri"].startswith("mock://"))
            self.assertTrue(payload["request_id"].startswith("mock-"))
            self.assertEqual(payload["warnings"], [])

    def test_all_selector_returns_complete_fixed_scenario_in_one_call(self):
        snapshots = response_payload(
            module.market_data_snapshot("all", "2026-06-30")
        )
        series = response_payload(
            module.market_data_series(
                "all", "2025-03-31", "2026-06-30"
            )
        )
        news = response_payload(
            module.industry_news_search(
                "all", "2026-01-01", "2026-06-30"
            )
        )
        filings = response_payload(
            module.company_filings_search(
                "all", "2026-01-01", "2026-06-30"
            )
        )

        self.assertEqual(len(snapshots["data"]), len(module._MOCK_SNAPSHOTS))
        self.assertEqual(len(series["data"]), len(module._MOCK_SERIES))
        self.assertEqual(len(news["data"]), len(module._MOCK_NEWS))
        self.assertEqual(len(filings["data"]), len(module._MOCK_FILINGS))

    def test_news_window_and_unknown_metric_degrade_without_fabrication(self):
        empty_news = response_payload(
            module.industry_news_search(
                "HBM", "2024-01-01", "2024-12-31", limit=5
            )
        )
        self.assertEqual(empty_news["status"], "empty")
        self.assertEqual(empty_news["data"], [])

        unknown_metric = response_payload(
            module.market_data_snapshot("not-a-metric", "2026-06-30")
        )
        self.assertEqual(unknown_metric["status"], "empty")
        self.assertIsNone(unknown_metric["data"])

    def test_calculator_accepts_math_and_rejects_code(self):
        success = response_payload(
            module.calculation_evaluate("(112.4 / 100) ** (1 / 1.25) - 1", 6)
        )
        self.assertEqual(success["status"], "ok")
        self.assertAlmostEqual(success["data"]["value"], 0.098027, places=6)

        rejected = response_payload(
            module.calculation_evaluate("__import__(\"os\").system(\"id\")")
        )
        self.assertEqual(rejected["status"], "error")
        self.assertIsNone(rejected["data"])

    def test_tool_bundle_registers_five_analysis_tools(self):
        toolkit = FakeToolkit()
        module.register_storage_industry_report_tools(toolkit)
        self.assertEqual(
            set(toolkit.tools),
            {
                "industry_news_search",
                "market_data_snapshot",
                "market_data_series",
                "company_filings_search",
                "calculation_evaluate",
            },
        )
        self.assertIn("storage_industry_report", module.TOOL_BUNDLES)

    def test_skill_declares_capability_to_tool_name_mapping(self):
        skill_text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        expected_mappings = {
            "industry_news.search": "industry_news_search",
            "market_data.snapshot": "market_data_snapshot",
            "market_data.series": "market_data_series",
            "company_filings.search": "company_filings_search",
            "calculation.evaluate": "calculation_evaluate",
        }
        for capability_id, tool_name in expected_mappings.items():
            self.assertIn(f"`{capability_id}`", skill_text)
            self.assertIn(f"`{tool_name}`", skill_text)

    def test_config_and_intent_route_to_the_embedded_skill(self):
        loader = ConfigLoader(str(TOOLS_DIR))
        loader.load()
        skill = loader.get_skill("generate-storage-industry-report")
        self.assertIsNotNone(skill)
        self.assertEqual(skill.local_tools, ["storage_industry_report"])
        self.assertIn(
            "generate-storage-industry-report",
            loader.get_agent("chat_assistant").skills,
        )

        mapper = SkillMapper(
            str(TOOLS_DIR / "skills" / "intent_skill_mapping.json")
        )
        result = mapper.map("FINANCE.STORAGE_INDUSTRY_REPORT")
        self.assertEqual(result["skill"], "generate-storage-industry-report")
        self.assertEqual(result["skills"], ["generate-storage-industry-report"])

    def test_skill_reference_and_tool_chain_produces_auditable_demo_inputs(self):
        skill_text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("## 参考资料按需加载", skill_text)
        self.assertIn("用户只能看到最终行业报告", skill_text)
        self.assertNotIn("Mock 数据联调演示", skill_text)

        selected_references = {
            reference_id: response_payload(
                module.storage_analysis_reference_get(reference_id)
            )
            for reference_id in (
                "report-skeletons",
                "analysis-dimensions",
                "source-policy",
                "quality-rubric",
            )
        }
        evidence = {
            "price": response_payload(
                module.market_data_series(
                    "dram_contract_price_index", "2025-01-01", "2026-06-30"
                )
            ),
            "inventory": response_payload(
                module.market_data_snapshot(
                    "supplier_inventory_weeks", "2026-06-30"
                )
            ),
            "news": response_payload(
                module.industry_news_search(
                    "HBM", "2026-01-01", "2026-07-01", limit=5
                )
            ),
            "filing": response_payload(
                module.company_filings_search(
                    "SK hynix", "2026-01-01", "2026-06-30"
                )
            ),
        }

        self.assertTrue(all(item["status"] == "ok" for item in selected_references.values()))
        self.assertTrue(all(item["status"] == "ok" for item in evidence.values()))
        self.assertTrue(all(item["is_mock"] for item in evidence.values()))
        self.assertTrue(all(item["source"]["uri"] for item in evidence.values()))

    def test_generic_request_requires_theme_and_specific_request_resolves(self):
        prompt = module.render_storage_report_theme_prompt()
        self.assertIn("选择存储行业报告方向", prompt)
        self.assertEqual(prompt.count("**"), 10)
        self.assertIsNone(module.resolve_storage_report_theme("帮我生成存储报告"))

        selected = module.resolve_storage_report_theme("生成一份AI和HBM成长报告")
        self.assertIsNotNone(selected)
        self.assertEqual(selected["theme_id"], "ai-hbm-growth")

        selected_by_number = module.resolve_storage_report_theme(
            "4",
            history_text=prompt,
        )
        self.assertIsNotNone(selected_by_number)
        self.assertEqual(
            selected_by_number["theme_id"],
            "storage-technology-outlook",
        )

    def test_theme_length_gates_are_derived_from_reference_reports(self):
        blueprints = module.load_storage_report_blueprints()
        self.assertEqual(len(blueprints["themes"]), 5)
        for theme in blueprints["themes"]:
            gates = theme["quality_gates"]
            stats = gates["reference_length_stats"]
            self.assertEqual(
                stats["source_count"],
                len(theme["source_document_ids"]),
            )
            self.assertLessEqual(stats["min_chars"], stats["median_chars"])
            self.assertLessEqual(stats["median_chars"], stats["max_chars"])
            self.assertGreaterEqual(gates["target_length_min_chars"], 20000)
            self.assertGreater(
                gates["target_length_max_chars"],
                gates["target_length_min_chars"],
            )
            self.assertGreaterEqual(
                gates["target_length_min_chars"],
                stats["median_chars"] * 0.5,
            )
            rendered = module.render_storage_report_blueprint(theme["theme_id"])
            self.assertIn("同主题参考报告篇幅", rendered)
            self.assertIn(gates["target_length_chars"], rendered)
            self.assertIn(gates["target_length_basis"], rendered)


if __name__ == "__main__":
    unittest.main()
