import shutil
import subprocess
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

from ..errors import ParseError
from ..models import (
    DocumentManifest,
    NORMALIZED_DOCUMENT_SCHEMA_VERSION,
    NORMALIZED_PARSER_CONTRACT,
    NormalizedDocument,
    Span,
    TocEntry,
    VisualExhibit,
)


WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_TOC_NUMBER = re.compile(
    r"^(?P<number>(?:\d{1,2}(?:\.\d{1,2}){0,3})|(?:[一二三四五六七八九十]+、)|"
    r"(?:（[一二三四五六七八九十]+）))\s*(?P<title>.+?)$"
)
_DOT_LEADER = re.compile(
    r"^(?P<body>.+?)\s*[\.．…·]{2,}\s*(?P<page>\d{1,3})\s*$"
)
_VISUAL_CAPTION = re.compile(
    r"^(?P<label>图表|图|表)\s*(?P<number>[A-Za-z0-9一二三四五六七八九十"
    r"\-—_.]+)\s*[：:.、]?\s*(?P<title>.*)$"
)
_SOURCE_LINE = re.compile(r"^(?:资料来源|数据来源|来源)[：:]?")
_NUMERIC_TOKEN = re.compile(
    r"(?:20\d{2}(?:Q[1-4])?|\d+(?:\.\d+)?%|\d+(?:\.\d+)?(?:万|亿|兆|TB|GB|ZB|YB)?)",
    re.IGNORECASE,
)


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


def _page_span_ids(spans: Sequence[Span]) -> dict[int, List[str]]:
    result: dict[int, List[str]] = {}
    for span in spans:
        if span.page is not None:
            result.setdefault(int(span.page), []).append(span.span_id)
    return result


def _toc_level(number: Optional[str]) -> int:
    if not number:
        return 1
    clean = number.rstrip("、")
    if clean.startswith("（"):
        return 2
    if clean[:1].isdigit():
        return min(3, clean.count(".") + 1)
    return 1


def _clean_toc_title(value: str) -> str:
    clean = re.sub(r"\s+", " ", value).strip(" .．…·\t")
    clean = re.sub(r"\s+\d{1,3}$", "", clean).strip()
    return re.sub(r"[\.．…·]{2,}\s*$", "", clean).strip()


