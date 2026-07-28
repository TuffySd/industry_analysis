#!/usr/bin/env python
"""
测试 GraphBuffer 和 CustomEvent 的流式输出

模拟 raw_chat.md 中的场景，验证：
1. [!graph: {...}] 标记被正确解析
2. 文本中不包含标记
3. parameters 字段被正确提取
"""
from src.executor.graph_parser import GraphBuffer, GraphInfo
from src.executor.ag_ui_event import CustomEvent


def test_raw_chat_scenario():
    """
    模拟 raw_chat.md 中的流式输出场景
    """
    print("=" * 70)
    print("测试 raw_chat.md 场景")
    print("=" * 70)
    
    # 模拟 LLM 流式输出的 chunk（参考 raw_chat.md 第30-42行）
    chunks = [
        "。\n\n[!",
        "graph: {\"",
        "pid\": 3",
        ", \"title\":",
        " \"主力资金表现\",",
        " \"type\": \"",
        "bar_graph\", \"",
        "parameters\": {\"code",
        "\": \"SZ3",
        "0020",
        "1\", \"type",
        "\": \"stock\"}}",
        "]\n\n**结论",
        "**：资金面",
    ]
    
    buffer = GraphBuffer()
    all_cleaned = []
    all_graphs = []
    
    print("\n处理 chunks:")
    print("-" * 70)
    
    for i, chunk in enumerate(chunks):
        cleaned, graphs = buffer.append(chunk)
        all_cleaned.append(cleaned)
        all_graphs.extend(graphs)
        
        if cleaned or graphs:
            print(f"Chunk {i+1:2d}: {repr(chunk)}")
            print(f"         -> cleaned: {repr(cleaned)}")
            if graphs:
                for g in graphs:
                    print(f"         -> graph: pid={g.pid}, title={g.title}, type={g.type}")
                    print(f"                  parameters={g.parameters}")
            print()
    
    # 刷新
    final_text, final_graphs = buffer.flush()
    if final_text:
        all_cleaned.append(final_text)
    all_graphs.extend(final_graphs)
    
    # 合并结果
    full_cleaned = "".join(all_cleaned)
    
    print("-" * 70)
    print(f"完整清理后文本:\n{full_cleaned}")
    print()
    print(f"检测到的图表数: {len(all_graphs)}")
    
    # 验证
    assert "[!graph:" not in full_cleaned, "错误：输出中包含 [!graph: 标记"
    assert len(all_graphs) == 1, f"错误：应该检测到1个图表，实际 {len(all_graphs)}"
    
    graph = all_graphs[0]
    assert graph.pid == 3, f"错误：pid 应该是 3，实际 {graph.pid}"
    assert graph.title == "主力资金表现", f"错误：title 不正确"
    assert graph.type == "bar_graph", f"错误：type 不正确"
    assert graph.parameters == {"code": "SZ300201", "type": "stock"}, f"错误：parameters 不正确: {graph.parameters}"
    
    # 生成 CUSTOM 事件
    event = CustomEvent.custom_graph(
        message_id="test-msg-123",
        graph_id=graph.pid,
        graph_title=graph.title,
        graph_type=graph.type,
        parameters=graph.parameters
    )
    
    print("\n生成的 CUSTOM 事件:")
    print(event.to_sse())
    
    # 验证事件格式
    event_dict = event.to_dict()
    assert event_dict["type"] == "CUSTOM"
    assert event_dict["name"] == "graph"
    assert event_dict["value"]["graphId"] == 3
    assert event_dict["value"]["graphTitle"] == "主力资金表现"
    assert event_dict["value"]["graphType"] == "bar_graph"
    assert event_dict["value"]["parameters"] == {"code": "SZ300201", "type": "stock"}
    
    print("\n✅ 测试通过!")


def test_multiple_markers():
    """测试多个图表标记"""
    print("\n" + "=" * 70)
    print("测试多个图表标记")
    print("=" * 70)
    
    buffer = GraphBuffer()
    
    text = """分析结果：

[!graph: {"pid": 1, "title": "五维雷达图", "type": "composite_graph", "parameters": {"stock": "SH600004"}}]

一些文本

[!graph: {"pid": 3, "title": "主力资金表现", "type": "bar_graph", "parameters": {"code": "SZ300201"}}]

结论"""
    
    cleaned, graphs = buffer.append(text)
    final_text, final_graphs = buffer.flush()
    
    all_graphs = graphs + final_graphs
    all_text = cleaned + final_text
    
    print(f"输入文本:\n{text}")
    print()
    print(f"清理后文本:\n{all_text}")
    print()
    print(f"检测到的图表:")
    for g in all_graphs:
        print(f"  - pid={g.pid}, title={g.title}, type={g.type}")
        print(f"    parameters={g.parameters}")
    
    assert len(all_graphs) == 2
    assert "[!graph:" not in all_text
    
    print("\n✅ 测试通过!")


