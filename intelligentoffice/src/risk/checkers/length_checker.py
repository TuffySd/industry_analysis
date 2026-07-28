"""Length Checker - Validate content length limits."""

from typing import Any, Optional
from src.risk.checkers.base import BaseChecker
from src.risk.schema import RiskCheckResult, RiskLevel, RiskCategory
from src.app.config import settings


class LengthChecker(BaseChecker):
    """Checker for content length limits.
    
    Validates that content does not exceed maximum allowed length.
    """
    
    def __init__(
        self,
        max_length: Optional[int] = None,
        min_length: int = 1,
        enabled: bool = True
    ):
        """Initialize the length checker.
        
        Args:
            max_length: Maximum allowed content length (default from settings)
            min_length: Minimum required content length
            enabled: Whether this checker is enabled
        """
        super().__init__(enabled=enabled)
        self.max_length = max_length or settings.RISK_MAX_INPUT_LENGTH
        self.min_length = min_length
    
    async def check(
        self,
        content: str,
        context: Optional[dict[str, Any]] = None
    ) -> RiskCheckResult:
        """Check content length.
        
        Args:
            content: The content to check
            context: Additional context (not used by this checker)
            
        Returns:
            RiskCheckResult with block action if length limit exceeded
        """
        if not self.enabled:
            return RiskCheckResult.allow()
        
        if content is None:
            content = ""
        
        content_length = len(content)
        # Check minimum length
        if content_length < self.min_length:
            return RiskCheckResult.block(
                message=f"Content too short. Minimum length is {self.min_length} character(s).",
                category=RiskCategory.LENGTH,
                level=RiskLevel.MEDIUM,
                details={
                    "actual_length": content_length,
                    "min_length": self.min_length,
                    "violation": "too_short"
                }
            )
        # Check maximum length
        if content_length > self.max_length:
            return RiskCheckResult.block(
                message=f"Content too long. Maximum length is {self.max_length} characters. Your message has {content_length} characters.",
                category=RiskCategory.LENGTH,
                level=RiskLevel.MEDIUM,
                details={
                    "actual_length": content_length,
                    "max_length": self.max_length,
                    "violation": "too_long"
                }
            )
        
        return RiskCheckResult.allow(
            message=f"Content length OK, {content_length} characters)"
        )
    
    def get_limits(self) -> dict[str, int]:
        """Get current length limits."""
        return {
            "min_length": self.min_length,
            "max_length": self.max_length
        }
