from typing import Any, Callable, Dict, List

from ..errors import MCPContractError
from .contracts import MCPContractRegistry


ToolHandler = Callable[[Dict[str, Any]], Dict[str, Any]]


class ProductionMCPRouter:
    """Contract-enforcing boundary for future company data-source adapters.

    Upstream news, market-data, and filing clients register handlers here. The
    transport layer can expose this router through the company-approved MCP SDK.
    """

    def __init__(self, registry: MCPContractRegistry):
        self.registry = registry
        self._handlers: Dict[str, ToolHandler] = {}

    def register(self, tool_name: str, handler: ToolHandler) -> None:
        self.registry.tool(tool_name)
        if tool_name in self._handlers:
            raise MCPContractError(f"Handler already registered: {tool_name}")
        self._handlers[tool_name] = handler

    def list_tools(self) -> List[Dict[str, Any]]:
        return [
            tool
            for tool in self.registry.public_tools()
            if tool["name"] in self._handlers
        ]

    def call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        self.registry.validate_input(tool_name, arguments)
        handler = self._handlers.get(tool_name)
        if handler is None:
            raise MCPContractError(f"No production handler registered: {tool_name}")
        result = handler(arguments)
        if not isinstance(result, dict):
            raise MCPContractError(
                f"Production handler returned non-object: {tool_name}"
            )
        self.registry.validate_output(tool_name, result)
        if result.get("is_mock") is not False:
            raise MCPContractError(
                f"Production handler must return is_mock=false: {tool_name}"
            )
        return result

