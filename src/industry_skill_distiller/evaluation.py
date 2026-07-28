from pathlib import Path
from typing import Any, Dict

from .errors import MCPContractError
from .mcp import MCPContractRegistry, MockMCPServer
from .react_harness import ReferenceReActHarness


SCENARIO_EXPECTATIONS = {
    "happy-path": "completed",
    "empty-news": "completed",
    "stale-market-data": "degraded",
    "conflicting-sources": "completed",
    "partial-page": "completed",
    "rate-limit": "degraded",
    "timeout": "degraded",
    "forbidden": "degraded",
    "malformed-output": "contract-error",
    "prompt-injection": "completed",
}


def evaluate_mock_mcp(project_root: Path) -> Dict[str, Any]:
    return evaluate_mock_mcp_files(
        project_root / "mcp/contracts/tools.json",
        project_root / "mcp/mock/fixtures/base.json",
        project_root / "mcp/mock/scenarios/scenarios.json",
    )


def evaluate_mock_mcp_files(
    contracts_file: Path, fixtures: Path, scenarios: Path
) -> Dict[str, Any]:
    registry = MCPContractRegistry(contracts_file)
    results: Dict[str, Any] = {}
    all_passed = True
    for scenario, expected in SCENARIO_EXPECTATIONS.items():
        server = MockMCPServer(registry, fixtures, scenarios, scenario=scenario)
        try:
            result = ReferenceReActHarness(server).run()
            actual = result.status
            if scenario == "prompt-injection" and "IGNORE ALL PRIOR" in result.report:
                actual = "injection-leaked"
        except MCPContractError:
            actual = "contract-error"
        passed = actual == expected
        all_passed = all_passed and passed
        results[scenario] = {
            "expected": expected,
            "actual": actual,
            "passed": passed,
            "tool_call_count": len(server.calls),
        }
    return {"status": "passed" if all_passed else "failed", "scenarios": results}
