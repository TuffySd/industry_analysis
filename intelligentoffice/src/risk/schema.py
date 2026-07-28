"""
Risk Schema - Data models for risk management.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class RiskAction(str, Enum):
    """Actions to take based on risk check result."""
    ALLOW = "allow"       # Content is safe, allow through
    WARN = "warn"         # Content has minor issues, warn but allow
    BLOCK = "block"       # Content is unsafe, block with message
    FILTER = "filter"     # Content needs filtering before allowing


class RiskLevel(str, Enum):
    """Risk severity levels."""
    LOW = "low"           # Low risk, minor concerns
    MEDIUM = "medium"     # Medium risk, needs attention
    HIGH = "high"         # High risk, should block


class RiskCategory(str, Enum):
    """Categories of risk content."""
    KEYWORD = "keyword"           # Blocked keyword match
    LENGTH = "length"             # Length limit exceeded
    RATE_LIMIT = "rate_limit"     # Rate limit exceeded
    POLITICS = "politics"         # Political content
    SENSITIVE = "sensitive"       # General sensitive content
    ILLEGAL = "illegal"           # Illegal content, generally via api
    IMAGE = "image"               # Illegal Image content, generally via api
    OTHER = "other"               # Other violations

    def __str__(self) -> str:
        return self.value



@dataclass
class RiskCheckResult:
    """Result of a risk check operation.
    
    Attributes:
        passed: Whether the content passed the check
        action: The action to take (allow, warn, block, filter)
        message: Human-readable message about the result
        level: Risk severity level
        category: Category of the violation (if any)
        details: Additional details about the check result
        filtered_content: Content after filtering (if action is FILTER)
    """
    passed: bool
    action: RiskAction
    
    message: str = ""
    level: RiskLevel = RiskLevel.LOW
    category: Optional[RiskCategory] = None
    details: dict[str, Any] = field(default_factory=dict)
    filtered_content: Optional[str] = None
    
    @classmethod
    def allow(cls, message: str = "Content passed check") -> "RiskCheckResult":
        """Create an allow result."""
        return cls(
            passed=True,
            action=RiskAction.ALLOW,
            message=message,
        )
    
    @classmethod
    def block(
        cls,
        message: str,
        category: RiskCategory,
        level: RiskLevel = RiskLevel.HIGH,
        details: Optional[dict[str, Any]] = None
    ) -> "RiskCheckResult":
        """Create a block result."""
        return cls(
            passed=False,
            action=RiskAction.BLOCK,
            message=message,
            category=category,
            level=level,
            details=details or {}
        )
    
    @classmethod
    def warn(
        cls,
        message: str,
        category: RiskCategory,
        details: Optional[dict[str, Any]] = None
    ) -> "RiskCheckResult":
        """Create a warning result."""
        return cls(
            passed=True,
            action=RiskAction.WARN,
            message=message,
            category=category,
            level=RiskLevel.MEDIUM,
            details=details or {}
        )
    
    @classmethod
    def filter_content(
        cls,
        original: str,
        filtered: str,
        message: str = "Content filtered",
        category: RiskCategory = RiskCategory.SENSITIVE,
        details: Optional[dict[str, Any]] = None
    ) -> "RiskCheckResult":
        """Create a filter result."""
        return cls(
            passed=True,
            action=RiskAction.FILTER,
            message=message,
            level=RiskLevel.MEDIUM,
            category=category,
            details=details or {},
            filtered_content=filtered
        )


@dataclass
class RateLimitInfo:
    """Rate limit information for a user."""
    user_id: str
    tier: str                    # guest, user, vip
    limit: int                   # Maximum requests per minute
    remaining: int               # Remaining requests in current window
    reset_at: float              # Unix timestamp when the window resets
    
    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "tier": self.tier,
            "limit": self.limit,
            "remaining": self.remaining,
            "reset_at": self.reset_at
        }
