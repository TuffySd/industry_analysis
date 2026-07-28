#!/usr/bin/env python
"""
测试 messages API 的图表事件输出

Usage:
    uv run python test_api_graph.py
"""
import httpx
import json
import asyncio

# API 配置
BASE_URL = "http://10.15.46.58:9000"
SESSION_ID = "86153341-8c4f-49bb-8068-52f2507a9ac4"
TOKEN = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJiMjJkNDE2Yy01NWJmLTQ4MjgtOWQxZS1iMGJlY2I4NTczNDIiLCJleHAiOjE3NzQyNTIwMzJ9.NF_Tfn2c5s-FsY4wEVDDbp-VTu1otSbHKB7USUbn-ic"


async def test_messages_api():
    """测试 messages API 并打印所有事件"""
    url = f"{BASE_URL}/api/sessions/{SESSION_ID}/messages"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {TOKEN}"
    }
    payload = {
        # "content": '请分析海伦哲的主力资金情况，并输出[!graph: {"pid": 3, "title": "主力资金表现", "type": "bar_graph"}]图表'
        "content": '分析海伦哲的主力资金情况'
        # "content": '中国平安北上资金流入量与股价表现是否正相关'
    }
    
    print("=" * 60)
    print("测试 Messages API - 事件检测")

    print("=" * 60)
    print(f"URL: {url}")
    print(f"Payload: {json.dumps(payload, ensure_ascii=False)}")
    print()
    
    event_count = 0
    event_list = []
    graph_events = []
    
    async with httpx.AsyncClient(timeout=1200, trust_env=False) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as response:
            print(f"Status: {response.status_code}")
            if response.status_code != 200:
                try:
                    print(f"[ERROR]: {response.text}")
                except Exception as e:
                    print(f"[EXCEPTION]: {e}")
            print("-" * 60)
            
            async for line in response.aiter_lines():
                if not line.strip():
                    continue
                
                # 解析 SSE 数据
                if line.startswith("data: "):
                    try:
                        print(line)

                        data = json.loads(line[6:])
                        event_list.append(data)
                        event_count += 1
                        
                        event_type = data.get("type", "unknown")
                        # # 高亮显示 CUSTOM 事件
                        if event_type == "CUSTOM":
                            if data.get('name') == 'graph':
                                graph_events.append(data)
                                print(f"\n🎯 [CUSTOM] Event #{event_count}")
                                print(f"   name: {data.get('name')}")
                                print(f"   value: {data.get('value')}")

                        # else:
                        #     # 简化输出其他事件
                        #     if event_type == "TEXT_MESSAGE_CONTENT":
                        #         delta = data.get("delta", "")
                        #         if len(delta) > 50:
                        #             delta = delta[:50] + "..."
                        #         print(f"[{event_type}] delta: {delta}")
                        #     else:
                        #         print(f"[{event_type}] {json.dumps({k:v for k,v in data.items() if k != 'delta'}, ensure_ascii=False)}")
                    except json.JSONDecodeError:
                        print(f"[EXCEPTION] {line}")
                else:
                    print(f"[LINE] {line}")
    
    print()
    print("=" * 60)
    print(f"ALL 事件数: {event_count}")
    print(f"CUSTOM 事件数: {len(graph_events)}")

    if graph_events:
        print("\n检测到的图表:")
        for g in graph_events:
            print(f"  - pid={g.get('graphId')}, title={g.get('title')}, type={g.get('graphType')}")
    
    print("=" * 60)
    # print(event_list)


if __name__ == "__main__":
    asyncio.run(test_messages_api())
