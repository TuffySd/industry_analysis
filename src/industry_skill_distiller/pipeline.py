import json
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional

from .compile import SkillCompiler, SkillDeployer
from .config import AppConfig, load_config
from .distill import DistillationService
from .distill import prompts as distillation_prompts
from .evaluation import (
    evaluate_distillation_maturity,
    evaluate_mock_mcp_files,
)
from .errors import DistillerError, ParseError
from .ingest import discover_reports, parse_document
from .llm import MockLLMClient, OpenAICompatibleChatClient
from .llm.base import LLMClient
from .models import (
    NORMALIZED_DOCUMENT_SCHEMA_VERSION,
    NORMALIZED_PARSER_CONTRACT,
    NormalizedDocument,
    Span,
    TocEntry,
    VisualExhibit,
)
from .mcp import MCPContractRegistry
from .preflight import run_preflight
from .schema import validate_file
from .util import (
    atomic_write_json,
    canonical_json_bytes,
    load_json,
    sha256_bytes,
    sha256_file,
    utc_now,
)


class DistillationPipeline:
    def __init__(self, config: AppConfig, llm: Optional[LLMClient] = None):
        self.config = config
        self.llm = llm or build_llm_client(config)

    @classmethod
    def from_config_path(
        cls, path: Path, llm: Optional[LLMClient] = None
    ) -> "DistillationPipeline":
        return cls(load_config(path), llm=llm)

    def run(self, check_llm: bool = True) -> Dict[str, Any]:
        run_id = (
            utc_now().replace(":", "").replace("+", "_")
            + "-"
            + uuid.uuid4().hex[:8]
        )
        run_path = self.config.paths.runs_dir / f"{run_id}.json"
        run_manifest: Dict[str, Any] = {
            "run_id": run_id,
            "started_at": utc_now(),
            "status": "running",
            "config": str(self.config.source_path),
            "stages": {},
        }
        try:
            run_manifest["stages"]["preflight"] = run_preflight(
                self.config, self.llm, check_llm=check_llm
            )
            manifests = discover_reports(self.config.paths.reports_dir)
            if len(manifests) < self.config.pipeline.minimum_report_count:
                raise DistillerError(
                    f"Found {len(manifests)} unique reports; minimum is "
                    f"{self.config.pipeline.minimum_report_count}"
                )
            run_manifest["stages"]["registry"] = {
                "status": "passed",
                "unique_report_count": len(manifests),
            }
            atomic_write_json(
                self.config.paths.work_dir / "registry" / "documents.json",
                [manifest.to_dict() for manifest in manifests],
            )

            normalized = self._parse_reports(manifests)
            if len(normalized) < self.config.pipeline.minimum_report_count:
                raise DistillerError(
                    "Too few reports passed parsing: "
                    f"{len(normalized)} < {self.config.pipeline.minimum_report_count}"
                )
            run_manifest["stages"]["parse"] = {
                "status": "passed",
                "parsed_report_count": len(normalized),
                "quarantined_count": len(manifests) - len(normalized),
            }

            service = DistillationService(
                self.llm,
                self.config.paths.schemas_dir,
                self.config.pipeline.max_document_chars_per_call,
                MCPContractRegistry(
                    self.config.paths.mcp_contracts_file
                ).capability_ids(),
                self.config.paths.work_dir / "stage-cache",
            )
            cards: List[Dict[str, Any]] = []
            profiles: List[Dict[str, Any]] = []
            report_statistics: List[Dict[str, Any]] = []
            call_records: List[Dict[str, Any]] = []
            bundles, workers = self._distill_reports(service, normalized)
            for document, bundle in zip(normalized, bundles):
                cards.append(bundle["methods"])
                profiles.append(bundle["profile"])
                report_statistics.append(
                    {
                        "document_id": document.document_id,
                        "title": document.title,
                        "text_chars": len(document.text),
                        "page_count": max(
                            (
                                int(span.page)
                                for span in document.spans
                                if span.page is not None
                            ),
                            default=1,
                        ),
                        "toc_entry_count": len(document.toc_entries),
                        "toc_depth": max(
                            (
                                int(item.level)
                                for item in document.toc_entries
                            ),
                            default=0,
                        ),
                        "toc_level_1_count": sum(
                            int(item.level) == 1
                            for item in document.toc_entries
                        ),
                        "toc_level_2_count": sum(
                            int(item.level) == 2
                            for item in document.toc_entries
                        ),
                        "toc_level_3_count": sum(
                            int(item.level) == 3
                            for item in document.toc_entries
                        ),
                        "body_visual_exhibit_count": sum(
                            1
                            for item in document.visual_exhibits
                            if not item.catalog_only
                        ),
                        "table_exhibit_count": sum(
                            1
                            for item in document.visual_exhibits
                            if not item.catalog_only
                            and item.exhibit_type == "table"
                        ),
                        "chart_exhibit_count": sum(
                            1
                            for item in document.visual_exhibits
                            if not item.catalog_only
                            and item.exhibit_type != "table"
                        ),
                    }
                )
                call_records.extend(bundle["llm_calls"])

            library, synthesis_call = service.synthesize(cards)
            call_records.append(synthesis_call)
            atomic_write_json(
                self.config.paths.work_dir
                / "cross-report"
                / "method-library.json",
                library,
            )
            standard_framework = load_json(
                self.config.paths.standard_report_framework_file
            )
            report_blueprint, blueprint_call = (
                service.synthesize_standard_report_blueprint(
                    standard_framework,
                    library,
                    profiles,
                    report_statistics,
                    cards,
                )
            )
            call_records.append(blueprint_call)
            atomic_write_json(
                self.config.paths.work_dir
                / "cross-report"
                / "standard-report-blueprint.json",
                report_blueprint,
            )
            maturity_evaluation = evaluate_distillation_maturity(
                normalized,
                profiles,
                cards,
                report_blueprint,
            )
            atomic_write_json(
                self.config.paths.work_dir
                / "cross-report"
                / "distillation-maturity.json",
                maturity_evaluation,
            )
            if maturity_evaluation["status"] != "passed":
                raise DistillerError(
                    "Distillation maturity gate failed: "
                    + "; ".join(maturity_evaluation["errors"][:8])
                )
            run_manifest["stages"]["distillation_maturity"] = (
                maturity_evaluation
            )
            run_manifest["stages"]["distill"] = {
                "status": "passed",
                "method_card_count": sum(len(item["cards"]) for item in cards),
                "report_blueprint_count": 1,
                "report_blueprint_id": report_blueprint["blueprint_id"],
                "mapped_section_count": report_blueprint[
                    "coverage_summary"
                ]["section_count"],
                "method_gap_section_count": report_blueprint[
                    "coverage_summary"
                ]["gap_count"],
                "llm_call_count": len(call_records),
                "executed_llm_call_count": sum(
                    not bool(record.get("cache_hit"))
                    for record in call_records
                ),
                "cached_llm_call_count": sum(
                    bool(record.get("cache_hit"))
                    for record in call_records
                ),
                "max_concurrent_reports": workers,
            }
            atomic_write_json(
                self.config.paths.work_dir / "llm-calls" / f"{run_id}.json",
                call_records,
            )

            mcp_root = self.config.paths.mcp_contracts_file.parent.parent
            mcp_evaluation = evaluate_mock_mcp_files(
                self.config.paths.mcp_contracts_file,
                mcp_root / "mock/fixtures/base.json",
                mcp_root / "mock/scenarios/scenarios.json",
            )
            if mcp_evaluation["status"] != "passed":
                raise DistillerError("Mock MCP end-to-end evaluation failed")
            run_manifest["stages"]["mock_mcp"] = mcp_evaluation

            compiler = SkillCompiler(
                self.config.skill,
                self.config.paths.schemas_dir,
                self.config.paths.mcp_contracts_file,
            )
            skill_manifest = compiler.compile_and_publish(
                library,
                self.config.paths.dist_dir,
                self.config.pipeline.profile,
                source_documents=[
                    {
                        "document_id": manifest.document_id,
                        "title": manifest.title or manifest.document_id,
                    }
                    for manifest in manifests
                ],
                report_blueprint=report_blueprint,
            )
            run_manifest["stages"]["compile"] = {
                "status": "passed",
                "skill_manifest": skill_manifest,
            }
            if self.config.deployment is not None:
                deployment = self.config.deployment
                run_manifest["stages"]["deployment"] = SkillDeployer().deploy(
                    source=self.config.paths.dist_dir,
                    target=deployment.target_dir,
                    host=deployment.host,
                    adapter_file=deployment.adapter_file,
                )
            run_manifest["status"] = "passed"
            run_manifest["completed_at"] = utc_now()
            atomic_write_json(run_path, run_manifest)
            return run_manifest
        except Exception as exc:
            run_manifest["status"] = "failed"
            run_manifest["completed_at"] = utc_now()
            run_manifest["error"] = {
                "type": type(exc).__name__,
                "message": str(exc),
                "traceback_tail": traceback.format_exc().splitlines()[-8:],
            }
            atomic_write_json(run_path, run_manifest)
            raise

    def rebuild_blueprint_from_cache(
        self, check_llm: bool = True
    ) -> Dict[str, Any]:
        """只使用既有画像、方法卡和方法库重建唯一标准蓝图。

        该入口不扫描 reports/，也不会调用报告画像或方法卡抽取操作。
        """
        run_id = (
            utc_now().replace(":", "").replace("+", "_")
            + "-blueprint-"
            + uuid.uuid4().hex[:8]
        )
        run_path = self.config.paths.runs_dir / f"{run_id}.json"
        run_manifest: Dict[str, Any] = {
            "run_id": run_id,
            "started_at": utc_now(),
            "status": "running",
            "mode": "rebuild-blueprint-from-cache",
            "config": str(self.config.source_path),
            "stages": {},
        }
        try:
            run_manifest["stages"]["preflight"] = run_preflight(
                self.config, self.llm, check_llm=check_llm
            )
            bundle_paths = sorted(
                path
                for path in (
                    self.config.paths.work_dir / "per-report"
                ).glob("*.json")
                # macOS creates AppleDouble sidecar files named ``._*.json``
                # when folders are copied to another filesystem. They contain
                # binary metadata rather than JSON and must not enter the
                # cached report bundle set.
                if not path.name.startswith("._")
            )
            if not bundle_paths:
                raise DistillerError(
                    "No cached per-report bundles found in work/per-report"
                )

            profiles: List[Dict[str, Any]] = []
            cards: List[Dict[str, Any]] = []
            report_statistics: List[Dict[str, Any]] = []
            source_documents: List[Dict[str, str]] = []
            for path in bundle_paths:
                bundle = load_json(path)
                profile = bundle.get("profile")
                methods = bundle.get("methods")
                if not isinstance(profile, dict) or not isinstance(
                    methods, dict
                ):
                    raise DistillerError(
                        f"Cached report bundle is incomplete: {path}"
                    )
                validate_file(
                    profile,
                    self.config.paths.schemas_dir
                    / "report-profile.schema.json",
                )
                validate_file(
                    methods,
                    self.config.paths.schemas_dir
                    / "method-cards.schema.json",
                )
                document_id = str(bundle.get("document_id") or "")
                if (
                    not document_id
                    or profile.get("document_id") != document_id
                    or methods.get("document_id") != document_id
                ):
                    raise DistillerError(
                        f"Cached report IDs are inconsistent: {path}"
                    )
                statistics = dict(
                    profile.get("document_statistics") or {}
                )
                statistics.update(
                    {
                        "document_id": document_id,
                        "title": str(
                            profile.get("primary_theme") or document_id
                        ),
                    }
                )
                profiles.append(profile)
                cards.append(methods)
                report_statistics.append(statistics)
                source_documents.append(
                    {
                        "document_id": document_id,
                        "title": str(
                            profile.get("primary_theme") or document_id
                        ),
                    }
                )

            library_path = (
                self.config.paths.work_dir
                / "cross-report"
                / "method-library.json"
            )
            if not library_path.is_file():
                raise DistillerError(
                    "Cached method library is missing: "
                    f"{library_path}"
                )
            library = load_json(library_path)
            validate_file(
                library,
                self.config.paths.schemas_dir
                / "method-library.schema.json",
            )
            cached_document_ids = {
                str(item["document_id"]) for item in source_documents
            }
            library_document_ids = {
                str(item)
                for item in library.get("source_document_ids") or []
            }
            if cached_document_ids != library_document_ids:
                raise DistillerError(
                    "Cached method library and per-report bundles cover "
                    "different documents"
                )
            run_manifest["stages"]["load_cached_methods"] = {
                "status": "passed",
                "report_bundle_count": len(bundle_paths),
                "method_card_count": sum(
                    len(item.get("cards") or []) for item in cards
                ),
                "method_dimension_count": len(
                    library.get("dimensions") or []
                ),
            }

            service = DistillationService(
                self.llm,
                self.config.paths.schemas_dir,
                self.config.pipeline.max_document_chars_per_call,
                MCPContractRegistry(
                    self.config.paths.mcp_contracts_file
                ).capability_ids(),
                self.config.paths.work_dir / "stage-cache",
            )
            standard_framework = load_json(
                self.config.paths.standard_report_framework_file
            )
            report_blueprint, blueprint_call = (
                service.synthesize_standard_report_blueprint(
                    standard_framework,
                    library,
                    profiles,
                    report_statistics,
                    cards,
                )
            )
            atomic_write_json(
                self.config.paths.work_dir
                / "cross-report"
                / "standard-report-blueprint.json",
                report_blueprint,
            )
            run_manifest["stages"]["blueprint"] = {
                "status": "passed",
                "blueprint_id": report_blueprint["blueprint_id"],
                "section_count": report_blueprint[
                    "coverage_summary"
                ]["section_count"],
                "covered_count": report_blueprint[
                    "coverage_summary"
                ]["covered_count"],
                "partial_count": report_blueprint[
                    "coverage_summary"
                ]["partial_count"],
                "gap_count": report_blueprint[
                    "coverage_summary"
                ]["gap_count"],
                "llm_call": blueprint_call,
            }

            mcp_root = self.config.paths.mcp_contracts_file.parent.parent
            mcp_evaluation = evaluate_mock_mcp_files(
                self.config.paths.mcp_contracts_file,
                mcp_root / "mock/fixtures/base.json",
                mcp_root / "mock/scenarios/scenarios.json",
            )
            if mcp_evaluation["status"] != "passed":
                raise DistillerError("Mock MCP end-to-end evaluation failed")
            run_manifest["stages"]["mock_mcp"] = mcp_evaluation

            skill_manifest = SkillCompiler(
                self.config.skill,
                self.config.paths.schemas_dir,
                self.config.paths.mcp_contracts_file,
            ).compile_and_publish(
                library,
                self.config.paths.dist_dir,
                self.config.pipeline.profile,
                source_documents=source_documents,
                report_blueprint=report_blueprint,
            )
            run_manifest["stages"]["compile"] = {
                "status": "passed",
                "skill_manifest": skill_manifest,
            }
            if self.config.deployment is not None:
                deployment = self.config.deployment
                run_manifest["stages"]["deployment"] = SkillDeployer().deploy(
                    source=self.config.paths.dist_dir,
                    target=deployment.target_dir,
                    host=deployment.host,
                    adapter_file=deployment.adapter_file,
                )
            run_manifest["status"] = "passed"
            run_manifest["completed_at"] = utc_now()
            atomic_write_json(run_path, run_manifest)
            return run_manifest
        except Exception as exc:
            run_manifest["status"] = "failed"
            run_manifest["completed_at"] = utc_now()
            run_manifest["error"] = {
                "type": type(exc).__name__,
                "message": str(exc),
                "traceback_tail": traceback.format_exc().splitlines()[-8:],
            }
            atomic_write_json(run_path, run_manifest)
            raise

    def _distill_reports(
        self,
        service: DistillationService,
        normalized: List[NormalizedDocument],
    ) -> tuple[List[Dict[str, Any]], int]:
        workers = min(
            self.config.pipeline.max_concurrent_reports,
            len(normalized),
        )
        if workers <= 1:
            return (
                [
                    self._distill_report(service, document)
                    for document in normalized
                ],
                max(workers, 1),
            )
        # Reports are independent until cross-report synthesis. Keep each
        # report's profile/card calls sequential, while allowing a bounded
        # number of reports to progress concurrently. map() preserves source
        # order so the downstream assets remain deterministic.
        with ThreadPoolExecutor(
            max_workers=workers,
            thread_name_prefix="report-distill",
        ) as executor:
            bundles = list(
                executor.map(
                    lambda document: self._distill_report(
                        service, document
                    ),
                    normalized,
                )
            )
        return bundles, workers

    def _parse_reports(self, manifests) -> List[NormalizedDocument]:
        results: List[NormalizedDocument] = []
        normalized_dir = self.config.paths.work_dir / "normalized"
        quarantine_dir = self.config.paths.work_dir / "quarantine"
        for manifest in manifests:
            cached_path = normalized_dir / f"{manifest.document_id}.json"
            if (
                self.config.pipeline.reuse_cached_results
                and cached_path.is_file()
            ):
                cached = load_json(cached_path)
                if (
                    cached.get("content_hash") == manifest.content_hash
                    and cached.get("schema_version")
                    == NORMALIZED_DOCUMENT_SCHEMA_VERSION
                    and cached.get("parser_contract")
                    == NORMALIZED_PARSER_CONTRACT
                ):
                    validate_file(
                        cached,
                        self.config.paths.schemas_dir
                        / "normalized-document.schema.json",
                    )
                    results.append(_normalized_from_dict(cached))
                    manifest.status = "parsed"
                    continue
            try:
                document = parse_document(manifest)
                value = document.to_dict()
                validate_file(
                    value,
                    self.config.paths.schemas_dir
                    / "normalized-document.schema.json",
                )
                atomic_write_json(cached_path, value)
                manifest.status = "parsed"
                results.append(document)
            except ParseError as exc:
                manifest.status = "quarantined"
                manifest.error = str(exc)
                atomic_write_json(
                    quarantine_dir / f"{manifest.document_id}.json",
                    manifest.to_dict(),
                )
        atomic_write_json(
            self.config.paths.work_dir / "registry" / "documents.json",
            [manifest.to_dict() for manifest in manifests],
        )
        return results

    def _distill_report(
        self, service: DistillationService, document: NormalizedDocument
    ) -> Dict[str, Any]:
        cache_key = self._distillation_cache_key(document)
        path = (
            self.config.paths.work_dir
            / "per-report"
            / f"{document.document_id}.json"
        )
        if self.config.pipeline.reuse_cached_results and path.is_file():
            cached = load_json(path)
            if (
                cached.get("content_hash") == document.content_hash
                and (
                    cached.get("distillation_cache_key") == cache_key
                    or self._can_migrate_legacy_report_cache(cached)
                )
            ):
                validate_file(
                    cached["profile"],
                    self.config.paths.schemas_dir / "report-profile.schema.json",
                )
                validate_file(
                    cached["methods"],
                    self.config.paths.schemas_dir / "method-cards.schema.json",
                )
                if cached.get("distillation_cache_key") != cache_key:
                    cached["distillation_cache_key"] = cache_key
                    cached["report_cache_contract"] = (
                        "report-distillation/v4"
                    )
                    atomic_write_json(path, cached)
                result = dict(cached)
                result["llm_calls"] = [
                    {**record, "cache_hit": True}
                    for record in cached["llm_calls"]
                ]
                return result
        profile, methods, calls = service.extract_report(
            document, cache_key=cache_key
        )
        bundle = {
            "bundle_version": "1.0",
            "document_id": document.document_id,
            "content_hash": document.content_hash,
            "distillation_cache_key": cache_key,
            "report_cache_contract": "report-distillation/v4",
            "profile": profile,
            "methods": methods,
            "llm_calls": calls,
        }
        atomic_write_json(path, bundle)
        return bundle

    def _distillation_cache_key(self, document: NormalizedDocument) -> str:
        prompt_text = "\n".join(
            (
                distillation_prompts.REPORT_PROFILE_SYSTEM,
                distillation_prompts.METHOD_CARD_SYSTEM,
            )
        )
        report_schema_names = (
            "report-profile.schema.json",
            "method-cards.schema.json",
        )
        schema_hashes = {
            name: sha256_file(self.config.paths.schemas_dir / name)
            for name in report_schema_names
        }
        identity = {
            "cache_contract": "report-distillation/v4",
            "document_content_hash": document.content_hash,
            "normalized_schema_version": document.schema_version,
            "normalized_parser_contract": document.parser_contract,
            "normalized_document_hash": sha256_bytes(
                canonical_json_bytes(document.to_dict())
            ),
            "llm_provider": self.config.llm.provider,
            "llm_model": str(
                getattr(self.llm, "model", type(self.llm).__name__)
            ),
            "max_document_chars_per_call": (
                self.config.pipeline.max_document_chars_per_call
            ),
            "prompt_hash": sha256_bytes(prompt_text.encode("utf-8")),
            "schema_hashes": schema_hashes,
        }
        return sha256_bytes(canonical_json_bytes(identity))

    def _can_migrate_legacy_report_cache(
        self, cached: Dict[str, Any]
    ) -> bool:
        if (
            cached.get("report_cache_contract") is not None
            or not cached.get("distillation_cache_key")
        ):
            return False
        calls = cached.get("llm_calls")
        if not isinstance(calls, list) or not calls:
            return False
        expected_model = str(
            getattr(self.llm, "model", type(self.llm).__name__)
        )
        allowed_operations = {
            "extract_report_profile",
            "extract_method_cards",
        }
        return all(
            isinstance(record, dict)
            and record.get("model") == expected_model
            and record.get("operation") in allowed_operations
            for record in calls
        )


