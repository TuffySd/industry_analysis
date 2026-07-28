from pathlib import Path
from typing import Any, Dict, List

from ..errors import MCPContractError, SchemaValidationError
from ..schema import validate
from ..util import load_json


class MCPContractRegistry:
    def __init__(self, path: Path):
        self.path = path
        value = load_json(path)
        if not isinstance(value, dict) or not isinstance(value.get("tools"), list):
            raise MCPContractError("MCP contracts file must contain a tools array")
        self.contract_version = str(value.get("contract_version", "unknown"))
        self.protocol_version = str(value.get("protocol_version", "2025-11-25"))
        self._tools: Dict[str, Dict[str, Any]] = {}
        self._capabilities: Dict[str, str] = {}
        for tool in value["tools"]:
            if not isinstance(tool, dict):
                raise MCPContractError("Each tool contract must be an object")
            name = str(tool.get("name") or "")
            capability_id = str(tool.get("capability_id") or "")
            if not name or not capability_id:
                raise MCPContractError(
                    "Each tool contract requires name and capability_id"
                )
            if name in self._tools or capability_id in self._capabilities:
                raise MCPContractError(f"Duplicate MCP contract: {name}")
            self._tools[name] = tool
            self._capabilities[capability_id] = name

    def names(self) -> List[str]:
        return sorted(self._tools)

    def capability_ids(self) -> List[str]:
        return sorted(self._capabilities)

    def tool(self, name: str) -> Dict[str, Any]:
        try:
            return self._tools[name]
        except KeyError as exc:
            raise MCPContractError(f"Unknown MCP tool: {name}") from exc

    def tool_for_capability(self, capability_id: str) -> str:
        try:
            return self._capabilities[capability_id]
        except KeyError as exc:
            raise MCPContractError(
                f"Unbound MCP capability: {capability_id}"
            ) from exc

    def public_tools(self) -> List[Dict[str, Any]]:
        keys = {"name", "description", "inputSchema", "outputSchema", "annotations"}
        return [
            {key: value for key, value in self._tools[name].items() if key in keys}
            for name in self.names()
        ]

    def validate_input(self, name: str, arguments: Dict[str, Any]) -> None:
        try:
            validate(arguments, self.tool(name)["inputSchema"])
        except SchemaValidationError as exc:
            raise MCPContractError(f"{name} input contract failed: {exc}") from exc

    def validate_output(self, name: str, result: Dict[str, Any]) -> None:
        try:
            validate(result, self.tool(name)["outputSchema"])
        except SchemaValidationError as exc:
            raise MCPContractError(f"{name} output contract failed: {exc}") from exc
