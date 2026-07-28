# """Rate Limiter - Redis-based rate limiting for user requests."""

# import time
# from typing import Any, Optional
# from src.risk.checkers.base import BaseChecker
# from src.risk.schema import RiskCheckResult, RiskAction, RiskLevel, RiskCategory, RateLimitInfo
# from src.risk.config import DEFAULT_RATE_LIMITS
# from src.app.config import settings
# from src.dao.redis_client import redis_client


# class RateLimiter(BaseChecker):
#     """Redis-based rate limiter using token bucket algorithm.
    
#     Implements per-user rate limiting with configurable tiers.
#     """
    
#     # Redis key prefix for rate limiting
#     KEY_PREFIX = "risk:rate"
    
#     def __init__(
#         self,
#         rate_limits: Optional[dict[str, int]] = None,
#         enabled: bool = True
#     ):
#         """Initialize the rate limiter.
        
#         Args:
#             rate_limits: Dict mapping tiers to requests per minute
#             enabled: Whether this checker is enabled
#         """
#         super().__init__(enabled=enabled)
#         self.rate_limits = rate_limits or DEFAULT_RATE_LIMITS
    
#     def _get_redis_key(self, user_id: str, tier: str) -> str:
#         """Generate Redis key for rate limit tracking.
        
#         Args:
#             user_id: User identifier
#             tier: User tier (guest, user, vip)
            
#         Returns:
#             Redis key string
#         """
#         return f"{self.KEY_PREFIX}:{user_id}:{tier}"
    
#     def _get_limit_for_tier(self, tier: str) -> int:
#         """Get rate limit for a tier.
        
#         Args:
#             tier: User tier
            
#         Returns:
#             Maximum requests per minute
#         """
#         return self.rate_limits.get(tier, self.rate_limits.get("user", 60))
    
#     async def _get_user_tier(
#         self,
#         user_id: str,
#         context: Optional[dict[str, Any]] = None
#     ) -> str:
#         """Determine user tier.
        
#         Args:
#             user_id: User identifier
#             context: Additional context that may contain tier info
            
#         Returns:
#             User tier string (guest, user, vip)
#         """
#         # Check if tier is provided in context
#         if context and "tier" in context:
#             return context["tier"]
        
#         # If no user_id or anonymous, return guest tier
#         if not user_id or user_id == "anonymous":
#             return "guest"
        
#         # Check for VIP status (could be from database lookup in future)
#         # For now, default to regular user
#         return "user"
    
#     async def check_rate_limit(
#         self,
#         user_id: str,
#         tier: Optional[str] = None,
#         context: Optional[dict[str, Any]] = None
#     ) -> RateLimitInfo:
#         """Check rate limit for a user.
        
#         Args:
#             user_id: User identifier
#             tier: User tier (if None, will be determined automatically)
#             context: Additional context
            
#         Returns:
#             RateLimitInfo with current rate limit status
#         """
#         if tier is None:
#             tier = await self._get_user_tier(user_id, context)
        
#         limit = self._get_limit_for_tier(tier)
#         key = self._get_redis_key(user_id, tier)
        
#         current_time = time.time()
#         window_start = int(current_time / 60) * 60  # Start of current minute
#         window_end = window_start + 60  # End of current minute
        
#         # Get current count
#         try:
#             current = await redis_client.get(key)
#             if current is None:
#                 current = 0
#                 # Set initial count with expiry at end of minute
#                 await redis_client.set(key, 1, expire=60)
#                 remaining = limit - 1
#             else:
#                 current = int(current)
#                 if current >= limit:
#                     remaining = 0
#                 else:
#                     # Increment counter
#                     await redis_client.set(key, current + 1, expire=60)
#                     remaining = limit - current - 1
#         except Exception as e:
#             # If Redis is unavailable, allow the request but log
#             print(f"Rate limiter Redis error: {e}")
#             remaining = limit
        
#         return RateLimitInfo(
#             user_id=user_id,
#             tier=tier,
#             limit=limit,
#             remaining=remaining,
#             reset_at=window_end
#         )
    
#     async def check(
#         self,
#         content: str,
#         context: Optional[dict[str, Any]] = None
#     ) -> RiskCheckResult:
#         """Check rate limit.
        
#         Args:
#             content: The content (not used by this checker)
#             context: Must contain 'user_id' for rate limiting
            
#         Returns:
#             RiskCheckResult with block action if rate limit exceeded
#         """
#         if not self.enabled:
#             return RiskCheckResult.allow()
        
#         # Get user_id from context
#         user_id = context.get("user_id", "anonymous") if context else "anonymous"
#         tier = context.get("tier") if context else None
        
#         rate_info = await self.check_rate_limit(user_id, tier, context)
        
#         if rate_info.remaining <= 0:
#             retry_after = int(rate_info.reset_at - time.time())
#             return RiskCheckResult.block(
#                 message=f"Rate limit exceeded. Please try again in {retry_after} seconds.",
#                 category=RiskCategory.RATE_LIMIT,
#                 level=RiskLevel.MEDIUM,
#                 details={
#                     "tier": rate_info.tier,
#                     "limit": rate_info.limit,
#                     "retry_after": retry_after,
#                     "reset_at": rate_info.reset_at
#                 }
#             )
        
#         return RiskCheckResult.allow(
#             message=f"Rate limit OK ({rate_info.remaining}/{rate_info.limit} remaining)"
#         )
    
#     async def reset(self, user_id: str, tier: Optional[str] = None) -> bool:
#         """Reset rate limit for a user.
        
#         Args:
#             user_id: User identifier
#             tier: User tier (if None, resets all tiers)
            
#         Returns:
#             True if reset successful
#         """
#         try:
#             if tier:
#                 key = self._get_redis_key(user_id, tier)
#                 await redis_client.delete(key)
#             else:
#                 # Delete all tier keys for this user
#                 for t in self.rate_limits.keys():
#                     key = self._get_redis_key(user_id, t)
#                     await redis_client.delete(key)
#             return True
#         except Exception as e:
#             print(f"Rate limiter reset error: {e}")
#             return False
    
#     def get_limits(self) -> dict[str, int]:
#         """Get current rate limits per tier."""
#         return self.rate_limits.copy()
