import tempfile
import unittest
from pathlib import Path

from industry_skill_distiller.distill.service import (
    DistillationService,
    _attach_reference_length_gates,
    _assert_chinese_method_library,
    _compact_method_cards_for_synthesis,
    _deduplicate_cards,
    _normalize_evidence_ids,
    _normalize_blueprint_source_document_ids,
    _sanitize_evidence_ids,
    _sanitize_blueprint_source_anchors,
    _whole_document_theme_signals,
)
from industry_skill_distiller.errors import SchemaValidationError
from tests.helpers import method_library
from industry_skill_distiller.llm.mock import MockLLMClient
from industry_skill_distiller.models import NormalizedDocument, Span


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class CountingMockLLMClient(MockLLMClient):
    def __init__(self):
        self.structured_call_count = 0

    def generate_structured(self, request):
        self.structured_call_count += 1
        return super().generate_structured(request)


class DistillationTests(unittest.TestCase):
    def test_reference_chart_gate_never_exceeds_runtime_capacity(self):
        blueprints = {
            "themes": [
                {
                    "source_document_ids": ["doc-a"],
                    "quality_gates": {"minimum_charts": 40},
                }
            ]
        }
        report_statistics = [
            {
                "document_id": "doc-a",
                "text_chars": 40000,
                "page_count": 50,
                "toc_entry_count": 30,
                "toc_depth": 3,
                "toc_level_1_count": 7,
                "toc_level_2_count": 20,
                "toc_level_3_count": 25,
                "body_visual_exhibit_count": 100,
                "table_exhibit_count": 12,
            }
        ]

        _attach_reference_length_gates(blueprints, report_statistics)

        self.assertEqual(
            blueprints["themes"][0]["quality_gates"]["minimum_charts"],
            12,
        )

    def test_blueprint_sources_follow_cross_report_support_ledger(self):
        blueprints = {
            "themes": [
                {
                    "source_document_ids": ["doc-a", "doc-stale"],
                    "cross_report_support": [
                        {"document_id": "doc-b"},
                        {"document_id": "doc-a"},
                    ],
                }
            ]
        }

        _normalize_blueprint_source_document_ids(blueprints)

        self.assertEqual(
            blueprints["themes"][0]["source_document_ids"],
            ["doc-a", "doc-b"],
        )

    def test_blueprint_support_ledger_includes_anchored_supporting_reports(self):
        blueprints = {
            "themes": [
                {
                    "source_document_ids": ["doc-core"],
                    "cross_report_support": [
                        {
                            "document_id": "doc-core",
                            "support_role": "core",
                            "whole_report_basis": ["核心问题", "完整结构"],
                            "evidence_ids": ["doc-core:span-0001"],
                        }
                    ],
                    "outline": [
                        {
                            "source_anchors": [
                                {
                                    "document_id": "doc-support",
                                    "evidence_ids": ["doc-support:span-0002"],
                                }
                            ],
                            "sections": [],
                        }
                    ],
                }
            ]
        }

        _normalize_blueprint_source_document_ids(blueprints)

        theme = blueprints["themes"][0]
        self.assertEqual(
            theme["source_document_ids"], ["doc-core", "doc-support"]
        )
        supporting = next(
            item
            for item in theme["cross_report_support"]
            if item["document_id"] == "doc-support"
        )
        self.assertEqual(supporting["support_role"], "supporting")
        self.assertEqual(
            supporting["evidence_ids"], ["doc-support:span-0002"]
        )

    def test_blueprint_anchor_identifier_drift_uses_real_method_evidence(self):
        blueprints = {
            "themes": [
                {
                    "cross_report_support": [
                        {
                            "document_id": "doc-a",
                            "evidence_ids": ["doc-a:span-9999"],
                        }
                    ],
                    "outline": [
                        {
                            "source_anchors": [
                                {
                                    "document_id": "doc-a",
                                    "evidence_ids": ["doc-a:span-9999"],
                                    "method_ids": ["method-real", "method-fake"],
                                }
                            ],
                            "sections": [],
                        }
                    ],
                }
            ]
        }

        _sanitize_blueprint_source_anchors(
            blueprints,
            {"doc-a": {"doc-a:span-0001", "doc-a:span-0002"}},
            {"doc-a": {"method-real"}},
            {"doc-a": {"method-real": {"doc-a:span-0002"}}},
        )

        anchor = blueprints["themes"][0]["outline"][0]["source_anchors"][0]
        self.assertEqual(anchor["method_ids"], ["method-real"])
        self.assertEqual(anchor["evidence_ids"], ["doc-a:span-0002"])
        support = blueprints["themes"][0]["cross_report_support"][0]
        self.assertEqual(support["evidence_ids"], ["doc-a:span-0001"])

    def test_synthesis_compaction_keeps_every_method_and_source(self):
        items = [
            {
                "source_document_id": f"doc-{index % 3}",
                "card": {
                    "method_id": f"method-{index}",
                    "title": "标题" * 100,
                    "dimension": "周期",
                    "objective": "目标" * 100,
                    "questions": ["问题" * 100] * 5,
                    "inputs": ["输入" * 100] * 5,
                    "steps": ["步骤" * 100] * 5,
                    "reasoning": ["推理" * 100] * 5,
                    "outputs": ["输出" * 100] * 5,
                    "visual_outputs": [],
                    "applicability": ["适用" * 100] * 3,
                    "risks": ["风险" * 100] * 3,
                    "writing_guidance": ["写作" * 100] * 3,
                    "evidence_ids": [f"doc-{index % 3}:span-0001"],
                    "confidence": 0.8,
                },
            }
            for index in range(12)
        ]

        compact = _compact_method_cards_for_synthesis(items)

        self.assertEqual(len(compact), len(items))
        self.assertEqual(
            {item["card"]["method_id"] for item in compact},
            {item["card"]["method_id"] for item in items},
        )
        self.assertEqual(
            {item["source_document_id"] for item in compact},
            {item["source_document_id"] for item in items},
        )
        self.assertTrue(
            all(len(item["card"]["title"]) <= 100 for item in compact)
        )

    def test_theme_signals_cover_all_full_document_method_cards(self):
        reports = [
            {
                "document_id": "doc-a",
                "cards": [
                    {
                        "method_id": "method-1",
                        "title": "前半篇方法",
                        "dimension": "cycle",
                        "objective": "分析周期",
                        "questions": ["周期在哪里"],
                        "outputs": ["周期判断"],
                        "applicability": ["周期研究"],
                        "evidence_ids": ["doc-a:span-0001"],
                    },
                    {
                        "method_id": "method-2",
                        "title": "后半篇方法",
                        "dimension": "competition",
                        "objective": "分析竞争",
                        "questions": ["壁垒是什么"],
                        "outputs": ["竞争判断"],
                        "applicability": ["竞争研究"],
                        "evidence_ids": ["doc-a:span-0099"],
                    },
                ],
            }
        ]

        signals = _whole_document_theme_signals(reports)

        self.assertEqual(signals[0]["method_signal_count"], 2)
        self.assertEqual(
            [item["method_id"] for item in signals[0]["method_signals"]],
            ["method-1", "method-2"],
        )
        self.assertIn(
            "doc-a:span-0099",
            signals[0]["method_signals"][1]["evidence_ids"],
        )

    def test_theme_signal_compression_does_not_only_keep_report_beginning(self):
        cards = [
            {
                "method_id": f"method-{index:03d}",
                "title": f"方法{index}",
                "dimension": "cycle" if index < 90 else "competition",
                "objective": "覆盖全文",
                "questions": [],
                "outputs": [],
                "applicability": [],
                "evidence_ids": [f"doc-a:span-{index:04d}"],
            }
            for index in range(100)
        ]

        signal = _whole_document_theme_signals(
            [{"document_id": "doc-a", "cards": cards}]
        )[0]

        self.assertEqual(signal["method_signal_count"], 100)
        self.assertEqual(signal["dimension_counts"]["competition"], 10)
        self.assertEqual(signal["method_signals"][-1]["method_id"], "method-099")

    def test_chinese_method_library_rejects_english_reader_content(self):
        library = method_library()
        with self.assertRaises(SchemaValidationError):
            _assert_chinese_method_library(library)

    def test_report_stage_cache_resumes_without_repeating_llm_calls(self):
        with tempfile.TemporaryDirectory() as temp:
            llm = CountingMockLLMClient()
            service = DistillationService(
                llm,
                PROJECT_ROOT / "schemas",
                10000,
                capability_ids=["industry_news.search"],
                stage_cache_dir=Path(temp),
            )
            document = NormalizedDocument(
                schema_version="1.0",
                document_id="doc-a",
                content_hash="a" * 64,
                title="Test report",
                text="Inventory and prices",
                spans=[
                    Span(
                        span_id="doc-a:span-0001",
                        text="Inventory and prices",
                        page=1,
                    )
                ],
                parser="test",
            )

            service.extract_report(document, cache_key="cache-a")
            _, _, records = service.extract_report(
                document, cache_key="cache-a"
            )

            self.assertEqual(llm.structured_call_count, 2)
            self.assertTrue(all(record["cache_hit"] for record in records))

    def test_short_evidence_id_is_expanded_only_when_unambiguous(self):
        allowed = {
            "doc-a:span-0001",
            "doc-a:span-0002",
        }

        self.assertEqual(
            _normalize_evidence_ids(
                ["span-0001", "[doc-a:span-0002]"], allowed
            ),
            ["doc-a:span-0001", "doc-a:span-0002"],
        )

    def test_unknown_evidence_id_is_dropped_with_real_fallback_anchor(self):
        valid, dropped, fallback = _sanitize_evidence_ids(
            ["doc-a:span-0812"],
            {"doc-a:span-0001", "doc-a:span-0002"},
        )

        self.assertEqual(valid, ["doc-a:span-0001"])
        self.assertEqual(dropped, ["doc-a:span-0812"])
        self.assertTrue(fallback)

    def test_duplicate_cards_merge_evidence_and_method_details(self):
        first = {
            "method_id": "cycle",
            "title": "Cycle analysis",
            "dimension": "cycle",
            "objective": "Find the cycle stage",
            "questions": ["Is inventory falling?"],
            "inputs": ["Inventory"],
            "steps": ["Check inventory"],
            "reasoning": ["Falling inventory is constructive"],
            "outputs": ["Cycle stage"],
            "visual_outputs": [
                {
                    "chart_type": "line",
                    "analytical_purpose": "Show the cycle",
                    "title_template": "Cycle trend",
                    "required_fields": ["Period", "Value"],
                    "source_requirements": ["Source"],
                }
            ],
            "applicability": ["Cycle tracking"],
            "risks": ["Single signal"],
            "writing_guidance": ["State scope"],
            "evidence_ids": ["doc-a:span-0001"],
            "confidence": 0.7,
        }
        second = {
            **first,
            "questions": ["Are prices confirming?"],
            "inputs": ["Contract price"],
            "steps": ["Cross-check prices"],
            "evidence_ids": ["doc-a:span-0002"],
            "confidence": 0.8,
        }

        result = _deduplicate_cards([first, second])

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["confidence"], 0.8)
        self.assertEqual(
            result[0]["evidence_ids"],
            ["doc-a:span-0002", "doc-a:span-0001"],
        )
        self.assertEqual(
            result[0]["questions"],
            ["Are prices confirming?", "Is inventory falling?"],
        )


if __name__ == "__main__":
    unittest.main()
