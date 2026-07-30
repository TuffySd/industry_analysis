"""
AG-UI 协议事件抽象

AG-UI Protocol 事件类型:
- RUN_STARTED: 运行开始
- RUN_FINISHED: 运行完成
- RUN_ERROR: 运行出错
- TEXT_MESSAGE_START: 文本消息开始
- TEXT_MESSAGE_CONTENT: 文本消息内容（增量）
- TEXT_MESSAGE_END: 文本消息结束
- TOOL_CALL_START: 工具调用开始
- TOOL_CALL_ARGS: 工具调用参数
- TOOL_CALL_END: 工具调用结束
- TOOL_CALL_RESULT: 工具调用结果
- CUSTOM_GRAPH: 图表调用
- CUSTOM_GRAPH_DATA: 图表数据
- INTENT_RECOGNIZED: 意图识别结果（意图引擎前置处理输出）
"""
from datetime import datetime, timezone
from typing import Any, Dict, Optional
import json
import time


class AgUiEvent:
    """
    AG-UI protocol event abstraction.
    
    统一的事件格式，发送到前端。
    基础字段:
    - type: 事件类型标识符
    - timestamp: ISO-8601 时间戳
    
    其他属性存储在扁平的 data map 中，序列化时展开到顶层。
    """
    
    def __init__(self, event_type: str, data: Optional[Dict[str, Any]] = None):
        self.type = event_type
        # self.timestamp = datetime.now(timezone.utc).isoformat()
        self.timestamp = time.time()
        self._data = data or {}
    
    def to_dict(self) -> Dict[str, Any]:
        """转为字典，data 中的字段展开到顶层"""
        result = {
            "type": self.type,
            "timestamp": self.timestamp,
        }
        result.update(self._data)
        return result
    
    def to_json(self) -> str:
        """转为 JSON 字符串"""
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    def to_sse(self) -> str:
        """转为 SSE 格式: data: {...}"""
        return f"data: {self.to_json()}\n\n"
    
    # ========== 工厂方法 ==========
    
    @classmethod
    def run_started(cls, thread_id: str, run_id: str, input_data: Optional[Any] = None) -> "AgUiEvent":
        """RUN_STARTED 事件"""
        payload = {
            "threadId": thread_id,
            "runId": run_id,
        }
        if input_data is not None:
            payload["input"] = input_data
        return cls("RUN_STARTED", payload)
    
    @classmethod
    def run_finished(cls, thread_id: str, run_id: str, result: Optional[Any] = None) -> "AgUiEvent":
        """RUN_FINISHED 事件"""
        payload = {
            "threadId": thread_id,
            "runId": run_id,
        }
        if result is not None:
            payload["result"] = result
        return cls("RUN_FINISHED", payload)
    
    @classmethod
    def run_error(cls, message: str, code: Optional[str] = None) -> "AgUiEvent":
        """RUN_ERROR 事件"""
        payload = {"message": message}
        if code:
            payload["code"] = code
        return cls("RUN_ERROR", payload)
    
    @classmethod
    def text_message_start(cls, message_id: str, role: str = "assistant") -> "AgUiEvent":
        """TEXT_MESSAGE_START 事件"""
        return cls("TEXT_MESSAGE_START", {
            "messageId": message_id,
            "role": role,
        })
    
    @classmethod
    def text_message_content(cls, message_id: str, delta: str) -> "AgUiEvent":
        """TEXT_MESSAGE_CONTENT 事件"""
        return cls("TEXT_MESSAGE_CONTENT", {
            "messageId": message_id,
            "delta": delta,
        })
    
    @classmethod
    def text_message_end(cls, message_id: str) -> "AgUiEvent":
        """TEXT_MESSAGE_END 事件"""
        return cls("TEXT_MESSAGE_END", {
            "messageId": message_id,
        })
    
    @classmethod
    def tool_call_start(cls, tool_call_id: str, tool_call_name: str, 
                        parent_message_id: Optional[str] = None) -> "AgUiEvent":
        """TOOL_CALL_START 事件"""
        payload = {
            "toolCallId": tool_call_id,
            "toolCallName": tool_call_name,
        }
        if parent_message_id:
            payload["parentMessageId"] = parent_message_id
        return cls("TOOL_CALL_START", payload)
    
    @classmethod
    def tool_call_args(cls, tool_call_id: str, delta: str) -> "AgUiEvent":
        """TOOL_CALL_ARGS 事件"""
        return cls("TOOL_CALL_ARGS", {
            "toolCallId": tool_call_id,
            "delta": delta,
        })
    
    @classmethod
    def tool_call_end(cls, tool_call_id: str) -> "AgUiEvent":
        """TOOL_CALL_END 事件"""
        return cls("TOOL_CALL_END", {
            "toolCallId": tool_call_id,
        })
    
    @classmethod
    def tool_call_result(cls, message_id: Optional[str], tool_call_id: str,
                         content: str) -> "AgUiEvent":
        """TOOL_CALL_RESULT 事件"""
        payload = {
            "toolCallId": tool_call_id,
            "content": content,
            "role": "tool",
        }
        if message_id:
            payload["messageId"] = message_id
        return cls("TOOL_CALL_RESULT", payload)
    @classmethod
    def reasoning_message_start(cls, message_id: str) -> "AgUiEvent":
        """REASONING_MESSAGE_START 事件"""
        return cls("REASONING_MESSAGE_START", {
            "messageId": message_id,
        })
    @classmethod
    def reasoning_message_end(cls, message_id: str) -> "AgUiEvent":
        """REASONING_MESSAGE_END 事件"""
        return cls("REASONING_MESSAGE_END", {
            "messageId": message_id,
        })
    @classmethod
    def reasoning_message_content(cls, message_id: str, delta: str) -> "AgUiEvent":
        """REASONING_MESSAGE_CONTENT 事件"""
        return cls("REASONING_MESSAGE_CONTENT", {
            "messageId": message_id,
            "delta": delta,
        })
    @classmethod
    def intent_recognized(
        cls,
        message_id: str,
        intent_type: str,
        intent_name: str,
        skills: list,
        is_fallback: bool = False,
        rewritten_text: Optional[str] = None,
        parent_message_id: Optional[str] = None,
    ) -> "AgUiEvent":
        """INTENT_RECOGNIZED 事件 — 意图引擎前置处理输出的意图识别结果。

        在意图分类完成、SkillMapper 选定 skill 之后发送，
        前端用于独立渲染意图标签/卡片，与 ThoughtChain 解耦。
        """
        payload = {
            "messageId": message_id,
            "intentType": intent_type,
            "intentName": intent_name,
            "skills": skills or [],
            "isFallback": bool(is_fallback),
        }
        if rewritten_text:
            payload["rewrittenText"] = rewritten_text
        if parent_message_id:
            payload["parentMessageId"] = parent_message_id
        return cls("INTENT_RECOGNIZED", payload)


    # ========== 选股技能自定义事件 ==========

    @classmethod
    def custom_select_result(cls, name: Optional[str], select_id: int, value: Any) -> "AgUiEvent":
        """CUSTOM SELECT RESULT 事件 - 选股条件解析结果"""
        payload = {
            "name": name,
            "value": {'data':value, 'select_id': select_id}
        }
        return cls("CUSTOM", payload)

