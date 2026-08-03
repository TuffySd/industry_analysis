import copy
import json
import re
import statistics
from difflib import SequenceMatcher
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


def _bounded_json_objects(
    items: Sequence[Dict[str, Any]], max_chars: int
) -> str:
    selected: List[Dict[str, Any]] = []
    size = 2
    for item in items:
        encoded = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
        if selected and size + len(encoded) + 1 > max_chars:
            break
        selected.append(item)
        size += len(encoded) + 1
    return json.dumps(selected, ensure_ascii=False, separators=(",", ":"))


def _compact_method_cards_for_synthesis(
    items: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Keep every method while removing verbose repetition from synthesis input."""

    def cut(value: Any, limit: int = 100) -> str:
        return str(value or "")[:limit]

    def values(card: Dict[str, Any], field: str, count: int, limit: int = 100):
        return [cut(value, limit) for value in list(card.get(field) or [])[:count]]

    compact: List[Dict[str, Any]] = []
    for item in items:
        card = item.get("card") or {}
        compact.append(
            {
                "source_document_id": item.get("source_document_id"),
                "card": {
                    "method_id": card.get("method_id"),
                    "title": cut(card.get("title")),
                    "dimension": cut(card.get("dimension")),
                    "objective": cut(card.get("objective"), 120),
                    "questions": values(card, "questions", 2),
                    "inputs": values(card, "inputs", 3),
                    "steps": values(card, "steps", 3),
                    "reasoning": values(card, "reasoning", 2, 120),
                    "outputs": values(card, "outputs", 2),
                    "visual_outputs": [
                        {
                            "chart_type": visual.get("chart_type"),
                            "analytical_purpose": cut(
                                visual.get("analytical_purpose")
                            ),
                        }
                        for visual in list(card.get("visual_outputs") or [])[:1]
                        if isinstance(visual, dict)
                    ],
                    "applicability": values(card, "applicability", 1),
                    "risks": values(card, "risks", 1),
                    "writing_guidance": values(
                        card, "writing_guidance", 1
                    ),
                    "evidence_ids": list(card.get("evidence_ids") or [])[:2],
                    "confidence": card.get("confidence"),
                },
            }
        )
    return compact


def _compact_profiles_for_standard_blueprint(
    profiles: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Keep only report intent; the fixed framework supplies chapter structure."""

    def values(item: Dict[str, Any], field: str, count: int) -> List[Any]:
        return list(item.get(field) or [])[:count]

    compact: List[Dict[str, Any]] = []
    for profile in profiles:
        compact.append(
            {
                "document_id": profile.get("document_id"),
                "report_type": profile.get("report_type"),
                "primary_theme": profile.get("primary_theme"),
                "secondary_themes": values(profile, "secondary_themes", 4),
                "objective": profile.get("objective"),
                "core_questions": values(profile, "core_questions", 5),
                "analysis_dimensions": values(
                    profile, "analysis_dimensions", 6
                ),
            }
        )
    return compact


def _compact_report_methods_for_standard_blueprint(
    reports: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Build an anchor index; full method logic already lives in the library."""

    def cut(value: Any, limit: int = 140) -> str:
        return str(value or "")[:limit]

    def values(
        card: Dict[str, Any], field: str, count: int, limit: int = 140
    ) -> List[str]:
        return [cut(value, limit) for value in list(card.get(field) or [])[:count]]

    compact: List[Dict[str, Any]] = []
    for report in reports:
        cards = []
        for card in report.get("cards") or []:
            cards.append(
                {
                    "method_id": card.get("method_id"),
                    "title": cut(card.get("title")),
                    "dimension": cut(card.get("dimension")),
                    "objective": cut(card.get("objective"), 120),
                    "questions": values(card, "questions", 2, 100),
                    "outputs": values(card, "outputs", 2, 100),
                    "visual_outputs": [
                        {
                            "chart_type": visual.get("chart_type"),
                            "analytical_purpose": cut(
                                visual.get("analytical_purpose"), 100
                            ),
                        }
                        for visual in list(card.get("visual_outputs") or [])[:1]
                        if isinstance(visual, dict)
                    ],
                    "evidence_ids": list(card.get("evidence_ids") or [])[:4],
                }
            )
        compact.append(
            {
                "document_id": report.get("document_id"),
                "cards": cards,
            }
        )
    return compact


def _render_toc_entries(document: NormalizedDocument) -> str:
    entries = [
        {
            "level": item.level,
            "number": item.number,
            "title": item.title,
            "page": item.page,
            "source_page": item.source_page,
            "extraction_method": item.extraction_method,
            "evidence_span_id": item.evidence_span_id,
        }
        for item in document.toc_entries[:240]
    ]
    return _bounded_json_objects(entries, 30000)


def _render_visual_exhibits(document: NormalizedDocument) -> str:
    body = [item for item in document.visual_exhibits if not item.catalog_only]
    catalog = [item for item in document.visual_exhibits if item.catalog_only]
    selected = body[:96] + catalog[:64]
    exhibits = [
        {
            "exhibit_type": item.exhibit_type,
            "title": item.title,
            "caption": item.caption,
            "source": item.source,
            "page": item.page,
            "data_text": [str(value)[:180] for value in item.data_text[:8]],
            "numeric_tokens": item.numeric_tokens[:20],
            "catalog_only": item.catalog_only,
            "extraction_method": item.extraction_method,
            "confidence": item.confidence,
            "evidence_span_ids": item.evidence_span_ids,
        }
        for item in selected
    ]
    return _bounded_json_objects(exhibits, 50000)


def _render_chunk_visual_exhibits(
    document: NormalizedDocument,
    chunk: Sequence[Span],
) -> str:
    """Render only exhibits that are attributable to the current text chunk."""
    span_ids = {span.span_id for span in chunk}
    pages = {int(span.page) for span in chunk if span.page is not None}
    selected = [
        item
        for item in document.visual_exhibits
        if not item.catalog_only
        and (
            bool(span_ids.intersection(item.evidence_span_ids))
            or (item.page is not None and int(item.page) in pages)
        )
    ]
    exhibits = [
        {
            "exhibit_id": item.exhibit_id,
            "exhibit_type": item.exhibit_type,
            "title": item.title,
            "caption": item.caption,
            "source": item.source,
            "page": item.page,
            "data_text": [str(value)[:180] for value in item.data_text[:12]],
            "numeric_tokens": item.numeric_tokens[:32],
            "confidence": item.confidence,
            "evidence_span_ids": item.evidence_span_ids,
        }
        for item in selected[:48]
    ]
    return _bounded_json_objects(exhibits, 24000)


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


def _aggregate_call_records(
    operation: str,
    records: Sequence[Dict[str, Any]],
    response_value: Dict[str, Any],
) -> Dict[str, Any]:
    """Expose chapter batches as one auditable logical blueprint call."""

    models = [str(item.get("model") or "") for item in records]
    request_ids = [
        str(item["request_id"])
        for item in records
        if item.get("request_id")
    ]
    return {
        "operation": operation,
        "cache_hit": bool(records) and all(
            bool(item.get("cache_hit")) for item in records
        ),
        "model": models[0] if models and len(set(models)) == 1 else "batched",
        "request_id": request_ids[0] if len(request_ids) == 1 else None,
        "request_ids": request_ids,
        "finish_reason": "batched",
        "usage": {
            "batch_count": len(records),
            "batches": [dict(item.get("usage") or {}) for item in records],
        },
        "latency_seconds": sum(
            float(item.get("latency_seconds") or 0.0) for item in records
        ),
        "retries": sum(int(item.get("retries") or 0) for item in records),
        "response_hash": sha256_bytes(
            json.dumps(
                response_value, ensure_ascii=False, sort_keys=True
            ).encode("utf-8")
        ),
        "batch_count": len(records),
        "batch_calls": [dict(item) for item in records],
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
        structural_evidence_ids = {
            item.evidence_span_id
            for item in document.toc_entries
            if item.evidence_span_id
        }
        for exhibit in document.visual_exhibits:
            structural_evidence_ids.update(exhibit.evidence_span_ids)
        profile_evidence_ids = {
            span.span_id for span in overview_spans
        } | structural_evidence_ids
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
                            _render_toc_entries(document),
                            _render_visual_exhibits(document),
                        ),
                    },
                ],
                response_schema=self._schema("report-profile.schema.json"),
                context={
                    "document_id": document.document_id,
                    "document_statistics": document_statistics,
                    "evidence_ids": sorted(profile_evidence_ids),
                },
                idempotency_key=f"{document.content_hash}:profile:v4",
            )
            profile_response = self.llm.generate_structured(profile_request)
            profile = _require_parsed(profile_response)
            profile_call = _call_record(
                profile_request.operation, profile_response
            )
        else:
            profile = cached_profile["value"]
            profile_call = cached_profile["call_record"]
        _assert_document_id(profile, document.document_id)
        profile["document_statistics"] = _document_statistics(document)
        profile["evidence_ids"], profile_dropped, profile_fallback = (
            _sanitize_evidence_ids(
                profile.get("evidence_ids", []), profile_evidence_ids
            )
        )
        nested_dropped, nested_fallbacks = _normalize_profile_nested_evidence(
            profile, profile_evidence_ids
        )
        profile_call["evidence_id_corrections"] = {
            "dropped_unknown_count": len(profile_dropped) + len(nested_dropped),
            "fallback_anchor_count": int(profile_fallback) + nested_fallbacks,
        }
        _assert_evidence_ids(
            profile["evidence_ids"], profile_evidence_ids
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
                                _render_chunk_visual_exhibits(document, chunk),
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
                        f"{document.content_hash}:method-cards:v4:"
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
            chunk_evidence_ids = {span.span_id for span in chunk}
            dropped_unknown: List[str] = []
            fallback_anchor_count = 0
            for card in cards_result["cards"]:
                (
                    card["evidence_ids"],
                    dropped,
                    fallback_applied,
                ) = _sanitize_evidence_ids(
                    card.get("evidence_ids", []), chunk_evidence_ids
                )
                dropped_unknown.extend(dropped)
                fallback_anchor_count += int(fallback_applied)
                _assert_evidence_ids(
                    card["evidence_ids"], chunk_evidence_ids
                )
                all_cards.append(card)
            cards_call["evidence_id_corrections"] = {
                "dropped_unknown_count": len(set(dropped_unknown)),
                "fallback_anchor_count": fallback_anchor_count,
            }
            validate_file(
                cards_result, self.schemas_dir / "method-cards.schema.json"
            )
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
        synthesis_view = _compact_method_cards_for_synthesis(flattened)
        synthesis_json = json.dumps(
            synthesis_view, ensure_ascii=False, separators=(",", ":")
        )
        cache_key = (
            "library:v4:"
            + sha256_bytes(
                json.dumps(
                    flattened, ensure_ascii=False, sort_keys=True
                ).encode("utf-8")
            )
        )
        cache_path = self._stage_cache_path(
            "cross-report", "method-library.json"
        )
        cached_library = self._load_stage_cache(cache_path, cache_key)
        if cached_library is None:
            cached_library = self._migrate_current_cross_report_output(
                "method-library.json", cache_path, cache_key,
                "synthesize_method_library"
            )
        if cached_library is not None:
            library = cached_library["value"]
            source_document_ids = sorted(
                {item["source_document_id"] for item in flattened}
            )
            _assert_capability_ids(
                library.get("capability_requirements", []),
                self.capability_ids,
            )
            _validate_method_library_semantics(
                library, source_document_ids
            )
            validate_file(
                library, self.schemas_dir / "method-library.schema.json"
            )
            return library, cached_library["call_record"]
        request = LLMRequest(
            operation="synthesize_method_library",
            messages=[
                {"role": "system", "content": prompts.SYNTHESIS_SYSTEM},
                {
                    "role": "user",
                    "content": prompts.synthesis_user(
                        synthesis_json,
                        ", ".join(self.capability_ids),
                    ),
                },
            ],
            response_schema=self._schema("method-library.schema.json"),
            context={"cards": flattened},
            idempotency_key=cache_key,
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
        call_record = _call_record(request.operation, response)
        call_record["source_method_card_count"] = len(flattened)
        call_record["synthesis_prompt_card_chars"] = len(synthesis_json)
        self._save_stage_cache(
            cache_path, cache_key, library, call_record
        )
        return library, call_record

    def _synthesize_legacy_report_blueprints(
        self,
        report_profiles: Iterable[Dict[str, Any]],
        method_library: Dict[str, Any],
        report_statistics: Iterable[Dict[str, Any]] = (),
        per_report_methods: Iterable[Dict[str, Any]] = (),
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """旧多主题产物兼容入口；当前 pipeline 不再调用。"""
        profiles = list(report_profiles)
        statistics_payload = list(report_statistics)
        report_methods_payload = list(per_report_methods)
        whole_document_signals = _whole_document_theme_signals(
            report_methods_payload
        )
        request_payload = {
            "profiles": profiles,
            "whole_document_signals": whole_document_signals,
            "per_report_methods": report_methods_payload,
            "method_library": method_library,
            "report_statistics": statistics_payload,
        }
        payload_hash = sha256_bytes(
            json.dumps(
                request_payload, ensure_ascii=False, sort_keys=True
            ).encode("utf-8")
        )
        # Raw LLM output and deterministic post-processing have independent
        # contracts.  A gate/formula change can therefore reuse the expensive
        # model response while rebuilding the validated final blueprint.
        raw_cache_key = "report-blueprints:v6:" + payload_hash
        cache_key = "report-blueprints-final:v9:" + payload_hash
        cache_path = self._stage_cache_path(
            "cross-report", "report-blueprints.json"
        )
        raw_cache_path = self._stage_cache_path(
            "cross-report", "report-blueprints-raw.json"
        )
        cached_blueprints = self._load_stage_cache(
            cache_path, cache_key
        )
        if cached_blueprints is not None:
            blueprints = cached_blueprints["value"]
            _validate_report_blueprints_semantics(
                blueprints,
                method_library,
                self.capability_ids,
                _theme_evidence_by_document(
                    profiles, report_methods_payload
                ),
                _theme_method_ids_by_document(report_methods_payload),
            )
            validate_file(
                blueprints,
                self.schemas_dir / "report-blueprints.schema.json",
            )
            return blueprints, cached_blueprints["call_record"]
        cached_raw_blueprints = self._load_stage_cache(
            raw_cache_path, raw_cache_key
        )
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
                        json.dumps(whole_document_signals, ensure_ascii=False),
                        json.dumps(method_library, ensure_ascii=False),
                        json.dumps(statistics_payload, ensure_ascii=False),
                        ", ".join(self.capability_ids),
                    ),
                },
            ],
            response_schema=self._schema("report-blueprints.schema.json"),
            context=request_payload,
            idempotency_key=raw_cache_key,
        )
        if cached_raw_blueprints is None:
            response = self.llm.generate_structured(request)
            blueprints = _require_parsed(response)
            call_record = _call_record(request.operation, response)
            self._save_stage_cache(
                raw_cache_path, raw_cache_key, blueprints, call_record
            )
        else:
            blueprints = cached_raw_blueprints["value"]
            call_record = cached_raw_blueprints["call_record"]
        evidence_by_document = _theme_evidence_by_document(
            profiles, report_methods_payload
        )
        _normalize_blueprint_source_document_ids(
            blueprints, evidence_by_document
        )
        _sanitize_blueprint_source_anchors(
            blueprints,
            evidence_by_document,
            _theme_method_ids_by_document(report_methods_payload),
            _theme_method_evidence_by_document(report_methods_payload),
        )
        _attach_reference_length_gates(blueprints, statistics_payload)
        _restore_blueprint_outline_depth(
            blueprints, profiles, report_methods_payload
        )
        _expose_required_final_section_titles(blueprints)
        _validate_report_blueprints_semantics(
            blueprints,
            method_library,
            self.capability_ids,
            evidence_by_document,
            _theme_method_ids_by_document(report_methods_payload),
        )
        validate_file(
            blueprints, self.schemas_dir / "report-blueprints.schema.json"
        )
        self._save_stage_cache(
            cache_path, cache_key, blueprints, call_record
        )
        return blueprints, call_record

    def synthesize_standard_report_blueprint(
        self,
        standard_framework: Dict[str, Any],
        method_library: Dict[str, Any],
        report_profiles: Iterable[Dict[str, Any]] = (),
        report_statistics: Iterable[Dict[str, Any]] = (),
        per_report_methods: Iterable[Dict[str, Any]] = (),
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """生成唯一固定目录蓝图；方法卡仅作分析来源锚点。"""
        profiles_payload = list(report_profiles)
        statistics_payload = list(report_statistics)
        report_methods_payload = list(per_report_methods)
        compact_profiles = _compact_profiles_for_standard_blueprint(
            profiles_payload
        )
        compact_report_methods = _compact_report_methods_for_standard_blueprint(
            report_methods_payload
        )
        request_payload = {
            "standard_framework": standard_framework,
            "method_library": method_library,
            "profiles": compact_profiles,
            "report_statistics": statistics_payload,
            "per_report_methods": compact_report_methods,
        }
        payload_hash = sha256_bytes(
            json.dumps(
                request_payload, ensure_ascii=False, sort_keys=True
            ).encode("utf-8")
        )
        cache_key = "standard-report-blueprint:v2:" + payload_hash
        cache_path = self._stage_cache_path(
            "cross-report", "standard-report-blueprint.json"
        )
        cached_blueprint = self._load_stage_cache(cache_path, cache_key)
        if cached_blueprint is not None:
            blueprint = cached_blueprint["value"]
            _validate_standard_report_blueprint_semantics(
                blueprint,
                standard_framework,
                method_library,
                self.capability_ids,
                report_methods_payload,
            )
            validate_file(
                blueprint,
                self.schemas_dir / "standard-report-blueprint.schema.json",
            )
            return blueprint, cached_blueprint["call_record"]

        batch_records: List[Dict[str, Any]] = []
        merged_mappings: List[Dict[str, Any]] = []
        for chapter in standard_framework.get("outline") or []:
            batch_framework = copy.deepcopy(standard_framework)
            batch_framework["outline"] = [copy.deepcopy(chapter)]
            chapter_id = str(chapter.get("section_id") or "chapter")
            safe_chapter_id = re.sub(r"[^A-Za-z0-9._-]+", "-", chapter_id)
            batch_payload = {
                "standard_framework": batch_framework,
                "method_library": method_library,
                "profiles": compact_profiles,
                "per_report_methods": compact_report_methods,
            }
            batch_hash = sha256_bytes(
                json.dumps(
                    batch_payload, ensure_ascii=False, sort_keys=True
                ).encode("utf-8")
            )
            batch_key = "standard-section-method-map:v2:" + batch_hash
            batch_path = self._stage_cache_path(
                "cross-report",
                f"standard-section-method-map-{safe_chapter_id}.json",
            )
            cached_batch = self._load_stage_cache(batch_path, batch_key)
            if cached_batch is not None:
                batch_mapping = cached_batch["value"]
                batch_record = cached_batch["call_record"]
            else:
                request = LLMRequest(
                    operation="map_methods_to_standard_blueprint",
                    messages=[
                        {
                            "role": "system",
                            "content": prompts.STANDARD_REPORT_BLUEPRINT_SYSTEM,
                        },
                        {
                            "role": "user",
                            "content": prompts.standard_report_blueprint_user(
                                json.dumps(
                                    batch_framework,
                                    ensure_ascii=False,
                                    separators=(",", ":"),
                                ),
                                json.dumps(
                                    method_library,
                                    ensure_ascii=False,
                                    separators=(",", ":"),
                                ),
                                json.dumps(
                                    compact_profiles,
                                    ensure_ascii=False,
                                    separators=(",", ":"),
                                ),
                                json.dumps(
                                    compact_report_methods,
                                    ensure_ascii=False,
                                    separators=(",", ":"),
                                ),
                            ),
                        },
                    ],
                    response_schema=self._schema(
                        "section-method-mapping.schema.json"
                    ),
                    context=batch_payload,
                    max_output_tokens=12000,
                    idempotency_key=batch_key,
                )
                response = self.llm.generate_structured(request)
                batch_mapping = _require_parsed(response)
                batch_record = _call_record(request.operation, response)
                _validate_section_method_mapping(
                    batch_mapping,
                    batch_framework,
                    method_library,
                    report_methods_payload,
                )
                self._save_stage_cache(
                    batch_path,
                    batch_key,
                    batch_mapping,
                    batch_record,
                )
            _validate_section_method_mapping(
                batch_mapping,
                batch_framework,
                method_library,
                report_methods_payload,
            )
            merged_mappings.extend(
                copy.deepcopy(batch_mapping.get("mappings") or [])
            )
            batch_records.append(batch_record)

        known_dimension_ids = {
            str(item.get("dimension_id") or "")
            for item in method_library.get("dimensions") or []
            if item.get("dimension_id")
        }
        used_dimension_ids = {
            str(dimension_id)
            for item in merged_mappings
            for dimension_id in item.get("dimension_ids") or []
        }
        mapping = {
            "schema_version": "1.0",
            "framework_id": str(standard_framework["framework_id"]),
            "mappings": merged_mappings,
            "unmapped_dimension_ids": sorted(
                known_dimension_ids - used_dimension_ids
            ),
        }
        _validate_section_method_mapping(
            mapping,
            standard_framework,
            method_library,
            report_methods_payload,
        )
        blueprint = _build_standard_report_blueprint(
            standard_framework,
            method_library,
            mapping,
            statistics_payload,
        )
        _validate_standard_report_blueprint_semantics(
            blueprint,
            standard_framework,
            method_library,
            self.capability_ids,
            report_methods_payload,
        )
        validate_file(
            blueprint,
            self.schemas_dir / "standard-report-blueprint.schema.json",
        )
        call_record = _aggregate_call_records(
            "map_methods_to_standard_blueprint",
            batch_records,
            mapping,
        )
        call_record["mapped_section_count"] = len(mapping["mappings"])
        call_record["mapped_dimension_count"] = blueprint[
            "coverage_summary"
        ]["mapped_dimension_count"]
        self._save_stage_cache(
            cache_path, cache_key, blueprint, call_record
        )
        return blueprint, call_record

    def _migrate_current_cross_report_output(
        self,
        filename: str,
        cache_path: Optional[Path],
        cache_key: str,
        operation: str,
    ) -> Optional[Dict[str, Any]]:
        """One-time migration for a completed output created before stage cache."""
        if self.stage_cache_dir is None:
            return None
        output_path = self.stage_cache_dir.parent / "cross-report" / filename
        per_report_dir = self.stage_cache_dir.parent / "per-report"
        if not output_path.is_file():
            return None
        report_paths = [
            path
            for path in per_report_dir.glob("*.json")
            if not path.name.startswith("._")
        ]
        if not report_paths:
            return None
        if output_path.stat().st_mtime < max(
            path.stat().st_mtime for path in report_paths
        ):
            return None
        value = load_json(output_path)
        record = {
            "operation": operation,
            "cache_hit": True,
            "cache_migrated_from_existing_output": True,
            "model": "existing-validated-output",
            "request_id": None,
            "finish_reason": "cached",
            "usage": {},
            "latency_seconds": 0.0,
            "retries": 0,
            "response_hash": sha256_bytes(
                json.dumps(
                    value, ensure_ascii=False, sort_keys=True
                ).encode("utf-8")
            ),
        }
        self._save_stage_cache(
            cache_path, cache_key, value, record
        )
        return {"value": value, "call_record": record}


def _whole_document_theme_signals(
    per_report_methods: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """把全文分块方法卡压缩为主题聚类输入，避免标题和首尾摘要支配分类。"""
    signals: List[Dict[str, Any]] = []
    for report in per_report_methods:
        document_id = str(report.get("document_id") or "")
        if not document_id:
            continue
        all_cards = list(report.get("cards") or [])
        dimension_counts: Dict[str, int] = {}
        for card in all_cards:
            dimension = str(card.get("dimension") or "未分类")
            dimension_counts[dimension] = dimension_counts.get(dimension, 0) + 1
        cards = []
        for card in _evenly_sample(all_cards, 80):
            cards.append(
                {
                    "method_id": card.get("method_id"),
                    "title": card.get("title"),
                    "dimension": card.get("dimension"),
                    "objective": card.get("objective"),
                    "questions": list(card.get("questions") or [])[:8],
                    "outputs": list(card.get("outputs") or [])[:8],
                    "applicability": list(card.get("applicability") or [])[:6],
                    "evidence_ids": list(card.get("evidence_ids") or [])[:16],
                }
            )
        signals.append(
            {
                "document_id": document_id,
                "coverage_basis": "由该报告全部正文分块的方法卡汇总",
                "method_signal_count": len(all_cards),
                "dimension_counts": dimension_counts,
                "sample_strategy": "不超过80张时全部保留；超过时在完整方法卡序列中等距取样，并保留全量维度计数",
                "method_signals": cards,
            }
        )
    return signals


def _normalize_blueprint_source_document_ids(
    blueprints: Dict[str, Any],
    evidence_by_document: Optional[Dict[str, set[str]]] = None,
) -> None:
    """Reconcile the theme support ledger with chapter-level source anchors.

    Models sometimes summarize only the core reports in ``cross_report_support``
    while using additional, valid supporting reports in chapter/section anchors.
    Those anchored reports are genuine inputs and must not be discarded.  Add a
    deterministic supporting entry for each one, then make the reconciled ledger
    the source of truth.  Merely declared but otherwise unused source IDs are
    intentionally dropped.
    """
    for theme in blueprints.get("themes") or []:
        support_items = list(theme.get("cross_report_support") or [])
        supported = {
            str(item.get("document_id") or "")
            for item in support_items
            if str(item.get("document_id") or "")
        }
        anchored_evidence: Dict[str, set[str]] = {}
        for chapter in theme.get("outline") or []:
            nodes = [chapter, *(chapter.get("sections") or [])]
            for node in nodes:
                for anchor in node.get("source_anchors") or []:
                    document_id = str(anchor.get("document_id") or "")
                    if not document_id:
                        continue
                    anchored_evidence.setdefault(document_id, set()).update(
                        str(item)
                        for item in anchor.get("evidence_ids") or []
                        if str(item)
                    )
        for document_id in sorted(set(anchored_evidence) - supported):
            evidence_ids = sorted(anchored_evidence[document_id])
            if not evidence_ids:
                evidence_ids = sorted(
                    (evidence_by_document or {}).get(document_id) or []
                )[:1]
            if not evidence_ids:
                continue
            support_items.append(
                {
                    "document_id": document_id,
                    "support_role": "supporting",
                    "whole_report_basis": [
                        "该报告在主题蓝图的章节或小节来源锚点中被实际引用",
                        "用于补充该主题的结构、分析方法或事实证据",
                    ],
                    "evidence_ids": evidence_ids[:16],
                }
            )
            supported.add(document_id)
        theme["cross_report_support"] = sorted(
            support_items, key=lambda item: str(item.get("document_id") or "")
        )
        if supported:
            theme["source_document_ids"] = sorted(supported)


def _sanitize_blueprint_source_anchors(
    blueprints: Dict[str, Any],
    evidence_by_document: Dict[str, set[str]],
    method_ids_by_document: Dict[str, set[str]],
    method_evidence_by_document: Dict[str, Dict[str, set[str]]],
) -> None:
    """Keep blueprint anchors inside the evidence/method IDs sent to the LLM.

    Prefer evidence belonging to the anchor's retained method IDs.  Only when
    that mapping is unavailable do we fall back to another real span from the
    same report.  This repairs identifier drift without inventing a source.
    """

    def sanitize_evidence(
        document_id: str,
        actual: Iterable[str],
        method_ids: Iterable[str] = (),
    ) -> List[str]:
        known = evidence_by_document.get(document_id, set())
        kept = [
            item
            for item in _normalize_evidence_ids(actual, known)
            if item in known
        ]
        if kept:
            return kept
        method_evidence = method_evidence_by_document.get(document_id, {})
        preferred = sorted(
            {
                evidence_id
                for method_id in method_ids
                for evidence_id in method_evidence.get(str(method_id), set())
                if evidence_id in known
            }
        )
        return preferred[:8] or sorted(known)[:1]

    for theme in blueprints.get("themes") or []:
        for support in theme.get("cross_report_support") or []:
            document_id = str(support.get("document_id") or "")
            support["evidence_ids"] = sanitize_evidence(
                document_id, support.get("evidence_ids") or []
            )
        for chapter in theme.get("outline") or []:
            nodes = [chapter, *(chapter.get("sections") or [])]
            for node in nodes:
                for anchor in node.get("source_anchors") or []:
                    document_id = str(anchor.get("document_id") or "")
                    known_methods = method_ids_by_document.get(
                        document_id, set()
                    )
                    method_ids = [
                        str(item)
                        for item in anchor.get("method_ids") or []
                        if str(item) in known_methods
                    ]
                    if not method_ids and known_methods:
                        method_ids = [sorted(known_methods)[0]]
                    anchor["method_ids"] = method_ids
                    anchor["evidence_ids"] = sanitize_evidence(
                        document_id,
                        anchor.get("evidence_ids") or [],
                        method_ids,
                    )


def _restore_blueprint_outline_depth(
    blueprints: Dict[str, Any],
    profiles: Sequence[Dict[str, Any]],
    per_report_methods: Sequence[Dict[str, Any]],
) -> None:
    """Restore missing L2/L3 TOC depth from source report profiles.

    A single cross-report synthesis call can preserve the theme and chapter
    logic yet compress every chapter to two sections.  The reference profiles
    already contain the exact source TOC titles, roles and evidence IDs, so use
    those auditable assets to fill the gap instead of inventing generic
    headings or weakening the maturity gate.
    """

    profiles_by_document = {
        str(item.get("document_id") or ""): item for item in profiles
    }
    cards_by_document = {
        str(item.get("document_id") or ""): list(item.get("cards") or [])
        for item in per_report_methods
    }
    supported_visual_types = {
        "line",
        "bar",
        "stacked_bar",
        "area",
        "pie",
        "scatter",
        "waterfall",
        "table",
        "diagram",
    }

    def normalized(value: Any) -> str:
        return re.sub(
            r"[^\u4e00-\u9fffA-Za-z0-9]", "", str(value or "")
        ).lower()

    def clean_toc_title(value: Any) -> str:
        text = re.sub(r"\s+", " ", str(value or "")).strip()
        text = re.sub(r"^[、，,。.；;：:\-—\s]+", "", text)
        return text.strip()

    def similarity(left: Any, right: Any) -> float:
        left_text = normalized(left)
        right_text = normalized(right)
        if not left_text or not right_text:
            return 0.0
        sequence = SequenceMatcher(None, left_text, right_text).ratio()
        left_chars = set(left_text)
        right_chars = set(right_text)
        overlap = len(left_chars & right_chars) / max(
            1, len(left_chars | right_chars)
        )
        return sequence * 0.65 + overlap * 0.35

    def number_depth(item: Dict[str, Any]) -> int:
        number = str(item.get("number") or "").strip().rstrip("、")
        if re.fullmatch(r"\d+(?:\.\d+)+", number):
            return min(3, number.count(".") + 1)
        return max(1, min(3, int(item.get("level") or 1)))

    def best_card(
        document_id: str,
        toc_item: Dict[str, Any],
        require_visual: bool = False,
    ) -> Optional[Dict[str, Any]]:
        cards = cards_by_document.get(document_id, [])
        if require_visual:
            visual_cards = [item for item in cards if item.get("visual_outputs")]
            if visual_cards:
                cards = visual_cards
        if not cards:
            return None
        evidence_ids = set(toc_item.get("evidence_ids") or [])
        toc_text = " ".join(
            [str(toc_item.get("title") or ""), str(toc_item.get("role") or "")]
        )
        return max(
            cards,
            key=lambda card: (
                2.0
                if evidence_ids.intersection(card.get("evidence_ids") or [])
                else 0.0
            )
            + similarity(
                toc_text,
                " ".join(
                    [
                        str(card.get("title") or ""),
                        str(card.get("objective") or ""),
                        *[str(item) for item in card.get("questions") or []],
                    ]
                ),
            ),
        )

    def source_anchor(
        document_id: str,
        toc_item: Dict[str, Any],
        cards: Sequence[Optional[Dict[str, Any]]],
    ) -> Dict[str, Any]:
        valid_cards = [item for item in cards if item]
        evidence_ids = list(toc_item.get("evidence_ids") or [])
        if not evidence_ids:
            evidence_ids = [
                str(item)
                for card in valid_cards
                for item in card.get("evidence_ids") or []
            ][:8]
        return {
            "document_id": document_id,
            "evidence_ids": list(dict.fromkeys(evidence_ids))[:16],
            "method_ids": list(
                dict.fromkeys(
                    str(card.get("method_id"))
                    for card in valid_cards
                    if card.get("method_id")
                )
            )[:4],
            "inherited_structure": (
                "复原来源报告目录"
                + (
                    f" {toc_item.get('number')}"
                    if toc_item.get("number")
                    else ""
                )
                + f"《{toc_item.get('title')}》"
            ),
        }

    def visual_requirement(card: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not card:
            return []
        result: List[Dict[str, Any]] = []
        for visual in card.get("visual_outputs") or []:
            chart_type = str(visual.get("chart_type") or "")
            if chart_type not in supported_visual_types:
                continue
            result.append(
                {
                    "chart_type": chart_type,
                    "analytical_purpose": str(
                        visual.get("analytical_purpose")
                        or "以标准化展项呈现本节核心判断"
                    ),
                    "data_requirements": list(
                        visual.get("required_fields")
                        or ["本节核心指标及可比口径"]
                    ),
                    "source_requirements": list(
                        visual.get("source_requirements")
                        or ["运行时事实工具与来源标注"]
                    ),
                }
            )
            break
        return result

    for theme in blueprints.get("themes") or []:
        outline = list(theme.get("outline") or [])
        if not outline:
            continue
        gates = theme.get("quality_gates") or {}
        source_ids = set(theme.get("source_document_ids") or [])
        existing_titles = {
            normalized(section.get("title"))
            for chapter in outline
            for section in chapter.get("sections") or []
        }
        level_two_candidates: List[Tuple[str, Dict[str, Any]]] = []
        level_three_candidates: List[Tuple[str, Dict[str, Any]]] = []
        level_three_counts: List[int] = []
        for document_id in sorted(source_ids):
            toc = list(
                (profiles_by_document.get(document_id) or {}).get(
                    "toc_hierarchy"
                )
                or []
            )
            document_level_three = 0
            for item in toc:
                depth = number_depth(item)
                candidate = dict(item)
                candidate["title"] = clean_toc_title(item.get("title"))
                title_key = normalized(candidate.get("title"))
                if not title_key or title_key in existing_titles:
                    continue
                if depth >= 3:
                    level_three_candidates.append((document_id, candidate))
                    document_level_three += 1
                elif depth == 2 and len(title_key) >= 6:
                    level_two_candidates.append((document_id, candidate))
            level_three_counts.append(document_level_three)

        current_sections = sum(
            len(chapter.get("sections") or []) for chapter in outline
        )
        required_sections = int(
            gates.get("minimum_second_level_sections") or current_sections
        )
        current_visuals = sum(
            len(section.get("visual_requirements") or [])
            for chapter in outline
            for section in chapter.get("sections") or []
        )
        required_visuals = int(gates.get("minimum_charts") or 0)
        core_sources = {
            str(item.get("document_id") or "")
            for item in theme.get("cross_report_support") or []
            if item.get("support_role") == "core"
        }

        def section_candidate_score(
            pair: Tuple[str, Dict[str, Any]]
        ) -> float:
            document_id, toc_item = pair
            toc_text = " ".join(
                [
                    str(toc_item.get("title") or ""),
                    str(toc_item.get("role") or ""),
                ]
            )
            return max(
                similarity(
                    toc_text,
                    " ".join(
                        [
                            str(chapter.get("title") or ""),
                            str(chapter.get("objective") or ""),
                        ]
                    ),
                )
                for chapter in outline
            ) + (0.08 if document_id in core_sources else 0.0)

        level_two_candidates.sort(
            key=lambda pair: (
                -section_candidate_score(pair),
                int(pair[1].get("source_page") or pair[1].get("page") or 9999),
                str(pair[1].get("number") or ""),
                str(pair[1].get("title") or ""),
            )
        )
        for document_id, toc_item in level_two_candidates:
            if current_sections >= required_sections:
                break
            title_key = normalized(toc_item.get("title"))
            if title_key in existing_titles:
                continue
            toc_text = " ".join(
                [str(toc_item.get("title") or ""), str(toc_item.get("role") or "")]
            )
            chapter = max(
                outline,
                key=lambda item: similarity(
                    toc_text,
                    " ".join(
                        [
                            str(item.get("title") or ""),
                            str(item.get("objective") or ""),
                            *[str(value) for value in item.get("questions") or []],
                        ]
                    ),
                )
                - 0.02 * len(item.get("sections") or []),
            )
            method = best_card(document_id, toc_item)
            visual_method = (
                best_card(document_id, toc_item, require_visual=True)
                if current_visuals < required_visuals
                else method
            )
            questions = list((method or {}).get("questions") or [])[:4]
            inputs = list((method or {}).get("inputs") or [])[:5]
            steps = list((method or {}).get("steps") or [])[:5]
            outputs = list((method or {}).get("outputs") or [])[:5]
            visuals = visual_requirement(visual_method)
            section_number = len(chapter.get("sections") or []) + 1
            chapter.setdefault("sections", []).append(
                {
                    "section_id": (
                        f"{chapter.get('chapter_id')}-restored-{section_number:02d}"
                    ),
                    "title": str(toc_item.get("title") or "来源目录复原小节"),
                    "objective": str(
                        toc_item.get("role")
                        or (method or {}).get("objective")
                        or "复原来源报告在本主题下的关键分析职责"
                    ),
                    "questions": questions
                    or [f"{toc_item.get('title')}应形成怎样的可验证判断？"],
                    "evidence_requirements": inputs
                    or ["运行时取得与本节对象、时间和口径一致的事实证据"],
                    "analysis_methods": steps
                    or [
                        str((method or {}).get("title") or "按来源目录执行结构化比较分析")
                    ],
                    "required_outputs": outputs
                    or [f"形成《{toc_item.get('title')}》的定量判断与限定条件"],
                    "visual_requirements": visuals,
                    "source_anchors": [
                        source_anchor(
                            document_id, toc_item, [method, visual_method]
                        )
                    ],
                    "subsections": [],
                }
            )
            existing_titles.add(title_key)
            current_sections += 1
            current_visuals += len(visuals)

        deepest_source_count = max(level_three_counts, default=0)
        restored_third_level_gate = (
            min(16, max(4, round(deepest_source_count * 0.30)))
            if deepest_source_count >= 6
            else 0
        )
        gates["minimum_third_level_sections"] = max(
            int(gates.get("minimum_third_level_sections") or 0),
            restored_third_level_gate,
        )
        required_subsections = int(
            gates.get("minimum_third_level_sections") or 0
        )
        current_subsections = sum(
            len(section.get("subsections") or [])
            for chapter in outline
            for section in chapter.get("sections") or []
        )
        level_three_candidates.sort(
            key=lambda pair: (
                int(pair[1].get("source_page") or pair[1].get("page") or 9999),
                str(pair[1].get("number") or ""),
                str(pair[1].get("title") or ""),
            )
        )
        subsection_titles = {
            normalized(subsection.get("title"))
            for chapter in outline
            for section in chapter.get("sections") or []
            for subsection in section.get("subsections") or []
        }
        for document_id, toc_item in level_three_candidates:
            if current_subsections >= required_subsections:
                break
            title_key = normalized(toc_item.get("title"))
            if title_key in subsection_titles or title_key in existing_titles:
                continue
            method = best_card(document_id, toc_item)
            sections = [
                section
                for chapter in outline
                for section in chapter.get("sections") or []
            ]
            parent = max(
                sections,
                key=lambda section: (
                    0.35
                    if any(
                        anchor.get("document_id") == document_id
                        for anchor in section.get("source_anchors") or []
                    )
                    else 0.0
                )
                + similarity(
                    " ".join(
                        [
                            str(toc_item.get("title") or ""),
                            str(toc_item.get("role") or ""),
                        ]
                    ),
                    " ".join(
                        [
                            str(section.get("title") or ""),
                            str(section.get("objective") or ""),
                        ]
                    ),
                ),
            )
            parent.setdefault("subsections", []).append(
                {
                    "subsection_id": (
                        f"{parent.get('section_id')}-restored-"
                        f"{len(parent.get('subsections') or []) + 1:02d}"
                    ),
                    "title": str(toc_item.get("title") or "来源目录复原议题"),
                    "purpose": str(
                        toc_item.get("role")
                        or (method or {}).get("objective")
                        or "还原来源报告的三级分析议题"
                    ),
                    "required_outputs": list(
                        (method or {}).get("outputs") or []
                    )[:4]
                    or [f"形成《{toc_item.get('title')}》的专项判断"],
                }
            )
            matching_anchor = next(
                (
                    anchor
                    for anchor in parent.get("source_anchors") or []
                    if anchor.get("document_id") == document_id
                ),
                None,
            )
            if matching_anchor is None:
                parent.setdefault("source_anchors", []).append(
                    source_anchor(document_id, toc_item, [method])
                )
            else:
                matching_anchor["evidence_ids"] = list(
                    dict.fromkeys(
                        [
                            *matching_anchor.get("evidence_ids", []),
                            *toc_item.get("evidence_ids", []),
                        ]
                    )
                )[:16]
                if method and method.get("method_id"):
                    matching_anchor["method_ids"] = list(
                        dict.fromkeys(
                            [
                                *matching_anchor.get("method_ids", []),
                                str(method["method_id"]),
                            ]
                        )
                    )[:4]
            subsection_titles.add(title_key)
            current_subsections += 1


def _expose_required_final_section_titles(
    blueprints: Dict[str, Any],
) -> None:
    """Make every final-section gate visible in the actual TOC headings."""

    for theme in blueprints.get("themes") or []:
        outline = list(theme.get("outline") or [])
        if not outline:
            continue
        headings = [
            str(chapter.get("title") or "")
            for chapter in outline
        ] + [
            str(section.get("title") or "")
            for chapter in outline
            for section in chapter.get("sections") or []
        ]
        for required_title in (
            (theme.get("quality_gates") or {}).get(
                "required_final_sections"
            )
            or []
        ):
            required = str(required_title)
            if not required or any(required in heading for heading in headings):
                continue
            keyword = required[-2:]
            target = next(
                (
                    chapter
                    for chapter in reversed(outline)
                    if keyword and keyword in str(chapter.get("title") or "")
                ),
                outline[-1],
            )
            current_title = str(target.get("title") or "收束章节")
            if required == "发展建议" and "投资建议" in current_title:
                target["title"] = (
                    current_title.replace(
                        "与投资建议", "、发展建议与投资启示"
                    )
                    if "与投资建议" in current_title
                    else current_title.replace(
                        "投资建议", "发展建议与投资启示"
                    )
                )
            else:
                target["title"] = current_title + f"与{required}"
            headings.append(target["title"])


def _evenly_sample(items: Sequence[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
    if len(items) <= limit:
        return list(items)
    if limit <= 1:
        return [items[0]]
    indexes = {
        round(index * (len(items) - 1) / (limit - 1))
        for index in range(limit)
    }
    return [items[index] for index in sorted(indexes)]


def _theme_evidence_by_document(
    profiles: Sequence[Dict[str, Any]],
    per_report_methods: Sequence[Dict[str, Any]],
) -> Dict[str, set[str]]:
    evidence: Dict[str, set[str]] = {}
    for profile in profiles:
        document_id = str(profile.get("document_id") or "")
        if document_id:
            values = evidence.setdefault(document_id, set())
            values.update(
                str(item) for item in profile.get("evidence_ids") or []
            )
            for collection_name in (
                "toc_hierarchy",
                "visual_exhibit_patterns",
            ):
                for item in profile.get(collection_name) or []:
                    values.update(
                        str(evidence_id)
                        for evidence_id in item.get("evidence_ids") or []
                        if str(evidence_id)
                    )
    for report in per_report_methods:
        document_id = str(report.get("document_id") or "")
        if not document_id:
            continue
        values = evidence.setdefault(document_id, set())
        for card in report.get("cards") or []:
            values.update(str(item) for item in card.get("evidence_ids") or [])
    return evidence


def _theme_method_ids_by_document(
    per_report_methods: Sequence[Dict[str, Any]],
) -> Dict[str, set[str]]:
    result: Dict[str, set[str]] = {}
    for report in per_report_methods:
        document_id = str(report.get("document_id") or "")
        if not document_id:
            continue
        result[document_id] = {
            str(card.get("method_id") or "")
            for card in report.get("cards") or []
            if card.get("method_id")
        }
    return result


def _theme_method_evidence_by_document(
    per_report_methods: Sequence[Dict[str, Any]],
) -> Dict[str, Dict[str, set[str]]]:
    result: Dict[str, Dict[str, set[str]]] = {}
    for report in per_report_methods:
        document_id = str(report.get("document_id") or "")
        if not document_id:
            continue
        method_evidence: Dict[str, set[str]] = {}
        for card in report.get("cards") or []:
            method_id = str(card.get("method_id") or "")
            if method_id:
                method_evidence[method_id] = {
                    str(item)
                    for item in card.get("evidence_ids") or []
                    if str(item)
                }
        result[document_id] = method_evidence
    return result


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
        "toc_entry_count": len(document.toc_entries),
        "toc_depth": max(
            (int(item.level) for item in document.toc_entries), default=0
        ),
        "toc_level_1_count": sum(
            int(item.level) == 1 for item in document.toc_entries
        ),
        "toc_level_2_count": sum(
            int(item.level) == 2 for item in document.toc_entries
        ),
        "toc_level_3_count": sum(
            int(item.level) == 3 for item in document.toc_entries
        ),
        "visual_exhibit_count": len(document.visual_exhibits),
        "body_visual_exhibit_count": sum(
            1 for item in document.visual_exhibits if not item.catalog_only
        ),
        "table_exhibit_count": sum(
            1
            for item in document.visual_exhibits
            if not item.catalog_only and item.exhibit_type == "table"
        ),
        "chart_exhibit_count": sum(
            1
            for item in document.visual_exhibits
            if not item.catalog_only and item.exhibit_type != "table"
        ),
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
        toc_counts = sorted(
            max(0, int(item.get("toc_entry_count") or 0))
            for item in source_statistics
        )
        toc_depths = sorted(
            max(0, int(item.get("toc_depth") or 0))
            for item in source_statistics
        )
        level_1_counts = sorted(
            max(0, int(item.get("toc_level_1_count") or 0))
            for item in source_statistics
        )
        level_2_counts = sorted(
            max(0, int(item.get("toc_level_2_count") or 0))
            for item in source_statistics
        )
        level_3_counts = sorted(
            max(0, int(item.get("toc_level_3_count") or 0))
            for item in source_statistics
        )
        body_visual_counts = sorted(
            max(0, int(item.get("body_visual_exhibit_count") or 0))
            for item in source_statistics
        )
        table_counts = sorted(
            max(0, int(item.get("table_exhibit_count") or 0))
            for item in source_statistics
        )
        median_toc = int(round(statistics.median(toc_counts)))
        median_level_1 = int(round(statistics.median(level_1_counts)))
        median_level_2 = int(round(statistics.median(level_2_counts)))
        median_level_3 = int(round(statistics.median(level_3_counts)))
        median_body_visuals = int(
            round(statistics.median(body_visual_counts))
        )
        median_tables = int(round(statistics.median(table_counts)))
        gates = theme.setdefault("quality_gates", {})
        target_min = max(
            12000,
            _round_to_thousand(median_chars * 0.62),
        )
        target_max = min(
            48000,
            max(
                target_min + 8000,
                _round_to_thousand(median_chars * 0.95),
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
                "reference_maturity_stats": {
                    "source_count": len(source_statistics),
                    "median_toc_entries": median_toc,
                    "maximum_toc_depth": max(toc_depths),
                    "median_level_1_headings": median_level_1,
                    "median_level_2_headings": median_level_2,
                    "median_level_3_headings": median_level_3,
                    "median_body_visual_exhibits": median_body_visuals,
                    "median_table_exhibits": median_tables,
                },
                "target_length_chars": (
                    f"{target_min}—{target_max}字（中文有效正文）"
                ),
                "target_length_min_chars": target_min,
                "target_length_max_chars": target_max,
                "target_length_basis": (
                    "按本主题来源报告提取正文字符数中位数的62%—95%折算；"
                    "运行时采用分章生成与合并，不再用单次模型输出上限反向压缩"
                    "研究深度。目录、来源表和风险章节计入正文，工具调用过程与"
                    "内部推理不计入。"
                ),
                # Runtime currently exposes twelve evidence-grounded standard
                # chart templates.  Keep the maturity gate sample-driven, but
                # never publish an impossible requirement above that capacity.
                "minimum_charts": min(
                    12,
                    max(
                        3,
                        int(gates.get("minimum_charts") or 0),
                        round(median_body_visuals * 0.15),
                    ),
                ),
                "minimum_tables": max(
                    int(gates.get("minimum_tables") or 0),
                    min(8, max(3, median_tables)),
                ),
                "minimum_chapters": max(
                    5,
                    int(gates.get("minimum_chapters") or 0),
                    min(10, round(median_level_1 * 0.80)),
                ),
                "toc_required": True,
                "minimum_second_level_sections": max(
                    10,
                    int(
                        gates.get("minimum_second_level_sections") or 0
                    ),
                    min(36, round(median_level_2 * 0.70)),
                ),
                "minimum_third_level_sections": max(
                    int(
                        gates.get("minimum_third_level_sections") or 0
                    ),
                    min(24, round(median_level_3 * 0.60)),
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


def _sanitize_evidence_ids(
    actual: Iterable[str], allowed: Iterable[str]
) -> Tuple[List[str], List[str], bool]:
    """Resolve shorthand IDs, drop hallucinated IDs, and retain a real anchor.

    A model typo must not weaken provenance or abort an otherwise valid report.
    Unknown IDs are never accepted. If no supplied ID survives, use the first
    deterministic span from the request's own evidence whitelist.
    """
    allowed_set = {str(item) for item in allowed if str(item)}
    normalized = _normalize_evidence_ids(actual, allowed_set)
    valid = [item for item in normalized if item in allowed_set]
    dropped = [item for item in normalized if item not in allowed_set]
    fallback_applied = False
    if not valid and allowed_set:
        valid = [sorted(allowed_set)[0]]
        fallback_applied = True
    return valid, dropped, fallback_applied


def _normalize_profile_nested_evidence(
    profile: Dict[str, Any], allowed: Iterable[str]
) -> Tuple[List[str], int]:
    allowed_set = set(allowed)
    dropped: List[str] = []
    fallback_count = 0
    for collection_name in ("toc_hierarchy", "visual_exhibit_patterns"):
        for item in profile.get(collection_name, []):
            if not isinstance(item, dict):
                continue
            (
                item["evidence_ids"],
                item_dropped,
                fallback_applied,
            ) = _sanitize_evidence_ids(
                item.get("evidence_ids", []), allowed_set
            )
            dropped.extend(item_dropped)
            fallback_count += int(fallback_applied)
            _assert_evidence_ids(item["evidence_ids"], allowed_set)
    return dropped, fallback_count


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
        toc_template = skeleton.get("toc_template")
        if not isinstance(toc_template, list) or len(toc_template) < 5:
            raise SchemaValidationError(
                f"Report skeleton {skeleton.get('name')!r} must contain "
                "a detailed toc_template"
            )
        if max(int(item.get("level") or 0) for item in toc_template) < 2:
            raise SchemaValidationError(
                f"Report skeleton {skeleton.get('name')!r} must preserve "
                "second-level headings"
            )
        required = set(skeleton.get("required_dimensions") or [])
        unknown = sorted(required - dimension_ids)
        if not required or unknown:
            raise SchemaValidationError(
                f"Report skeleton {skeleton.get('name')!r} has invalid "
                f"required_dimensions: {unknown or 'empty'}"
            )
    _assert_chinese_method_library(library)


def _validate_blueprint_source_anchors(
    anchors: Sequence[Dict[str, Any]],
    theme_id: str,
    node_id: str,
    theme_sources: set[str],
    evidence_by_document: Dict[str, set[str]],
    method_ids_by_document: Dict[str, set[str]],
) -> None:
    if not anchors:
        raise SchemaValidationError(
            f"Report theme {theme_id!r} node {node_id!r} has no source anchors"
        )
    for anchor in anchors:
        document_id = str(anchor.get("document_id") or "")
        if document_id not in theme_sources:
            raise SchemaValidationError(
                f"Report theme {theme_id!r} node {node_id!r} anchors an "
                f"out-of-scope document: {document_id!r}"
            )
        evidence_ids = {
            str(item) for item in anchor.get("evidence_ids") or []
        }
        known_evidence = evidence_by_document.get(document_id, set())
        if not evidence_ids or not evidence_ids.issubset(known_evidence):
            raise SchemaValidationError(
                f"Report theme {theme_id!r} node {node_id!r} has invalid "
                f"evidence anchors: {sorted(evidence_ids - known_evidence)}"
            )
        method_ids = {str(item) for item in anchor.get("method_ids") or []}
        known_methods = method_ids_by_document.get(document_id, set())
        if not method_ids or not method_ids.issubset(known_methods):
            raise SchemaValidationError(
                f"Report theme {theme_id!r} node {node_id!r} has invalid "
                f"method anchors: {sorted(method_ids - known_methods)}"
            )


def _validate_report_blueprints_semantics(
    blueprints: Dict[str, Any],
    method_library: Dict[str, Any],
    capability_ids: Sequence[str],
    evidence_by_document: Optional[Dict[str, set[str]]] = None,
    method_ids_by_document: Optional[Dict[str, set[str]]] = None,
) -> None:
    themes = blueprints.get("themes")
    if not isinstance(themes, list) or len(themes) < 2:
        raise SchemaValidationError(
            "Report blueprints must contain at least two topic themes"
        )
    known_sources = set(method_library.get("source_document_ids") or [])
    taxonomy = blueprints.get("theme_taxonomy") or {}
    if taxonomy.get("abstraction_axis") != "domain-and-decision-task":
        raise SchemaValidationError(
            "Report themes must use the domain-and-decision-task abstraction axis"
        )
    expected_core_support = min(2, max(1, len(known_sources)))
    if int(taxonomy.get("minimum_core_report_support") or 0) < expected_core_support:
        raise SchemaValidationError(
            "Report theme taxonomy allows insufficient cross-report core support"
        )
    known_dimensions = {
        str(item.get("dimension_id") or "")
        for item in method_library.get("dimensions", [])
        if isinstance(item, dict)
    }
    allowed_capabilities = set(capability_ids)
    theme_ids: set[str] = set()
    for theme in themes:
        theme_id = str(theme.get("theme_id") or "")
        if not theme_id or theme_id in theme_ids:
            raise SchemaValidationError(
                "Report blueprint theme IDs must be non-empty and unique"
            )
        theme_ids.add(theme_id)
        theme_name = str(theme.get("name") or "")
        if re.search(r"(?:19|20)\d{2}", theme_name):
            raise SchemaValidationError(
                f"Report theme {theme_id!r} is overfit to a calendar year"
            )
        if len(themes) > 1 and re.search(r"全景|综合", theme_name):
            raise SchemaValidationError(
                f"Report theme {theme_id!r} is an overlapping catch-all theme"
            )
        if theme.get("abstraction_level") != "domain-and-decision-task":
            raise SchemaValidationError(
                f"Report theme {theme_id!r} has an inconsistent abstraction level"
            )
        sources = set(theme.get("source_document_ids") or [])
        if not sources or sources - known_sources:
            raise SchemaValidationError(
                f"Report theme {theme_id!r} references unknown source documents: "
                f"{sorted(sources - known_sources)}"
            )
        support_items = list(theme.get("cross_report_support") or [])
        support_documents = [
            str(item.get("document_id") or "") for item in support_items
        ]
        if len(support_documents) != len(set(support_documents)):
            raise SchemaValidationError(
                f"Report theme {theme_id!r} has duplicate support documents"
            )
        if set(support_documents) != sources:
            raise SchemaValidationError(
                f"Report theme {theme_id!r} source documents and support audit differ"
            )
        core_documents = {
            str(item.get("document_id") or "")
            for item in support_items
            if item.get("support_role") == "core"
        }
        if len(core_documents) < expected_core_support:
            raise SchemaValidationError(
                f"Report theme {theme_id!r} lacks independent full-report core support"
            )
        for support in support_items:
            document_id = str(support.get("document_id") or "")
            cited = {str(item) for item in support.get("evidence_ids") or []}
            allowed = (evidence_by_document or {}).get(document_id)
            if allowed is not None and not cited.issubset(allowed):
                raise SchemaValidationError(
                    f"Report theme {theme_id!r} cites unknown full-report evidence "
                    f"for {document_id!r}: {sorted(cited - allowed)}"
                )
        boundary = theme.get("scope_boundary") or {}
        included = {str(item) for item in boundary.get("included_topics") or []}
        excluded = {str(item) for item in boundary.get("excluded_topics") or []}
        if included & excluded:
            raise SchemaValidationError(
                f"Report theme {theme_id!r} has contradictory scope boundaries"
            )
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
            _validate_blueprint_source_anchors(
                chapter.get("source_anchors") or [],
                theme_id,
                chapter_id,
                sources,
                evidence_by_document or {},
                method_ids_by_document or {},
            )
            sections = chapter.get("sections") or []
            if len(sections) < 2:
                raise SchemaValidationError(
                    f"Report theme {theme_id!r} chapter {chapter_id!r} "
                    "must contain at least two second-level sections"
                )
            for section in sections:
                _validate_blueprint_source_anchors(
                    section.get("source_anchors") or [],
                    theme_id,
                    str(section.get("section_id") or ""),
                    sources,
                    evidence_by_document or {},
                    method_ids_by_document or {},
                )
        quality_gates = theme.get("quality_gates") or {}
        reference_length = quality_gates.get("reference_length_stats") or {}
        reference_maturity = quality_gates.get("reference_maturity_stats") or {}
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
        if int(reference_maturity.get("source_count") or 0) != len(sources):
            raise SchemaValidationError(
                f"Report theme {theme_id!r} maturity statistics do not match sources"
            )
        second_level_count = sum(
            len(chapter.get("sections") or []) for chapter in outline
        )
        third_level_count = sum(
            len(section.get("subsections") or [])
            for chapter in outline
            for section in chapter.get("sections") or []
        )
        if second_level_count < int(
            quality_gates.get("minimum_second_level_sections") or 0
        ):
            raise SchemaValidationError(
                f"Report theme {theme_id!r} does not meet its second-level TOC gate"
            )
        if third_level_count < int(
            quality_gates.get("minimum_third_level_sections") or 0
        ):
            raise SchemaValidationError(
                f"Report theme {theme_id!r} does not meet its third-level TOC gate"
            )
        if quality_gates.get("chart_contract") != "industry-report-chart/v1":
            raise SchemaValidationError(
                f"Report theme {theme_id!r} uses an unsupported chart contract"
            )
        visual_requirement_count = sum(
            len(section.get("visual_requirements") or [])
            for chapter in outline
            for section in chapter.get("sections") or []
        )
        if visual_requirement_count < int(
            quality_gates.get("minimum_charts") or 0
        ):
            raise SchemaValidationError(
                f"Report theme {theme_id!r} has fewer chart candidates than its gate"
            )
        heading_text = "｜".join(
            [str(chapter.get("title") or "") for chapter in outline]
            + [
                str(section.get("title") or "")
                for chapter in outline
                for section in chapter.get("sections") or []
            ]
        )
        missing_final_sections = [
            str(required_title)
            for required_title in quality_gates.get(
                "required_final_sections", []
            )
            if str(required_title) not in heading_text
        ]
        if missing_final_sections:
            raise SchemaValidationError(
                f"Report theme {theme_id!r} does not expose required final "
                f"sections in its TOC: {missing_final_sections}"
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
        for item in skeleton.get("toc_template", []):
            natural_language_values.extend(
                [
                    (
                        f"skeletons[{index}].toc_template.title",
                        str(item.get("title") or ""),
                    ),
                    (
                        f"skeletons[{index}].toc_template.role",
                        str(item.get("role") or ""),
                    ),
                ]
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
        for visual in dimension.get("visual_outputs", []):
            natural_language_values.extend(
                [
                    (
                        f"dimensions[{index}].visual_outputs.analytical_purpose",
                        str(visual.get("analytical_purpose") or ""),
                    ),
                    (
                        f"dimensions[{index}].visual_outputs.title_template",
                        str(visual.get("title_template") or ""),
                    ),
                ]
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
        "visual_outputs",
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


def _iter_framework_sections(
    sections: Sequence[Dict[str, Any]],
) -> Iterable[Dict[str, Any]]:
    for section in sections:
        yield section
        yield from _iter_framework_sections(
            section.get("children") or []
        )


def _method_evidence_index(
    per_report_methods: Sequence[Dict[str, Any]],
) -> Dict[str, Dict[str, set[str]]]:
    index: Dict[str, Dict[str, set[str]]] = {}
    for report in per_report_methods:
        document_id = str(report.get("document_id") or "")
        methods: Dict[str, set[str]] = {}
        for card in report.get("cards") or []:
            method_id = str(card.get("method_id") or "")
            if method_id:
                methods[method_id] = {
                    str(value) for value in card.get("evidence_ids") or []
                }
        if document_id:
            index[document_id] = methods
    return index


def _validate_section_method_mapping(
    mapping: Dict[str, Any],
    standard_framework: Dict[str, Any],
    method_library: Dict[str, Any],
    per_report_methods: Sequence[Dict[str, Any]],
) -> None:
    framework_id = str(standard_framework.get("framework_id") or "")
    if mapping.get("framework_id") != framework_id:
        raise SchemaValidationError(
            "Section mapping framework_id does not match standard framework"
        )
    expected_section_ids = [
        str(item.get("section_id") or "")
        for item in _iter_framework_sections(
            standard_framework.get("outline") or []
        )
    ]
    mapped_section_ids = [
        str(item.get("section_id") or "")
        for item in mapping.get("mappings") or []
    ]
    if len(mapped_section_ids) != len(set(mapped_section_ids)):
        raise SchemaValidationError(
            "Section mapping contains duplicate section_id values"
        )
    if set(mapped_section_ids) != set(expected_section_ids):
        missing = sorted(set(expected_section_ids) - set(mapped_section_ids))
        unknown = sorted(set(mapped_section_ids) - set(expected_section_ids))
        raise SchemaValidationError(
            "Section mapping must cover the fixed framework exactly; "
            f"missing={missing}, unknown={unknown}"
        )

    known_dimension_ids = {
        str(item.get("dimension_id") or "")
        for item in method_library.get("dimensions") or []
        if item.get("dimension_id")
    }
    method_index = _method_evidence_index(per_report_methods)
    used_dimension_ids: set[str] = set()
    for item in mapping.get("mappings") or []:
        dimension_ids = {
            str(value) for value in item.get("dimension_ids") or []
        }
        unknown_dimensions = dimension_ids - known_dimension_ids
        if unknown_dimensions:
            raise SchemaValidationError(
                "Section mapping references unknown dimension_id values: "
                f"{sorted(unknown_dimensions)}"
            )
        status = str(item.get("coverage_status") or "")
        if status == "gap" and dimension_ids:
            raise SchemaValidationError(
                f"Gap section {item.get('section_id')} cannot map dimensions"
            )
        if status == "covered" and not dimension_ids:
            raise SchemaValidationError(
                f"Covered section {item.get('section_id')} needs dimensions"
            )
        if (
            status != "gap"
            and method_index
            and not item.get("source_anchors")
        ):
            raise SchemaValidationError(
                "Covered or partial section needs at least one method-card "
                f"source anchor: {item.get('section_id')}"
            )
        for anchor in item.get("source_anchors") or []:
            document_id = str(anchor.get("document_id") or "")
            if document_id not in method_index:
                raise SchemaValidationError(
                    f"Unknown source anchor document_id: {document_id}"
                )
            known_method_ids = set(method_index[document_id])
            anchor_method_ids = {
                str(value) for value in anchor.get("method_ids") or []
            }
            if anchor_method_ids - known_method_ids:
                raise SchemaValidationError(
                    "Source anchor references unknown method_ids for "
                    f"{document_id}: "
                    f"{sorted(anchor_method_ids - known_method_ids)}"
                )
            allowed_evidence_ids = {
                evidence_id
                for method_id in anchor_method_ids
                for evidence_id in method_index[document_id].get(
                    method_id, set()
                )
            }
            anchor_evidence_ids = {
                str(value) for value in anchor.get("evidence_ids") or []
            }
            if anchor_evidence_ids - allowed_evidence_ids:
                raise SchemaValidationError(
                    "Source anchor references evidence outside its methods: "
                    f"{sorted(anchor_evidence_ids - allowed_evidence_ids)}"
                )
        used_dimension_ids.update(dimension_ids)

    expected_unmapped = known_dimension_ids - used_dimension_ids
    actual_unmapped = {
        str(value) for value in mapping.get("unmapped_dimension_ids") or []
    }
    if actual_unmapped != expected_unmapped:
        raise SchemaValidationError(
            "unmapped_dimension_ids must equal known dimensions not used by "
            f"any section; expected={sorted(expected_unmapped)}, "
            f"actual={sorted(actual_unmapped)}"
        )


def _standard_blueprint_quality_gates(
    standard_framework: Dict[str, Any],
    report_statistics: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    gates = copy.deepcopy(standard_framework["quality_gates"])
    characters = sorted(
        max(0, int(item.get("text_chars") or 0))
        for item in report_statistics
    ) or [20000]
    pages = sorted(
        max(1, int(item.get("page_count") or 1))
        for item in report_statistics
    ) or [30]

    def median(values: Sequence[int]) -> int:
        return int(round(statistics.median(values)))

    median_chars = median(characters)
    target_min = max(12000, int(round(median_chars * 0.75)))
    target_max = max(target_min + 3000, int(round(median_chars * 1.10)))
    body_visuals = [
        max(0, int(item.get("body_visual_exhibit_count") or 0))
        for item in report_statistics
    ] or [8]
    table_exhibits = [
        max(0, int(item.get("table_exhibit_count") or 0))
        for item in report_statistics
    ] or [3]
    toc_entries = [
        max(0, int(item.get("toc_entry_count") or 0))
        for item in report_statistics
    ] or [20]
    toc_depths = [
        max(0, int(item.get("toc_depth") or 0))
        for item in report_statistics
    ] or [3]
    gates.update(
        {
            "reference_length_stats": {
                "source_count": max(1, len(report_statistics)),
                "min_chars": min(characters),
                "median_chars": median_chars,
                "max_chars": max(characters),
                "min_pages": min(pages),
                "median_pages": median(pages),
                "max_pages": max(pages),
            },
            "reference_maturity_stats": {
                "median_toc_entries": median(toc_entries),
                "maximum_toc_depth": max(toc_depths),
                "median_body_visual_exhibits": median(body_visuals),
                "median_table_exhibits": median(table_exhibits),
            },
            "target_length_chars": (
                f"{target_min}—{target_max}字（中文有效正文）"
            ),
            "target_length_min_chars": target_min,
            "target_length_max_chars": target_max,
            "target_length_basis": (
                "依据全部来源研报正文字符数中位数，并结合标准行内报告"
                "四个一级章节的完整交付要求折算"
            ),
            "minimum_charts": max(
                3, min(12, int(round(median(body_visuals) * 0.35)))
            ),
            "minimum_source_items": max(5, len(report_statistics)),
        }
    )
    return gates


def _build_standard_report_blueprint(
    standard_framework: Dict[str, Any],
    method_library: Dict[str, Any],
    mapping: Dict[str, Any],
    report_statistics: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    mappings_by_id = {
        str(item["section_id"]): item for item in mapping["mappings"]
    }

    def build_section(source: Dict[str, Any]) -> Dict[str, Any]:
        section_id = str(source["section_id"])
        assigned = mappings_by_id[section_id]
        return {
            "section_id": section_id,
            "title": str(source["title"]),
            "level": int(source["level"]),
            "required": bool(source["required"]),
            "objective": str(source["objective"]),
            "questions": list(source["questions"]),
            "evidence_requirements": list(
                source["evidence_requirements"]
            ),
            "required_outputs": list(source["required_outputs"]),
            "method_dimension_ids": list(assigned["dimension_ids"]),
            "mapping_reason": str(assigned["mapping_reason"]),
            "coverage_status": str(assigned["coverage_status"]),
            "gap_description": str(assigned["gap_description"]),
            "analysis_methods": list(assigned["analysis_methods"]),
            "writing_requirements": list(
                assigned["writing_requirements"]
            ),
            "source_anchors": copy.deepcopy(
                assigned["source_anchors"]
            ),
            "visual_requirements": copy.deepcopy(
                assigned["visual_requirements"]
            ),
            "children": [
                build_section(child)
                for child in source.get("children") or []
            ],
        }

    outline = [
        build_section(section)
        for section in standard_framework.get("outline") or []
    ]
    all_sections = list(_iter_framework_sections(outline))
    mapped_dimensions = {
        dimension_id
        for section in all_sections
        for dimension_id in section.get("method_dimension_ids") or []
    }
    capability_requirements = list(
        method_library.get("capability_requirements") or []
    )
    return {
        "schema_version": "1.0",
        "blueprint_id": str(standard_framework["framework_id"]),
        "name": str(standard_framework["name"]),
        "default_title": str(standard_framework["default_title"]),
        "description": str(standard_framework["description"]),
        "source_framework": str(standard_framework["source_document"]),
        "source_document_ids": list(
            method_library["source_document_ids"]
        ),
        "target_readers": list(standard_framework["target_readers"]),
        "required_capabilities": [
            str(item["capability_id"])
            for item in capability_requirements
            if item.get("required")
        ],
        "optional_capabilities": [
            str(item["capability_id"])
            for item in capability_requirements
            if not item.get("required")
        ],
        "outline": outline,
        "narrative_flow": list(standard_framework["narrative_flow"]),
        "quality_gates": _standard_blueprint_quality_gates(
            standard_framework, report_statistics
        ),
        "coverage_summary": {
            "section_count": len(all_sections),
            "covered_count": sum(
                item["coverage_status"] == "covered"
                for item in all_sections
            ),
            "partial_count": sum(
                item["coverage_status"] == "partial"
                for item in all_sections
            ),
            "gap_count": sum(
                item["coverage_status"] == "gap"
                for item in all_sections
            ),
            "mapped_dimension_count": len(mapped_dimensions),
        },
        "unmapped_dimension_ids": list(mapping["unmapped_dimension_ids"]),
    }


def _validate_standard_report_blueprint_semantics(
    blueprint: Dict[str, Any],
    standard_framework: Dict[str, Any],
    method_library: Dict[str, Any],
    allowed_capability_ids: Sequence[str],
    per_report_methods: Sequence[Dict[str, Any]],
) -> None:
    if blueprint.get("blueprint_id") != standard_framework.get(
        "framework_id"
    ):
        raise SchemaValidationError(
            "Standard blueprint ID must equal the fixed framework ID"
        )
    fixed_fields = (
        "name",
        "default_title",
        "description",
        "target_readers",
        "narrative_flow",
    )
    for field in fixed_fields:
        if blueprint.get(field) != standard_framework.get(field):
            raise SchemaValidationError(
                f"Standard blueprint changed fixed framework field: {field}"
            )
    for field, expected in standard_framework["quality_gates"].items():
        if blueprint.get("quality_gates", {}).get(field) != expected:
            raise SchemaValidationError(
                f"Standard blueprint changed fixed quality gate: {field}"
            )
    if blueprint.get("source_framework") != standard_framework.get(
        "source_document"
    ):
        raise SchemaValidationError(
            "Standard blueprint changed source framework"
        )
    if set(blueprint.get("source_document_ids") or []) != set(
        method_library.get("source_document_ids") or []
    ):
        raise SchemaValidationError(
            "Standard blueprint source documents must equal method library "
            "source documents"
        )

    expected_sections = list(
        _iter_framework_sections(standard_framework.get("outline") or [])
    )
    actual_sections = list(
        _iter_framework_sections(blueprint.get("outline") or [])
    )
    if len(expected_sections) != len(actual_sections):
        raise SchemaValidationError(
            "Standard blueprint changed the fixed outline length"
        )
    immutable_section_fields = (
        "section_id",
        "title",
        "level",
        "required",
        "objective",
        "questions",
        "evidence_requirements",
        "required_outputs",
    )
    for expected, actual in zip(expected_sections, actual_sections):
        for field in immutable_section_fields:
            if actual.get(field) != expected.get(field):
                raise SchemaValidationError(
                    "Standard blueprint changed fixed section "
                    f"{expected.get('section_id')} field {field}"
                )

    mapping = {
        "framework_id": blueprint["blueprint_id"],
        "mappings": [
            {
                "section_id": item["section_id"],
                "dimension_ids": item["method_dimension_ids"],
                "coverage_status": item["coverage_status"],
                "mapping_reason": item["mapping_reason"],
                "gap_description": item["gap_description"],
                "analysis_methods": item["analysis_methods"],
                "writing_requirements": item["writing_requirements"],
                "source_anchors": item["source_anchors"],
                "visual_requirements": item["visual_requirements"],
            }
            for item in actual_sections
        ],
        "unmapped_dimension_ids": blueprint["unmapped_dimension_ids"],
    }
    _validate_section_method_mapping(
        mapping,
        standard_framework,
        method_library,
        per_report_methods,
    )

    allowed = set(allowed_capability_ids)
    requested = set(blueprint.get("required_capabilities") or []) | set(
        blueprint.get("optional_capabilities") or []
    )
    if requested - allowed:
        raise SchemaValidationError(
            "Standard blueprint requests unsupported capabilities: "
            f"{sorted(requested - allowed)}"
        )
    summary = blueprint.get("coverage_summary") or {}
    if int(summary.get("section_count") or 0) != len(actual_sections):
        raise SchemaValidationError(
            "Standard blueprint coverage_summary.section_count is invalid"
        )
    if (
        int(summary.get("covered_count") or 0)
        + int(summary.get("partial_count") or 0)
        + int(summary.get("gap_count") or 0)
        != len(actual_sections)
    ):
        raise SchemaValidationError(
            "Standard blueprint coverage counts do not add up"
        )
