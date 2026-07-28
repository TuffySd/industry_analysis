"""
Agent 执行上下文

封装执行过程中需要的所有信息
"""
from dataclasses import dataclass, field
from typing import Any, Optional, TYPE_CHECKING
import asyncio

from .execution_mode import ExecutionMode

if TYPE_CHECKING:
    from agentscope.agent import ReActAgent
    from agentscope.message import Msg


@dataclass
class AgentExecutionContext:
    """
    Agent 执行上下文
    封装执行过程中需要的所有信息
    """
    
    # ========== 基础信息 ==========
    
    # 会话ID
    session_id: str = ""
    
    # 运行ID
    run_id: str = ""
    
    # 消息ID
    message_id: str = ""
    
    # 用户ID
    user_id: str = ""
    
    # ========== 内容信息 ==========
    
    # 原始用户输入
    user_content: str = ""
    
    # 改写后的内容
    rewritten_content: str = ""
    
    # 文件ID列表
    file_ids: Optional[str] = None
    
    # ========== Agent 相关 ==========
    
    # Agent 实例 (延迟导入避免循环依赖)
    agent: Optional[Any] = None
    
    # 输入消息
    input_message: Optional[Any] = None
    
    # 记忆上下文
    memory_context: Optional[Any] = None
    
    # ========== 执行模式 ==========
    
    # 执行模式
    execution_mode: ExecutionMode = ExecutionMode.STREAMING_AGUI
    
    # 流式输出队列（流式模式使用）
    output_queue: Optional[asyncio.Queue] = None
    
    # 执行结果
    execute_result: str = ""
    
    @classmethod
    def create(
        cls,
        session_id: str,
        user_id: str,
        user_content: str,
        message_id: str = "",
        run_id: str = "",
        execution_mode: ExecutionMode = ExecutionMode.STREAMING_AGUI,
        file_ids: Optional[str] = None,
    ) -> "AgentExecutionContext":
        """创建执行上下文的便捷方法"""
        import uuid
        
        if not message_id:
            message_id = str(uuid.uuid4())
        if not run_id:
            run_id = f"run_{session_id}_{message_id}"
        
        return cls(
            session_id=session_id,
            run_id=run_id,
            message_id=message_id,
            user_id=user_id,
            user_content=user_content,
            execution_mode=execution_mode,
            file_ids=file_ids,
        )
    
    def set_agent(self, agent: Any) -> "AgentExecutionContext":
        """设置 Agent 实例"""
        self.agent = agent
        return self
    
    def set_input_message(self, msg: Any) -> "AgentExecutionContext":
        """设置输入消息"""
        self.input_message = msg
        return self
    
    def set_memory_context(self, memory_context: Any) -> "AgentExecutionContext":
        """设置记忆上下文"""
        self.memory_context = memory_context
        return self
    
    def create_output_queue(self) -> asyncio.Queue:
        """创建输出队列"""
        if self.output_queue is None:
            self.output_queue = asyncio.Queue()
        return self.output_queue
