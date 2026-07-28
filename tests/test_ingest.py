import tempfile
import unittest
from pathlib import Path

from industry_skill_distiller.demo import _create_minimal_docx
from industry_skill_distiller.ingest import discover_reports, parse_document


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


if __name__ == "__main__":
    unittest.main()

