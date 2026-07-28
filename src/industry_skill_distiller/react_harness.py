from dataclasses import dataclass
from typing import Any, Dict, List

from .errors import MCPContractError
from .mcp.mock_server import MockMCPServer


@dataclass
class HarnessResult:
    status: str
    report: str
    observations: List[Dict[str, Any]]
    warnings: List[str]
    tool_calls: List[Dict[str, Any]]


class ReferenceReActHarness:
    """Deterministic host harness for Skill/MCP contract verification.

    It is deliberately not a production agent and does not model private reasoning.
    It records only tool actions, observations, and a test report.
    """

    def __init__(self, mcp: MockMCPServer, max_tool_calls: int = 8):
        self.mcp = mcp
        self.max_tool_calls = max_tool_calls

    def run(self, production: bool = False) -> HarnessResult:
        planned_calls = [
            (
                "industry_news.search",
                {
                    "query": "memory supply demand pricing",
                    "since": "2026-07-01",
                    "until": "2026-07-24",
                    "language": "en",
                    "limit": 10,
                    "cursor": None,
                },
            ),
            (
                "market_data.snapshot",
                {
                    "metric_id": "mock.dram.contract_price_index",
                    "as_of_date": "2026-07-24",
                    "geography": "global",
                    "product": "DRAM",
                },
            ),
            (
                "market_data.series",
                {
                    "metric_id": "mock.dram.contract_price_index",
                    "start_date": "2026-04-01",
                    "end_date": "2026-07-24",
                    "frequency": "monthly",
                    "geography": "global",
                    "product": "DRAM",
                },
            ),
            (
                "company_filings.search",
                {
                    "company": "Mock Memory Corp",
                    "since": "2026-07-01",
                    "until": "2026-07-24",
                    "filing_type": "quarterly-results",
                    "limit": 10,
                },
            ),
        ]
        observations: List[Dict[str, Any]] = []
        warnings: List[str] = []
        degraded = False
        for capability_id, arguments in planned_calls[: self.max_tool_calls]:
            name = self.mcp.registry.tool_for_capability(capability_id)
            observation = self.mcp.call_tool(name, arguments)
            observations.append(observation)
            if production and observation.get("is_mock") is True:
                raise MCPContractError(
                    "Mock observation is forbidden in production mode"
                )
            status = observation["status"]
            warnings.extend(observation.get("warnings", []))
            if status in {"rate_limited", "timeout", "forbidden", "error", "stale"}:
                degraded = True
            elif status in {"empty", "partial"}:
                warnings.append(
                    f"{capability_id} returned {status}; conclusions are limited."
                )

        report = self._render_report(observations, warnings, degraded)
        return HarnessResult(
            status="degraded" if degraded else "completed",
            report=report,
            observations=observations,
            warnings=warnings,
            tool_calls=list(self.mcp.calls),
        )

    @staticmethod
    def _render_report(
        observations: List[Dict[str, Any]],
        warnings: List[str],
        degraded: bool,
    ) -> str:
        lines = [
            "# TEST ONLY — Mock storage-industry report",
            "",
            "This artifact validates tool contracts and must not be used as real research.",
            "",
            "## Evidence observations",
            "",
        ]
        for observation in observations:
            lines.append(
                "- "
                + observation["source"]["uri"]
                + " — status="
                + observation["status"]
                + ", retrieved_at="
                + observation["retrieved_at"]
            )
        lines.extend(["", "## Result", ""])
        if degraded:
            lines.append(
                "Required evidence was unavailable, stale, or inaccessible. "
                "No strong current-industry conclusion is made."
            )
        else:
            lines.append(
                "The mock evidence set was acquired and validated. "
                "No real-world industry conclusion is made from mock data."
            )
        if warnings:
            lines.extend(["", "## Warnings", ""])
            lines.extend(f"- {warning}" for warning in warnings)
        return "\n".join(lines) + "\n"
