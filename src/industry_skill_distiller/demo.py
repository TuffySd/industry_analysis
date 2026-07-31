import json
import zipfile
from pathlib import Path
from typing import Any, Dict

from .pipeline import DistillationPipeline
from .util import atomic_write_json


DEMO_PARAGRAPHS = [
    "存储行业周期需要联合观察供需、库存和价格，而不能只使用单一价格指标。",
    "需求分析区分智能手机、个人电脑、服务器和汽车应用，并使用位元增长统一容量口径。",
    "供给分析同时考察产能、稼动率、制程迁移、良率和资本开支纪律。",
    "库存下降后，现货价格通常先于合同价格变化，但短期现货上涨也可能来自补库存。",
    "只有当库存、价格和供给纪律相互验证时，周期拐点判断才具有较高置信度。",
    "价格改善向盈利传导时，需要拆分销量、ASP、产品结构、成本和良率。",
    "报告结论应保留需求不及预期、扩产超预期和技术替代等反向情景。",
]


def _create_minimal_docx(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    paragraphs = "".join(
        "<w:p><w:r><w:t>"
        + _xml_escape(paragraph)
        + "</w:t></w:r></w:p>"
        for paragraph in DEMO_PARAGRAPHS
    )
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/'
        'wordprocessingml/2006/main"><w:body>'
        + paragraphs
        + "</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", document_xml)


def _xml_escape(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def run_demo(workspace: Path, project_root: Path) -> Dict[str, Any]:
    workspace = workspace.resolve()
    project_root = project_root.resolve()
    reports = workspace / "reports"
    _create_minimal_docx(reports / "demo-storage-cycle-report.docx")
    config = {
        "contract_version": "1.0",
        "project_root": ".",
        "paths": {
            "reports_dir": "reports",
            "work_dir": "work",
            "runs_dir": "runs",
            "dist_dir": "dist/generate-storage-industry-report",
            "schemas_dir": str(project_root / "schemas"),
            "mcp_contracts_file": str(project_root / "mcp/contracts/tools.json"),
            "mcp_bindings_file": str(
                project_root / "config/mcp-bindings.mock.json"
            ),
            "standard_report_framework_file": str(
                project_root / "config/standard-industry-report-framework.json"
            ),
        },
        "llm": {
            "provider": "mock",
            "base_url_env": "UNUSED",
            "api_key_env": "UNUSED",
            "model_env": "UNUSED",
            "allowed_base_url_hosts": [],
            "timeout_seconds": 10,
            "max_retries": 0,
            "temperature": 0.0,
            "max_output_tokens": 4096,
        },
        "pipeline": {
            "minimum_report_count": 1,
            "max_document_chars_per_call": 60000,
            "reuse_cached_results": False,
            "require_human_review": False,
            "profile": "portable-package",
        },
        "skill": {
            "name": "generate-storage-industry-report",
            "description": (
                "Generate evidence-grounded storage-industry analysis reports "
                "using distilled methods and MCP tools for current information."
            ),
        },
    }
    config_path = workspace / "pipeline.demo.json"
    atomic_write_json(config_path, config)
    pipeline = DistillationPipeline.from_config_path(config_path)
    return pipeline.run(check_llm=True)
