"""Keyword Checker - Block content containing specific keywords."""

import re
from typing import Any, Optional
from src.risk.checkers.base import BaseChecker
from src.risk.schema import RiskCheckResult, RiskLevel, RiskCategory


BLOCKED_KEYWORDS = {
    "大智慧": "涉及到大智慧相关的问题，请以官方公告为准",
    "湘财股份": "涉及到湘财股份相关的问题，请以官方公告为准",
}


class KeywordChecker(BaseChecker):
    """Checker for blocked keywords.
    
    Blocks content containing specific keywords with custom response messages.
    """
    
    def __init__(
        self,
        enabled: bool = True,
        blocked_keywords: Optional[dict[str, str]] = None,
        case_sensitive: bool = False
    ):
        """Initialize the keyword checker.
        
        Args:
            enabled: Whether this checker is enabled
            blocked_keywords: Dict mapping keywords to block messages
            case_sensitive: Whether keyword matching should be case sensitive
        """
        super().__init__(enabled=enabled)
        self.blocked_keywords = blocked_keywords or BLOCKED_KEYWORDS
        self.case_sensitive = case_sensitive
        
        # Pre-compile regex patterns for efficiency
        self._patterns: dict[str, re.Pattern] = {}
        for keyword in self.blocked_keywords.keys():
            flags = 0 if case_sensitive else re.IGNORECASE
            self._patterns[keyword] = re.compile(re.escape(keyword), flags)
    
    def add_keyword(self, keyword: str, message: str) -> None:
        """Add a new blocked keyword.
        
        Args:
            keyword: The keyword to block
            message: The message to show when blocked
        """
        self.blocked_keywords[keyword] = message
        flags = 0 if self.case_sensitive else re.IGNORECASE
        self._patterns[keyword] = re.compile(re.escape(keyword), flags)
    
    def remove_keyword(self, keyword: str) -> bool:
        """Remove a blocked keyword.
        
        Args:
            keyword: The keyword to remove
            
        Returns:
            True if keyword was removed, False if not found
        """
        if keyword in self.blocked_keywords:
            del self.blocked_keywords[keyword]
            del self._patterns[keyword]
            return True
        return False
    
    async def check(
        self,
        content: str,
        context: Optional[dict[str, Any]] = None
    ) -> RiskCheckResult:
        """Check content for blocked keywords.
        
        Args:
            content: The content to check
            context: Additional context (not used by this checker)
            
        Returns:
            RiskCheckResult with block action if keyword found
        """
        if not self.enabled:
            return RiskCheckResult.allow()
        
        if not content:
            return RiskCheckResult.allow()
        
        # Check each blocked keyword
        for keyword, message in self.blocked_keywords.items():
            pattern = self._patterns.get(keyword)
            if pattern and pattern.search(content):
                return RiskCheckResult.block(
                    message=message,
                    category=RiskCategory.KEYWORD,
                    level=RiskLevel.HIGH,
                    details={
                        "matched_keyword": keyword,
                        "pattern_matched": True
                    }
                )
        
        return RiskCheckResult.allow()
    
    def get_blocked_keywords(self) -> list[str]:
        """Get list of all blocked keywords."""
        return list(self.blocked_keywords.keys())
