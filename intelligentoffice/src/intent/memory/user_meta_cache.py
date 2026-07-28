"""用户元信息缓存。

当前缓存 employee_no（即 users.username，ESF 接口用作 u_id）。每轮请求都查 DB
解析 employee_no 是纯额外 IO；employee_no 在用户登录期间不变，适合 Redis 缓存。

Key 形如 `user_meta:employee_no:{user_id}`，TTL 24h（sliding：每次读到都续期）。
Redis 不可达时静默回退到调用方（即 caller 自己查 DB 并不缓存），不阻塞主流程。
"""
from __future__ import annotations

import asyncio
import logging
from typing import Optional

from src.app.config import settings
from src.dao.redis_client import redis_client as _redis

logger = logging.getLogger(__name__)


_KEY_PREFIX = "user_meta:employee_no"
_DEFAULT_TTL_SECONDS = getattr(settings, "STM_REDIS_TTL_SECONDS", 24 * 3600)
_REDIS_OP_TIMEOUT = 0.5


def _redis_key(user_id: str) -> str:
    return f"{_KEY_PREFIX}:{user_id}"


async def get_cached_employee_no(user_id: str) -> Optional[str]:
    """读缓存。Redis 不可达 / key 不存在 → 返回 None。

    命中时 sliding：刷新 TTL 让活跃用户保持高命中率。
    """
    client = _redis.client
    if client is None:
        return None
    try:
        key = _redis_key(user_id)
        raw = await asyncio.wait_for(client.get(key), timeout=_REDIS_OP_TIMEOUT)
        if not raw:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        # sliding TTL：忽略 expire 失败（不影响主路径）
        try:
            await asyncio.wait_for(
                client.expire(key, _DEFAULT_TTL_SECONDS), timeout=_REDIS_OP_TIMEOUT
            )
        except Exception:
            pass
        return raw
    except Exception as exc:
        logger.warning(
            "[UserMetaCache] get_cached_employee_no(%s) failed: %s", user_id, exc
        )
        return None


async def set_cached_employee_no(
    user_id: str, employee_no: str, ttl_seconds: int = _DEFAULT_TTL_SECONDS
) -> None:
    """写缓存。Redis 不可达 → 静默忽略（不阻塞主流程）。"""
    client = _redis.client
    if client is None or not employee_no:
        return
    try:
        await asyncio.wait_for(
            client.setex(_redis_key(user_id), ttl_seconds, employee_no),
            timeout=_REDIS_OP_TIMEOUT,
        )
    except Exception as exc:
        logger.warning(
            "[UserMetaCache] set_cached_employee_no(%s) failed: %s", user_id, exc
        )
