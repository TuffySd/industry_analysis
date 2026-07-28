from pathlib import Path
from typing import Dict

from ..errors import MCPContractError
from ..util import load_json
from .contracts import MCPContractRegistry


class CapabilityBindings:
    def __init__(self, path: Path, registry: MCPContractRegistry):
        value = load_json(path)
        raw = value.get("bindings") if isinstance(value, dict) else None
        if not isinstance(raw, dict):
            raise MCPContractError("MCP bindings file must contain a bindings object")
        self.binding_version = str(value.get("binding_version", "unknown"))
        self.environment = str(value.get("environment", "unknown"))
        self._bindings: Dict[str, str] = {
            str(capability): str(tool_name)
            for capability, tool_name in raw.items()
        }
        for capability, tool_name in self._bindings.items():
            contract_name = registry.tool_for_capability(capability)
            if contract_name != tool_name:
                raise MCPContractError(
                    f"Binding {capability} -> {tool_name} does not match "
                    f"contract tool {contract_name}"
                )

    def resolve(self, capability_id: str) -> str:
        try:
            return self._bindings[capability_id]
        except KeyError as exc:
            raise MCPContractError(
                f"Capability is not bound in this environment: {capability_id}"
            ) from exc

    def count(self) -> int:
        return len(self._bindings)

