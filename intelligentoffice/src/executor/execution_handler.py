"""
Agent 执行处理器

"""
from abc import ABC, abstractmethod
from typing import Any, AsyncGenerator, Callable, Dict, Optional, Tuple
import asyncio
import json

from agentscope.message import Msg
from agentscope.agent import ReActAgent
from agentscope.pipeline import stream_printing_messages

from .execution_context import AgentExecutionContext
from .ag_ui_event import AgUiEvent
from .graph_parser import GraphBuffer, GraphInfo


async def stream_agent_output(
    agent: ReActAgent,
    input_msg: Msg,
) -> AsyncGenerator[Tuple[Msg, bool], None]:
    """
    流式输出 Agent 响应
    
    使用 agentscope.pipeline.stream_printing_messages 获取流式输出
    
    Yields:
        (msg_chunk, is_last): 消息块和是否是最后一个
    """
    async for msg_chunk, is_last in stream_printing_messages(
        agents=[agent],
        coroutine_task=agent(input_msg),
    ):
        yield msg_chunk, is_last


class AgentExecutionHandler(ABC):
    """
    Agent 执行处理器统一接口
    负责 Agent 的执行和输出处理
    """
    
    @abstractmethod
    def on_run_start(self, context: AgentExecutionContext) -> None:
        """开始执行 Agent"""
        pass
    
    @abstractmethod
    async def execute_agent(self, agent: ReActAgent, input_msg: Msg) -> str:
        """执行 Agent 并处理输出"""
        pass
    
    @abstractmethod
    def on_run_finish(self, context: AgentExecutionContext) -> None:
        """Agent 执行完成"""
        pass
    
    @abstractmethod
    def on_run_error(self, error_message: str, error_code: str) -> None:
        """Agent 执行出错"""
        pass
    
    @abstractmethod
    def get_full_content(self) -> str:
        """获取完整的输出内容"""
        pass


class SyncOutputHandler(AgentExecutionHandler):
    """
    同步执行处理器
    不使用任何协议，直接返回结果
    """
    
    def __init__(self):
        self._result = ""
    
    def on_run_start(self, context: AgentExecutionContext) -> None:
        # 同步模式不需要发送启动事件
        pass
    
    async def execute_agent(self, agent: ReActAgent, input_msg: Msg) -> str:
        """执行 Agent 并返回完整结果"""
        # 使用 agent 的 __call__ 方法（异步）
        response = await agent(input_msg)
        
        # 提取文本内容
        if hasattr(response, 'content'):
            content = response.content
            if isinstance(content, str):
                self._result = content
            elif isinstance(content, list):
                # 从 content blocks 中提取文本
                texts = []
                for block in content:
                    if isinstance(block, dict) and block.get('type') == 'text':
                        texts.append(block.get('text', ''))
                    elif hasattr(block, 'text'):
                        texts.append(block.text)
                self._result = ''.join(texts)
        
        return self._result
    
    def on_run_finish(self, context: AgentExecutionContext) -> None:
        # 同步模式不需要发送完成事件
        pass
    
    def on_run_error(self, error_message: str, error_code: str) -> None:
        raise RuntimeError(error_message)
    
    def get_full_content(self) -> str:
        return self._result


class DefaultStreamingOutputHandler(AgentExecutionHandler):
    """
    默认流式输出处理器
    不使用任何协议，直接流式输出文本
    """
    
    def __init__(self, output_queue: asyncio.Queue):
        self._queue = output_queue
        self._full_content = ""
    
    def on_run_start(self, context: AgentExecutionContext) -> None:
        # 默认模式不发送启动事件
        pass
    
    async def execute_agent(self, agent: ReActAgent, input_msg: Msg) -> str:
        """执行 Agent 并流式输出文本"""
        last_text_content = ""
        
        # 使用 stream_agent_output 获取流式输出
        async for msg_chunk, is_last in stream_agent_output(
            agent,
            input_msg,
        ):
            if not hasattr(msg_chunk, 'content'):
                continue
            
            content = msg_chunk.content
            if isinstance(content, str):
                # 计算增量
                if content.startswith(last_text_content):
                    delta = content[len(last_text_content):]
                    last_text_content = content
                else:
                    delta = content
                    last_text_content = last_text_content + content
                
                if delta:
                    self._full_content += delta
                    await self._queue.put(delta)
            
            elif isinstance(content, list):
                # 处理 content blocks
                for block in content:
                    block_dict = block if isinstance(block, dict) else getattr(block, '__dict__', {})
                    block_type = block_dict.get('type')
                    
                    if block_type == 'text':
                        text = block_dict.get('text', '')
                        if text and len(text) > len(last_text_content):
                            delta = text[len(last_text_content):]
                            last_text_content = text
                            self._full_content += delta
                            await self._queue.put(delta)
        
        return self._full_content
    
    def on_run_finish(self, context: AgentExecutionContext) -> None:
        # 发送完成信号
        asyncio.create_task(self._queue.put(None))
    
    def on_run_error(self, error_message: str, error_code: str) -> None:
        asyncio.create_task(self._queue.put(f"__ERROR__: {error_message}"))
    
    def get_full_content(self) -> str:
        return self._full_content


