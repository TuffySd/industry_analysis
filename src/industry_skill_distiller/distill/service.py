import json
import statistics
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from ..errors import SchemaValidationError
from ..llm.base import LLMClient, LLMRequest, LLMResponse
from ..models import NormalizedDocument, Span
from ..schema import validate_file
from ..util import atomic_write_json, load_json, sha256_bytes
from . import prompts


def _render_spans(spans: Sequence[Span]) -> str:
    return "\n\n".join(f"[{span.span_id}]\n{span.text}" for span in spans)


def _chunk_spans(spans: Sequence[Span], max_chars: int) -> List[List[Span]]:
    chunks: List[List[Span]] = []
    current: List[Span] = []
    current_size = 0
    for span in spans:
        size = len(span.span_id) + len(span.text) + 6
        if current and current_size + size > max_chars:
            chunks.append(current)
            current = []
            current_size = 0
        current.append(span)
        current_size += size
    if current:
        chunks.append(current)
    return chunks


def _call_record(operation: str, response: LLMResponse) -> Dict[str, Any]:
    return {
        "operation": operation,
        "cache_hit": False,
        "model": response.model,
        "request_id": response.request_id,
        "finish_reason": response.finish_reason,
        "usage": response.usage,
        "latency_seconds": response.latency_seconds,
        "retries": response.retries,
        "response_hash": sha256_bytes(response.text.encode("utf-8")),
    }