def build_llm_client(config: AppConfig) -> LLMClient:
    if config.llm.provider == "mock":
        return MockLLMClient()
    if config.llm.provider == "openai_compatible":
        return OpenAICompatibleChatClient(config.llm)
    raise DistillerError(f"Unsupported LLM provider: {config.llm.provider}")


def _normalized_from_dict(value: Dict[str, Any]) -> NormalizedDocument:
    return NormalizedDocument(
        schema_version=value["schema_version"],
        document_id=value["document_id"],
        content_hash=value["content_hash"],
        title=value["title"],
        text=value["text"],
        spans=[
            Span(
                span_id=item["span_id"],
                text=item["text"],
                page=item.get("page"),
                section_path=list(item.get("section_path", [])),
            )
            for item in value["spans"]
        ],
        parser=value["parser"],
        parser_contract=value["parser_contract"],
        toc_entries=[
            TocEntry(
                entry_id=item["entry_id"],
                level=int(item["level"]),
                title=item["title"],
                number=item.get("number"),
                page=item.get("page"),
                source_page=item.get("source_page"),
                extraction_method=item.get("extraction_method", "toc-text"),
                evidence_span_id=item.get("evidence_span_id"),
            )
            for item in value.get("toc_entries", [])
        ],
        visual_exhibits=[
            VisualExhibit(
                exhibit_id=item["exhibit_id"],
                page=item.get("page"),
                exhibit_type=item["exhibit_type"],
                title=item["title"],
                caption=item["caption"],
                source=item.get("source"),
                data_text=list(item.get("data_text", [])),
                numeric_tokens=list(item.get("numeric_tokens", [])),
                image_count=int(item.get("image_count", 0)),
                drawing_count=int(item.get("drawing_count", 0)),
                catalog_only=bool(item.get("catalog_only", False)),
                extraction_method=item.get(
                    "extraction_method", "caption-heuristic"
                ),
                confidence=float(item.get("confidence", 0.0)),
                evidence_span_ids=list(item.get("evidence_span_ids", [])),
            )
            for item in value.get("visual_exhibits", [])
        ],
        warnings=list(value.get("warnings", [])),
    )
