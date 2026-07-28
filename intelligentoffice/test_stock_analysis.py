"""
测试股票分析 skill 功能
"""
import asyncio
import sys
import os

# 添加项目根目录到路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.services.mcp_service import get_mcp_service
from src.executor.agents import AgentFactory
from agentscope.message import Msg


async def test_skill_registration():
    """测试 skill 注册功能"""
    print("=" * 60)
    print("测试 Skill 注册功能")
    print("=" * 60)

    # 获取 MCP 服务
    print("\n[1] 获取 MCP 服务...")
    mcp_service = await get_mcp_service()
    print("    ✓ MCP 服务已创建")

    # 注册股票分析 skill
    print("\n[2] 注册股票分析 skill...")
    try:
        mcp_service.register_skills("src/agents/skills/stock_analysis")
        print("    ✓ Skill 已注册")
    except Exception as e:
        print(f"    ✗ 注册失败: {e}")
        import traceback
        traceback.print_exc()
        return

    # 检查 skill 是否注册成功
    print("\n[3] 检查注册的 skills:")
    if mcp_service.toolkit.skills:
        for name, skill in mcp_service.toolkit.skills.items():
            print(f"    - 名称: {name}")
            print(f"      描述: {skill.get('description', 'N/A')}")
            print(f"      目录: {skill.get('dir', 'N/A')}")
    else:
        print("    ✗ 未找到注册的 skills")

    # 获取 skill prompt
    print("\n[4] 获取 Skill Prompt:")
    skill_prompt = mcp_service.toolkit.get_agent_skill_prompt()
    if skill_prompt:
        print("    " + "-" * 50)
        for line in skill_prompt.split("\n"):
            print("    " + line)
        print("    " + "-" * 50)
    else:
        print("    ✗ 未获取到 skill prompt")

    # 创建 agent
    print("\n[5] 创建 Agent...")
    agent = AgentFactory.create_chat_agent(toolkit=mcp_service.get_toolkit())
    print(f"    ✓ Agent '{agent.name}' 已创建")

    # 检查系统提示
    print("\n[6] 检查系统提示:")
    print("    " + "-" * 50)
    print(agent.system_prompt)
    print("    " + "-" * 50)

    print("\n" + "=" * 60)
    print("测试完成")
    print("=" * 60)


async def test_agent_with_mock():
    """测试 Agent 响应（不连接 MCP 服务器）"""
    print("\n" + "=" * 60)
    print("测试 Agent 响应（模拟模式）")
    print("=" * 60)

    # 获取 MCP 服务
    print("\n[1] 获取 MCP 服务并注册 skill...")
    mcp_service = await get_mcp_service()
    # 检查 skill 是否已注册
    if "stock_analysis" not in mcp_service.toolkit.skills:
        mcp_service.register_skills("src/agents/skills/stock_analysis")
        print("    ✓ MCP 服务已创建，skill 已注册")
    else:
        print("    ✓ MCP 服务已创建，skill 已存在")

    # 创建 agent
    print("\n[2] 创建 Agent...")
    agent = AgentFactory.create_chat_agent(toolkit=mcp_service.get_toolkit())
    print(f"    ✓ Agent '{agent.name}' 已创建")

    # 测试用例
    test_cases = [
        {
            "name": "股票相关查询",
            "input": "苹果股票今天多少钱？",
        },
        {
            "name": "普通聊天",
            "input": "你好，今天天气怎么样？",
        },
    ]

    print("\n" + "=" * 60)
    print("开始测试用例")
    print("=" * 60)

    for i, test_case in enumerate(test_cases, 1):
        print(f"\n[测试 {i}] {test_case['name']}")
        print(f"输入: {test_case['input']}")
        print("-" * 60)

        try:
            # 创建消息
            message = Msg(name="user", role="user", content=test_case['input'])

            # 获取响应
            response = await agent.reply(message)

            print(f"响应:\n{response.content}")
            print("-" * 60)
        except Exception as e:
            print(f"✗ 错误: {e}")
            import traceback
            traceback.print_exc()

    print("\n" + "=" * 60)
    print("测试完成")
    print("=" * 60)


async def main():
    """主函数"""
    # 测试 skill 注册
    await test_skill_registration()

    # 测试 agent 响应
    await test_agent_with_mock()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n\n测试被中断")
    except Exception as e:
        print(f"\n\n测试失败: {e}")
        import traceback
        traceback.print_exc()