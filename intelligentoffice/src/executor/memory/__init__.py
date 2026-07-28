"""
Memory 模块 - 记忆管理

核心组件:
- MemoryRecord: 记忆记录
- FileBasedLongTermMemory: 基于文件的长期记忆
- MemoryContext: 记忆上下文（整合短期记忆、长期记忆和用户标签）
- QueryRewriteService: 查询改写服务
- MemoryCompressionService: 记忆压缩服务
"""

from .memory_record import MemoryRecord
from .long_term_memory import FileBasedLongTermMemory
from .memory_context import MemoryContext
from .query_rewrite import QueryRewriteService
from .compression_service import MemoryCompressionService, get_compression_service

__all__ = [
    "MemoryRecord",
    "FileBasedLongTermMemory",
    "MemoryContext",
    "QueryRewriteService",
    "MemoryCompressionService",
    "get_compression_service",
]
