"""
统一 Agent 执行引擎

提供统一的执行入口，支持多种执行模式:
- SYNC: 同步执行
- STREAMING_SIMPLE: 简单流式输出
- STREAMING_AGUI: AG-UI 协议流式输出
"""
from typing import Any, AsyncGenerator, Callable, Dict, List, Optional
from dataclasses import dataclass
import asyncio
import uuid
import logging

from agentscope.message import Msg
from agentscope.agent import ReActAgent

from .execution_mode import ExecutionMode
from .execution_context import AgentExecutionContext
from .execution_handler import (
    AgentExecutionHandler,
    OutputHandlerFactory,
)
from .agent_pool import AgentPool, get_agent_pool


logger = logging.getLogger(__name__)


@dataclass
class ExecutionResult:
    """执行结果"""
    success: bool
    content: str
    message_id: str
    error: Optional[str] = None


class UnifiedAgentExecutor:
    """
    统一 Agent 执行引擎
    提供统一的执行入口，支持多种执行模式
    """
    
    def __init__(
        self,
        agent_pool: Optional[AgentPool] = None,
        tool_name_mapper: Optional[Callable[[str], Optional[str]]] = None,
    ):
        """
        初始化执行器
        
        Args:
            agent_pool: Agent 池，不传则使用全局池
            tool_name_mapper: 工具名称映射函数（用于展示友好名称）
        """
        self._agent_pool = agent_pool or get_agent_pool()
        self._tool_name_mapper = tool_name_mapper
        self._conversation_cache: Dict[str, List[Dict]] = {}  # 会话历史缓存
    
    # ===================== 核心执行入口 =====================
    
    async def execute(
        self,
        context: AgentExecutionContext,
    ) -> ExecutionResult:
        """
        根据上下文中的模式自动选择执行方式
        
        Args:
            context: 执行上下文
            
        Returns:
            执行结果
        """
        mode = context.execution_mode
        
        if mode == ExecutionMode.SYNC:
            return await self._execute_sync(context)
        elif mode == ExecutionMode.STREAMING_SIMPLE:
            # 流式模式需要单独处理，这里只启动
            return await self._execute_streaming(context, use_agui=False)
        elif mode == ExecutionMode.STREAMING_AGUI:
            return await self._execute_streaming(context, use_agui=True)
        else:
            raise ValueError(f"Unknown execution mode: {mode}")
    
    async def execute_streaming(
        self,
        context: AgentExecutionContext,
    ) -> AsyncGenerator[str, None]:
        """
        流式执行，返回异步生成器
        
        Args:
            context: 执行上下文
            
        Yields:
            流式输出的内容块
        """
        # 确保有输出队列
        queue = context.create_output_queue()
        
        # 在后台任务中执行 Agent
        asyncio.create_task(self._execute_in_background(context))
        
        # 从队列中读取并 yield
        while True:
            item = await queue.get()
            if item is None:  # 完成信号
                break
            yield item
    
    # ===================== 便捷执行方法 =====================
    
    async def execute_with_agent_name(
        self,
        agent_name: str,
        session_id: str,
        user_id: str,
        user_content: str,
        execution_mode: ExecutionMode = ExecutionMode.STREAMING_AGUI,
        file_ids: Optional[str] = None,
    ) -> ExecutionResult:
        """
        通过 Agent 名称执行
        
        Args:
            agent_name: Agent 名称（从 AgentPool 获取）
            session_id: 会话 ID
            user_id: 用户 ID
            user_content: 用户输入内容
            execution_mode: 执行模式
            file_ids: 文件 ID 列表
            
        Returns:
            执行结果
        """
        # 从 AgentPool 创建 Agent
        agent = self._agent_pool.create(agent_name)
        if agent is None:
            return ExecutionResult(
                success=False,
                content="",
                message_id="",
                error=f"Agent not found: {agent_name}",
            )
        
        # 恢复会话历史
        self._restore_history(agent, session_id)
        
        # 构建输入消息
        input_msg = Msg(name="user", content=user_content, role="user")
        
        # 构建执行上下文
        context = AgentExecutionContext.create(
            session_id=session_id,
            user_id=user_id,
            user_content=user_content,
            execution_mode=execution_mode,
            file_ids=file_ids,
        )
        context.set_agent(agent).set_input_message(input_msg)
        
        # 执行
        result = await self.execute(context)
        
        # 保存消息到历史
        self._save_message(session_id, "user", user_content)
        if result.success:
            self._save_message(session_id, "assistant", result.content)
        
        return result
    
    async def stream_with_agent_name(
        self,
        agent_name: str,
        session_id: str,
        user_id: str,
        user_content: str,
        use_agui: bool = True,
        file_ids: Optional[str] = None,
    ) -> AsyncGenerator[str, None]:
        """
        通过 Agent 名称流式执行
        
        Args:
            agent_name: Agent 名称
            session_id: 会话 ID
            user_id: 用户 ID
            user_content: 用户输入内容
            use_agui: 是否使用 AG-UI 协议
            file_ids: 文件 ID 列表
            
        Yields:
            流式输出的内容块
        """
        # 从 AgentPool 创建 Agent
        agent = self._agent_pool.create(agent_name)
        if agent is None:
            yield f"data: {{\"type\": \"RUN_ERROR\", \"message\": \"Agent not found: {agent_name}\"}}"
            return
        
        # 恢复会话历史
        self._restore_history(agent, session_id)
        
        # 构建输入消息
        input_msg = Msg(name="user", content=user_content, role="user")
        
        # 构建执行上下文
        execution_mode = ExecutionMode.STREAMING_AGUI if use_agui else ExecutionMode.STREAMING_SIMPLE
        context = AgentExecutionContext.create(
            session_id=session_id,
            user_id=user_id,
            user_content=user_content,
            execution_mode=execution_mode,
            file_ids=file_ids,
        )
        context.set_agent(agent).set_input_message(input_msg)
        
        # 保存用户消息
        self._save_message(session_id, "user", user_content)
        
        # 流式执行
        full_content = ""
        async for chunk in self.execute_streaming(context):
            yield chunk
            # 尝试从 AG-UI 事件中提取文本内容
            if use_agui and "TEXT_MESSAGE_CONTENT" in chunk:
                try:
                    import json
                    data = json.loads(chunk.replace("data: ", ""))
                    if data.get("type") == "TEXT_MESSAGE_CONTENT":
                        full_content += data.get("delta", "")
                except:
                    pass
            elif not use_agui:
                full_content += chunk
        
        # 保存助手消息
        if full_content:
            self._save_message(session_id, "assistant", full_content)
    
    # ===================== 私有方法 =====================
    
    async def _execute_sync(self, context: AgentExecutionContext) -> ExecutionResult:
        """同步执行"""
        handler = OutputHandlerFactory.create_sync_handler()
        return await self._execute_internal(context, handler)
    
    async def _execute_streaming(
        self, 
        context: AgentExecutionContext, 
        use_agui: bool
    ) -> ExecutionResult:
        """流式执行"""
        queue = context.create_output_queue()
        
        if use_agui:
            handler = OutputHandlerFactory.create_agui_streaming_handler(
                queue, self._tool_name_mapper
            )
        else:
            handler = OutputHandlerFactory.create_default_streaming_handler(queue)
        
        return await self._execute_internal(context, handler)
    
    async def _execute_in_background(self, context: AgentExecutionContext) -> None:
        """在后台执行 Agent"""
        try:
            queue = context.output_queue
            
            if context.execution_mode == ExecutionMode.STREAMING_AGUI:
                handler = OutputHandlerFactory.create_agui_streaming_handler(
                    queue, self._tool_name_mapper
                )
            else:
                handler = OutputHandlerFactory.create_default_streaming_handler(queue)
            
            await self._execute_internal(context, handler)
        except Exception as e:
            logger.error(f"Background execution error: {e}")
            if context.output_queue:
                await context.output_queue.put(None)
    
    async def _execute_internal(
        self,
        context: AgentExecutionContext,
        handler: AgentExecutionHandler,
    ) -> ExecutionResult:
        """内部执行逻辑（同步和流式共用）"""
        try:
            # 1. 开始执行（发送启动事件）
            handler.on_run_start(context)
            
            # 2. 执行 Agent
            agent = context.agent
            input_msg = context.input_message
            
            if agent is None or input_msg is None:
                raise ValueError("Agent and input message are required")
            
            result = await handler.execute_agent(agent, input_msg)
            context.execute_result = result
            
            # 3. 发送完成事件
            handler.on_run_finish(context)
            
            return ExecutionResult(
                success=True,
                content=result,
                message_id=context.message_id,
            )
            
        except Exception as e:
            error_msg = f"Execution failed: {str(e)}"
            handler.on_run_error(error_msg, "EXECUTION_ERROR")
            logger.error(error_msg, exc_info=True)
            
            return ExecutionResult(
                success=False,
                content="",
                message_id=context.message_id,
                error=error_msg,
            )
    
    def _restore_history(self, agent: ReActAgent, session_id: str) -> None:
        """恢复会话历史到 Agent"""
        history = self._conversation_cache.get(session_id, [])
        for msg in history:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            agent_msg = Msg(
                name=role,
                content=content,
                role=role,
            )
            agent.memory.add_message(agent_msg)
    
    def _save_message(self, session_id: str, role: str, content: str) -> None:
        """保存消息到会话历史"""
        if session_id not in self._conversation_cache:
            self._conversation_cache[session_id] = []
        
        self._conversation_cache[session_id].append({
            "id": str(uuid.uuid4()),
            "role": role,
            "content": content,
        })
    
    def load_conversation_history(self, session_id: str) -> List[Dict]:
        """加载会话历史"""
        return self._conversation_cache.get(session_id, [])
    
    def clear_conversation_history(self, session_id: str) -> None:
        """清除会话历史"""
        if session_id in self._conversation_cache:
            del self._conversation_cache[session_id]


# ========== 全局单例 ==========

_global_executor: Optional[UnifiedAgentExecutor] = None


def get_executor(
    agent_pool: Optional[AgentPool] = None,
    tool_name_mapper: Optional[Callable[[str], Optional[str]]] = None,
) -> UnifiedAgentExecutor:
    """获取全局执行器实例"""
    global _global_executor
    if _global_executor is None:
        _global_executor = UnifiedAgentExecutor(agent_pool, tool_name_mapper)
    return _global_executor