# 定义自定义事件
class CustomEvent(AgUiEvent):
    """自定义事件 - 用于发送图表等自定义数据"""

    def __init__(self, name: str = "graph", value: Optional[Dict[str, Any]] = None):
        super().__init__("CUSTOM", data={"name": name, "value": value})

    @classmethod
    def industry_report_chart(
        cls,
        message_id: str,
        contract: str,
        chart: Dict[str, Any],
    ) -> "CustomEvent":
        """发送受限图表协议；前端将白名单字段转换为 ECharts option。"""
        return cls(
            name="industry_report_chart",
            value={
                "messageId": message_id,
                "contract": contract,
                "chart": chart,
            },
        )

    @classmethod
    def custom_graph(cls, message_id: str, graph_id: int, graph_title: str, graph_type: str = "", parameters: Optional[Dict[str, Any]] = None) -> "CustomEvent":
        """
        CUSTOM 事件 - 发送图表数据到前端

        Args:
            message_id: 关联的消息ID
            graph_id: 图表ID (pid)
            graph_title: 图表标题
            graph_type: 图表类型 (bar_graph, line_graph, composite_graph)

        Returns:
            CustomEvent: CUSTOM 事件对象
        """
        return cls(name="graph", value={
            "messageId": message_id,
            "graphId": graph_id,
            "graphTitle": graph_title,
            "graphType": graph_type,
            "parameters": parameters
        })

