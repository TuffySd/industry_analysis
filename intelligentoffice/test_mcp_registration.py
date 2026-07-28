#!/usr/bin/env python3
"""
测试 MCP 配置加载和注册
"""
import asyncio
import os
import sys

# 添加项目路径
backend_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, backend_dir)

from src.tools.service.tool_service import ToolService
from src.app.config import settings


async def test_mcp_registration():
    """测试 MCP 注册"""
    print("="*80)
    print("测试 MCP 工具注册")
    print("="*80)
    
    # 检查 API Key
    print(f"\n1. 检查 API Key")
    if settings.DASHSCOPE_API_KEY:
        print(f"✓ DASHSCOPE_API_KEY 已配置 (前8位: {settings.DASHSCOPE_API_KEY[:8]}...)")
    else:
        print("✗ DASHSCOPE_API_KEY 未配置")
        return
    
    # 创建 ToolService
    print(f"\n2. 创建 ToolService")
    tool_service = ToolService()
    print(f"✓ MCP 配置目录: {tool_service._mcp_configs_dir}")
    
    # 加载配置文件
    print(f"\n3. 加载 MCP 配置文件")
    configs = await tool_service.load_mcp_configs_from_dir()
    print(f"✓ 找到 {len(configs)} 个激活的 MCP 配置")
    for config in configs:
        print(f"  - {config['name']}: {config['config']['name']}")
    
    # 注册 MCP 客户端
    print(f"\n4. 注册 MCP 客户端")
    try:
        registered_count = await tool_service.register_mcp_from_configs()
        print(f"✓ 成功注册 {registered_count} 个 MCP 客户端")
    except Exception as e:
        print(f"✗ 注册失败: {e}")
        import traceback
        traceback.print_exc()
        return
    
    # 列出注册的工具
    print(f"\n5. 列出已注册的工具")
    registered_info = tool_service.list_registered_tools()
    print(f"✓ MCP 工具总数: {registered_info['total_mcp_tools']}")
    print(f"✓ Agent Skills: {registered_info['total_skills']}")
    
    if registered_info['mcp_tools']:
        print(f"\n已注册的 MCP 工具:")
        for tool in registered_info['mcp_tools']:
            print(f"  - {tool['name']}: {tool['description'][:60]}...")
    
    # 获取 toolkit
    print(f"\n6. 验证 Toolkit")
    toolkit = tool_service.get_toolkit()
    tool_schemas = toolkit.get_json_schemas()
    print(f"✓ Toolkit 包含 {len(tool_schemas)} 个工具")
    
    print("\n" + "="*80)
    print("测试完成")
    print("="*80)


if __name__ == "__main__":
    asyncio.run(test_mcp_registration())
