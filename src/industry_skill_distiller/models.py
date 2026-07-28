from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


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
class NormalizedDocument:
    schema_version: str
    document_id: str
    content_hash: str
    title: str
    text: str
    spans: List[Span]
    parser: str
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        result = asdict(self)
        result["spans"] = [span.to_dict() for span in self.spans]
        return result

