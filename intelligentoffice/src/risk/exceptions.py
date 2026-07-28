"""Risk Control Exceptions - Custom exceptions for risk control operations."""

from typing import Optional
from src.risk.schema import RiskAction, RiskCategory, RiskLevel


class RiskControlException(Exception):
    """Base exception for risk control operations."""
    
    def __init__(
        self,
        message: str,
        action: RiskAction = RiskAction.BLOCK,
        level: RiskLevel = RiskLevel.HIGH,
        category: Optional[RiskCategory] = None,
        details: Optional[dict] = None
    ):
        self.message = message
        self.action = action
        self.level = level
        self.category = category
        self.details = details or {}
        super().__init__(self.message)


class RiskBlockedException(RiskControlException):
    """Raised when content is blocked by risk control."""
    
    def __init__(
        self,
        message: str,
        category: Optional[RiskCategory] = None,
        level: RiskLevel = RiskLevel.HIGH,
        details: Optional[dict] = None
    ):
        super().__init__(
            message=message,
            action=RiskAction.BLOCK,
            category=category,
            level=level,
            details=details
        )


class RiskWarningException(RiskControlException):
    """Raised when content triggers a warning but is allowed."""
    
    def __init__(
        self,
        message: str,
        category: Optional[RiskCategory] = None,
        level: RiskLevel = RiskLevel.MEDIUM,
        details: Optional[dict] = None
    ):
        super().__init__(
            message=message,
            action=RiskAction.WARN,
            category=category,
            level=level,
            details=details
        )


class RateLimitExceededException(RiskControlException):
    """Raised when rate limit is exceeded."""
    
    def __init__(
        self,
        message: str = "Rate limit exceeded. Please try again later.",
        retry_after: int = 60,
        details: Optional[dict] = None
    ):
        self.retry_after = retry_after
        super().__init__(
            message=message,
            action=RiskAction.BLOCK,
            category=RiskCategory.RATE_LIMIT,
            level=RiskLevel.MEDIUM,
            details=details or {"retry_after": retry_after}
        )


class RiskControlServiceException(Exception):
    """Raised when risk control service encounters an internal error."""
    
    def __init__(self, message: str, original_exception: Optional[Exception] = None):
        self.message = message
        self.original_exception = original_exception
        super().__init__(self.message)