class DistillationService:
    def __init__(
        self,
        llm: LLMClient,
        schemas_dir: Path,
        max_document_chars: int,
        capability_ids: Sequence[str] = (),
        stage_cache_dir: Optional[Path] = None,
    ):
        self.llm = llm
        self.schemas_dir = schemas_dir
        self.max_document_chars = max_document_chars
        self.capability_ids = tuple(sorted(set(capability_ids)))
        self.stage_cache_dir = stage_cache_dir

    def _schema(self, name: str) -> Dict[str, Any]:
        with (self.schemas_dir / name).open("r", encoding="utf-8") as handle:
            return json.load(handle)

    def extract_report(
        self, document: NormalizedDocument, cache_key: str = ""
    ) -> Tuple[Dict[str, Any], Dict[str, Any], List[Dict[str, Any]]]:
        call_records: List[Dict[str, Any]] = []

        overview_spans = _overview_spans(document.spans, self.max_document_chars)
        profile_cache = self._stage_cache_path(
            document.document_id, "profile.json"
        )
        cached_profile = self._load_stage_cache(profile_cache, cache_key)
        if cached_profile is None:
            document_statistics = _document_statistics(document)
            profile_request = LLMRequest(
                operation="extract_report_profile",
                messages=[
                    {"role": "system", "content": prompts.REPORT_PROFILE_SYSTEM},
                    {
                        "role": "user",
                        "content": prompts.report_profile_user(
                            document.document_id,
                            document.title,
                            _render_spans(overview_spans),
                            document_statistics,
                        ),
                    },
                ],
                response_schema=self._schema("report-profile.schema.json"),
                context={
                    "document_id": document.document_id,
                    "document_statistics": document_statistics,
                    "evidence_ids": [
                        span.span_id for span in overview_spans
                    ],
                },
                idempotency_key=f"{document.content_hash}:profile:v3",
            )
            profile_response = self.llm.generate_structured(profile_request)
            profile = _require_parsed(profile_response)
            profile_call = _call_record(
                profile_request.operation, profile_response
            )
        else:
            profile = cached_profile["value"]
            profile_call = cached_profile["call_record"]
        overview_evidence_ids = {
            span.span_id for span in overview_spans
        }
        _assert_document_id(profile, document.document_id)
        profile["document_statistics"] = _document_statistics(document)
        profile["evidence_ids"] = _normalize_evidence_ids(
            profile.get("evidence_ids", []), overview_evidence_ids
        )
        _assert_evidence_ids(
            profile["evidence_ids"], overview_evidence_ids
        )
        validate_file(profile, self.schemas_dir / "report-profile.schema.json")
        if cached_profile is None:
            self._save_stage_cache(
                profile_cache, cache_key, profile, profile_call
            )
        call_records.append(profile_call)

        all_cards: List[Dict[str, Any]] = []
        profile_json = json.dumps(profile, ensure_ascii=False)
        chunks = _chunk_spans(document.spans, self.max_document_chars)
        for index, chunk in enumerate(chunks, 1):
            cards_cache = self._stage_cache_path(
                document.document_id, f"method-cards-{index:04d}.json"
            )
            cached_cards = self._load_stage_cache(cards_cache, cache_key)
            if cached_cards is None:
                cards_request = LLMRequest(
                    operation="extract_method_cards",
                    messages=[
                        {
                            "role": "system",
                            "content": prompts.METHOD_CARD_SYSTEM,
                        },
                        {
                            "role": "user",
                            "content": prompts.method_cards_user(
                                document.document_id,
                                document.title,
                                profile_json,
                                _render_spans(chunk),
                            ),
                        },
                    ],
                    response_schema=self._schema("method-cards.schema.json"),
                    context={
                        "document_id": document.document_id,
                        "evidence_ids": [
                            span.span_id for span in chunk
                        ],
                        "chunk_index": index,
                    },
                    idempotency_key=(
                        f"{document.content_hash}:method-cards:v2:"
                        f"chunk-{index}"
                    ),
                )
                cards_response = self.llm.generate_structured(cards_request)
                cards_result = _require_parsed(cards_response)
                cards_call = _call_record(
                    cards_request.operation, cards_response
                )
            else:
                cards_result = cached_cards["value"]
                cards_call = cached_cards["call_record"]
            _assert_document_id(cards_result, document.document_id)
            validate_file(
                cards_result, self.schemas_dir / "method-cards.schema.json"
            )
            chunk_evidence_ids = {span.span_id for span in chunk}
            for card in cards_result["cards"]:
                card["evidence_ids"] = _normalize_evidence_ids(
                    card.get("evidence_ids", []), chunk_evidence_ids
                )
                _assert_evidence_ids(
                    card["evidence_ids"], chunk_evidence_ids
                )
                all_cards.append(card)
            if cached_cards is None:
                self._save_stage_cache(
                    cards_cache, cache_key, cards_result, cards_call
                )
            call_records.append(cards_call)

        deduplicated = _deduplicate_cards(all_cards)
        result = {
            "schema_version": "1.0",
            "document_id": document.document_id,
            "cards": deduplicated,
        }
        validate_file(result, self.schemas_dir / "method-cards.schema.json")
        return profile, result, call_records
    def _stage_cache_path(
        self, document_id: str, filename: str
    ) -> Optional[Path]:
        if self.stage_cache_dir is None:
            return None
        return self.stage_cache_dir / document_id / filename

    @staticmethod
    def _load_stage_cache(
        path: Optional[Path], cache_key: str
    ) -> Optional[Dict[str, Any]]:
        if path is None or not cache_key or not path.is_file():
            return None
        cached = load_json(path)
        if cached.get("distillation_cache_key") != cache_key:
            return None
        value = cached.get("value")
        call_record = cached.get("call_record")
        if not isinstance(value, dict) or not isinstance(call_record, dict):
            return None
        record = dict(call_record)
        record["cache_hit"] = True
        return {"value": value, "call_record": record}

    @staticmethod
    def _save_stage_cache(
        path: Optional[Path],
        cache_key: str,
        value: Dict[str, Any],
        call_record: Dict[str, Any],
    ) -> None:
        if path is None or not cache_key:
            return
        atomic_write_json(
            path,
            {
                "stage_cache_contract": "distillation-stage/v1",
                "distillation_cache_key": cache_key,
                "value": value,
                "call_record": call_record,
            },
        )

    def synthesize(
        self, per_report_cards: Iterable[Dict[str, Any]]
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        flattened: List[Dict[str, Any]] = []
        for report in per_report_cards:
            document_id = report["document_id"]
            for card in report["cards"]:
                flattened.append(
                    {"source_document_id": document_id, "card": card}
                )
        request = LLMRequest(
            operation="synthesize_method_library",
            messages=[
                {"role": "system", "content": prompts.SYNTHESIS_SYSTEM},
                {
                    "role": "user",
                    "content": prompts.synthesis_user(
                        json.dumps(flattened, ensure_ascii=False),
                        ", ".join(self.capability_ids),
                    ),
                },
            ],
            response_schema=self._schema("method-library.schema.json"),
            context={"cards": flattened},
            idempotency_key=(
                "library:v1:"
                + sha256_bytes(
                    json.dumps(
                        flattened, ensure_ascii=False, sort_keys=True
                    ).encode("utf-8")
                )
            ),
        )
        response = self.llm.generate_structured(request)
        library = _require_parsed(response)
        source_document_ids = sorted(
            {item["source_document_id"] for item in flattened}
        )
        library["source_document_ids"] = source_document_ids
        _assert_capability_ids(
            library.get("capability_requirements", []), self.capability_ids
        )
        _validate_method_library_semantics(
            library, source_document_ids
        )
        validate_file(library, self.schemas_dir / "method-library.schema.json")
        return library, _call_record(request.operation, response)

    def synthesize_report_blueprints(
        self,
        report_profiles: Iterable[Dict[str, Any]],
        method_library: Dict[str, Any],
        report_statistics: Iterable[Dict[str, Any]] = (),
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """把单篇报告的主题/目录差异编译成运行时可执行的报告蓝图。"""
        profiles = list(report_profiles)
        statistics_payload = list(report_statistics)
        request_payload = {
            "profiles": profiles,
            "method_library": method_library,
            "report_statistics": statistics_payload,
        }
        request = LLMRequest(
            operation="synthesize_report_blueprints",
            messages=[
                {
                    "role": "system",
                    "content": prompts.REPORT_BLUEPRINT_SYSTEM,
                },
                {
                    "role": "user",
                    "content": prompts.report_blueprints_user(
                        json.dumps(profiles, ensure_ascii=False),
                        json.dumps(method_library, ensure_ascii=False),
                        json.dumps(statistics_payload, ensure_ascii=False),
                        ", ".join(self.capability_ids),
                    ),
                },
            ],
            response_schema=self._schema("report-blueprints.schema.json"),
            context=request_payload,
            idempotency_key=(
                "report-blueprints:v1:"
                + sha256_bytes(
                    json.dumps(
                        request_payload, ensure_ascii=False, sort_keys=True
                    ).encode("utf-8")
                )
            ),
        )
        response = self.llm.generate_structured(request)
        blueprints = _require_parsed(response)
        _attach_reference_length_gates(blueprints, statistics_payload)
        _validate_report_blueprints_semantics(
            blueprints,
            method_library,
            self.capability_ids,
        )
        validate_file(
            blueprints, self.schemas_dir / "report-blueprints.schema.json"
        )
        return blueprints, _call_record(request.operation, response)


def _document_statistics(document: NormalizedDocument) -> Dict[str, int]:
    return {
        "text_chars": max(1, len(document.text)),
        "page_count": max(
            (
                int(span.page)
                for span in document.spans
                if span.page is not None
            ),
            default=1,
        ),
        "span_count": max(1, len(document.spans)),
    }


def _attach_reference_length_gates(
    blueprints: Dict[str, Any],
    report_statistics: Sequence[Dict[str, Any]],
) -> None:
    """用来源文档的实际篇幅覆盖 LLM 猜测的篇幅门禁。"""
    statistics_by_document = {
        str(item.get("document_id") or ""): item
        for item in report_statistics
        if item.get("document_id")
    }
    if not statistics_by_document:
        return
    for theme in blueprints.get("themes", []):
        source_statistics = [
            statistics_by_document[document_id]
            for document_id in theme.get("source_document_ids", [])
            if document_id in statistics_by_document
        ]
        if not source_statistics:
            continue
        char_counts = sorted(
            max(1, int(item.get("text_chars") or 1))
            for item in source_statistics
        )
        page_counts = sorted(
            max(1, int(item.get("page_count") or 1))
            for item in source_statistics
        )
        median_chars = int(round(statistics.median(char_counts)))
        median_pages = int(round(statistics.median(page_counts)))
        gates = theme.setdefault("quality_gates", {})
        minimum_chapters = max(5, int(gates.get("minimum_chapters") or 5))
        target_min = max(
            12000,
            minimum_chapters * 2500,
            _round_to_thousand(median_chars * 0.60),
        )
        target_max = min(
            32000,
            max(
                target_min + 8000,
                _round_to_thousand(median_chars * 0.85),
            ),
        )
        if target_max <= target_min:
            target_min = max(12000, target_max - 6000)
        gates.update(
            {
                "reference_length_stats": {
                    "source_count": len(source_statistics),
                    "min_chars": min(char_counts),
                    "median_chars": median_chars,
                    "max_chars": max(char_counts),
                    "min_pages": min(page_counts),
                    "median_pages": median_pages,
                    "max_pages": max(page_counts),
                },
                "target_length_chars": (
                    f"{target_min}—{target_max}字（中文有效正文）"
                ),
                "target_length_min_chars": target_min,
                "target_length_max_chars": target_max,
                "target_length_basis": (
                    "按本主题来源报告提取正文字符数中位数的60%—85%折算，"
                    "同时按每个一级章节至少2500字校正下限；为适配当前单次"
                    "模型输出能力，上限为32000字。目录、来源表和风险章节计入正文，"
                    "工具调用过程与内部推理不计入。"
                ),
            }
        )


def _round_to_thousand(value: float) -> int:
    return max(1000, int(round(value / 1000.0)) * 1000)


def _overview_spans(spans: Sequence[Span], max_chars: int) -> List[Span]:
    if len(_render_spans(spans)) <= max_chars:
        return list(spans)
    budget = max_chars // 2
    beginning: List[Span] = []
    ending: List[Span] = []
    size = 0
    for span in spans:
        if size + len(span.text) > budget:
            break
        beginning.append(span)
        size += len(span.text)
    size = 0
    for span in reversed(spans):
        if span in beginning or size + len(span.text) > budget:
            break
        ending.append(span)
        size += len(span.text)
    selected = beginning + list(reversed(ending))
    if selected:
        return selected
    if not spans:
        return []
    first = spans[0]
    return [
        Span(
            span_id=first.span_id,
            text=first.text[:max_chars],
            page=first.page,
            section_path=list(first.section_path),
        )
    ]


def _require_parsed(response: LLMResponse) -> Dict[str, Any]:
    if response.parsed is None:
        raise SchemaValidationError("Structured LLM response has no parsed object")
    return response.parsed


def _assert_evidence_ids(
    actual: Iterable[str], allowed: Iterable[str]
) -> None:
    allowed_set = set(allowed)
    invalid = sorted({item for item in actual if item not in allowed_set})
    if invalid:
        raise SchemaValidationError(
            f"LLM returned unknown evidence IDs: {invalid[:5]}"
        )


def _normalize_evidence_ids(
    actual: Iterable[str], allowed: Iterable[str]
) -> List[str]:
    allowed_set = set(allowed)
    suffix_index: Dict[str, List[str]] = {}
    for full_id in allowed_set:
        suffix = full_id.rsplit(":", 1)[-1]
        suffix_index.setdefault(suffix, []).append(full_id)
    normalized: List[str] = []
    for item in actual:
        clean = str(item).strip().strip("[]")
        if clean in allowed_set:
            resolved = clean
        else:
            matches = suffix_index.get(clean, [])
            resolved = matches[0] if len(matches) == 1 else clean
        if resolved not in normalized:
            normalized.append(resolved)
    return normalized


def _assert_document_id(value: Dict[str, Any], expected: str) -> None:
    actual = value.get("document_id")
    if actual != expected:
        raise SchemaValidationError(
            f"LLM returned document_id {actual!r}; expected {expected!r}"
        )


def _assert_capability_ids(
    requirements: Iterable[Dict[str, Any]], allowed: Sequence[str]
) -> None:
    allowed_set = set(allowed)
    actual = {
        str(item.get("capability_id") or "") for item in requirements
    }
    invalid = sorted(item for item in actual if item not in allowed_set)
    if invalid:
        raise SchemaValidationError(
            f"LLM returned unsupported MCP capability IDs: {invalid}"
        )


def _validate_method_library_semantics(
    library: Dict[str, Any], source_document_ids: Sequence[str]
) -> None:
    skeletons = library.get("skeletons")
    dimensions = library.get("dimensions")
    if not isinstance(skeletons, list) or not skeletons:
        raise SchemaValidationError(
            "Method library must contain at least one report skeleton"
        )
    if not isinstance(dimensions, list) or not dimensions:
        raise SchemaValidationError(
            "Method library must contain at least one analysis dimension"
        )
    dimension_ids = {
        str(item.get("dimension_id") or "")
        for item in dimensions
        if isinstance(item, dict)
    }
    if "" in dimension_ids or len(dimension_ids) != len(dimensions):
        raise SchemaValidationError(
            "Analysis dimension IDs must be non-empty and unique"
        )
    known_sources = set(source_document_ids)
    for item in dimensions:
        for field in (
            "questions",
            "inputs",
            "steps",
            "reasoning",
            "outputs",
            "applicability",
            "risks",
            "writing_guidance",
            "supporting_document_ids",
        ):
            if not isinstance(item.get(field), list) or not item[field]:
                raise SchemaValidationError(
                    f"Analysis dimension {item.get('dimension_id')!r} "
                    f"has no {field}"
                )
        unsupported_sources = sorted(
            set(item["supporting_document_ids"]) - known_sources
        )
        if unsupported_sources:
            raise SchemaValidationError(
                "Analysis dimension references unknown source documents: "
                f"{unsupported_sources}"
            )
    for skeleton in skeletons:
        sections = skeleton.get("sections")
        if not isinstance(sections, list) or len(sections) < 3:
            raise SchemaValidationError(
                f"Report skeleton {skeleton.get('name')!r} "
                "must contain at least three sections"
            )
        required = set(skeleton.get("required_dimensions") or [])
        unknown = sorted(required - dimension_ids)
        if not required or unknown:
            raise SchemaValidationError(
                f"Report skeleton {skeleton.get('name')!r} has invalid "
                f"required_dimensions: {unknown or 'empty'}"
            )
    _assert_chinese_method_library(library)


def _validate_report_blueprints_semantics(
    blueprints: Dict[str, Any],
    method_library: Dict[str, Any],
    capability_ids: Sequence[str],
) -> None:
    themes = blueprints.get("themes")
    if not isinstance(themes, list) or len(themes) < 2:
        raise SchemaValidationError(
            "Report blueprints must contain at least two topic themes"
        )
    known_sources = set(method_library.get("source_document_ids") or [])
    known_dimensions = {
        str(item.get("dimension_id") or "")
        for item in method_library.get("dimensions", [])
        if isinstance(item, dict)
    }
    allowed_capabilities = set(capability_ids)
    theme_ids: set[str] = set()
    covered_sources: set[str] = set()
    for theme in themes:
        theme_id = str(theme.get("theme_id") or "")
        if not theme_id or theme_id in theme_ids:
            raise SchemaValidationError(
                "Report blueprint theme IDs must be non-empty and unique"
            )
        theme_ids.add(theme_id)
        sources = set(theme.get("source_document_ids") or [])
        if not sources or sources - known_sources:
            raise SchemaValidationError(
                f"Report theme {theme_id!r} references unknown source documents: "
                f"{sorted(sources - known_sources)}"
            )
        covered_sources.update(sources)
        requested_capabilities = set(
            theme.get("required_capabilities") or []
        ) | set(theme.get("optional_capabilities") or [])
        unsupported_capabilities = sorted(
            requested_capabilities - allowed_capabilities
        )
        if unsupported_capabilities:
            raise SchemaValidationError(
                f"Report theme {theme_id!r} requests unsupported capabilities: "
                f"{unsupported_capabilities}"
            )
        outline = theme.get("outline") or []
        if len(outline) < 5:
            raise SchemaValidationError(
                f"Report theme {theme_id!r} must contain at least five chapters"
            )
        chapter_ids: set[str] = set()
        for chapter in outline:
            chapter_id = str(chapter.get("chapter_id") or "")
            if not chapter_id or chapter_id in chapter_ids:
                raise SchemaValidationError(
                    f"Report theme {theme_id!r} has duplicate chapter IDs"
                )
            chapter_ids.add(chapter_id)
            unknown_dimensions = sorted(
                set(chapter.get("required_dimensions") or [])
                - known_dimensions
            )
            if unknown_dimensions:
                raise SchemaValidationError(
                    f"Report theme {theme_id!r} references unknown dimensions: "
                    f"{unknown_dimensions}"
                )
        quality_gates = theme.get("quality_gates") or {}
        reference_length = quality_gates.get("reference_length_stats") or {}
        target_min = int(quality_gates.get("target_length_min_chars") or 0)
        target_max = int(quality_gates.get("target_length_max_chars") or 0)
        median_chars = int(reference_length.get("median_chars") or 0)
        if target_min <= 0 or target_max <= target_min:
            raise SchemaValidationError(
                f"Report theme {theme_id!r} has an invalid target length range"
            )
        if median_chars and target_min < median_chars * 0.5:
            raise SchemaValidationError(
                f"Report theme {theme_id!r} compresses source length too aggressively"
            )
        if int(reference_length.get("source_count") or 0) != len(sources):
            raise SchemaValidationError(
                f"Report theme {theme_id!r} length statistics do not match sources"
            )
    missing_sources = sorted(known_sources - covered_sources)
    if missing_sources:
        raise SchemaValidationError(
            "Report themes do not cover all source reports: "
            f"{missing_sources}"
        )


def _assert_chinese_method_library(library: Dict[str, Any]) -> None:
    natural_language_values: List[Tuple[str, str]] = [
        ("scope_summary", str(library.get("scope_summary") or ""))
    ]
    for index, skeleton in enumerate(library.get("skeletons", [])):
        natural_language_values.extend(
            [
                (f"skeletons[{index}].name", str(skeleton.get("name") or "")),
                (
                    f"skeletons[{index}].purpose",
                    str(skeleton.get("purpose") or ""),
                ),
            ]
        )
        natural_language_values.extend(
            (f"skeletons[{index}].sections", str(value))
            for value in skeleton.get("sections", [])
        )
    for index, dimension in enumerate(library.get("dimensions", [])):
        for field in ("title", "objective"):
            natural_language_values.append(
                (
                    f"dimensions[{index}].{field}",
                    str(dimension.get(field) or ""),
                )
            )
        for field in (
            "questions",
            "inputs",
            "steps",
            "reasoning",
            "outputs",
            "applicability",
            "risks",
            "writing_guidance",
        ):
            natural_language_values.extend(
                (f"dimensions[{index}].{field}", str(value))
                for value in dimension.get(field, [])
            )
    for field in ("reasoning_patterns", "writing_rules", "quality_rules"):
        natural_language_values.extend(
            (field, str(value)) for value in library.get(field, [])
        )
    natural_language_values.extend(
        ("capability_requirements.purpose", str(item.get("purpose") or ""))
        for item in library.get("capability_requirements", [])
    )
    invalid = [
        path
        for path, value in natural_language_values
        if not any("\u4e00" <= character <= "\u9fff" for character in value)
    ]
    if invalid:
        raise SchemaValidationError(
            "Method library contains non-Chinese reader-facing fields: "
            + ", ".join(invalid[:8])
        )


def _deduplicate_cards(cards: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    unique: Dict[str, Dict[str, Any]] = {}
    list_fields = (
        "questions",
        "inputs",
        "steps",
        "reasoning",
        "outputs",
        "applicability",
        "risks",
        "writing_guidance",
        "evidence_ids",
    )
    for card in cards:
        key = str(card.get("method_id") or "")
        if not key:
            key = sha256_bytes(
                json.dumps(card, ensure_ascii=False, sort_keys=True).encode("utf-8")
            )[:16]
            card["method_id"] = "method-" + key
        current = unique.get(key)
        if current is None:
            unique[key] = dict(card)
            continue
        if float(card.get("confidence", 0)) > float(
            current.get("confidence", 0)
        ):
            preferred = dict(card)
            secondary = current
        else:
            preferred = current
            secondary = card
        for field in list_fields:
            merged: List[Any] = []
            for item in list(preferred.get(field, [])) + list(
                secondary.get(field, [])
            ):
                if item not in merged:
                    merged.append(item)
            if merged or field in preferred or field in secondary:
                preferred[field] = merged
        preferred["confidence"] = max(
            float(current.get("confidence", 0)),
            float(card.get("confidence", 0)),
        )
        unique[key] = preferred
    return [unique[key] for key in sorted(unique)]
