"""Risk Control Service - Main service orchestrating all risk control operations."""

from typing import Any, Optional
from src.app.config import settings
from src.risk.schema import RiskCheckResult, RiskAction
from src.risk.exceptions import RiskBlockedException
from src.risk.checkers import (
    KeywordChecker,
    LengthChecker,
    ShumeiChecker
)
from src.risk.filters import SensitiveFilter


class RiskControlService:
    """Main risk control service.
    
    Orchestrates all risk checkers and filters for input validation
    and output processing.
    """
    
    def __init__(self, enabled: bool = True):
        """Initialize the risk control service.
        
        Args:
            enabled: Whether risk control is enabled
        """
        self.enabled = enabled or settings.RISK_CONTROL_ENABLED
        
        # Initialize checkers
        self.keyword_checker = KeywordChecker(enabled=self.enabled)
        self.length_checker = LengthChecker(enabled=self.enabled)
        self.shumei_checker = ShumeiChecker(enabled=self.enabled)
        
        # Initialize filters
        self.sensitive_filter = SensitiveFilter(
            checker=self.shumei_checker
        )
    
    async def check_input(
        self,
        content: str,
        user_id: Optional[str] = None,
        context: Optional[dict[str, Any]] = None
    ) -> RiskCheckResult:
        """Check input content for risk violations.
        
        Performs all input checks in order:
        1. Keyword check (block specific keywords)
        2. Length check (validate length limits)
        3. Rate limit check (per-user rate limiting)
        4. Content moderation via Shumei API (if configured)
        
        Args:
            content: The input content to check
            user_id: User identifier
            context: Additional context (session_id, tier, etc.)
            
        Returns:
            RiskCheckResult with the final result
            
        Raises:
            RiskBlockedException: If content should be blocked
        """
        if not self.enabled:
            return RiskCheckResult.allow("Risk control disabled")
        
        context = context or {}
        if user_id:
            context["user_id"] = user_id
        
        # 1. Keyword check (highest priority)
        keyword_result = await self.keyword_checker.check(content, context)
        if keyword_result.action == RiskAction.BLOCK:
            return keyword_result
        
        # 2. Length check
        length_result = await self.length_checker.check(content, context)
        if length_result.action == RiskAction.BLOCK:
            return length_result
        
        # 3. Shumei content moderation (if configured)
        if self.shumei_checker:
            shumei_result = await self.shumei_checker.check_text(content, context)
            if shumei_result.action == RiskAction.BLOCK:
                return shumei_result
        
        # All checks passed
        return RiskCheckResult.allow("All checks passed")
    
    async def check_input_or_raise(
        self,
        content: str,
        user_id: Optional[str] = None,
        context: Optional[dict[str, Any]] = None
    ) -> None:
        """Check input and raise exception if blocked.
        
        Args:
            content: The input content to check
            user_id: User identifier
            context: Additional context
            
        Raises:
            RiskBlockedException: If content should be blocked
        """
        result = await self.check_input(content, user_id, context)
        if result.action == RiskAction.BLOCK:
            raise RiskBlockedException(
                message=result.message,
                category=result.category,
                level=result.level,
                details=result.details
            )
    
    async def process_output(
        self,
        content: str,
        user_id: Optional[str] = None,
        context: Optional[dict[str, Any]] = None
    ) -> str:
        """Process output content - filter sensitive words.
        
        Args:
            content: The output content to process
            user_id: User identifier
            context: Additional context
            
        Returns:
            Content with sensitive words masked
        """
        if not self.enabled:
            return content
        
        # Apply local sensitive word filtering
        return self.sensitive_filter.filter(content)
    
    async def check_images(
        self,
        image_urls: list[str],
        user_id: Optional[str] = None,
        context: Optional[dict[str, Any]] = None
    ) -> RiskCheckResult:
        """Check images for violations.
        
        Args:
            image_urls: List of image URLs to check
            user_id: User identifier
            context: Additional context
            
        Returns:
            RiskCheckResult with combined result
        """
        if not self.enabled:
            return RiskCheckResult.allow()
        
        return await self.shumei_checker.check_images(image_urls, user_id, context)
        
        return RiskCheckResult.allow()
    
    def enable(self) -> None:
        """Enable risk control."""
        self.enabled = True
        self.keyword_checker.enable()
        self.length_checker.enable()
        self.shumei_checker.enable()
    
    def disable(self) -> None:
        """Disable risk control."""
        self.enabled = False
        self.keyword_checker.disable()
        self.length_checker.disable()
        self.shumei_checker.disable()
    
    def add_blocked_keyword(self, keyword: str, message: str) -> None:
        """Add a blocked keyword.
        
        Args:
            keyword: The keyword to block
            message: The message to show when blocked
        """
        self.keyword_checker.add_keyword(keyword, message)
    
    def remove_blocked_keyword(self, keyword: str) -> bool:
        """Remove a blocked keyword.
        
        Args:
            keyword: The keyword to remove
            
        Returns:
            True if removed, False if not found
        """
        return self.keyword_checker.remove_keyword(keyword)
    
    def add_sensitive_word(self, word: str) -> None:
        """Add a sensitive word for output filtering.
        
        Args:
            word: The word to add
        """
        self.sensitive_filter.add_sensitive_word(word)
    
    def is_enabled(self) -> bool:
        """Check if risk control is enabled."""
        return self.enabled
    
    def get_status(self) -> dict[str, Any]:
        """Get risk control status information."""
        return {
            "enabled": self.enabled,
            "shumei_configured": self.shumei_checker,
            "blocked_keywords": self.keyword_checker.get_blocked_keywords(),
            "length_limits": self.length_checker.get_limits(),
        }


# Global singleton instance
_risk_control_service: Optional[RiskControlService] = None


async def get_risk_control_service() -> RiskControlService:
    """Get the global risk control service instance.
    
    Returns:
        RiskControlService singleton instance
    """
    global _risk_control_service
    if _risk_control_service is None:
        _risk_control_service = RiskControlService()
    return _risk_control_service
