"""
通用工具函数
"""

from __future__ import annotations

import asyncio
import time
from functools import wraps
from typing import Callable, Optional

from loguru import logger as _loguru_logger


def timing(func: Callable = None, *, logger_obj=None):
    """方法耗时计时装饰器，同时支持同步和异步函数

    用法:
        @timing
        def my_func():
            pass

        @timing(logger=my_logger)
        def my_func():
            pass
    """
    _logger = logger_obj or _loguru_logger

    def decorator(f: Callable) -> Callable:
        @wraps(f)
        def sync_wrapper(*args, **kwargs):
            start = time.perf_counter()
            result = f(*args, **kwargs)
            elapsed = (time.perf_counter() - start) * 1000
            _logger.info(f"[timing] {f.__qualname__} took {elapsed:.2f}ms")
            return result

        @wraps(f)
        async def async_wrapper(*args, **kwargs):
            start = time.perf_counter()
            result = await f(*args, **kwargs)
            elapsed = (time.perf_counter() - start) * 1000
            _logger.info(f"[timing] {f.__qualname__} took {elapsed:.2f}ms")
            return result

        return async_wrapper if asyncio.iscoroutinefunction(f) else sync_wrapper

    if func is not None:
        return decorator(func)
    return decorator


__all__ = ["timing"]