def _extract_toc_entries(
    document_id: str,
    page_texts: Sequence[Tuple[int, str]],
    pdf_toc: Sequence[Sequence[object]] = (),
) -> List[TocEntry]:
    entries: List[TocEntry] = []
    useful_pdf_toc = [
        item
        for item in pdf_toc
        if len(item) >= 3
        and str(item[1]).strip()
        and not re.fullmatch(r"幻灯片\s*\d+", str(item[1]).strip())
        and str(item[1]).strip() not in {"封面目录", "版权声明"}
    ]
    if len(useful_pdf_toc) >= 5:
        for index, item in enumerate(useful_pdf_toc[:180], 1):
            raw_title = _clean_toc_title(str(item[1]))
            match = _TOC_NUMBER.match(raw_title)
            number = match.group("number") if match else None
            title = _clean_toc_title(match.group("title") if match else raw_title)
            if not title:
                continue
            entries.append(
                TocEntry(
                    entry_id=f"{document_id}:toc-{index:03d}",
                    level=max(1, min(3, int(item[0]))),
                    number=number,
                    title=title,
                    page=max(1, int(item[2])),
                    source_page=None,
                    extraction_method="pdf-outline",
                )
            )
        return entries

    seen: set[str] = set()
    for source_page, text in page_texts[:12]:
        compact = re.sub(r"\s+", "", text)
        if "目录" not in compact and "CONTENTS" not in text.upper():
            continue
        lines = [re.sub(r"\s+", " ", item).strip() for item in text.splitlines()]
        fallback_titles: List[str] = []
        for line_index, line in enumerate(lines):
            if not line or line in {"目录", "目 录", "CONTENTS", "正文目录"}:
                continue
            if re.sub(r"\s+", "", line) in {"图表目录", "图目录", "表目录"}:
                continue
            if _VISUAL_CAPTION.match(line):
                continue
            if re.fullmatch(r"0[1-9]|1\d|20", line):
                next_line = (
                    lines[line_index + 1]
                    if line_index + 1 < len(lines)
                    else ""
                )
                previous_line = lines[line_index - 1] if line_index else ""
                if (
                    next_line
                    and not next_line.isdigit()
                    and previous_line.isdigit()
                    and int(previous_line) > int(line)
                    and 4 <= len(next_line) <= 72
                ):
                    number = str(int(line))
                    title = _clean_toc_title(next_line)
                    key = f"{number}:{title}"
                    if title and key not in seen:
                        seen.add(key)
                        entries.append(
                            TocEntry(
                                entry_id=(
                                    f"{document_id}:toc-{len(entries) + 1:03d}"
                                ),
                                level=1,
                                number=number,
                                title=title,
                                page=(
                                    int(previous_line)
                                    if previous_line.isdigit()
                                    else None
                                ),
                                source_page=source_page,
                                extraction_method="toc-split-layout",
                            )
                        )
                continue
            if line.isdigit():
                continue
            target_page: Optional[int] = None
            leader = _DOT_LEADER.match(line)
            body = line
            if leader:
                body = leader.group("body")
                target_page = int(leader.group("page"))
            match = _TOC_NUMBER.match(body)
            if match:
                number = match.group("number")
                title = _clean_toc_title(match.group("title"))
                level = _toc_level(number)
                if str(number).rstrip("、") == "20" and re.match(
                    r"2\d\s*年", title
                ):
                    continue
            elif leader:
                number = None
                title = _clean_toc_title(body)
                level = 1
            else:
                if (
                    4 <= len(line) <= 72
                    and not line.isdigit()
                    and "请仔细阅读" not in line
                    and not _SOURCE_LINE.match(line)
                ):
                    fallback_titles.append(_clean_toc_title(line))
                continue
            key = f"{number or ''}:{title}"
            if title and key not in seen:
                seen.add(key)
                entries.append(
                    TocEntry(
                        entry_id=f"{document_id}:toc-{len(entries) + 1:03d}",
                        level=level,
                        number=number,
                        title=title,
                        page=target_page,
                        source_page=source_page,
                        extraction_method="toc-text",
                    )
                )
        if len(entries) < 3:
            for title in fallback_titles[:24]:
                key = f":{title}"
                if title and key not in seen:
                    seen.add(key)
                    entries.append(
                        TocEntry(
                            entry_id=f"{document_id}:toc-{len(entries) + 1:03d}",
                            level=1,
                            title=title,
                            source_page=source_page,
                            extraction_method="toc-layout-fallback",
                        )
                    )
    seen_numbers = {
        str(item.number) for item in entries if str(item.number or "").strip()
    }
    for source_page, text in page_texts:
        for raw_line in text.splitlines():
            line = re.sub(r"\s+", " ", raw_line).strip()
            match = _TOC_NUMBER.match(line)
            if not match:
                continue
            number = str(match.group("number") or "").rstrip("、")
            if "." not in number and not re.fullmatch(r"0[1-9]", number):
                continue
            title = _clean_toc_title(match.group("title"))
            if (
                number in seen_numbers
                or not 4 <= len(title) <= 100
                or not re.search(r"[\u4e00-\u9fff]", title)
                or _SOURCE_LINE.match(title)
            ):
                continue
            seen_numbers.add(number)
            entries.append(
                TocEntry(
                    entry_id=f"{document_id}:toc-{len(entries) + 1:03d}",
                    level=_toc_level(number),
                    number=number,
                    title=title,
                    page=source_page,
                    source_page=source_page,
                    extraction_method="body-heading",
                )
            )
            if len(entries) >= 180:
                return entries
    return entries[:180]


