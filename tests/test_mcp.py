import unittest
from pathlib import Path

from industry_skill_distiller.errors import MCPContractError
from industry_skill_distiller.evaluation import evaluate_mock_mcp
from industry_skill_distiller.mcp import (
    MCPContractRegistry,
    MockMCPServer,
    ProductionMCPRouter,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class MCPTests(unittest.TestCase):
    def setUp(self):
        self.registry = MCPContractRegistry(
            PROJECT_ROOT / "mcp/contracts/tools.json"
        )
        self.fixtures = PROJECT_ROOT / "mcp/mock/fixtures/base.json"
        self.scenarios = PROJECT_ROOT / "mcp/mock/scenarios/scenarios.json"

    def test_all_mock_scenarios_pass(self):
        result = evaluate_mock_mcp(PROJECT_ROOT)
        self.assertEqual(result["status"], "passed")

    def test_malformed_output_is_rejected_by_contract(self):
        server = MockMCPServer(
            self.registry,
            self.fixtures,
            self.scenarios,
            scenario="malformed-output",
        )
        with self.assertRaises(MCPContractError):
            server.call_tool(
                "industry_news_search",
                {
                    "query": "memory",
                    "since": "2026-07-01",
                    "until": "2026-07-24",
                },
            )

    def test_jsonrpc_lists_schema_defined_tools(self):
        server = MockMCPServer(
            self.registry, self.fixtures, self.scenarios, scenario="happy-path"
        )
        response = server.handle_jsonrpc(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        )
        names = {tool["name"] for tool in response["result"]["tools"]}
        self.assertIn("industry_news_search", names)
        self.assertIn("market_data_series", names)

    def test_calculator_rejects_code(self):
        server = MockMCPServer(
            self.registry, self.fixtures, self.scenarios, scenario="happy-path"
        )
        result = server.call_tool(
            "calculation_evaluate",
            {"expression": "__import__('os').system('echo unsafe')", "precision": 2},
        )
        self.assertEqual(result["status"], "error")

    def test_production_router_rejects_mock_observations(self):
        mock = MockMCPServer(
            self.registry, self.fixtures, self.scenarios, scenario="happy-path"
        )
        router = ProductionMCPRouter(self.registry)
        router.register(
            "industry_news_search",
            lambda arguments: mock.call_tool("industry_news_search", arguments),
        )
        with self.assertRaises(MCPContractError):
            router.call_tool(
                "industry_news_search",
                {
                    "query": "memory",
                    "since": "2026-07-01",
                    "until": "2026-07-24",
                },
            )


if __name__ == "__main__":
    unittest.main()
