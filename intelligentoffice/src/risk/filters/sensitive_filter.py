"""Sensitive Filter - Mask sensitive words in output content."""

import re
from typing import Optional


# Default sensitive words to mask
DEFAULT_SENSITIVE_WORDS: list[str] = [
    # Add sensitive words here as needed
]


class SensitiveFilter:
    """Filter for masking sensitive words in content."""

    def __init__(
        self,
        checker: Optional[any] = None,
        sensitive_words: Optional[list[str]] = None,
        mask_char: str = "*"
    ):
        self.checker = checker
        self.sensitive_words = sensitive_words or DEFAULT_SENSITIVE_WORDS
        self.mask_char = mask_char
        
        # Build regex pattern
        self._pattern = self._build_pattern()
    
    def _build_pattern(self) -> Optional[re.Pattern]:
        """Build regex pattern from sensitive words."""
        if not self.sensitive_words:
            return None
        escaped = sorted(
            (re.escape(word) for word in self.sensitive_words),
            key=len,
            reverse=True
        )
        return re.compile("|".join(escaped), re.IGNORECASE)
    
    def _mask_word(self, word: str) -> str:
        """Mask a sensitive word."""
        length = len(word)
        if length <= 2:
            return self.mask_char * length
        # Show first and last char
        return word[0] + self.mask_char * (length - 2) + word[-1]
    
    def filter(self, content: str) -> str:
        """Filter and mask sensitive words in content."""
        if not content or not self._pattern:
            return content
        
        def replace_match(match: re.Match) -> str:
            return self._mask_word(match.group())
        
        return self._pattern.sub(replace_match, content)
    
    def add_sensitive_word(self, word: str) -> None:
        """Add a sensitive word."""
        if word not in self.sensitive_words:
            self.sensitive_words.append(word)
            self._pattern = self._build_pattern()
    
    def get_sensitive_words(self) -> list[str]:
        """Get all sensitive words."""
        return self.sensitive_words.copy()
        