#!/usr/bin/env python
"""
测试 CustomEvent 输出格式
"""
from src.executor.ag_ui_event import CustomEvent
from src.executor.graph_parser import GraphBuffer


def test_custom_event_format():
    """测试 CustomEvent 输出格式"""
    print("=" * 60)
    print("测试 CustomEvent 输出格式")
    print("=" * 60)
    
    # 创建图表事件
    event = CustomEvent.custom_graph(
        message_id="msg-123",
        graph_id=3,
        graph_title="主力资金表现",
        graph_type="bar_graph"
    )
    
    # 输出各种格式
    print("\n1. to_dict():")
    print(f"   {event.to_dict()}")
    
    print("\n2. to_json():")
    print(f"   {event.to_json()}")
    
    print("\n3. to_sse():")
    print(f"   {event.to_sse()}")
    
    # 验证格式
    result = event.to_dict()
    assert result["type"] == "CUSTOM", f"type 应该是 CUSTOM, 实际是 {result['type']}"
    assert result["name"] == "graph", f"name 应该是 graph, 实际是 {result['name']}"
    assert "value" in result, "应该有 value 字段"
    assert result["value"]["graphId"] == 3, "graphId 应该是 3"
    assert result["value"]["graphTitle"] == "主力资金表现", "graphTitle 应该正确"
    assert result["value"]["graphType"] == "bar_graph", "graphType 应该正确"
    
    print("\n✅ 所有测试通过!")


def test_graph_buffer_with_custom_event():
    """测试 GraphBuffer 解析并生成 CustomEvent"""
    print("\n" + "=" * 60)
    print("测试 GraphBuffer + CustomEvent")
    print("=" * 60)
    
    buffer = GraphBuffer()
    
    # 模拟 LLM 输出
    text = "分析结果：\n[!graph: {\"pid\": 1, \"title\": \"五维雷达图\", \"type\": \"composite_graph\"}]\n结论"
    
    cleaned, graphs = buffer.append(text)
    
    print(f"\n输入文本: {repr(text)}")
    print(f"清理后文本: {repr(cleaned)}")
    print(f"检测到图表数: {len(graphs)}")
    
    if graphs:
        graph = graphs[0]
        event = CustomEvent.custom_graph(
            message_id="test-msg",
            graph_id=graph.pid,
            graph_title=graph.title,
            graph_type=graph.type
        )
        print(f"\n生成的 SSE 事件:")
        print(f"   {event.to_sse()}")
    
    assert "[!graph:" not in cleaned, "图表标记应该被移除"
    print("\n✅ 测试通过!")


def test_industry_report_chart_event():
    chart = {
        "schema_version": "industry-report-chart/v1",
        "renderer": "echarts",
        "chart_id": "dram-trend",
    }
    event = CustomEvent.industry_report_chart(
        message_id="msg-report",
        contract="industry-report-chart/v1",
        chart=chart,
    ).to_dict()

    assert event["type"] == "CUSTOM"
    assert event["name"] == "industry_report_chart"
    assert event["value"]["messageId"] == "msg-report"
    assert event["value"]["chart"]["chart_id"] == "dram-trend"


def test_cross_chunk_parsing():
    """测试跨 chunk 解析"""
    print("\n" + "=" * 60)
    print("测试跨 Chunk 解析")
    print("=" * 60)
    
    buffer = GraphBuffer()
    
    # 模拟图表标记被拆分到多个 chunk
    chunks = [
        "分析结果：\n[!graph: {\"pi",
        "d\": 2, \"title\": \"F10财务分析\", \"type\": \"composite_graph\"}]\n后续内容"
    ]
    
    print(f"\nChunk 1: {repr(chunks[0])}")
    cleaned1, graphs1 = buffer.append(chunks[0])
    print(f"  清理后: {repr(cleaned1)}, 图表数: {len(graphs1)}")
    
    print(f"\nChunk 2: {repr(chunks[1])}")
    cleaned2, graphs2 = buffer.append(chunks[1])
    print(f"  清理后: {repr(cleaned2)}, 图表数: {len(graphs2)}")
    
    # 刷新
    final_text, final_graphs = buffer.flush()
    print(f"\nFlush: {repr(final_text)}, 图表数: {len(final_graphs)}")
    
    all_graphs = graphs1 + graphs2 + final_graphs
    print(f"\n总图表数: {len(all_graphs)}")
    
    if all_graphs:
        for g in all_graphs:
            print(f"  🎯 pid={g.pid}, title={g.title}")
        print("\n✅ 跨 chunk 解析成功!")
    else:
        print("\n⚠️ 未检测到图表，可能需要进一步优化")


if __name__ == "__main__":
    test_custom_event_format()
    test_graph_buffer_with_custom_event()
    test_cross_chunk_parsing()
    test_industry_report_chart_event()
