import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

from ..errors import ParseError
from ..models import DocumentManifest, NormalizedDocument, Span


WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _spans_from_paragraphs(
    document_id: str, paragraphs: Iterable[Tuple[str, Optional[int]]]
) -> List[Span]:
    spans: List[Span] = []
    for text, page in paragraphs:
        clean = " ".join(text.split())
        if not clean:
            continue
        spans.append(
            Span(
                span_id=f"{document_id}:span-{len(spans) + 1:04d}",
                text=clean,
                page=page,
                section_path=[],
            )
        )
    return spans


def _parse_docx(path: Path, manifest: DocumentManifest) -> NormalizedDocument:
    try:
        with zipfile.ZipFile(path) as archive:
            xml_bytes = archive.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        raise ParseError(f"Invalid DOCX: {type(exc).__name__}") from exc
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise ParseError("DOCX document.xml is invalid") from exc

    paragraphs: List[Tuple[str, Optional[int]]] = []
    for paragraph in root.iter(f"{{{WORD_NS}}}p"):
        texts = [
            node.text or ""
            for node in paragraph.iter(f"{{{WORD_NS}}}t")
            if node.text
        ]
        if texts:
            paragraphs.append(("".join(texts), None))
    spans = _spans_from_paragraphs(manifest.document_id, paragraphs)
    if not spans:
        raise ParseError("DOCX contains no extractable text")
    return NormalizedDocument(
        schema_version="1.0",
        document_id=manifest.document_id,
        content_hash=manifest.content_hash,
        title=manifest.title or path.stem,
        text="\n\n".join(span.text for span in spans),
        spans=spans,
        parser="stdlib-docx",
        warnings=["Page numbers and layout geometry are unavailable in stdlib mode."],
    )


def _parse_pdf_docling(
    path: Path, manifest: DocumentManifest
) -> Optional[NormalizedDocument]:
    try:
        from docling.document_converter import DocumentConverter  # type: ignore
    except ImportError:
        return None
    try:
        result = DocumentConverter().convert(path)
        markdown = result.document.export_to_markdown()
    except Exception as exc:
        raise ParseError(f"Docling PDF parse failed: {type(exc).__name__}") from exc
    spans = _spans_from_paragraphs(
        manifest.document_id,
        ((paragraph, None) for paragraph in markdown.split("\n\n")),
    )
    if not spans:
        raise ParseError("Docling returned no extractable text")
    return NormalizedDocument(
        schema_version="1.0",
        document_id=manifest.document_id,
        content_hash=manifest.content_hash,
        title=manifest.title or path.stem,
        text="\n\n".join(span.text for span in spans),
        spans=spans,
        parser="docling",
        warnings=[],
    )


def _parse_pdf_pypdf(
    path: Path, manifest: DocumentManifest
) -> Optional[NormalizedDocument]:
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError:
        return None
    try:
        reader = PdfReader(str(path))
        paragraphs: List[Tuple[str, Optional[int]]] = []
        for page_number, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ""
            paragraphs.extend(
                (paragraph, page_number) for paragraph in text.split("\n\n")
            )
    except Exception as exc:
        raise ParseError(f"pypdf parse failed: {type(exc).__name__}") from exc
    spans = _spans_from_paragraphs(manifest.document_id, paragraphs)
    if not spans:
        raise ParseError("pypdf returned no extractable text")
    return NormalizedDocument(
        schema_version="1.0",
        document_id=manifest.document_id,
        content_hash=manifest.content_hash,
        title=manifest.title or path.stem,
        text="\n\n".join(span.text for span in spans),
        spans=spans,
        parser="pypdf",
        warnings=["Table geometry may be incomplete without Docling."],
    )


def _parse_pdf_pdftotext(
    path: Path, manifest: DocumentManifest
) -> Optional[NormalizedDocument]:
    executable = shutil.which("pdftotext")
    if executable is None:
        return None
    try:
        completed = subprocess.run(
            [executable, "-layout", str(path), "-"],
            check=True,
            capture_output=True,
            text=True,
            timeout=180,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        raise ParseError(f"pdftotext failed: {type(exc).__name__}") from exc
    pages = completed.stdout.split("\f")
    paragraphs: List[Tuple[str, Optional[int]]] = []
    for page_number, page in enumerate(pages, 1):
        paragraphs.extend(
            (paragraph, page_number) for paragraph in page.split("\n\n")
        )
    spans = _spans_from_paragraphs(manifest.document_id, paragraphs)
    if not spans:
        raise ParseError("pdftotext returned no extractable text")
    return NormalizedDocument(
        schema_version="1.0",
        document_id=manifest.document_id,
        content_hash=manifest.content_hash,
        title=manifest.title or path.stem,
        text="\n\n".join(span.text for span in spans),
        spans=spans,
        parser="pdftotext",
        warnings=["Table geometry may be incomplete without Docling."],
    )


def _parse_pdf(path: Path, manifest: DocumentManifest) -> NormalizedDocument:
    for parser in (_parse_pdf_docling, _parse_pdf_pypdf, _parse_pdf_pdftotext):
        result = parser(path, manifest)
        if result is not None:
            return result
    raise ParseError(
        "No PDF backend is available. Install the documents extra or pdftotext."
    )


def parse_document(manifest: DocumentManifest) -> NormalizedDocument:
    path = Path(manifest.path)
    if manifest.format == "docx":
        return _parse_docx(path, manifest)
    if manifest.format == "pdf":
        return _parse_pdf(path, manifest)
    raise ParseError(f"Unsupported report format: {manifest.format}")

