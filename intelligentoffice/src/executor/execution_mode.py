"""
Agent 执行模式枚举

"""
from enum import Enum


class ExecutionMode(Enum):
    """Agent 执行模式"""
    
    # 同步模式 - 阻塞执行，返回完整结果
    SYNC = "sync"
    
    # 流式模式（简单）- 流式输出，不使用任何协议
    STREAMING_SIMPLE = "streaming_simple"
    
    # 流式模式（AG-UI协议）- 流式输出，遵循 AG-UI 协议
    STREAMING_AGUI = "streaming_agui"
