import json
import traceback
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from .compile import SkillCompiler
from .config import AppConfig, load_config
from .distill import DistillationService
from .distill import prompts as distillation_prompts
from .evaluation import evaluate_mock_mcp_files
from .errors import DistillerError, ParseError
from .ingest import discover_reports, parse_document
from .llm import MockLLMClient, OpenAICompatibleChatClient
from .llm.base import LLMClient
from .models import NormalizedDocument, Span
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
            for document in normalized:
                bundle = self._distill_report(service, document)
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
            report_blueprints, blueprint_call = (
                service.synthesize_report_blueprints(
                    profiles,
                    library,
                    report_statistics,
                )
            )
            call_records.append(blueprint_call)
            atomic_write_json(
                self.config.paths.work_dir
                / "cross-report"
                / "report-blueprints.json",
                report_blueprints,
            )
            run_manifest["stages"]["distill"] = {
                "status": "passed",
                "method_card_count": sum(len(item["cards"]) for item in cards),
                "report_theme_count": len(report_blueprints["themes"]),
                "llm_call_count": len(call_records),
                "executed_llm_call_count": sum(
                    not bool(record.get("cache_hit"))
                    for record in call_records
                ),
                "cached_llm_call_count": sum(
                    bool(record.get("cache_hit"))
                    for record in call_records
                ),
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
                report_blueprints=report_blueprints,
            )
            run_manifest["stages"]["compile"] = {
                "status": "passed",
                "skill_manifest": skill_manifest,
            }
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
                if cached.get("content_hash") == manifest.content_hash:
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
                        "report-distillation/v3"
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
            "report_cache_contract": "report-distillation/v3",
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
            "cache_contract": "report-distillation/v3",
            "document_content_hash": document.content_hash,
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
        warnings=list(value.get("warnings", [])),
    )
