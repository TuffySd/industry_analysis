"""
记忆管理使用示例

展示如何集成和使用记忆管理系统
"""

import asyncio
from src.intent.memory import MemoryManager, ShortTermMemory, LongTermMemory, UserProfile


async def example_basic_usage():
    """基础使用示例"""
    print("=== 基础使用示例 ===\n")

    session_id = "session_001"

    # 1. 创建记忆管理器
    manager = MemoryManager(
        user_id="user_001",
        stm_config={
            "max_turns": 10,
            "max_tokens": 4000,
            "compression_threshold": 0.8,
        },
    )

    # 2. 添加用户交互
    await manager.add_interaction(
        user_message="我想了解一下贵州茅台最近的表现",
        assistant_message="贵州茅台(600519)最近表现稳定，股价在2300元左右波动。",
        session_id=session_id,
        metadata={"stock_code": "600519"},
    )

    await manager.add_interaction(
        user_message="我的风险偏好是稳健型",
        assistant_message="了解，已记录您的风险偏好为稳健型。我会为您推荐低风险的投资产品。",
        session_id=session_id,
    )

    # 3. 获取上下文（用于Agent）
    context = await manager.get_context_for_agent(
        session_id=session_id,
        query="茅台股票分析",
        include_profile=True,
    )

    print("短期记忆消息数:", len(context["short_term_messages"]))
    print("用户画像:", context["user_profile"])

    # 4. 添加工具调用结果
    await manager.add_tool_result(
        tool_name="股票查询",
        tool_input={"code": "600519"},
        tool_output={"price": 2350, "change": "+1.2%"},
        session_id=session_id,
    )

    # 5. 等待异步任务完成
    await manager.wait_pending_tasks()

    # 6. 查看统计
    stats = await manager.get_memory_stats(session_id=session_id)
    print("\n记忆统计:", stats)


async def example_short_term_memory():
    """短期记忆示例"""
    print("\n=== 短期记忆示例 ===\n")

    stm = ShortTermMemory(
        user_id="user_001",
        session_id="session_demo",
        max_turns=5,
        max_tokens=1000,
    )

    # 添加多轮对话
    for i in range(10):
        await stm.add_from_dict("user", f"用户消息 {i+1}")
        await stm.add_from_dict("assistant", f"助手回复 {i+1}")

    # 获取上下文
    context = await stm.get_context()
    has_summary = await stm.has_summary()
    print(f"保留的消息数: {len(context)}")
    print(f"是否有压缩摘要: {has_summary}")

    # 提取金融实体（静态方法，不依赖状态）
    text = "我想买入600519茅台股票，投资10万元"
    entities = ShortTermMemory.extract_financial_entities(text)
    print(f"\n提取的实体: {entities}")


async def example_user_profile():
    """用户画像示例"""
    print("\n=== 用户画像示例 ===\n")
    
    profile = UserProfile(user_id="user_002")
    
    # 设置静态属性
    profile.set_static_attr("age", 35)
    profile.set_static_attr("occupation", "工程师")
    profile.set_static_attr("income_level", "high")
    
    # 更新风险承受能力
    from src.intent.memory.user_profile import RiskLevel
    profile.update_risk_tolerance(RiskLevel.C4, reason="用户明确表示可承受较高风险")
    
    # 添加关注主题
    profile.add_interest("科技股", weight=2.0)
    profile.add_interest("新能源", weight=1.5)
    profile.add_interest("医疗健康", weight=1.0)
    
    # 更新持仓
    profile.update_holding_status(
        symbol="600519",
        quantity=100,
        cost=2000,
        current_price=2350
    )
    
    # 添加标签
    profile.add_tag("价值投资者")
    profile.add_tag("长期持有")
    
    # 行为推断
    profile.infer_from_behavior(
        action="query",
        context={"query": "我想找一些稳健的低风险理财产品"}
    )
    
    # 生成System Prompt上下文
    prompt_context = profile.get_system_prompt_context()
    print("System Prompt上下文:\n", prompt_context)
    
    # 导出
    profile_json = profile.to_json()
    print(f"\n画像JSON长度: {len(profile_json)} 字符")


async def example_agent_integration():
    """Agent集成示例"""
    print("\n=== Agent集成示例 ===\n")

    # 模拟Agent执行流程
    manager = MemoryManager(user_id="user_003")
    session_id = "session_001"

    # Step 1: 用户提问
    user_query = "帮我分析一下茅台股票值不值得买"

    # Step 2: 获取上下文（包含记忆）
    context = await manager.get_context_for_agent(
        session_id=session_id,
        query=user_query,
        include_profile=True,
        retrieve_ltm=True,
    )

    # Step 3: Agent调用工具（异步保存工具结果）
    await manager.add_tool_result(
        tool_name="股票基本面分析",
        tool_input={"code": "600519"},
        tool_output={
            "pe_ratio": 35.6,
            "pb_ratio": 12.3,
            "roe": 0.32,
            "conclusion": "估值偏高但基本面优秀",
        },
        session_id=session_id,
        importance=0.8,
    )

    # Step 4: Agent生成回复
    assistant_reply = "根据基本面分析，茅台当前PE为35.6，虽然估值偏高，但ROE达到32%，基本面优秀。考虑到您的稳健型风险偏好，建议小仓位参与。"

    # Step 5: 保存交互（异步更新长期记忆和用户画像）
    await manager.add_interaction(
        user_message=user_query,
        assistant_message=assistant_reply,
        session_id=session_id,
        metadata={"tool_used": "股票基本面分析"},
    )

    # Step 6: 等待所有异步任务完成（可选，不影响主流程）
    await manager.wait_pending_tasks()

    print("Agent执行完成，记忆已异步更新")

    # Step 7: 会话结束时归档
    await manager.archive_session(session_id=session_id)
    print("会话已归档到长期记忆")


async def example_memory_retrieval():
    """记忆检索示例"""
    print("\n=== 记忆检索示例 ===\n")
    
    manager = MemoryManager(user_id="user_004")
    session_id = "session_004"

    # 模拟添加一些历史交互
    interactions = [
        ("我想买入茅台", "已记录您对茅台的关注"),
        ("帮我查看医疗板块", "医疗板块今日涨幅2.3%"),
        ("我的持仓收益如何", "您的总收益为+12.5%"),
    ]

    for user_msg, asst_msg in interactions:
        await manager.add_interaction(user_msg, asst_msg, session_id=session_id)
    
    await manager.wait_pending_tasks()
    
    # 检索相关记忆
    query = "我之前关注过哪些股票？"
    memories = await manager.retrieve_offline_memory(
        query=query,
        memory_types=["conversation"]
    )
    
    print(f"检索到 {len(memories)} 条相关记忆")
    for mem in memories:
        print(f"- {mem.summary}")


async def main():
    """运行所有示例"""
    await example_basic_usage()
    await example_short_term_memory()
    await example_user_profile()
    await example_agent_integration()
    await example_memory_retrieval()


if __name__ == "__main__":
    asyncio.run(main())
