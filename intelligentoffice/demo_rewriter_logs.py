"""
演示改写日志输出效果

这个脚本展示了在实际ChatService中改写问题时的完整日志输出
"""

import asyncio
from src.intent.memory_service import get_memory_service
from src.intent.rewriter import RewriterPipeline
from src.intent.memory.user_profile import RiskLevel


async def demo_single_rewrite():
    """演示单个问题的改写日志"""
    
    # 获取记忆服务
    memory_service = await get_memory_service()
    memory_manager = await memory_service.get_memory_manager("demo_user")
    
    # 设置用户画像
    memory_manager.user_profile.set_static_attr("name", "李四")
    memory_manager.user_profile.update_risk_tolerance(RiskLevel.C3, "中等风险")
    
    # 添加历史对话
    memory_manager.short_term_memory.add_from_dict(
        "user", "我想买一些科技股"
    )
    memory_manager.short_term_memory.add_from_dict(
        "assistant", "好的，科技股板块最近表现不错。您对哪些公司感兴趣？"
    )
    memory_manager.short_term_memory.add_from_dict(
        "user", "我持有300750宁德时代500股"
    )
    
    # 模拟用户输入
    user_input = "灵德今天割肉了，收益-10%"
    user_id = "demo_user"
    session_id = "demo_session_001"
    
    # ===== 以下是ChatService中的改写逻辑 =====
    print(f"\n{'='*100}")
    print("🔄 问题改写处理开始")
    print(f"{'='*100}")
    print(f"📝 原始问题: {user_input}")
    print(f"👤 用户ID: {user_id}")
    print(f"💬 会话ID: {session_id}")
    
    # 打印用户上下文
    risk_level = memory_manager.user_profile.static_attrs.get('risk_tolerance')
    if risk_level:
        print(f"⚠️  用户风险等级: {risk_level}")
    
    # 打印短期记忆摘要
    recent_messages = list(memory_manager.short_term_memory.messages)[-3:]
    if recent_messages:
        print(f"\n💭 短期记忆上下文 (最近{len(recent_messages)}条):")
        for i, msg in enumerate(recent_messages, 1):
            role = msg.role if hasattr(msg, 'role') else 'unknown'
            content = msg.content if hasattr(msg, 'content') else str(msg)
            content_preview = content[:50] + '...' if len(content) > 50 else content
            print(f"   {i}. [{role}] {content_preview}")
    
    print(f"\n{'─'*100}")
    print("⚙️  执行改写...")
    
    # 创建改写管道
    rewriter = RewriterPipeline(
        enable_ner=True,
        enable_correction=True,
        enable_normalization=True,
        enable_enrichment=True
    )
    
    # 执行改写
    rewrite_result = rewriter.rewrite(
        text=user_input,
        user_id=user_id,
        session_id=session_id,
        short_term_memory=recent_messages,
        user_profile={
            'risk_tolerance': memory_manager.user_profile.static_attrs.get('risk_tolerance'),
            'holding_status': memory_manager.user_profile.dynamic_attrs.get('holding_status', {})
        }
    )
    
    rewritten_text = rewrite_result.final_text
    
    print(f"\n{'─'*100}")
    print("✅ 改写完成")
    print(f"{'─'*100}")
    
    # 详细改写结果
    print(f"\n📊 改写结果详情:")
    print(f"   ├─ 原始文本: {user_input}")
    print(f"   └─ 改写文本: {rewritten_text}")
    
    # 改写统计
    print(f"\n📈 改写统计:")
    print(f"   ├─ 纠正数量: {len(rewrite_result.corrections)}处")
    print(f"   ├─ 术语映射: {len(rewrite_result.term_mappings)}个")
    print(f"   ├─ 识别实体: {len(rewrite_result.entities)}个")
    print(f"   ├─ 执行阶段: {' → '.join(rewrite_result.stages_applied)}")
    print(f"   └─ 置信度: {rewrite_result.confidence:.2%}")
    
    # 纠正详情
    if rewrite_result.corrections:
        print(f"\n🔧 纠正详情:")
        for i, corr in enumerate(rewrite_result.corrections, 1):
            corr_type = corr['type']
            original = corr['original']
            corrected = corr['corrected']
            print(f"   {i}. [{corr_type}] '{original}' → '{corrected}'")
    
    # 术语映射详情
    if rewrite_result.term_mappings:
        print(f"\n📚 术语标准化:")
        for i, (user_term, std_term) in enumerate(rewrite_result.term_mappings.items(), 1):
            print(f"   {i}. '{user_term}' → '{std_term}'")
    
    # 实体识别详情
    if rewrite_result.entities:
        print(f"\n🏷️  识别实体:")
        for entity_type, entities in rewrite_result.entities.items():
            if entities:
                print(f"   ├─ {entity_type}: {entities[:3]}{'...' if len(entities) > 3 else ''}")
    
    print(f"\n{'='*100}")
    print(f"🚀 改写后的问题将传递给Agent: {rewritten_text}")
    print(f"{'='*100}\n")
    
    # 展示改写效果
    print("\n" + "="*100)
    print("💡 改写效果对比")
    print("="*100)
    print(f"原始输入: {user_input}")
    print(f"改写输出: {rewritten_text}")
    print("\n优化点:")
    print("  ✅ 纠正了股票名称错误（灵德 → 宁德时代）")
    print("  ✅ 标准化了用户俗语（割肉 → 止损平仓）")
    print("  ✅ 修复了数值逻辑（收益-10% → 亏损10%）")
    print("  ✅ 增强了上下文（添加风险等级和历史对话）")
    print("="*100)


if __name__ == "__main__":
    asyncio.run(demo_single_rewrite())
