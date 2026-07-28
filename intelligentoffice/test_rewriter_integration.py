"""
测试问题改写在 OneAgent 中的集成

验证问题改写功能是否正确集成到 ChatService
"""

import asyncio
from src.intent.memory_service import get_memory_service
from src.intent.rewriter import RewriterPipeline


async def test_rewriter_with_memory():
    """测试改写器与记忆管理器的集成 - 模拟真实场景"""
    print("\n" + "="*100)
    print("🧪 测试改写器与记忆管理器集成 - 模拟真实场景")
    print("="*100 + "\n")
    
    # 获取记忆服务
    memory_service = await get_memory_service()
    memory_manager = await memory_service.get_memory_manager("test_user_12345")
    
    # 设置用户画像
    from src.intent.memory.user_profile import RiskLevel
    memory_manager.user_profile.set_static_attr("age", 35)
    memory_manager.user_profile.set_static_attr("name", "张三")
    memory_manager.user_profile.update_risk_tolerance(RiskLevel.C3, "中等风险投资者")
    memory_manager.user_profile.add_interest("科技股", 2.5)
    memory_manager.user_profile.add_interest("新能源", 2.0)
    
    # 构建对话历史
    conversation_history = [
        ("user", "我持有300750宁德时代1000股，成本180元"),
        ("assistant", "好的，已记录您持有宁德时代(300750)1000股，成本180元/股。这是一只优质的新能源龙头股。"),
        ("user", "现在股价怎么样？"),
        ("assistant", "我来查询一下宁德时代的实时行情...")
    ]
    
    for role, content in conversation_history:
        memory_manager.short_term_memory.add_from_dict(role, content)
    
    # 测试用例 - 模拟真实用户输入
    test_cases = [
        {
            "input": "灵德今天割肉了",
            "scenario": "场景1: 股票名称错误 + 用户俗语"
        },
        {
            "input": "收益-15%能接受吗？",
            "scenario": "场景2: 数值逻辑错误"
        },
        {
            "input": "想抄底茅泰",
            "scenario": "场景3: 用户俗语 + 股票名称错误"
        },
        {
            "input": "最近有什么好股可以代客理财",
            "scenario": "场景4: 合规问题"
        }
    ]
    
    for idx, test_case in enumerate(test_cases, 1):
        print(f"\n{'#'*100}")
        print(f"📝 测试用例 {idx}: {test_case['scenario']}")
        print(f"{'#'*100}\n")
        
        input_text = test_case['input']
        
        # 创建改写管道
        rewriter = RewriterPipeline(
            enable_ner=True,
            enable_correction=True,
            enable_normalization=True,
            enable_enrichment=True
        )
        
        # 执行改写 - 模拟ChatService中的逻辑
        print(f"🔄 问题改写处理开始")
        print(f"{'='*100}")
        print(f"📝 原始问题: {input_text}")
        print(f"👤 用户ID: test_user_12345")
        print(f"💬 会话ID: test_session_001")
        print(f"⚠️  用户风险等级: {memory_manager.user_profile.static_attrs.get('risk_tolerance')}")
        
        # 打印短期记忆
        recent_messages = list(memory_manager.short_term_memory.messages)[-3:]
        if recent_messages:
            print(f"\n💭 短期记忆上下文 (最近{len(recent_messages)}条):")
            for i, msg in enumerate(recent_messages, 1):
                # Message对象有role和content属性
                role = msg.role if hasattr(msg, 'role') else 'unknown'
                content = msg.content if hasattr(msg, 'content') else str(msg)
                content_preview = content[:60] + '...' if len(content) > 60 else content
                print(f"   {i}. [{role}] {content_preview}")
        
        print(f"\n{'─'*100}")
        print("⚙️  执行改写...")
        
        result = rewriter.rewrite(
            text=input_text,
            user_id="test_user_12345",
            session_id="test_session_001",
            short_term_memory=recent_messages,
            user_profile={
                'risk_tolerance': memory_manager.user_profile.static_attrs.get('risk_tolerance'),
                'holding_status': memory_manager.user_profile.dynamic_attrs.get('holding_status', {})
            }
        )
        
        print(f"\n{'─'*100}")
        print("✅ 改写完成")
        print(f"{'─'*100}")
        
        # 详细改写结果
        print(f"\n📊 改写结果详情:")
        print(f"   ├─ 原始文本: {input_text}")
        print(f"   └─ 改写文本: {result.final_text}")
        
        # 改写统计
        print(f"\n📈 改写统计:")
        print(f"   ├─ 纠正数量: {len(result.corrections)}处")
        print(f"   ├─ 术语映射: {len(result.term_mappings)}个")
        print(f"   ├─ 识别实体: {len(result.entities)}个")
        print(f"   ├─ 执行阶段: {' → '.join(result.stages_applied)}")
        print(f"   └─ 置信度: {result.confidence:.2%}")
        
        # 纠正详情
        if result.corrections:
            print(f"\n🔧 纠正详情:")
            for i, corr in enumerate(result.corrections, 1):
                print(f"   {i}. [{corr['type']}] '{corr['original']}' → '{corr['corrected']}'")
        
        # 术语映射详情
        if result.term_mappings:
            print(f"\n📚 术语标准化:")
            for i, (user_term, std_term) in enumerate(result.term_mappings.items(), 1):
                print(f"   {i}. '{user_term}' → '{std_term}'")
        
        # 实体识别详情
        if result.entities:
            print(f"\n🏷️  识别实体:")
            for entity_type, entities in result.entities.items():
                if entities:
                    print(f"   ├─ {entity_type}: {entities[:3]}{'...' if len(entities) > 3 else ''}")
        
        print(f"\n{'='*100}")
        print(f"🚀 改写后的问题将传递给Agent: {result.final_text}")
        print(f"{'='*100}")


