"""Base Checker Interface - Abstract base class for all risk checkers."""

from abc import ABC, abstractmethod
from typing import Any, Optional
from src.risk.schema import RiskCheckResult


class BaseChecker(ABC):
    """Abstract base class for risk checkers.
    
    All risk checkers must inherit from this class and implement
    the check() method.
    """
    
    def __init__(self, enabled: bool = True):
        """Initialize the checker.
        
        Args:
            enabled: Whether this checker is enabled
        """
        self.enabled = enabled
    
    @abstractmethod
    async def check(
        self,
        content: str,
        context: Optional[dict[str, Any]] = None
    ) -> RiskCheckResult:
        """Check content for risk violations.
        
        Args:
            content: The content to check
            context: Additional context (user_id, session_id, etc.)
            
        Returns:
            RiskCheckResult with the check result
        """
        pass
    
    def enable(self) -> None:
        """Enable this checker."""
        self.enabled = True
    
    def disable(self) -> None:
        """Disable this checker."""
        self.enabled = False
    
    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(enabled={self.enabled})"
