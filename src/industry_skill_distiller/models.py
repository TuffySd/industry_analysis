from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


NORMALIZED_DOCUMENT_SCHEMA_VERSION = "1.3"
NORMALIZED_PARSER_CONTRACT = "storage-report-parser/2026-07-30-v1"


@dataclass
class DocumentManifest:
    schema_version: str
    document_id: str
    content_hash: str
    path: str
    format: str
    size_bytes: int
    status: str = "registered"
    title: Optional[str] = None
    publisher: Optional[str] = None
    published_at: Optional[str] = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Span:
    span_id: str
    text: str
    page: Optional[int] = None
    section_path: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TocEntry:
    entry_id: str
    level: int
    title: str
    number: Optional[str] = None
    page: Optional[int] = None
    source_page: Optional[int] = None
    extraction_method: str = "toc-text"
    evidence_span_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class VisualExhibit:
    exhibit_id: str
    page: Optional[int]
    exhibit_type: str
    title: str
    caption: str
    source: Optional[str] = None
    data_text: List[str] = field(default_factory=list)
    numeric_tokens: List[str] = field(default_factory=list)
    image_count: int = 0
    drawing_count: int = 0
    catalog_only: bool = False
    extraction_method: str = "caption-heuristic"
    confidence: float = 0.0
    evidence_span_ids: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class NormalizedDocument:
    schema_version: str
    document_id: str
    content_hash: str
    title: str
    text: str
    spans: List[Span]
    parser: str
    parser_contract: str = NORMALIZED_PARSER_CONTRACT
    toc_entries: List[TocEntry] = field(default_factory=list)
    visual_exhibits: List[VisualExhibit] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        result = asdict(self)
        result["spans"] = [span.to_dict() for span in self.spans]
        result["toc_entries"] = [entry.to_dict() for entry in self.toc_entries]
        result["visual_exhibits"] = [
            exhibit.to_dict() for exhibit in self.visual_exhibits
        ]
        return result