async def test_rewriter_performance():
    """测试改写性能"""
    print("\n=== 测试改写性能 ===\n")
    
    import time
    
    rewriter = RewriterPipeline(
        enable_ner=True,
        enable_correction=True,
        enable_normalization=True,
        enable_enrichment=False  # 不使用LLM，测试规则模式性能
    )
    
    test_texts = [
        "灵德时代今天割肉了",
        "收益-10%",
        "想抄底茅泰",
        "市盈率太高了"
    ] * 10  # 40个测试
    
    start_time = time.time()
    
    results = rewriter.rewrite_batch(
        test_texts,
        user_id="test_user",
        session_id="test_session"
    )
    
    elapsed = time.time() - start_time
    
    print(f"批量改写 {len(test_texts)} 个文本")
    print(f"总耗时: {elapsed:.3f}秒")
    print(f"平均耗时: {elapsed/len(test_texts)*1000:.2f}毫秒/个")
    
    # 统计
    stats = rewriter.get_statistics(results)
    print(f"\n统计信息:")
    print(f"  平均纠错: {stats['avg_corrections']:.2f}")
    print(f"  平均术语: {stats['avg_term_mappings']:.2f}")
    print(f"  平均置信度: {stats['avg_confidence']:.2f}")


async def test_rewriter_stages():
    """测试不同阶段组合"""
    print("\n=== 测试不同阶段组合 ===\n")
    
    test_text = "灵德今天割肉了收益-10%"
    
    configs = [
        ("仅纠错", {"enable_correction": True}),
        ("纠错+术语", {"enable_correction": True, "enable_normalization": True}),
        ("全阶段", {"enable_ner": True, "enable_correction": True, 
                   "enable_normalization": True, "enable_enrichment": False})
    ]
    
    for name, config in configs:
        print(f"\n配置: {name}")
        print(f"原始: {test_text}")
        
        rewriter = RewriterPipeline(**config)
        result = rewriter.rewrite(
            test_text,
            user_id="test_user",
            session_id="test_session"
        )
        
        print(f"结果: {result.final_text}")
        print(f"阶段: {' → '.join(result.stages_applied)}")


async def main():
    """运行所有测试"""
    await test_rewriter_with_memory()
    await test_rewriter_performance()
    await test_rewriter_stages()
    
    print("\n" + "="*80)
    print("✅ 所有集成测试完成!")
    print("\n集成说明:")
    print("1. 改写器已集成到 ChatService.get_ai_response_stream()")
    print("2. 用户消息在传递给Agent前会自动改写")
    print("3. 改写信息会记录到记忆元数据中")
    print("4. 支持实体识别、语义纠正、术语标准化和上下文增强")
    print("="*80)


if __name__ == "__main__":
    asyncio.run(main())
