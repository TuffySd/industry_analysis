"""
Executor 模块 - Agent 统一执行框架

基于 Java 版本 agentscope/framework 转写的 Python 实现

核心组件:
- ExecutionMode: 执行模式枚举 (SYNC / STREAMING_SIMPLE / STREAMING_AGUI)
- AgUiEvent: AG-UI 协议事件类
- AgentExecutionContext: Agent 执行上下文
- AgentExecutionHandler: 执行处理器接口
- AgentFactory: Agent 工厂 (每次请求创建独立实例)
- AgentPool: Agent 工厂池
- UnifiedAgentExecutor: 统一执行器入口
- AgentExecutionService: Agent 执行服务 (封装通用业务逻辑)
"""

from .execution_mode import ExecutionMode
from .ag_ui_event import AgUiEvent
from .execution_context import AgentExecutionContext
from .execution_handler import (
    AgentExecutionHandler,
    SyncOutputHandler,
    DefaultStreamingOutputHandler,
    AgUiStreamingOutputHandler,
    OutputHandlerFactory,
)
from .agent_factory import AgentFactory
from .agent_pool import AgentPool, get_agent_pool
from .unified_executor import UnifiedAgentExecutor, get_executor
from .execution_service import AgentExecutionService, get_execution_service

__all__ = [
    "ExecutionMode",
    "AgUiEvent",
    "AgentExecutionContext",
    "AgentExecutionHandler",
    "SyncOutputHandler",
    "DefaultStreamingOutputHandler",
    "AgUiStreamingOutputHandler",
    "OutputHandlerFactory",
    "AgentFactory",
    "AgentPool",
    "get_agent_pool",
    "UnifiedAgentExecutor",
    "get_executor",
    "AgentExecutionService",
    "get_execution_service",
]
