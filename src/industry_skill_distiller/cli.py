import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

from .compile import validate_portable_skill
from .config import load_config
from .demo import run_demo
from .evaluation import evaluate_mock_mcp
from .mcp import MCPContractRegistry, MockMCPServer
from .pipeline import DistillationPipeline, build_llm_client
from .preflight import run_preflight


def _json_print(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="industry-skill",
        description="Distill storage-industry reports into a portable SKILL.md.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="Run the complete pipeline.")
    run_parser.add_argument("--config", type=Path, required=True)
    run_parser.add_argument(
        "--skip-health-check",
        action="store_true",
        help="Skip the live LLM health check; intended only for controlled debugging.",
    )
    blueprint_parser = subparsers.add_parser(
        "rebuild-blueprint",
        help=(
            "Rebuild the single standard report blueprint from cached "
            "profiles, method cards, and method library without re-extraction."
        ),
    )
    blueprint_parser.add_argument("--config", type=Path, required=True)
    blueprint_parser.add_argument(
        "--skip-health-check",
        action="store_true",
        help="Skip the live LLM health check; intended only for controlled debugging.",
    )

    preflight_parser = subparsers.add_parser(
        "preflight", help="Validate configuration and service contracts."
    )
    preflight_parser.add_argument("--config", type=Path, required=True)
    preflight_parser.add_argument("--skip-health-check", action="store_true")

    skill_parser = subparsers.add_parser(
        "validate-skill", help="Validate a compiled portable skill."
    )
    skill_parser.add_argument("--path", type=Path, required=True)

    mcp_parser = subparsers.add_parser(
        "validate-mcp", help="Run all deterministic Mock MCP scenarios."
    )
    mcp_parser.add_argument("--project-root", type=Path, default=Path.cwd())

    server_parser = subparsers.add_parser(
        "mock-mcp", help="Run the dependency-free Mock MCP stdio server."
    )
    server_parser.add_argument("--project-root", type=Path, default=Path.cwd())
    server_parser.add_argument("--scenario", default="happy-path")

    demo_parser = subparsers.add_parser(
        "demo", help="Run an isolated end-to-end demo with a synthetic DOCX."
    )
    demo_parser.add_argument("--workspace", type=Path, required=True)
    demo_parser.add_argument("--project-root", type=Path, default=Path.cwd())
    return parser


def main(argv: Optional[Sequence[str]] = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            pipeline = DistillationPipeline.from_config_path(args.config)
            _json_print(pipeline.run(check_llm=not args.skip_health_check))
        elif args.command == "rebuild-blueprint":
            pipeline = DistillationPipeline.from_config_path(args.config)
            _json_print(
                pipeline.rebuild_blueprint_from_cache(
                    check_llm=not args.skip_health_check
                )
            )
        elif args.command == "preflight":
            config = load_config(args.config)
            llm = build_llm_client(config)
            _json_print(
                run_preflight(
                    config, llm, check_llm=not args.skip_health_check
                )
            )
        elif args.command == "validate-skill":
            _json_print(validate_portable_skill(args.path.resolve()))
        elif args.command == "validate-mcp":
            result = evaluate_mock_mcp(args.project_root.resolve())
            _json_print(result)
            if result["status"] != "passed":
                raise SystemExit(1)
        elif args.command == "mock-mcp":
            root = args.project_root.resolve()
            registry = MCPContractRegistry(root / "mcp/contracts/tools.json")
            server = MockMCPServer(
                registry,
                root / "mcp/mock/fixtures/base.json",
                root / "mcp/mock/scenarios/scenarios.json",
                scenario=args.scenario,
            )
            server.serve_stdio()
        elif args.command == "demo":
            _json_print(
                run_demo(args.workspace, args.project_root.resolve())
            )
        else:
            parser.error(f"Unknown command: {args.command}")
    except SystemExit:
        raise
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)

