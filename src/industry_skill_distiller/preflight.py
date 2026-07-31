from pathlib import Path
from typing import Any, Dict

from .config import AppConfig, ensure_runtime_directories
from .llm.base import LLMClient
from .mcp import CapabilityBindings, MCPContractRegistry
from .schema import validate_file
from .util import load_json, scan_secrets


def run_preflight(
    config: AppConfig, llm: LLMClient, check_llm: bool = True
) -> Dict[str, Any]:
    ensure_runtime_directories(config)
    schema_files = sorted(config.paths.schemas_dir.glob("*.schema.json"))
    if not schema_files:
        raise ValueError(f"No schemas found in {config.paths.schemas_dir}")
    for path in schema_files:
        value = load_json(path)
        if not isinstance(value, dict) or value.get("type") != "object":
            raise ValueError(f"Schema root must be an object schema: {path}")
    framework = load_json(config.paths.standard_report_framework_file)
    if (
        not isinstance(framework, dict)
        or not framework.get("framework_id")
        or not framework.get("outline")
    ):
        raise ValueError(
            "Standard report framework must define framework_id and outline: "
            f"{config.paths.standard_report_framework_file}"
        )
    validate_file(
        framework,
        config.paths.schemas_dir / "standard-report-framework.schema.json",
    )

    contracts = MCPContractRegistry(config.paths.mcp_contracts_file)
    bindings = CapabilityBindings(config.paths.mcp_bindings_file, contracts)
    config_secret_findings = scan_secrets([config.source_path])
    if config_secret_findings:
        raise ValueError(
            "Plaintext secret-like value found in config: "
            + ", ".join(config_secret_findings)
        )
    health = (
        llm.health_check()
        if check_llm
        else {"status": "skipped", "provider": config.llm.provider}
    )
    return {
        "status": "passed",
        "schema_count": len(schema_files),
        "mcp_contract_version": contracts.contract_version,
        "mcp_tool_count": len(contracts.names()),
        "mcp_binding_version": bindings.binding_version,
        "mcp_binding_environment": bindings.environment,
        "mcp_binding_count": bindings.count(),
        "llm": health,
        "paths": {
            "reports_dir": str(config.paths.reports_dir),
            "work_dir": str(config.paths.work_dir),
            "runs_dir": str(config.paths.runs_dir),
            "dist_dir": str(config.paths.dist_dir),
            "standard_report_framework_file": str(
                config.paths.standard_report_framework_file
            ),
            "runtime_skill_dir": (
                str(config.deployment.target_dir)
                if config.deployment is not None
                else None
            ),
            "runtime_adapter_file": (
                str(config.deployment.adapter_file)
                if config.deployment is not None
                else None
            ),
        },
    }
