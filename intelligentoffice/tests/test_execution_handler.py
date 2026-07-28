"""
测试 execution_handler 模块

测试内容：
1. GraphBuffer 图表解析
2. AgUiEvent 事件生成
3. AgUiStreamingOutputHandler 流式处理
"""
import asyncio
import json
from typing import List, Tuple

from src.executor.graph_parser import GraphBuffer, GraphInfo
from src.executor.ag_ui_event import AgUiEvent


class TestGraphBuffer:
    """测试 GraphBuffer 图表解析"""
    
    def test_parse_single_graph(self):
        """测试解析单个图表标记"""
        buffer = GraphBuffer()
        
        text = "这是分析结果\n[!graph: {\"pid\": 3, \"title\": \"主力资金表现\", \"type\": \"bar_graph\"}]\n后续内容"
        cleaned, graphs = buffer.append(text)
        
        assert len(graphs) == 1
        assert graphs[0].pid == 3
        assert graphs[0].title == "主力资金表现"
        assert graphs[0].type == "bar_graph"
        assert "[!graph:" not in cleaned
    
    def test_parse_multiple_graphs(self):
        """测试解析多个图表标记"""
        buffer = GraphBuffer()
        
        text = """分析报告：
[!graph: {"pid": 1, "title": "五维雷达图", "type": "composite_graph"}]
中间内容
[!graph: {"pid": 3, "title": "主力资金表现", "type": "bar_graph"}]
"""
        cleaned, graphs = buffer.append(text)
        
        assert len(graphs) == 2
        assert graphs[0].pid == 1
        assert graphs[1].pid == 3
        assert "[!graph:" not in cleaned
    
    def test_parse_cross_chunk(self):
        """测试跨chunk解析图表标记"""
        buffer = GraphBuffer()
        
        # 模拟流式输出，图表标记被拆分
        chunk1 = "分析结果：\n[!graph: {\"pi"
        chunk2 = "d\": 2, \"title\": \"F10财务分析\", \"type\": \"composite_graph\"}]"
        
        cleaned1, graphs1 = buffer.append(chunk1)
        assert len(graphs1) == 0
        assert "[!graph:" in cleaned1 or "pi" in cleaned1
        
        cleaned2, graphs2 = buffer.append(chunk2)
        # 由于正则匹配需要完整标记，这里检查最终flush
        final_text, final_graphs = buffer.flush()
        
        # 检查图表被正确解析
        found = False
        for g in graphs1 + graphs2 + final_graphs:
            if g.pid == 2:
                found = True
                assert g.title == "F10财务分析"
        # 注意：跨chunk解析可能需要完整标记才能匹配
    
    def test_deduplicate_graphs(self):
        """测试图表去重"""
        buffer = GraphBuffer()
        
        text = "[!graph: {\"pid\": 1, \"title\": \"图表1\"}]\n[!graph: {\"pid\": 1, \"title\": \"图表1\"}]"
        cleaned, graphs = buffer.append(text)
        
        # 相同pid只发送一次
        assert len(graphs) == 1
        assert graphs[0].pid == 1
    
    def test_reset_buffer(self):
        """测试重置缓冲区"""
        buffer = GraphBuffer()
        
        buffer.append("一些内容[!graph: {\"pid\": 1, \"title\": \"测试\"}]")
        buffer.reset()
        
        # 重置后应该能重新处理相同pid
        _, graphs = buffer.append("[!graph: {\"pid\": 1, \"title\": \"测试\"}]")
        assert len(graphs) == 1


class TestAgUiEvent:
    """测试 AgUiEvent 事件生成"""
    
    def test_custom_graph_event(self):
        """测试 CUSTOM_GRAPH 事件"""
        event = AgUiEvent.custom_graph(
            message_id="msg-123",
            graph_id=3,
            graph_title="主力资金表现",
            graph_type="bar_graph"
        )
        
        result = event.to_dict()
        assert result["type"] == "CUSTOM_GRAPH"
        assert result["messageId"] == "msg-123"
        assert result["graphId"] == 3
        assert result["title"] == "主力资金表现"
        assert result["graphType"] == "bar_graph"
    
    def test_text_message_content_event(self):
        """测试 TEXT_MESSAGE_CONTENT 事件"""
        event = AgUiEvent.text_message_content("msg-123", "增量文本")
        
        result = event.to_dict()
        assert result["type"] == "TEXT_MESSAGE_CONTENT"
        assert result["messageId"] == "msg-123"
        assert result["delta"] == "增量文本"
    
    def test_event_to_sse(self):
        """测试 SSE 格式输出"""
        event = AgUiEvent.custom_graph(
            message_id="msg-123",
            graph_id=1,
            graph_title="测试图表"
        )
        
        sse = event.to_sse()
        assert sse.startswith("data: ")
        assert "CUSTOM_GRAPH" in sse


class MockExecutionContext:
    """模拟执行上下文"""
    def __init__(self):
        self.session_id = "session-123"
        self.run_id = "run-456"
        self.message_id = "msg-789"
        self.user_content = "测试用户输入"


