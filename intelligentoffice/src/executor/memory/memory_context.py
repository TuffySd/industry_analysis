"""
记忆上下文类

整合短期记忆、长期记忆和用户标签
"""
import logging
from typing import Dict, List, Optional

from agentscope.message import Msg
from agentscope.memory import InMemoryMemory

from .memory_record import MemoryRecord
from .long_term_memory import FileBasedLongTermMemory


logger = logging.getLogger(__name__)


class MemoryContext:
    """
    记忆上下文类
    整合短期记忆、长期记忆和用户标签
    """
    
    def __init__(
        self,
        user_id: str,
        session_id: str,
        long_term_memory: Optional[FileBasedLongTermMemory] = None,
    ):
        """
        初始化记忆上下文
        
        Args:
            user_id: 用户 ID
            session_id: 会话 ID
            long_term_memory: 长期记忆实例
        """
        self._user_id = user_id
        self._session_id = session_id
        self._long_term_memory = long_term_memory
        self._short_term_memory = InMemoryMemory()
        self._user_tags: Dict[str, str] = {}
        
        # 从长期记忆加载用户标签
        if long_term_memory is not None:
            self._user_tags = long_term_memory.get_user_tags()
            logger.debug(f"Loaded {len(self._user_tags)} user tags for user {user_id}")
    
    @property
    def user_id(self) -> str:
        return self._user_id
    
    @property
    def session_id(self) -> str:
        return self._session_id
    
    def add_short_term_message(self, message: Msg) -> None:
        """添加消息到短期记忆"""
        self._short_term_memory.add_message(message)
        logger.debug(f"Added message to short term memory for session {self._session_id}")
    
    def get_short_term_messages(self) -> List[Msg]:
        """获取短期记忆"""
        return self._short_term_memory.get_messages()
    
    def add_long_term_memory(self, content: str, metadata: Optional[Dict[str, str]] = None) -> None:
        """添加长期记忆"""
        if self._long_term_memory is not None:
            self._long_term_memory.add(content, metadata)
            logger.debug(f"Added long term memory for user {self._user_id}")
    
    def search_long_term_memory(self, query: str, limit: int = 5) -> List[MemoryRecord]:
        """搜索长期记忆"""
        if self._long_term_memory is not None:
            return self._long_term_memory.search(query, limit)
        return []
    
    def get_user_tags(self) -> Dict[str, str]:
        """获取用户标签"""
        return self._user_tags.copy()
    
    def set_user_tag(self, key: str, value: str) -> None:
        """设置用户标签"""
        self._user_tags[key] = value
        if self._long_term_memory is not None:
            self._long_term_memory.set_user_tag(key, value)
    
    def set_user_tags(self, tags: Dict[str, str]) -> None:
        """批量设置用户标签"""
        self._user_tags.update(tags)
        if self._long_term_memory is not None:
            self._long_term_memory.set_user_tags(tags)
    
    def get_memory_summary(self) -> str:
        """
        获取记忆摘要
        
        Returns:
            格式化的记忆摘要文本
        """
        summary_parts = []
        
        # 用户标签
        if self._user_tags:
            summary_parts.append("【用户标签】")
            for key, value in self._user_tags.items():
                summary_parts.append(f"  {key}: {value}")
            summary_parts.append("")
        
        # 长期记忆（最近5条）
        long_term_memories = self.search_long_term_memory("", 5)
        if long_term_memories:
            summary_parts.append("【长期记忆（最近5条）】")
            for i, record in enumerate(long_term_memories, 1):
                summary_parts.append(f"  {i}. {record.content} ({record.get_formatted_timestamp()})")
            summary_parts.append("")
        
        # 短期记忆
        short_term_msgs = self.get_short_term_messages()
        if short_term_msgs:
            summary_parts.append("【短期记忆】")
            for msg in short_term_msgs[-10:]:  # 最近10条
                role = msg.role if hasattr(msg, 'role') else 'unknown'
                content = msg.content if isinstance(msg.content, str) else str(msg.content)
                summary_parts.append(f"  {role}: {content[:100]}...")
        else:
            summary_parts.append("【短期记忆】当前会话无消息")
        
        return "\n".join(summary_parts)


def create_memory_context(
    user_id: str,
    session_id: str,
    memory_dir: str = "./memory_data",
    agent_name: str = "OneAgent",
) -> Optional[MemoryContext]:
    """
    创建记忆上下文的便捷函数
    
    Args:
        user_id: 用户 ID
        session_id: 会话 ID
        memory_dir: 记忆存储目录
        agent_name: Agent 名称
        
    Returns:
        MemoryContext 实例，如果 user_id 为空则返回 None
    """
    if not user_id:
        return None
    
    try:
        long_term_memory = FileBasedLongTermMemory(
            user_id=user_id,
            agent_name=agent_name,
            memory_dir=memory_dir,
        )
        return MemoryContext(user_id, session_id, long_term_memory)
    except Exception as e:
        logger.error(f"Failed to create memory context: {e}")
        return None
