"""
测试记忆管理集成

验证 OneAgent 是否成功集成了记忆管理功能
"""

import asyncio
from src.intent.memory_service import get_memory_service
from src.intent.one_agent import AgentFactory


async def test_memory_integration():
    """测试记忆管理集成"""
    print("=== 测试记忆管理集成 ===\n")
    
    # 1. 获取记忆服务
    memory_service = await get_memory_service()
    print("✓ 记忆服务初始化成功")
    
    # 2. 为测试用户创建记忆管理器
    test_user_id = "test_user_001"
    memory_manager = await memory_service.get_memory_manager(test_user_id)
    print(f"✓ 为用户 {test_user_id} 创建记忆管理器")
    
    # 3. 设置用户画像
    from src.intent.memory.user_profile import RiskLevel
    memory_manager.user_profile.set_static_attr("age", 30)
    memory_manager.user_profile.set_static_attr("occupation", "软件工程师")
    memory_manager.user_profile.update_risk_tolerance(RiskLevel.C3, "初始设置")
    memory_manager.user_profile.add_interest("科技股", 2.0)
    memory_manager.user_profile.add_interest("AI概念", 1.5)
    print("✓ 用户画像设置完成")
    
    # 4. 创建 Agent（注入记忆管理器）
    agent = AgentFactory.create_chat_agent(
        toolkit=None,  # 暂不使用工具
        memory_manager=memory_manager,
        user_id=test_user_id
    )
    print("✓ Agent 创建成功（已注入记忆管理器）")
    
    # 5. 模拟对话
    print("\n--- 模拟对话 1 ---")
    await memory_manager.add_interaction(
        user_message="我想了解一下最近科技股的表现",
        assistant_message="最近科技股整体表现不错，尤其是AI相关概念股涨幅明显。"
    )
    print("✓ 对话 1 已保存到记忆")
    
    print("\n--- 模拟对话 2 ---")
    await memory_manager.add_interaction(
        user_message="我的风险偏好是稳健型",
        assistant_message="了解，已记录您的风险偏好为稳健型。我会为您推荐中低风险的投资产品。"
    )
    print("✓ 对话 2 已保存到记忆")
    
    # 6. 查看记忆统计
    stats = await memory_manager.get_memory_stats()
    print("\n--- 记忆统计 ---")
    print(f"短期记忆: {stats['short_term']}")
    print(f"用户画像: {stats['profile']}")
    
    # 7. 获取 Agent 上下文
    context = await memory_manager.get_context_for_agent(
        query="科技股投资建议",
        include_profile=True
    )
    print("\n--- Agent 上下文 ---")
    print(f"短期记忆消息数: {len(context['short_term_messages'])}")
    print(f"长期记忆: {len(context['long_term_memories'])} 条")
    print(f"\n用户画像注入到 System Prompt:")
    print(context['user_profile'])
    
    # 8. 测试会话归档
    print("\n--- 测试会话归档 ---")
    await memory_manager.archive_session("test_session_001")
    print("✓ 会话已归档到长期记忆")
    
    # 9. 等待异步任务完成
    print("\n--- 等待异步任务 ---")
    await memory_manager.wait_pending_tasks()
    print("✓ 所有异步任务已完成")
    
    print("\n=== 测试完成 ===")
    print("✅ 记忆管理已成功集成到 OneAgent!")


async def test_memory_service_singleton():
    """测试记忆服务单例模式"""
    print("\n=== 测试单例模式 ===\n")
    
    service1 = await get_memory_service()
    service2 = await get_memory_service()
    
    assert service1 is service2, "记忆服务应该是单例"
    print("✓ 记忆服务单例模式正常")


async def main():
    """运行所有测试"""
    await test_memory_integration()
    await test_memory_service_singleton()


if __name__ == "__main__":
    asyncio.run(main())