def _layout_toc_from_blocks(
    page_number: int,
    blocks: Sequence[Sequence[object]],
) -> List[List[object]]:
    """Recover unnumbered PDF TOCs from indentation and dot leaders.

    Many broker reports encode the printed TOC as positioned text without
    semantic bookmarks or section numbers.  Flattening the page to plain text
    makes every entry look like a level-one heading.  Here the left edge of the
    text block is retained as structural evidence: entries sharing the same
    indentation receive the same level and the more-indented rows become child
    sections.
    """
    ordered = sorted(
        (
            item
            for item in blocks
            if len(item) > 4 and str(item[4]).strip()
        ),
        key=lambda item: (float(item[1]), float(item[0])),
    )
    compact = "".join(re.sub(r"\s+", "", str(item[4])) for item in ordered)
    if "目录" not in compact or "图表目录" in compact[:80]:
        return []
    candidates: List[Tuple[float, str, int]] = []
    for item in ordered:
        raw = re.sub(r"\s+", " ", str(item[4]).replace("\n", " ")).strip()
        leader = _DOT_LEADER.match(raw)
        if not leader:
            continue
        title = _clean_toc_title(leader.group("body"))
        if (
            not title
            or _VISUAL_CAPTION.match(title)
            or re.sub(r"\s+", "", title) in {"目录", "图表目录"}
        ):
            continue
        candidates.append((float(item[0]), title, int(leader.group("page"))))
    if len(candidates) < 3:
        return []
    indent_levels: List[float] = []
    for x0, _, _ in candidates:
        if not any(abs(x0 - known) <= 4.0 for known in indent_levels):
            indent_levels.append(x0)
    indent_levels.sort()
    return [
        [
            min(
                3,
                1
                + min(
                    range(len(indent_levels)),
                    key=lambda index: abs(indent_levels[index] - x0),
                ),
            ),
            title,
            target_page,
        ]
        for x0, title, target_page in candidates
    ]


def _chart_type_hint(label: str, title: str) -> Tuple[str, float]:
    if label == "表":
        return "table", 0.95
    if any(token in title for token in ("架构", "框架", "流程", "路线图", "原理", "场景")):
        return "diagram", 0.72
    if any(token in title for token in ("占比", "份额", "结构", "构成")):
        return "pie", 0.62
    if any(token in title for token in ("走势", "趋势", "增速", "同比", "价格", "变化", "预测")):
        return "line", 0.68
    if any(token in title for token in ("排名", "对比", "比较", "规模", "出货", "资本开支")):
        return "bar", 0.58
    return "chart", 0.42


def _extract_visual_exhibits_from_page(
    document_id: str,
    page_number: int,
    text: str,
    image_count: int = 0,
    drawing_count: int = 0,
) -> List[VisualExhibit]:
    lines = [re.sub(r"\s+", " ", item).strip() for item in text.splitlines()]
    lines = [item for item in lines if item]
    compact = re.sub(r"\s+", "", text)
    catalog_page = any(
        token in compact for token in ("图表目录", "图目录", "表目录")
    )
    sources = [item for item in lines if _SOURCE_LINE.match(item)]
    exhibits: List[VisualExhibit] = []
    for line_index, line in enumerate(lines):
        match = _VISUAL_CAPTION.match(line)
        if not match:
            continue
        label = match.group("label")
        number = match.group("number")
        title = _clean_toc_title(match.group("title")) or f"{label}{number}"
        exhibit_type, confidence = _chart_type_hint(label, title)
        context = lines[max(0, line_index - 10) : min(len(lines), line_index + 11)]
        numeric_tokens: List[str] = []
        for token in _NUMERIC_TOKEN.findall(" ".join(context)):
            if token not in numeric_tokens:
                numeric_tokens.append(token)
        exhibits.append(
            VisualExhibit(
                exhibit_id=(
                    f"{document_id}:exhibit-p{page_number:03d}-"
                    f"{len(exhibits) + 1:02d}"
                ),
                page=page_number,
                exhibit_type=exhibit_type,
                title=title,
                caption=line,
                source=sources[0] if sources else None,
                data_text=context[:24],
                numeric_tokens=numeric_tokens[:80],
                image_count=max(0, image_count),
                drawing_count=max(0, drawing_count),
                catalog_only=catalog_page,
                extraction_method="caption-and-layout-heuristic",
                confidence=confidence if not catalog_page else min(confidence, 0.5),
            )
        )
    # Slide-like research PDFs often render the chart itself as an image while
    # leaving only a short, unprefixed title in the text layer.  Requiring a
    # literal “图/表” prefix therefore misses most exhibits.  A source line plus
    # image/drawing density is a stronger signal than the prefix alone.
    page_visual_signal = (
        image_count + drawing_count >= 15
        or (bool(sources) and image_count >= 3)
        or (bool(sources) and drawing_count >= 4)
    )
    if not exhibits and not catalog_page and page_visual_signal:
        title_candidates = [
            item
            for item in lines
            if 4 <= len(item) <= 80
            and not item.isdigit()
            and not _SOURCE_LINE.match(item)
            and "请仔细阅读" not in item
            and not item.startswith("Ø")
            and not re.search(r"[。；;]$", item)
            and not re.match(r"^\d+(?:\.\d+){1,3}\s+", item)
        ]
        heading = (
            "；".join(title_candidates[-3:])
            if title_candidates
            else f"第{page_number}页视觉展项"
        )
        numeric_tokens = list(dict.fromkeys(_NUMERIC_TOKEN.findall(text)))[:80]
        exhibits.append(
            VisualExhibit(
                exhibit_id=f"{document_id}:exhibit-p{page_number:03d}-01",
                page=page_number,
                exhibit_type="page-visual",
                title=heading,
                caption=heading,
                source=sources[0] if sources else None,
                data_text=lines[:32],
                numeric_tokens=numeric_tokens,
                image_count=max(0, image_count),
                drawing_count=max(0, drawing_count),
                extraction_method="visual-density-fallback",
                confidence=0.3,
            )
        )
    return exhibits


