import tempfile
import unittest
from pathlib import Path

from industry_skill_distiller.demo import _create_minimal_docx
from industry_skill_distiller.ingest import discover_reports, parse_document
from industry_skill_distiller.ingest.parsers import (
    _extract_toc_entries,
    _extract_visual_exhibits_from_page,
    _layout_toc_from_blocks,
)


class IngestTests(unittest.TestCase):
    def test_registry_deduplicates_identical_reports(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = root / "a.docx"
            second = root / "nested/b.docx"
            _create_minimal_docx(first)
            second.parent.mkdir(parents=True)
            second.write_bytes(first.read_bytes())
            manifests = discover_reports(root)
            self.assertEqual(len(manifests), 1)

    def test_stdlib_docx_parser_preserves_evidence_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "report.docx"
            _create_minimal_docx(path)
            manifest = discover_reports(root)[0]
            document = parse_document(manifest)
            self.assertEqual(document.parser, "stdlib-docx")
            self.assertGreaterEqual(len(document.spans), 3)
            self.assertTrue(
                all(span.span_id.startswith(manifest.document_id) for span in document.spans)
            )

    def test_printed_toc_preserves_second_and_third_level_headings(self):
        entries = _extract_toc_entries(
            "doc-a",
            [
                (
                    3,
                    "目录\n1 行业基础……4\n1.1 产品分类……5\n"
                    "1.1.1 性能与成本比较……6\n2026年7月29日",
                )
            ],
        )

        self.assertEqual([item.level for item in entries[:3]], [1, 2, 3])
        self.assertEqual(entries[2].title, "性能与成本比较")
        self.assertNotIn("2026年7月29日", [item.title for item in entries])

    def test_visual_caption_extracts_type_source_and_numeric_context(self):
        exhibits = _extract_visual_exhibits_from_page(
            "doc-a",
            8,
            "DRAM价格指数\n2025Q1 100\n2026Q2 112.4\n"
            "图 8：DRAM合约价走势\n资料来源：示例数据库",
            image_count=1,
            drawing_count=20,
        )

        self.assertEqual(len(exhibits), 1)
        self.assertEqual(exhibits[0].exhibit_type, "line")
        self.assertIn("资料来源", exhibits[0].source)
        self.assertIn("2026Q2", exhibits[0].numeric_tokens)

    def test_layout_toc_uses_indentation_for_unnumbered_entries(self):
        blocks = [
            (280, 80, 320, 100, "目录\n"),
            (110, 120, 500, 140, "供给端分析 …… 12\n"),
            (145, 145, 500, 165, "资本开支与产能 …… 13\n"),
            (145, 170, 500, 190, "库存与稼动率 …… 15\n"),
            (110, 200, 500, 220, "需求端分析 …… 18\n"),
            (145, 225, 500, 245, "AI服务器需求 …… 19\n"),
        ]

        recovered = _layout_toc_from_blocks(2, blocks)

        self.assertEqual([item[0] for item in recovered], [1, 2, 2, 1, 2])

    def test_unprefixed_slide_chart_is_preserved_as_page_visual(self):
        exhibits = _extract_visual_exhibits_from_page(
            "doc-a",
            6,
            "1.3 市场规模\n资料来源：研究院\n"
            "正文说明。\n2018~2024年中国存储芯片市场规模（亿）",
            image_count=3,
            drawing_count=1,
        )

        self.assertEqual(len(exhibits), 1)
        self.assertEqual(exhibits[0].exhibit_type, "page-visual")
        self.assertIn("市场规模", exhibits[0].title)


if __name__ == "__main__":
    unittest.main()
