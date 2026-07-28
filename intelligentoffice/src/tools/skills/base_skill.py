from abc import ABC, abstractmethod
from typing import Any, Dict


class Skill(ABC):
    """Base class for all skills."""

    def __init__(self, name: str, description: str):
        self.name = name
        self.description = description

    @abstractmethod
    async def perform(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """Perform the skill with given context."""
        pass

    def get_info(self) -> Dict[str, str]:
        """Get skill information."""
        return {
            "name": self.name,
            "description": self.description,
        }