def _attach_visual_evidence(
    spans: Sequence[Span],
    toc_entries: Sequence[TocEntry],
    exhibits: Sequence[VisualExhibit],
) -> None:
    page_ids = _page_span_ids(spans)
    for entry in toc_entries:
        if entry.source_page is not None:
            ids = page_ids.get(int(entry.source_page), [])
            entry.evidence_span_id = ids[0] if ids else None
    for exhibit in exhibits:
        if exhibit.page is not None:
            exhibit.evidence_span_ids = page_ids.get(int(exhibit.page), [])[:4]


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
        schema_version=NORMALIZED_DOCUMENT_SCHEMA_VERSION,
        document_id=manifest.document_id,
        content_hash=manifest.content_hash,
        title=manifest.title or path.stem,
        text="\n\n".join(span.text for span in spans),
        spans=spans,
        parser="stdlib-docx",
        parser_contract=NORMALIZED_PARSER_CONTRACT,
        toc_entries=[],
        visual_exhibits=[],
        warnings=["Page numbers and layout geometry are unavailable in stdlib mode."],
    )


def _parse_pdf_pymupdf(
    path: Path, manifest: DocumentManifest
) -> Optional[NormalizedDocument]:
    try:
        import pymupdf  # type: ignore
    except ImportError:
        return None
    try:
        document = pymupdf.open(path)
        paragraphs: List[Tuple[str, Optional[int]]] = []
        page_texts: List[Tuple[int, str]] = []
        exhibits: List[VisualExhibit] = []
        layout_toc: List[List[object]] = []
        for page_number, page in enumerate(document, 1):
            text = page.get_text("text") or ""
            page_texts.append((page_number, text))
            blocks = sorted(
                page.get_text("blocks"),
                key=lambda item: (round(float(item[1]), 1), round(float(item[0]), 1)),
            )
            if page_number <= 12:
                recovered_toc = _layout_toc_from_blocks(page_number, blocks)
                if len(recovered_toc) > len(layout_toc):
                    layout_toc = recovered_toc
            paragraphs.extend(
                (str(block[4]), page_number)
                for block in blocks
                if len(block) > 4 and str(block[4]).strip()
            )
            exhibits.extend(
                _extract_visual_exhibits_from_page(
                    manifest.document_id,
                    page_number,
                    text,
                    image_count=len(page.get_images(full=True)),
                    drawing_count=len(page.get_drawings()),
                )
            )
        pdf_toc = document.get_toc(simple=True) or layout_toc
    except Exception as exc:
        raise ParseError(f"PyMuPDF parse failed: {type(exc).__name__}") from exc
    finally:
        if "document" in locals():
            document.close()
    spans = _spans_from_paragraphs(manifest.document_id, paragraphs)
    if not spans:
        raise ParseError("PyMuPDF returned no extractable text")
    toc_entries = _extract_toc_entries(manifest.document_id, page_texts, pdf_toc)
    _attach_visual_evidence(spans, toc_entries, exhibits)
    return NormalizedDocument(
        schema_version=NORMALIZED_DOCUMENT_SCHEMA_VERSION,
        document_id=manifest.document_id,
        content_hash=manifest.content_hash,
        title=manifest.title or path.stem,
        text="\n\n".join(span.text for span in spans),
        spans=spans,
        parser="pymupdf-visual",
        parser_contract=NORMALIZED_PARSER_CONTRACT,
        toc_entries=toc_entries,
        visual_exhibits=exhibits,
        warnings=[
            "Chart types and data labels are heuristic; verify against the source page before treating extracted chart semantics as facts."
        ],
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
        schema_version=NORMALIZED_DOCUMENT_SCHEMA_VERSION,
        document_id=manifest.document_id,
        content_hash=manifest.content_hash,
        title=manifest.title or path.stem,
        text="\n\n".join(span.text for span in spans),
        spans=spans,
        parser="docling",
        parser_contract=NORMALIZED_PARSER_CONTRACT,
        toc_entries=_extract_toc_entries(
            manifest.document_id, [(1, markdown)]
        ),
        visual_exhibits=_extract_visual_exhibits_from_page(
            manifest.document_id, 1, markdown
        ),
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
        page_texts: List[Tuple[int, str]] = []
        exhibits: List[VisualExhibit] = []
        for page_number, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ""
            page_texts.append((page_number, text))
            paragraphs.extend(
                (paragraph, page_number) for paragraph in text.split("\n\n")
            )
            exhibits.extend(
                _extract_visual_exhibits_from_page(
                    manifest.document_id, page_number, text
                )
            )
    except Exception as exc:
        raise ParseError(f"pypdf parse failed: {type(exc).__name__}") from exc
    spans = _spans_from_paragraphs(manifest.document_id, paragraphs)
    if not spans:
        raise ParseError("pypdf returned no extractable text")
    toc_entries = _extract_toc_entries(manifest.document_id, page_texts)
    _attach_visual_evidence(spans, toc_entries, exhibits)
    return NormalizedDocument(
        schema_version=NORMALIZED_DOCUMENT_SCHEMA_VERSION,
        document_id=manifest.document_id,
        content_hash=manifest.content_hash,
        title=manifest.title or path.stem,
        text="\n\n".join(span.text for span in spans),
        spans=spans,
        parser="pypdf",
        parser_contract=NORMALIZED_PARSER_CONTRACT,
        toc_entries=toc_entries,
        visual_exhibits=exhibits,
        warnings=["Visual geometry is unavailable; chart metadata is derived from extracted captions."],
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
    page_texts: List[Tuple[int, str]] = []
    exhibits: List[VisualExhibit] = []
    for page_number, page in enumerate(pages, 1):
        page_texts.append((page_number, page))
        paragraphs.extend(
            (paragraph, page_number) for paragraph in page.split("\n\n")
        )
        exhibits.extend(
            _extract_visual_exhibits_from_page(
                manifest.document_id, page_number, page
            )
        )
    spans = _spans_from_paragraphs(manifest.document_id, paragraphs)
    if not spans:
        raise ParseError("pdftotext returned no extractable text")
    toc_entries = _extract_toc_entries(manifest.document_id, page_texts)
    _attach_visual_evidence(spans, toc_entries, exhibits)
    return NormalizedDocument(
        schema_version=NORMALIZED_DOCUMENT_SCHEMA_VERSION,
        document_id=manifest.document_id,
        content_hash=manifest.content_hash,
        title=manifest.title or path.stem,
        text="\n\n".join(span.text for span in spans),
        spans=spans,
        parser="pdftotext",
        parser_contract=NORMALIZED_PARSER_CONTRACT,
        toc_entries=toc_entries,
        visual_exhibits=exhibits,
        warnings=["Visual geometry is unavailable; chart metadata is derived from extracted captions."],
    )


def _parse_pdf(path: Path, manifest: DocumentManifest) -> NormalizedDocument:
    for parser in (
        _parse_pdf_pymupdf,
        _parse_pdf_docling,
        _parse_pdf_pypdf,
        _parse_pdf_pdftotext,
    ):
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
