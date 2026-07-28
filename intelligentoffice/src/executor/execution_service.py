"""
Agent 执行服务

封装所有通用的业务逻辑：记忆管理、消息保存、查询改写等
"""
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from datetime import datetime
import uuid
import logging

from agentscope.message import Msg

from .execution_context import AgentExecutionContext
from .memory.memory_context import MemoryContext
from .memory.long_term_memory import FileBasedLongTermMemory
from .memory.query_rewrite import QueryRewriteService

logger = logging.getLogger(__name__)


@dataclass
class ChatMessage:
    """聊天消息实体"""
    id: str
    role: str
    content: str
    created_at: datetime = field(default_factory=datetime.now)


class AgentExecutionService:
    """
    Agent 执行服务
    封装所有通用的业务逻辑：记忆管理、消息保存、查询改写等
    """
    
    MEMORY_DIR = "./memory_data"
    
    def __init__(
        self,
        cache_service: Optional[Any] = None,
        query_rewrite_service: Optional[QueryRewriteService] = None,
    ):
        """
        初始化执行服务
        
        Args:
            cache_service: 缓存服务（可选）
            query_rewrite_service: 查询改写服务（可选）
        """
        self._cache_service = cache_service
        self._query_rewrite_service = query_rewrite_service
        self._memory_context_cache: Dict[str, MemoryContext] = {}
        self._conversation_cache: Dict[str, List[ChatMessage]] = {}
    
    def prepare_execution(
        self,
        session_id: str,
        user_id: str,
        content: str,
        file_ids: Optional[str] = None,
    ) -> AgentExecutionContext:
        """
        准备执行上下文（执行前的准备工作）
        
        Args:
            session_id: 会话 ID
            user_id: 用户 ID
            content: 用户输入内容
            file_ids: 文件 ID 列表
            
        Returns:
            准备好的执行上下文
        """
        message_id = str(uuid.uuid4())
        run_id = f"run_{session_id}_{message_id}"
        
        # 获取或创建记忆上下文
        memory_context = self.get_or_create_memory_context(session_id, user_id)
        
        # 查询改写
        rewritten_content = self._rewrite_query_with_context(content, memory_context)
        
        # 保存用户消息
        self._save_message(session_id, "user", content)
        
        # 添加到短期记忆
        if memory_context and memory_context.user_id:
            memory_context.add_short_term_message(
                Msg(name="user", content=rewritten_content, role="user")
            )
        
        # 构建执行上下文
        context = AgentExecutionContext.create(
            session_id=session_id,
            user_id=user_id,
            user_content=content,
        )
        context.run_id = run_id
        context.message_id = message_id
        context.rewritten_content = rewritten_content
        context.memory_context = memory_context
        context.file_ids = file_ids
        
        return context
    
    def complete_execution(
        self,
        context: AgentExecutionContext,
        assistant_response: str,
    ) -> None:
        """
        完成执行（执行后的收尾工作）
        
        Args:
            context: 执行上下文
            assistant_response: 助手回复内容
        """
        # 保存助手消息
        self._save_message(context.session_id, "assistant", assistant_response)
        
        # 添加到短期记忆
        if context.memory_context:
            context.memory_context.add_short_term_message(
                Msg(name="assistant", content=assistant_response, role="assistant")
            )
    
    def get_or_create_memory_context(
        self,
        session_id: str,
        user_id: str,
    ) -> Optional[MemoryContext]:
        """
        获取或创建记忆上下文
        
        Args:
            session_id: 会话 ID
            user_id: 用户 ID
            
        Returns:
            记忆上下文，如果用户 ID 为空则返回 None
        """
        if not user_id:
            return None
        
        cache_key = f"{session_id}:{user_id}"
        
        if cache_key in self._memory_context_cache:
            return self._memory_context_cache[cache_key]
        
        try:
            # 创建长期记忆
            long_term_memory = FileBasedLongTermMemory(
                user_id=user_id,
                agent_name="OneAgent",
                base_dir=self.MEMORY_DIR,
            )
            
            # 创建记忆上下文
            memory_context = MemoryContext(
                user_id=user_id,
                session_id=session_id,
                long_term_memory=long_term_memory,
            )
            
            self._memory_context_cache[cache_key] = memory_context
            return memory_context
            
        except Exception as e:
            logger.error(f"Failed to create memory context: {e}")
            return None
    
    def _rewrite_query_with_context(
        self,
        content: str,
        memory_context: Optional[MemoryContext],
    ) -> str:
        """
        查询改写（基于上下文）
        
        Args:
            content: 原始查询内容
            memory_context: 记忆上下文
            
        Returns:
            改写后的查询内容
        """
        if not memory_context or not self._query_rewrite_service:
            return content
        
        try:
            return self._query_rewrite_service.rewrite_query(content, memory_context)
        except Exception as e:
            logger.error(f"Query rewrite failed, using original: {e}")
            return content
    
    def _save_message(
        self,
        session_id: str,
        role: str,
        content: str,
    ) -> None:
        """
        保存消息到缓存
        
        Args:
            session_id: 会话 ID
            role: 消息角色
            content: 消息内容
        """
        try:
            if session_id not in self._conversation_cache:
                self._conversation_cache[session_id] = []
            
            message = ChatMessage(
                id=str(uuid.uuid4()),
                role=role,
                content=content,
            )
            self._conversation_cache[session_id].append(message)
            
            # 如果有外部缓存服务，也保存一份
            if self._cache_service:
                try:
                    self._cache_service.set(
                        self._get_session_key(session_id),
                        self._conversation_cache[session_id],
                    )
                except Exception as e:
                    logger.warning(f"Failed to save to cache service: {e}")
                    
        except Exception as e:
            logger.error(f"Failed to save message: {e}")
    
    def load_conversation_history(self, session_id: str) -> List[ChatMessage]:
        """
        加载会话历史
        
        Args:
            session_id: 会话 ID
            
        Returns:
            会话消息列表
        """
        # 先尝试从内存缓存加载
        if session_id in self._conversation_cache:
            return self._conversation_cache[session_id]
        
        # 尝试从外部缓存服务加载
        if self._cache_service:
            try:
                messages = self._cache_service.get(self._get_session_key(session_id))
                if messages:
                    return messages
            except Exception as e:
                logger.warning(f"Failed to load from cache service: {e}")
        
        return []
    
    def clear_conversation_history(self, session_id: str) -> None:
        """
        清除会话历史
        
        Args:
            session_id: 会话 ID
        """
        if session_id in self._conversation_cache:
            del self._conversation_cache[session_id]
        
        if self._cache_service:
            try:
                self._cache_service.delete(self._get_session_key(session_id))
            except Exception:
                pass
    
    def _get_session_key(self, session_id: str) -> str:
        """获取会话缓存键"""
        return f"chat:session:{session_id}"


# ========== 全局单例 ==========

_execution_service: Optional[AgentExecutionService] = None


def get_execution_service(
    cache_service: Optional[Any] = None,
    query_rewrite_service: Optional[QueryRewriteService] = None,
) -> AgentExecutionService:
    """获取全局执行服务实例"""
    global _execution_service
    if _execution_service is None:
        _execution_service = AgentExecutionService(cache_service, query_rewrite_service)
    return _execution_service
