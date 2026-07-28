"""
测试问题改写模块
"""

import asyncio
from src.intent.rewriter import (
    FinancialNER,
    NERContext,
    SemanticCorrector,
    TermNormalizer,
    ContextEnricher,
    RewriterPipeline
)


def test_entity_recognition():
    """测试实体识别"""
    print("=== 测试实体识别 ===\n")
    
    ner = FinancialNER()
    
    test_cases = [
        "我想买入600519茅台，投资10万元",
        "昨天灵德时代涨了5%",
        "我的风险偏好是稳健型，想加仓科技股"
    ]
    
    for text in test_cases:
        print(f"文本: {text}")
        
        context = NERContext(
            session_id="test_session",
            user_id="test_user",
            stage="TERMINOLOGY"
        )
        
        result = ner.recognize(text, context)
        print(f"识别到 {len(result.entities)} 个实体:")
        for entity in result.entities:
            print(f"  - {entity.type}: {entity.text} -> {entity.value}")
        print()


def test_semantic_correction():
    """测试语义纠正"""
    print("\n=== 测试语义纠正 ===\n")
    
    corrector = SemanticCorrector()
    
    test_cases = [
        "灵德时代今天表现不错",
        "我的收益-10%了",
        "想做代客理财",
        "茅泰股票可以买吗"
    ]
    
    for text in test_cases:
        print(f"原始: {text}")
        corrected, corrections = corrector.correct(text)
        print(f"纠正: {corrected}")
        if corrections:
            for c in corrections:
                print(f"  [{c.type}] {c.original} -> {c.corrected} ({c.reason})")
        print()


def test_term_normalization():
    """测试术语标准化"""
    print("\n=== 测试术语标准化 ===\n")
    
    normalizer = TermNormalizer()
    
    test_cases = [
        "今天割肉了",
        "想抄底这只股票",
        "市盈率太高了",
        "那个产品收益怎么样"
    ]
    
    for text in test_cases:
        print(f"原始: {text}")
        normalized, mappings = normalizer.normalize(text)
        print(f"标准化: {normalized}")
        if mappings:
            print(f"术语映射: {mappings}")
        print()


def test_context_enrichment():
    """测试上下文增强"""
    print("\n=== 测试上下文增强 ===\n")
    
    enricher = ContextEnricher()  # 不使用LLM，使用规则
    
    # 模拟上下文
    class MockMessage:
        def __init__(self, content):
            self.content = content
    
    short_term_memory = [
        MockMessage("我持有300750宁德时代"),
        MockMessage("最近科技股表现如何")
    ]
    
    user_profile = {
        'risk_tolerance': 'C3',
        'holding_status': {
            '300750': {'quantity': 100, 'cost': 200}
        }
    }
    
    text = "我想割肉了"
    
    print(f"原始: {text}")
    output = enricher.enrich(
        text,
        short_term_memory,
        "用户历史关注科技股",
        user_profile
    )
    
    print(f"增强: {output.final_query}")
    print(f"上下文: {output.context_enhanced}")
    print(f"实体: {output.entities}")
    print()


def test_full_pipeline():
    """测试完整管道"""
    print("\n=== 测试完整改写管道 ===\n")
    
    pipeline = RewriterPipeline(
        enable_ner=True,
        enable_correction=True,
        enable_normalization=True,
        enable_enrichment=True,
        llm_client=None  # 不使用LLM
    )
    
    # 模拟上下文
    class MockMessage:
        def __init__(self, content):
            self.content = content
    
    short_term_memory = [MockMessage("我持有灵德时代")]
    
    user_profile = {
        'risk_tolerance': 'C3',
        'holding_status': {'300750': {}}
    }
    
    test_cases = [
        "灵德今天割肉了",
        "收益-10%能接受吗",
        "想抄底那个产品"
    ]
    
    for text in test_cases:
        print(f"{'='*60}")
        print(f"原始文本: {text}\n")
        
        result = pipeline.rewrite(
            text,
            user_id="test_user",
            session_id="test_session",
            short_term_memory=short_term_memory,
            long_term_memory="用户偏好科技股",
            user_profile=user_profile
        )
        
        print(result.get_summary())
        print(f"\n修改追踪:")
        if result.modification_trace:
            for trace in result.modification_trace:
                print(f"  {trace}")
        print()


def test_batch_rewrite():
    """测试批量改写"""
    print("\n=== 测试批量改写 ===\n")
    
    pipeline = RewriterPipeline(
        enable_correction=True,
        enable_normalization=True,
        enable_enrichment=False  # 批量时可能不需要上下文增强
    )
    
    texts = [
        "灵德时代怎么样",
        "茅泰值得投资吗",
        "想割肉清仓",
        "收益-5%了"
    ]
    
    results = pipeline.rewrite_batch(
        texts,
        user_id="test_user",
        session_id="test_session"
    )
    
    print(f"批量改写 {len(texts)} 个文本:\n")
    for i, (original, result) in enumerate(zip(texts, results), 1):
        print(f"{i}. {original} -> {result.final_text}")
    
    # 统计
    print(f"\n统计信息:")
    stats = pipeline.get_statistics(results)
    print(f"  总数: {stats['total']}")
    print(f"  平均纠错: {stats['avg_corrections']:.2f}")
    print(f"  平均术语映射: {stats['avg_term_mappings']:.2f}")
    print(f"  阶段使用: {stats['stages_usage']}")


def main():
    """运行所有测试"""
    test_entity_recognition()
    test_semantic_correction()
    test_term_normalization()
    test_context_enrichment()
    test_full_pipeline()
    test_batch_rewrite()
    
    print("\n" + "="*60)
    print("✅ 所有测试完成!")


if __name__ == "__main__":
    main()