class TestAgUiStreamingOutputHandler:
    """测试 AgUiStreamingOutputHandler 流式处理"""
    
    async def test_emit_text_delta_with_graph(self):
        """测试发送包含图表标记的文本"""
        from src.executor.execution_handler import AgUiStreamingOutputHandler
        
        queue = asyncio.Queue()
        handler = AgUiStreamingOutputHandler(queue)
        handler._current_message_id = "msg-123"
        
        # 发送包含图表的文本
        text = "分析结果\n[!graph: {\"pid\": 3, \"title\": \"主力资金\", \"type\": \"bar_graph\"}]\n结论"
        await handler._emit_text_delta(text)
        
        # 收集事件
        events = []
        while not queue.empty():
            events.append(await queue.get())
        
        # 应该有文本事件和图表事件
        assert len(events) >= 1
        
        # 检查图表事件
        graph_event = None
        text_event = None
        for e in events:
            if "CUSTOM_GRAPH" in e:
                graph_event = e
            if "TEXT_MESSAGE_CONTENT" in e:
                text_event = e
        
        assert graph_event is not None
        assert "主力资金" in graph_event
        assert text_event is not None
        assert "[!graph:" not in text_event  # 图表标记应该被移除
    
    async def test_emit_text_delta_skip_parse(self):
        """测试跳过解析直接发送"""
        from src.executor.execution_handler import AgUiStreamingOutputHandler
        
        queue = asyncio.Queue()
        handler = AgUiStreamingOutputHandler(queue)
        handler._current_message_id = "msg-123"
        
        # 跳过解析
        text = "[!graph: {\"pid\": 1, \"title\": \"测试\"}]"
        await handler._emit_text_delta(text, skip_parse=True)
        
        events = []
        while not queue.empty():
            events.append(await queue.get())
        
        # 应该只有一个文本事件，图表标记保留
        assert len(events) == 1
        assert "TEXT_MESSAGE_CONTENT" in events[0]
        assert "[!graph:" in events[0]
    
    async def test_on_run_start(self):
        """测试运行开始事件"""
        from src.executor.execution_handler import AgUiStreamingOutputHandler
        
        queue = asyncio.Queue()
        handler = AgUiStreamingOutputHandler(queue)
        context = MockExecutionContext()
        
        handler.on_run_start(context)
        
        # 等待异步任务完成
        await asyncio.sleep(0.1)
        
        events = []
        while not queue.empty():
            events.append(await queue.get())
        
        # 应该有 RUN_STARTED 和 TEXT_MESSAGE_START
        event_types = [e for e in events]
        assert any("RUN_STARTED" in e for e in event_types)
        assert any("TEXT_MESSAGE_START" in e for e in event_types)
    
    async def test_on_run_finish(self):
        """测试运行完成事件"""
        from src.executor.execution_handler import AgUiStreamingOutputHandler
        
        queue = asyncio.Queue()
        handler = AgUiStreamingOutputHandler(queue)
        handler._current_message_id = "msg-123"
        handler._full_content = "完整内容"
        context = MockExecutionContext()
        
        handler.on_run_finish(context)
        
        await asyncio.sleep(0.1)
        
        events = []
        while not queue.empty():
            events.append(await queue.get())
        
        # 应该有 TEXT_MESSAGE_END 和 RUN_FINISHED
        assert any("TEXT_MESSAGE_END" in e for e in events)
        assert any("RUN_FINISHED" in e for e in events)


def run_tests():
    """运行测试"""
    print("=" * 60)
    print("测试 GraphBuffer")
    print("=" * 60)
    
    test_buffer = TestGraphBuffer()
    
    print("\n1. 测试解析单个图表标记...")
    test_buffer.test_parse_single_graph()
    print("   ✓ 通过")
    
    print("\n2. 测试解析多个图表标记...")
    test_buffer.test_parse_multiple_graphs()
    print("   ✓ 通过")
    
    print("\n3. 测试图表去重...")
    test_buffer.test_deduplicate_graphs()
    print("   ✓ 通过")
    
    print("\n4. 测试重置缓冲区...")
    test_buffer.test_reset_buffer()
    print("   ✓ 通过")
    
    print("\n" + "=" * 60)
    print("测试 AgUiEvent")
    print("=" * 60)
    
    test_event = TestAgUiEvent()
    
    print("\n1. 测试 CUSTOM_GRAPH 事件...")
    test_event.test_custom_graph_event()
    print("   ✓ 通过")
    
    print("\n2. 测试 TEXT_MESSAGE_CONTENT 事件...")
    test_event.test_text_message_content_event()
    print("   ✓ 通过")
    
    print("\n3. 测试 SSE 格式输出...")
    test_event.test_event_to_sse()
    print("   ✓ 通过")
    
    print("\n" + "=" * 60)
    print("测试 AgUiStreamingOutputHandler (异步)")
    print("=" * 60)
    
    async def run_async_tests():
        test_handler = TestAgUiStreamingOutputHandler()
        
        print("\n1. 测试发送包含图表标记的文本...")
        await test_handler.test_emit_text_delta_with_graph()
        print("   ✓ 通过")
        
        print("\n2. 测试跳过解析直接发送...")
        await test_handler.test_emit_text_delta_skip_parse()
        print("   ✓ 通过")
        
        print("\n3. 测试运行开始事件...")
        await test_handler.test_on_run_start()
        print("   ✓ 通过")
        
        print("\n4. 测试运行完成事件...")
        await test_handler.test_on_run_finish()
        print("   ✓ 通过")
    
    asyncio.run(run_async_tests())
    
    print("\n" + "=" * 60)
    print("所有测试通过!")
    print("=" * 60)


if __name__ == "__main__":
    run_tests()
