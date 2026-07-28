from pathlib import Path
from typing import Dict, List

from ..models import DocumentManifest
from ..util import sha256_file


SUPPORTED_EXTENSIONS = {".pdf": "pdf", ".docx": "docx"}


def discover_reports(reports_dir: Path) -> List[DocumentManifest]:
    manifests: List[DocumentManifest] = []
    seen_hashes: Dict[str, str] = {}
    candidates = sorted(
        path
        for path in reports_dir.rglob("*")
        if path.is_file()
        and path.suffix.lower() in SUPPORTED_EXTENSIONS
        and not any(part.startswith(".") for part in path.relative_to(reports_dir).parts)
    )
    for path in candidates:
        content_hash = sha256_file(path)
        if content_hash in seen_hashes:
            continue
        document_id = "doc-" + content_hash[:16]
        seen_hashes[content_hash] = document_id
        manifests.append(
            DocumentManifest(
                schema_version="1.0",
                document_id=document_id,
                content_hash=content_hash,
                path=path.resolve().as_posix(),
                format=SUPPORTED_EXTENSIONS[path.suffix.lower()],
                size_bytes=path.stat().st_size,
                title=path.stem,
            )
        )
    return manifests

