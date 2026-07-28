from __future__ import annotations

import json
import logging
import uuid
from typing import Any, AsyncGenerator, Dict, List, Optional, Union

import httpx

from ..base_skill import Skill
from src.app.config import settings
from src.executor.ag_ui_event import AgUiEvent

import asyncio

logger = logging.getLogger(__name__)


class StockSelectionSkill(Skill):
    """选股技能

    基于用户查询条件筛选符合条件的股票，支持基本面、技术面、消息面等多维度选股。
    调用流式选股接口，处理 SSE 响应，输出条件解析结果和选股列表。
    """

    def __init__(self) -> None:
        super().__init__(
            name="stock_selection",
            description="选股技能，基于用户查询条件筛选符合条件的股票，支持基本面、技术面、消息面等多维度选股。",
        )
        self._api_url = settings.STOCK_SELECTOR_API_URL
        self._timeout = settings.STOCK_SELECTOR_TIMEOUT


    async def perform(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """执行选股技能（非流式，返回完整结果）

        Args:
            context: 技能上下文，应包含用户查询

        Returns:
            包含选股结果、条件解析和文本总结的字典
        """
        # 从上下文中提取用户查询
        logger.info(f'使用选股stock_selection模块')
        query = context.get("query", "")

        if not query:
            return {
                "skill": self.name,
                "error": "未提供选股查询条件",
                "summary": "请提供具体的选股条件，例如：'推荐几只基本面好的股票'",
            }

        # 生成跟踪ID
        trace_id = str(uuid.uuid4())

        try:
            # 调用流式选股接口
            events = await self._call_stocks_selector_stream(query, trace_id)

            # 处理流式响应 - 只保留 CONDITION 和 SEARCH 事件
            condition_events = []
            search_events = []

            for event in events:
                event_type = event.get("event", "").upper()
                if event_type == "CONDITION":
                    condition_events.append(event)
                elif event_type == "SEARCH":
                    search_events.append(event)
                # 忽略 THINKING, DEBUG 等其他事件

            # 构建输出
            output = {
                "skill": self.name,
                "query": query,
                "trace_id": trace_id,
                "type": "CUSTOM",
                "SELECT_CONDITION": condition_events,
                "SELECT_STOCKS": search_events,
            }

            return output

        except httpx.TimeoutException:
            error_msg = f"选股接口超时，请稍后重试"
            logger.error(f"Stock selection timeout: {error_msg}")
            return {
                "skill": self.name,
                "error": "timeout",
                "summary": error_msg,
            }
        except httpx.ConnectError as e:
            error_msg = f"无法连接选股服务，请检查网络连接"
            logger.error(f"Stock selection connection error: {e}")
            return {
                "skill": self.name,
                "error": "connection_error",
                "summary": error_msg,
            }
        except Exception as e:
            error_msg = f"选股过程中发生错误：{e}"
            logger.error(f"Stock selection error: {e}", exc_info=True)
            return {
                "skill": self.name,
                "error": str(e),
                "summary": error_msg,
            }

    async def perform_stream(
        self,
        context: Dict[str, Any],
    ) -> AsyncGenerator[Union[AgUiEvent, str], None]:
        """执行选股技能（流式，产生 AG-UI 事件）

        过滤并转换 API 返回的事件：
        - CONDITION 事件 → CUSTOM_SELECT_CONDITION AG-UI 事件
        - SEARCH 事件 → CUSTOM_SELECT_STOCKS AG-UI 事件
        - 其他事件（THINKING, DEBUG）被忽略

        Args:
            context: 技能上下文，应包含用户查询
            message_id: 关联的消息ID，用于 AG-UI 事件

        Yields:
            AgUiEvent: AG-UI 格式的事件
            str: 文本总结（最后产生）
        """
        # 从上下文中提取用户查询
        query = context.get("query", "")

        if not query:
            yield "请提供具体的选股条件，例如：'推荐几只基本面好的股票'"
            return

        # 生成跟踪ID
        trace_id = str(uuid.uuid4())
        logger.info(f"[StockSelection] 开始流式选股 (trace_id={trace_id}, query={query})")

        try:
            # 调用流式选股接口并实时处理事件
            condition_events = []
            search_events = []

            async for event in self._call_stocks_selector_stream_iter(query, trace_id):
                event_type = event.get("event", "").upper()
                logger.info(
                    f"[StockSelection] 收到事件类型: {event_type}, 事件内容: {json.dumps(event, ensure_ascii=False)[:200]}")
                print(f'event_type:{event_type}')
                if event_type == "CONDITION":
                    condition_events.append(event)
                    # 转换为 AG-UI 事件并产出
                    agui_event = self._convert_condition_to_agui(event)
                    if agui_event:
                        print(f"[StockSelection] 成功转换 CONDITION 事件")
                        yield agui_event

                elif event_type == "SEARCH":
                    search_events.append(event)
                    # 转换为 AG-UI 事件并产出
                    agui_event = self._convert_search_to_agui(event)
                    if agui_event:
                        print(f"[StockSelection] 成功转换 SEARCH 事件")
                        yield agui_event
                else:
                    logger.debug(f"[StockSelection] 忽略事件类型: {event_type}")

            logger.info(
                f"[StockSelection] 流式选股完成 (trace_id={trace_id}), CONDITION: {len(condition_events)}, SEARCH: {len(search_events)}")

        except httpx.TimeoutException:
            error_msg = "选股接口超时，请稍后重试"
            logger.error(f"[StockSelection] {error_msg}")
            yield error_msg

        except httpx.ConnectError as e:
            error_msg = "无法连接选股服务，请检查网络连接"
            logger.error(f"[StockSelection] {error_msg}: {e}")
            yield error_msg

        except Exception as e:
            error_msg = f"选股过程中发生错误：{e}"
            logger.error(f"[StockSelection] {error_msg}", exc_info=True)
            yield error_msg

    async def _call_stocks_selector_stream(
        self,
        query: str,
        trace_id: str,
    ) -> List[Dict[str, Any]]:
        """调用流式选股接口

        Args:
            query: 用户查询条件
            trace_id: 追踪ID

        Returns:
            解析后的事件列表
        """
        payload = {"query": query}
        headers = {
            "trace_id": trace_id,
            "Content-Type": "application/json",
        }

        events = []

        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream(
                "POST",
                self._api_url,
                json=payload,
                headers=headers,
            ) as response:
                if response.status_code != 200:
                    error_body = await response.aread()
                    raise Exception(
                        f"API returned status {response.status_code}: {error_body.decode()}"
                    )

                logger.info(f"[StockSelection] 开始接收流式选股结果 (trace_id={trace_id})")

                async for line in response.aiter_lines():
                    if not line:
                        continue

                    if line.startswith("data:"):
                        # 提取 SSE 数据内容 (去掉 'data: ' 前缀)
                        data_str = line[5:].strip()
                        if data_str:
                            try:
                                event = json.loads(data_str)
                                events.append(event)
                                event_type = event.get("event", "unknown")
                                logger.debug(f"[StockSelection] 收到事件: {event_type}")
                            except json.JSONDecodeError as e:
                                logger.warning(f"[StockSelection] JSON 解析失败: {data_str[:100]}... Error: {e}")
                    elif line.startswith("event:"):
                        # SSE event 类型行，忽略
                        pass
                    elif line.startswith("id:"):
                        # SSE id 行，忽略
                        pass

        logger.info(f"[StockSelection] 流式响应接收完成，共 {len(events)} 个事件")
        return events

    async def _call_stocks_selector_stream_iter(
        self,
        query: str,
        trace_id: str,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """调用流式选股接口（迭代器版本，实时产出事件）

        Args:
            query: 用户查询条件
            trace_id: 追踪ID

        Yields:
            解析后的事件字典
        """
        payload = {"query": query}
        headers = {
            "trace_id": trace_id,
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream(
                "POST",
                self._api_url,
                json=payload,
                headers=headers,
            ) as response:
                if response.status_code != 200:
                    error_body = await response.aread()
                    raise Exception(
                        f"API returned status {response.status_code}: {error_body.decode()}"
                    )

                logger.info(f"[StockSelection] 开始接收流式选股结果 (trace_id={trace_id})")

                async for line in response.aiter_lines():
                    if not line:
                        continue

                    if line.startswith("data:"):
                        data_str = line[5:].strip()
                        if data_str:
                            try:
                                event = json.loads(data_str)
                                yield event
                                event_type = event.get("event", "unknown")
                                logger.debug(f"[StockSelection] 收到事件: {event_type}")
                            except json.JSONDecodeError as e:
                                logger.warning(f"[StockSelection] JSON 解析失败: {data_str[:100]}... Error: {e}")
                    elif line.startswith("event:"):
                        pass
                    elif line.startswith("id:"):
                        pass

        logger.info(f"[StockSelection] 流式响应接收完成 (trace_id={trace_id})")


    def _convert_condition_to_agui(
        self,
        event: Dict[str, Any],
    ) -> Optional[AgUiEvent]:
        """将 CONDITION 事件转换为 CUSTOM_SELECT_CONDITION AG-UI 事件

        Args:
            event: API 返回的 CONDITION 事件
            message_id: 关联的消息ID

        Returns:
            AgUiEvent 或 None
        """
        try:
            condition_data = event.get("data", {})
            return AgUiEvent.custom_select_result("SELECT_CONDITION", 1, condition_data)

        except Exception as e:
            logger.error(f"[StockSelection] 转换 CONDITION 事件失败: {e}")
            return None


    def _convert_search_to_agui(
        self,
        event: Dict[str, Any],
    ) -> Optional[AgUiEvent]:
        """将 SEARCH 事件转换为 CUSTOM_SELECT_STOCKS AG-UI 事件

        Args:
            event: API 返回的 SEARCH 事件

        Returns:
            AgUiEvent 或 None
        """
        try:
            search_data = event.get("data", {})
            return AgUiEvent.custom_select_result("SELECT_STOCKS", 2, search_data)

        except Exception as e:
            logger.error(f"[StockSelection] 转换 SEARCH 事件失败: {e}")
            return None



stock_selection_skill = StockSelectionSkill()
# ============================================================================
#  standalone test function - for direct API testing without skill framework
# ============================================================================

async def fetch_stock_stream_example():
    """示例：直接调用选股API（用于测试）

    这是一个独立的测试函数，可以直接运行来测试选股API的连接和响应。
    不需要通过Skill框架，直接调用底层API。
    """
    import httpx
    import json

    url = "http://10.51.12.2:1033/v2/stocks_selector_stream"

    payload = {
        "query": "最近三天涨幅大于10%的股票"
    }

    headers = {
        "trace_id": "your_custom_trace_id_123",
        "Content-Type": "application/json"
    }

    async with httpx.AsyncClient(timeout=None) as client:
        async with client.stream("POST", url, json=payload, headers=headers) as response:
            if response.status_code != 200:
                print(f"Error: {response.status_code}")
                return

            print("--- 开始接收流式选股结果 ---")
            async for line in response.aiter_lines():
                if line.startswith("data:"):
                    data_str = line[5:].strip()
                    if data_str:
                        try:
                            data_json = json.loads(data_str)
                            print(f"收到事件: {data_json}")
                        except json.JSONDecodeError:
                            print(f"原始数据: {data_str}")


# if __name__ == "__main__":
#     asyncio.run(fetch_stock_stream_example())
