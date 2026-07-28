"""
Agent 工厂池

工厂模式:
池中存储的是 AgentFactory（轻量元数据 + 创建函数），而非 ReActAgent 实例。
每次调用 create() 创建全新的 Agent 实例，请求结束后由 GC 回收。

解决的问题:
┌──────────────┬─────────────────────────────────┬─────────────────────────────────┐
│    问题      │          单例模式                 │          工厂模式                 │
├──────────────┼─────────────────────────────────┼─────────────────────────────────┤
│  线程安全    │ 多线程共享对话记忆，互相污染     │ 独立实例，天然隔离                │
│  会话混乱    │ 不同用户的上下文混在一起         │ 每次请求全新上下文                │
│  内存泄漏    │ 对话记忆持续积累，永不释放       │ 请求结束后 GC 自动回收            │
└──────────────┴─────────────────────────────────┴─────────────────────────────────┘
"""
from typing import Dict, List, Optional, Set
from threading import Lock
import logging

from agentscope.agent import ReActAgent

from .agent_factory import AgentFactory


logger = logging.getLogger(__name__)


class AgentPool:
    """
    Agent 工厂池 - 统一管理项目中所有 AgentFactory 的容器
    """
    
    def __init__(self):
        self._pool: Dict[str, AgentFactory] = {}
        self._lock = Lock()
    
    # ===================== 核心方法 =====================
    
    def create(self, name: str) -> Optional[ReActAgent]:
        """
        创建全新的 Agent 实例 - 每次调用返回独立实例，无共享状态
        
        从池中获取对应的 AgentFactory，调用其 create() 方法构建全新 ReActAgent。
        调用方应在请求结束后释放引用，由 GC 自动回收。
        
        Args:
            name: Agent 名称
            
        Returns:
            全新的 ReActAgent 实例，工厂不存在时返回 None
        """
        factory = self._pool.get(name)
        if factory is None:
            logger.warning(f"[AgentPool] 未找到 Agent 工厂: name={name}")
            return None
        
        logger.debug(f"[AgentPool] 创建 Agent 实例: name={name}")
        return factory.create()
    
    def get_factory(self, name: str) -> Optional[AgentFactory]:
        """
        获取指定名称的 AgentFactory
        
        Args:
            name: Agent 名称
            
        Returns:
            AgentFactory 实例，不存在时返回 None
        """
        return self._pool.get(name)
    
    # ===================== 注册方法 =====================
    
    def register(self, factory: AgentFactory) -> None:
        """
        注册 AgentFactory 到池中
        
        Args:
            factory: AgentFactory 实例
        """
        if factory is None or not factory.name:
            logger.warning("[AgentPool] 注册失败: AgentFactory 无效")
            return
        
        with self._lock:
            if factory.name in self._pool:
                logger.warning(f"[AgentPool] Agent 工厂已存在，将被覆盖: name={factory.name}")
            
            self._pool[factory.name] = factory
            logger.info(f"[AgentPool] 注册 Agent 工厂: name={factory.name}")
    
    def register_all(self, factories: List[AgentFactory]) -> None:
        """
        批量注册 AgentFactory
        
        Args:
            factories: AgentFactory 列表
        """
        for factory in factories:
            self.register(factory)
    
    # ===================== 查询方法 =====================
    
    def get_all_factories(self) -> List[AgentFactory]:
        """
        获取所有已注册的 Agent 工厂列表
        
        Returns:
            所有 AgentFactory 的列表
        """
        return list(self._pool.values())
    
    def get_names(self) -> Set[str]:
        """
        获取所有已注册的 Agent 名称集合
        
        Returns:
            Agent 名称集合
        """
        return set(self._pool.keys())
    
    def size(self) -> int:
        """
        获取池中 Agent 工厂数量
        
        Returns:
            Agent 工厂数量
        """
        return len(self._pool)
    
    def contains(self, name: str) -> bool:
        """
        判断池中是否包含指定名称的 Agent 工厂
        
        Args:
            name: Agent 名称
            
        Returns:
            存在返回 True，否则返回 False
        """
        return name in self._pool
    
    def get_agent_descriptions(self) -> Dict[str, str]:
        """
        获取所有 Agent 的名称→描述映射
        
        用于 PDCA 的 Plan 阶段，让 PlanAgent 知道有哪些可用的 Agent 及其能力描述，
        从而在计划中合理指派每个步骤使用的 Agent。从工厂元数据读取，无需创建实例。
        
        Returns:
            Agent 名称到描述的映射
        """
        descriptions = {}
        for name, factory in self._pool.items():
            desc = factory.description
            descriptions[name] = desc if desc else "No description"
        return descriptions
    
    def clear(self) -> None:
        """清空池中所有工厂"""
        with self._lock:
            self._pool.clear()
            logger.info("[AgentPool] 已清空所有 Agent 工厂")


# ========== 全局单例 ==========

_global_pool: Optional[AgentPool] = None


def get_agent_pool() -> AgentPool:
    """获取全局 AgentPool 实例"""
    global _global_pool
    if _global_pool is None:
        _global_pool = AgentPool()
    return _global_pool