def test_expected_output_format():
    """测试期望的输出格式"""
    print("\n" + "=" * 70)
    print("测试期望的输出格式 (参考 raw_chat.md)")
    print("=" * 70)
    
    # 创建图表事件
    event = CustomEvent.custom_graph(
        message_id="183d4ead-4fa9-4f2f-b01a-8bcf85cddc50",
        graph_id=3,
        graph_title="主力资金表现",
        graph_type="bar_graph",
        parameters={"code": "SH600004"}
    )
    
    print("\n期望格式:")
    print('data: {"type": "CUSTOM", "timestamp": ..., "name": "graph", "value": {"messageId": "183d4ead-4fa9-4f2f-b01a-8bcf85cddc50", "graphId": 3, "graphTitle": "主力资金表现", "graphType": "bar_graph", "parameters": {"code": "SH600004"}}}')
    
    print("\n实际输出:")
    print(event.to_sse())
    
    # 验证字段
    d = event.to_dict()
    assert d["type"] == "CUSTOM"
    assert d["name"] == "graph"
    assert d["value"]["messageId"] == "183d4ead-4fa9-4f2f-b01a-8bcf85cddc50"
    assert d["value"]["graphId"] == 3
    assert d["value"]["graphTitle"] == "主力资金表现"
    assert d["value"]["graphType"] == "bar_graph"
    assert d["value"]["parameters"] == {"code": "SH600004"}
    
    print("\n✅ 测试通过!")


def test_split_bracket_and_marker():
    """
    测试 '[' 和 '!graph:' 被拆分到不同 chunk 的情况
    这是用户报告的问题场景
    """
    print("\n" + "=" * 70)
    print("测试 '[' 和 '!graph:' 被拆分的情况")
    print("=" * 70)
    
    buffer = GraphBuffer()
    
    # 模拟用户报告的场景：'[' 和 '!graph:' 在不同 chunk
    chunks = [
        " 个百分点\n\n[",  # '[' 单独在末尾
        "!graph: {\"",      # '!graph:' 在下一个 chunk 开头
        "pid\": 4",
        ", \"title\":",
        " \"北上资金\",",
        " \"type\": \"",
        "line_graph\", \"",
        "parameters\": {\"code",
        "\": \"SZ3",
        "0020",
        "1\", \"type\":",
        " \"stock\"}}",
        "]\n\n北向资金",
    ]
    
    all_cleaned = []
    all_graphs = []
    
    print("\n处理 chunks:")
    print("-" * 70)
    
    for i, chunk in enumerate(chunks):
        cleaned, graphs = buffer.append(chunk)
        all_cleaned.append(cleaned)
        all_graphs.extend(graphs)
        
        if cleaned or graphs:
            print(f"Chunk {i+1:2d}: {repr(chunk)}")
            print(f"         -> cleaned: {repr(cleaned)}")
            if graphs:
                for g in graphs:
                    print(f"         -> graph: pid={g.pid}, title={g.title}")
            print()
    
    # 刷新
    final_text, final_graphs = buffer.flush()
    if final_text:
        all_cleaned.append(final_text)
    all_graphs.extend(final_graphs)
    
    full_cleaned = "".join(all_cleaned)
    
    print("-" * 70)
    print(f"完整清理后文本:\n{full_cleaned[:200]}...")
    print(f"\n检测到的图表数: {len(all_graphs)}")
    
    # 验证
    assert "[!graph:" not in full_cleaned, "错误：输出中包含 [!graph: 标记"
    assert "!graph:" not in full_cleaned, "错误：输出中包含 !graph: 片段"
    assert len(all_graphs) == 1, f"错误：应该检测到1个图表，实际 {len(all_graphs)}"
    
    graph = all_graphs[0]
    assert graph.pid == 4, f"错误：pid 应该是 4，实际 {graph.pid}"
    assert graph.title == "北上资金", f"错误：title 不正确"
    assert graph.type == "line_graph", f"错误：type 不正确"
    
    print("\n✅ 测试通过: '[' 和 '!graph:' 被正确处理")


if __name__ == "__main__":
    test_raw_chat_scenario()
    test_multiple_markers()
    test_expected_output_format()
    test_split_bracket_and_marker()
    print("\n" + "=" * 70)
    print("所有测试完成!")
    print("=" * 70)