class ToolCallInfo:
    """工具调用信息"""
    def __init__(self, tool_id: str, name: str):
        self.id = tool_id
        self.name = name
        self.args_json: str = ""
        self.result_text: str = ""
        self.result_sent: bool = False


class AgUiStreamingOutputHandler(AgentExecutionHandler):
    """
    AG-UI 协议流式执行处理器
    封装所有 AG-UI 协议相关的事件发送逻辑
    支持图表数据 [!graph: {...}] 的检测和提取
    """
    
    def __init__(
        self, 
        output_queue: asyncio.Queue,
        tool_name_mapper: Optional[Callable[[str], Optional[str]]] = None
    ):
        self._queue = output_queue
        self._tool_name_mapper = tool_name_mapper
        self._full_content = ""
        self._tool_calls: Dict[str, ToolCallInfo] = {}
        self._pending_tool_call_ids: list = []
        self._current_message_id: str = ""
        self._graph_buffer = GraphBuffer()
    
    def on_run_start(self, context: AgentExecutionContext) -> None:
        """发送 RUN_STARTED 和 TEXT_MESSAGE_START 事件"""
        self._current_message_id = context.message_id
        self._graph_buffer.reset()
        
        # RUN_STARTED
        event = AgUiEvent.run_started(
            context.session_id,
            context.run_id,
            {
                "messageId": context.message_id,
                "role": "user",
                "content": context.user_content,
            }
        )
        asyncio.create_task(self._emit_event(event))
        
        # TEXT_MESSAGE_START
        event = AgUiEvent.text_message_start(context.message_id, "assistant")
        asyncio.create_task(self._emit_event(event))
    
    async def execute_agent(self, agent: ReActAgent, input_msg: Msg) -> str:
        """执行 Agent 并发送 AG-UI 事件"""
        last_text_content = ""
        sent_tool_events = set()
        sent_tool_results = set()
        
        # 使用 stream_agent_output 获取流式输出
        async for msg_chunk, is_last in stream_agent_output(
            agent,
            input_msg,
        ):
            if not hasattr(msg_chunk, 'content'):
                continue
            
            content = msg_chunk.content
            
            if isinstance(content, str):
                # 简单字符串内容
                if content != last_text_content:
                    delta = content[len(last_text_content):]
                    last_text_content = content
                    await self._emit_text_delta(delta)
            
            elif isinstance(content, list):
                # 处理 content blocks
                for block in content:
                    block_dict = block if isinstance(block, dict) else getattr(block, '__dict__', {})
                    block_type = block_dict.get('type')
                    
                    if block_type == 'text':
                        # 文本块 - 流式发送
                        text = block_dict.get('text', '')
                        if text and len(text) > len(last_text_content):
                            delta = text[len(last_text_content):]
                            last_text_content = text
                            await self._emit_text_delta(delta)
                    
                    elif block_type == 'tool_use':
                        # 工具调用开始
                        await self._handle_tool_use_block(block_dict, sent_tool_events)
                    
                    elif block_type == 'tool_result':
                        # 工具调用结果
                        await self._handle_tool_result_block(block_dict, sent_tool_results)
        
        # 刷新图表缓冲区
        final_text, final_graphs = self._graph_buffer.flush()
        if final_text:
            await self._emit_text_delta(final_text, skip_parse=True)
        for graph in final_graphs:
            await self._emit_graph_data(graph)
        
        return self._full_content
    
    def on_run_finish(self, context: AgentExecutionContext) -> None:
        """发送 TEXT_MESSAGE_END 和 RUN_FINISHED 事件"""
        # TEXT_MESSAGE_END
        event = AgUiEvent.text_message_end(context.message_id)
        asyncio.create_task(self._emit_event(event))
        
        # RUN_FINISHED
        event = AgUiEvent.run_finished(
            context.session_id,
            context.run_id,
            {
                "messageId": context.message_id,
                "content": self._full_content,
            }
        )
        asyncio.create_task(self._emit_event(event))
        
        # 发送完成信号
        asyncio.create_task(self._queue.put(None))
    
    def on_run_error(self, error_message: str, error_code: str) -> None:
        """发送 RUN_ERROR 事件"""
        event = AgUiEvent.run_error(error_message, error_code)
        asyncio.create_task(self._emit_event(event))
        asyncio.create_task(self._queue.put(None))
    
    def get_full_content(self) -> str:
        return self._full_content
    
    # ========== 私有方法 ==========
    
    async def _emit_event(self, event: AgUiEvent) -> None:
        """发送 AG-UI 事件"""
        await self._queue.put(event.to_sse())
    
    async def _emit_text_delta(self, delta: str, skip_parse: bool = False) -> None:
        """发送文本增量，并解析图表数据"""
        if not delta:
            return
        
        if skip_parse:
            # 跳过解析，直接发送
            self._full_content += delta
            event = AgUiEvent.text_message_content(self._current_message_id, delta)
            await self._emit_event(event)
            return
        
        # 解析图表数据
        cleaned_delta, graphs = self._graph_buffer.append(delta)
        
        # 发送清理后的文本
        if cleaned_delta:
            self._full_content += cleaned_delta
            event = AgUiEvent.text_message_content(self._current_message_id, cleaned_delta)
            await self._emit_event(event)
        
        # 发送图表数据事件
        for graph in graphs:
            await self._emit_graph_data(graph)
    
    async def _emit_graph_data(self, graph: GraphInfo) -> None:
        """发送图表数据事件"""
        event = AgUiEvent.custom_graph(
            message_id=self._current_message_id,
            graph_id=graph.pid,
            graph_title=graph.title,
            graph_type=graph.type
        )
        await self._emit_event(event)
    
    async def _handle_tool_use_block(self, block_dict: dict, sent_events: set) -> None:
        """处理工具调用块"""
        tool_call_id = block_dict.get('id', '')
        tool_name = block_dict.get('name', '')
        
        # 使用工具名称映射（如果提供）
        if self._tool_name_mapper:
            mapped_name = self._tool_name_mapper(tool_name)
            if mapped_name:
                tool_name = mapped_name
        
        if tool_call_id and tool_call_id not in sent_events:
            info = ToolCallInfo(tool_call_id, tool_name)
            self._tool_calls[tool_call_id] = info
            self._pending_tool_call_ids.append(tool_call_id)
            
            # TOOL_CALL_START
            event = AgUiEvent.tool_call_start(
                tool_call_id, 
                tool_name or "", 
                self._current_message_id
            )
            await self._emit_event(event)
            
            # TOOL_CALL_ARGS
            tool_input = block_dict.get('input', {})
            args_json = json.dumps(tool_input, ensure_ascii=False) if tool_input else ""
            info.args_json = args_json
            if args_json:
                event = AgUiEvent.tool_call_args(tool_call_id, args_json)
                await self._emit_event(event)
            
            # TOOL_CALL_END
            event = AgUiEvent.tool_call_end(tool_call_id)
            await self._emit_event(event)
            
            sent_events.add(tool_call_id)
    
    async def _handle_tool_result_block(self, block_dict: dict, sent_results: set) -> None:
        """处理工具结果块"""
        tool_call_id = block_dict.get('id', '')
        info = None
        
        if tool_call_id:
            info = self._tool_calls.get(tool_call_id)
        
        # 如果没有找到，尝试从 pending 队列匹配
        if info is None and self._pending_tool_call_ids:
            queued_id = self._pending_tool_call_ids[0]
            info = self._tool_calls.get(queued_id)
            if info and not info.result_sent:
                tool_call_id = queued_id
        
        if tool_call_id and info and not info.result_sent and tool_call_id not in sent_results:
            # 提取结果文本
            output = block_dict.get('output', '')
            if isinstance(output, list):
                # 从 content blocks 提取文本
                texts = []
                for item in output:
                    if isinstance(item, dict) and item.get('type') == 'text':
                        texts.append(item.get('text', ''))
                result_text = ''.join(texts)
            else:
                result_text = str(output)
            
            # 移除换行符
            result_text = result_text.replace('\r\n', '').replace('\n', '')
            info.result_text = result_text
            
            # TOOL_CALL_RESULT
            event = AgUiEvent.tool_call_result(
                self._current_message_id,
                tool_call_id,
                result_text
            )
            await self._emit_event(event)
            
            info.result_sent = True
            sent_results.add(tool_call_id)
            
            if tool_call_id in self._pending_tool_call_ids:
                self._pending_tool_call_ids.remove(tool_call_id)


class OutputHandlerFactory:
    """执行处理器工厂"""
    
    @staticmethod
    def create_sync_handler() -> AgentExecutionHandler:
        """创建同步执行处理器"""
        return SyncOutputHandler()
    
    @staticmethod
    def create_default_streaming_handler(output_queue: asyncio.Queue) -> AgentExecutionHandler:
        """创建默认流式执行处理器（不使用 AG-UI 协议）"""
        return DefaultStreamingOutputHandler(output_queue)
    
    @staticmethod
    def create_agui_streaming_handler(
        output_queue: asyncio.Queue,
        tool_name_mapper: Optional[Callable[[str], Optional[str]]] = None
    ) -> AgentExecutionHandler:
        """创建 AG-UI 协议的流式执行处理器"""
        return AgUiStreamingOutputHandler(output_queue, tool_name_mapper)
