import tempfile
import unittest
from pathlib import Path

from industry_skill_distiller.distill.service import (
    DistillationService,
    _assert_chinese_method_library,
    _deduplicate_cards,
    _normalize_evidence_ids,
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
