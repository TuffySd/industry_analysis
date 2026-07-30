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
RUNTIME_ADAPTER = (
    TOOLS_DIR
    / "runtime-adapters"
    / "generate-storage-industry-report.md"
)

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
    def test_runtime_adapter_keeps_host_rules_outside_compiled_skill(self):
        text = RUNTIME_ADAPTER.read_text(encoding="utf-8")
        self.assertIn("IntelligentOffice 运行时适配", text)
        self.assertIn("tool_use", text)
        self.assertIn("report_chart_build", text)
        self.assertIn("2500—4000", text)

    def test_reference_catalog_and_reader_are_whitelisted(self):
        catalog = json.loads(
            (SKILL_ROOT / "references" / "index.json").read_text(encoding="utf-8")
        )
        self.assertEqual(catalog["reader_capability_id"], "analysis_reference.get")
        self.assertEqual(len(catalog["references"]), 10)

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

    def test_report_chart_builder_emits_safe_render_contract(self):
        result = response_payload(
            module.report_chart_build(
                chart_id="dram-price-trend",
                chart_type="line",
                title="DRAM合约价指数走势",
                categories_json='["2025Q1","2026Q2"]',
                series_json='[{"name":"DRAM","data":[100,112.4]}]',
                source_refs_json=(
                    '[{"label":"存储行业指标库",'
                    '"as_of_date":"2026-06-30",'
                    '"scope":"全球DRAM合约价指数"}]'
                ),
                insight="价格指数较基期回升。",
            )
        )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(
            result["data"]["chart"]["schema_version"],
            "industry-report-chart/v1",
        )
        blocks = module.extract_report_chart_blocks(
            result["data"]["markdown_block"]
        )
        self.assertEqual(len(blocks), 1)

        rejected = response_payload(
            module.report_chart_build(
                chart_id="unsafe",
                chart_type="line",
                title="<script>alert(1)</script>",
                categories_json='["Q1"]',
                series_json='[{"name":"x","data":[1]}]',
                source_refs_json=(
                    '[{"label":"source","as_of_date":"2026-06-30",'
                    '"scope":"test"}]'
                ),
                insight="test",
            )
        )
        self.assertEqual(rejected["status"], "error")

    def test_evidence_ledger_rejects_ungrounded_chart_decomposition(self):
        ledger = module.create_storage_evidence_ledger()
        series_response = module.market_data_series(
            "dram_contract_price_index", "2025-03-31", "2026-06-30"
        )
        self.assertTrue(
            module.record_storage_tool_evidence(
                ledger, "market_data_series", series_response
            )
        )
        grounded = {
            "series": [
                {"name": "DRAM", "data": [100.0, 96.0, 112.4]}
            ]
        }
        fabricated = {
            "series": [
                {"name": "贡献拆分", "data": [100.0, 4.5, 3.2, 112.4]}
            ]
        }

        self.assertEqual(
            module.validate_report_chart_evidence(grounded, ledger), []
        )
        unsupported = module.validate_report_chart_evidence(
            fabricated, ledger
        )
        self.assertEqual(
            [item["value"] for item in unsupported], [4.5, 3.2]
        )

        fabricated_insight = {
            "series": [{"name": "DRAM", "data": [100.0, 112.4]}],
            "insight": "库存对涨价贡献4.5点。",
        }
        insight_unsupported = module.validate_report_chart_evidence(
            fabricated_insight, ledger
        )
        self.assertEqual(insight_unsupported[0]["field"], "insight")
        self.assertEqual(insight_unsupported[0]["value"], 4.5)

    def test_host_preparation_preserves_events_inputs_and_theme_chart_relevance(self):
        for theme in module.list_storage_report_themes():
            calls = module.prepare_storage_report_runtime_inputs(
                theme["theme_id"]
            )
            names = [item["name"] for item in calls]
            required = module.required_storage_report_tools(theme["theme_id"])
            self.assertTrue(required.issubset(set(names)))
            self.assertEqual(
                names.count("report_chart_build"),
                theme["quality_gates"]["minimum_charts"],
            )
            self.assertTrue(
                all(item["arguments"] for item in calls),
                "宿主事件必须向前端提供实际工具参数",
            )

            ledger = module.create_storage_evidence_ledger()
            chart_specs = []
            for item in calls:
                if item["name"] == "report_chart_build":
                    chart_specs.append(
                        module.report_chart_spec_from_response(item["response"])
                    )
                else:
                    module.record_storage_tool_evidence(
                        ledger, item["name"], item["response"]
                    )
            self.assertTrue(
                all(
                    module.validate_report_chart_evidence(spec, ledger) == []
                    for spec in chart_specs
                )
            )

        domestic_theme = next(
            (
                theme
                for theme in module.list_storage_report_themes()
                if any(
                    keyword in (
                        str(theme.get("name") or "")
                        + str(theme.get("description") or "")
                    )
                    for keyword in ("国产", "中国", "自主可控", "本土")
                )
            ),
            None,
        )
        if domestic_theme:
            domestic = module.prepare_storage_report_runtime_inputs(
                domestic_theme["theme_id"]
            )
            domestic_chart_ids = [
                item["arguments"]["chart_id"]
                for item in domestic
                if item["name"] == "report_chart_build"
            ]
            self.assertIn("localization-trend", domestic_chart_ids)

    def test_host_preparation_can_satisfy_reference_dense_twelve_chart_gate(self):
        original = module.get_storage_report_quality_gates
        module.get_storage_report_quality_gates = lambda _theme_id: {
            "minimum_charts": 12
        }
        try:
            calls = module.prepare_storage_report_runtime_inputs(
                module.list_storage_report_themes()[0]["theme_id"]
            )
        finally:
            module.get_storage_report_quality_gates = original
        ledger = module.create_storage_evidence_ledger()
        chart_specs = []
        for item in calls:
            if item["name"] == "report_chart_build":
                chart_specs.append(
                    module.report_chart_spec_from_response(item["response"])
                )
            else:
                module.record_storage_tool_evidence(
                    ledger, item["name"], item["response"]
                )
        self.assertEqual(len(chart_specs), 12)
        self.assertTrue(
            all(
                module.validate_report_chart_evidence(spec, ledger) == []
                for spec in chart_specs
            )
        )

    def test_rounded_calculations_toc_and_evidence_tables_pass_numeric_grounding(self):
        ledger = module.create_storage_evidence_ledger()
        theme_id = module.list_storage_report_themes()[0]["theme_id"]
        for item in module.prepare_storage_report_runtime_inputs(theme_id):
            if item["name"] != "report_chart_build":
                module.record_storage_tool_evidence(
                    ledger, item["name"], item["response"]
                )
        report = (
            "# 存储行业深度分析报告\n\n"
            "## 目录\n\n5.3 周期位置与领先指标交叉验证\n\n"
            "## 执行摘要\n\n"
            "DRAM较底部上涨17.08%，库存下降33.33%。\n\n"
            "旗舰终端普遍配备12GB内存。\n\n"
            + module.render_storage_evidence_tables()
        )

        unsupported = module._unsupported_numeric_claims(report, ledger)
        self.assertEqual(
            [item["value"] for item in unsupported], [12.0]
        )
        cleaned = module.remove_unsupported_numeric_sentences(report, ledger)
        self.assertNotIn("12GB", cleaned)
        self.assertIn("17.08%", cleaned)
        self.assertIn("## 数据来源", cleaned)
        self.assertGreaterEqual(cleaned.count("| S"), 20)
        self.assertNotIn("mock", cleaned.lower())
        self.assertEqual(
            module.audit_storage_report_output(
                cleaned,
                theme_id,
                ledger,
            )["unsupported_numeric_claims"],
            [],
        )

    def test_final_report_audit_detects_truncation_and_unsupported_numbers(self):
        theme = module.list_storage_report_themes()[0]
        ledger = module.create_storage_evidence_ledger()
        module.record_storage_tool_evidence(
            ledger,
            "market_data_series",
            module.market_data_series(
                "all", "2025-03-31", "2026-06-30"
            ),
        )
        truncated = "\n\n".join(
            [
                "# 存储行业深度分析报告",
                "## 目录",
                "## 执行摘要\n价格指数为112.4点。",
                f"## 1. {theme['outline'][0]['title']}",
                (
                    "### 1.1 "
                    + theme["outline"][0]["sections"][0]["title"]
                    + "\n库存去化贡献4.5点。"
                ),
            ]
        )

        audit = module.audit_storage_report_output(
            truncated, theme["theme_id"], ledger
        )

        self.assertFalse(audit["passed"])
        self.assertTrue(audit["missing_chapters"])
        self.assertTrue(audit["missing_sections"])
        self.assertTrue(audit["missing_subsections"])
        self.assertEqual(
            audit["unsupported_numeric_claims"][0]["value"], 4.5
        )

    def test_tool_bundle_registers_six_analysis_tools(self):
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
                "report_chart_build",
            },
        )
        self.assertIn("storage_industry_report", module.TOOL_BUNDLES)

    def test_skill_declares_capability_to_tool_name_mapping(self):
        skill_text = (
            (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
            + "\n"
            + RUNTIME_ADAPTER.read_text(encoding="utf-8")
        )
        expected_mappings = {
            "industry_news.search": "industry_news_search",
            "market_data.snapshot": "market_data_snapshot",
            "market_data.series": "market_data_series",
            "company_filings.search": "company_filings_search",
            "calculation.evaluate": "calculation_evaluate",
            "report_chart.compose": "report_chart_build",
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
        host_prompt = skill_text + "\n" + RUNTIME_ADAPTER.read_text(
            encoding="utf-8"
        )
        self.assertIn("## 参考资料按需加载", skill_text)
        self.assertIn("只能看到最终行业报告", host_prompt)
        self.assertNotIn("Mock 数据联调演示", host_prompt)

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
        themes = module.list_storage_report_themes()
        self.assertIn("选择一个同粒度的研究视角", prompt)
        self.assertIn("AI、HBM、2030等具体议题", prompt)
        self.assertEqual(prompt.count("**"), len(themes) * 2)
        self.assertIsNone(module.resolve_storage_report_theme("帮我生成存储报告"))

        named_theme = themes[0]
        explicitly_named = module.resolve_storage_report_theme(
            f"生成{named_theme['name']}方向报告，并补充重点议题"
        )
        self.assertIsNotNone(explicitly_named)
        self.assertEqual(explicitly_named["theme_id"], named_theme["theme_id"])

        selected_index = min(4, len(themes))
        selected_by_number = module.resolve_storage_report_theme(
            str(selected_index),
            history_text=prompt,
        )
        self.assertIsNotNone(selected_by_number)
        self.assertEqual(
            selected_by_number["theme_id"],
            themes[selected_index - 1]["theme_id"],
        )

    def test_theme_length_gates_are_derived_from_reference_reports(self):
        blueprints = module.load_storage_report_blueprints()
        self.assertGreaterEqual(len(blueprints["themes"]), 2)
        self.assertEqual(
            blueprints["theme_taxonomy"]["abstraction_axis"],
            "domain-and-decision-task",
        )
        for theme in blueprints["themes"]:
            self.assertEqual(
                theme["abstraction_level"], "domain-and-decision-task"
            )
            self.assertNotRegex(theme["name"], r"(?:19|20)\d{2}|全景|综合")
            self.assertGreaterEqual(
                sum(
                    item["support_role"] == "core"
                    for item in theme["cross_report_support"]
                ),
                2,
            )
            self.assertEqual(
                set(theme["source_document_ids"]),
                {
                    item["document_id"]
                    for item in theme["cross_report_support"]
                },
            )
            gates = theme["quality_gates"]
            stats = gates["reference_length_stats"]
            self.assertEqual(
                stats["source_count"],
                len(theme["source_document_ids"]),
            )
            self.assertLessEqual(stats["min_chars"], stats["median_chars"])
            self.assertLessEqual(stats["median_chars"], stats["max_chars"])
            self.assertGreater(gates["target_length_min_chars"], 0)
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
            self.assertTrue(gates["toc_required"])
            self.assertGreaterEqual(gates["minimum_second_level_sections"], 10)
            self.assertGreaterEqual(gates["minimum_third_level_sections"], 0)
            self.assertEqual(
                gates["chart_contract"], "industry-report-chart/v1"
            )
            self.assertGreaterEqual(gates["minimum_charts"], 4)
            self.assertIn("二级节不少于", rendered)
            self.assertIn("图表协议", rendered)
            self.assertIn("研究视角边界", rendered)
            self.assertIn(theme["differentiation"], rendered)
            self.assertTrue(
                all(
                    len(chapter.get("sections", [])) >= 2
                    for chapter in theme["outline"]
                )
            )


if __name__ == "__main__":
    unittest.main()
