"""
Agent 工厂

设计动机:
ReActAgent 在推理过程中会积累对话记忆和中间状态，如果多个线程共享同一个单例 Agent，
会导致 线程上下文污染 和 会话上下文混乱。
工厂模式确保每次请求创建独立实例，请求结束后实例被 GC 回收，避免内存泄漏。

生命周期:
┌─────────────────┐     ┌──────────────────┐     ┌─────────────────┐
│  AgentFactory    │     │ UnifiedExecutor   │     │   GC 回收        │
│ (单例，启动时    │ ──→ │ create() 创建     │ ──→ │ 请求结束后       │
│  注册)           │     │ 请求级Agent实例    │     │ 自动释放         │
└─────────────────┘     └──────────────────┘     └─────────────────┘
"""
from typing import Any, Callable, Optional

from agentscope.agent import ReActAgent


class AgentFactory:
    """
    Agent 工厂 - 持有 Agent 元数据和创建函数，每次调用 create() 返回全新的 ReActAgent 实例
    """
    
    def __init__(
        self,
        name: str,
        description: str,
        creator: Callable[[], ReActAgent],
        custom_creator: Optional[Callable[[Callable[[Any], None]], ReActAgent]] = None
    ):
        """
        构造 Agent 工厂
        
        Args:
            name: Agent 唯一名称
            description: Agent 功能描述（供 PDCA Plan 阶段了解 Agent 能力）
            creator: Agent 实例创建函数（每次调用产生全新实例）
            custom_creator: 支持 Builder 定制的创建函数（可选）
        """
        self._name = name
        self._description = description
        self._creator = creator
        self._custom_creator = custom_creator
    
    @property
    def name(self) -> str:
        """Agent 名称"""
        return self._name
    
    @property
    def description(self) -> str:
        """Agent 描述"""
        return self._description
    
    def create(self, customizer: Optional[Callable[[Any], None]] = None) -> ReActAgent:
        """
        创建一个全新的 ReActAgent 实例
        
        每次调用返回独立实例，无共享状态，线程安全。
        调用方应在请求结束后释放引用，由 GC 自动回收。
        
        Args:
            customizer: 可选的定制函数，用于在创建时修改 Agent 配置
            
        Returns:
            全新的 ReActAgent 实例
        """
        if customizer and self._custom_creator:
            # 支持定制：调用 custom_creator 并传入定制器
            return self._custom_creator(customizer)
        else:
            # 默认创建
            return self._creator()
    
    def __repr__(self) -> str:
        return f"AgentFactory(name={self._name}, description={self._description[:50]}...)"


# ========== 便捷构建器 ==========

class AgentFactoryBuilder:
    """Agent 工厂构建器"""
    
    def __init__(self, name: str):
        self._name = name
        self._description = ""
        self._creator: Optional[Callable[[], ReActAgent]] = None
        self._custom_creator: Optional[Callable[[Callable[[Any], None]], ReActAgent]] = None
    
    def description(self, desc: str) -> "AgentFactoryBuilder":
        """设置描述"""
        self._description = desc
        return self
    
    def creator(self, func: Callable[[], ReActAgent]) -> "AgentFactoryBuilder":
        """设置创建函数"""
        self._creator = func
        return self
    
    def custom_creator(
        self, func: Callable[[Callable[[Any], None]], ReActAgent]
    ) -> "AgentFactoryBuilder":
        """设置支持定制的创建函数"""
        self._custom_creator = func
        return self
    
    def build(self) -> AgentFactory:
        """构建 AgentFactory"""
        if self._creator is None:
            raise ValueError("creator is required")
        return AgentFactory(
            name=self._name,
            description=self._description,
            creator=self._creator,
            custom_creator=self._custom_creator,
        )


def agent_factory(name: str) -> AgentFactoryBuilder:
    """创建 AgentFactory 构建器的便捷函数"""
    return AgentFactoryBuilder(name)
