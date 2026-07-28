import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict
from urllib.parse import urlparse

from .errors import ConfigurationError
from .util import load_json


@dataclass(frozen=True)
class PathsConfig:
    project_root: Path
    reports_dir: Path
    work_dir: Path
    runs_dir: Path
    dist_dir: Path
    schemas_dir: Path
    mcp_contracts_file: Path
    mcp_bindings_file: Path


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    base_url_env: str
    api_key_env: str
    model_env: str
    allowed_base_url_hosts: tuple
    timeout_seconds: int
    max_retries: int
    temperature: float
    max_output_tokens: int

    def resolve_secret_values(self) -> Dict[str, str]:
        if self.provider == "mock":
            return {"base_url": "", "api_key": "", "model": "mock-llm"}
        values = {
            "base_url": os.environ.get(self.base_url_env, "").strip(),
            "api_key": os.environ.get(self.api_key_env, "").strip(),
            "model": os.environ.get(self.model_env, "").strip(),
        }
        missing = [key for key, value in values.items() if not value]
        if missing:
            names = {
                "base_url": self.base_url_env,
                "api_key": self.api_key_env,
                "model": self.model_env,
            }
            raise ConfigurationError(
                "Missing LLM environment variables: "
                + ", ".join(names[key] for key in missing)
            )
        parsed = urlparse(values["base_url"])
        if parsed.scheme != "https" or not parsed.hostname:
            raise ConfigurationError(
                "LLM base URL must be an absolute HTTPS URL"
            )
        if (
            self.allowed_base_url_hosts
            and parsed.hostname not in self.allowed_base_url_hosts
        ):
            raise ConfigurationError(
                "LLM base URL host is not in allowed_base_url_hosts"
            )
        return values


@dataclass(frozen=True)
class PipelineOptions:
    minimum_report_count: int
    max_document_chars_per_call: int
    reuse_cached_results: bool
    require_human_review: bool
    profile: str


@dataclass(frozen=True)
class SkillConfig:
    name: str
    description: str


@dataclass(frozen=True)
class AppConfig:
    contract_version: str
    source_path: Path
    paths: PathsConfig
    llm: LLMConfig
    pipeline: PipelineOptions
    skill: SkillConfig


def _required(mapping: Dict[str, Any], key: str, context: str) -> Any:
    if key not in mapping:
        raise ConfigurationError(f"Missing {context}.{key}")
    return mapping[key]


def load_config(path: Path) -> AppConfig:
    source_path = path.resolve()
    data = load_json(source_path)
    if not isinstance(data, dict):
        raise ConfigurationError("Configuration root must be an object")

    config_dir = source_path.parent
    project_root_raw = Path(str(_required(data, "project_root", "config")))
    project_root = (
        project_root_raw
        if project_root_raw.is_absolute()
        else (config_dir / project_root_raw)
    ).resolve()

    raw_paths = _required(data, "paths", "config")

    def resolve_path(key: str) -> Path:
        raw = Path(str(_required(raw_paths, key, "paths")))
        return raw.resolve() if raw.is_absolute() else (project_root / raw).resolve()

    paths = PathsConfig(
        project_root=project_root,
        reports_dir=resolve_path("reports_dir"),
        work_dir=resolve_path("work_dir"),
        runs_dir=resolve_path("runs_dir"),
        dist_dir=resolve_path("dist_dir"),
        schemas_dir=resolve_path("schemas_dir"),
        mcp_contracts_file=resolve_path("mcp_contracts_file"),
        mcp_bindings_file=resolve_path("mcp_bindings_file"),
    )

    raw_llm = _required(data, "llm", "config")
    llm = LLMConfig(
        provider=str(_required(raw_llm, "provider", "llm")),
        base_url_env=str(_required(raw_llm, "base_url_env", "llm")),
        api_key_env=str(_required(raw_llm, "api_key_env", "llm")),
        model_env=str(_required(raw_llm, "model_env", "llm")),
        allowed_base_url_hosts=tuple(
            str(item) for item in raw_llm.get("allowed_base_url_hosts", [])
        ),
        timeout_seconds=int(raw_llm.get("timeout_seconds", 120)),
        max_retries=int(raw_llm.get("max_retries", 3)),
        temperature=float(raw_llm.get("temperature", 0.1)),
        max_output_tokens=int(raw_llm.get("max_output_tokens", 8192)),
    )

    raw_pipeline = _required(data, "pipeline", "config")
    profile = str(raw_pipeline.get("profile", "portable-package"))
    if profile not in {"portable-package", "portable-single-file"}:
        raise ConfigurationError(f"Unsupported pipeline profile: {profile}")
    pipeline = PipelineOptions(
        minimum_report_count=int(raw_pipeline.get("minimum_report_count", 1)),
        max_document_chars_per_call=int(
            raw_pipeline.get("max_document_chars_per_call", 60000)
        ),
        reuse_cached_results=bool(raw_pipeline.get("reuse_cached_results", True)),
        require_human_review=bool(raw_pipeline.get("require_human_review", False)),
        profile=profile,
    )

    raw_skill = _required(data, "skill", "config")
    skill = SkillConfig(
        name=str(_required(raw_skill, "name", "skill")),
        description=str(_required(raw_skill, "description", "skill")),
    )
    if not skill.name or any(
        character not in "abcdefghijklmnopqrstuvwxyz0123456789-"
        for character in skill.name
    ):
        raise ConfigurationError(
            "skill.name must contain lowercase letters, digits, and hyphens only"
        )

    return AppConfig(
        contract_version=str(data.get("contract_version", "1.0")),
        source_path=source_path,
        paths=paths,
        llm=llm,
        pipeline=pipeline,
        skill=skill,
    )


def ensure_runtime_directories(config: AppConfig) -> None:
    for path in (
        config.paths.reports_dir,
        config.paths.work_dir,
        config.paths.runs_dir,
        config.paths.dist_dir.parent,
    ):
        path.mkdir(parents=True, exist_ok=True)

    resolved = [
        config.paths.reports_dir.resolve(),
        config.paths.work_dir.resolve(),
        config.paths.runs_dir.resolve(),
        config.paths.dist_dir.resolve(),
    ]
    for index, left in enumerate(resolved):
        for right in resolved[index + 1 :]:
            if left == right:
                raise ConfigurationError(f"Runtime paths must be distinct: {left}")
            if left in right.parents or right in left.parents:
                raise ConfigurationError(
                    f"Runtime paths must not contain each other: {left}, {right}"
                )
