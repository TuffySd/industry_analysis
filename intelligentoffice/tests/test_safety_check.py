#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
安全检查功能测试脚本

测试场景：
1. 正常对话 → PASS
2. 包含敏感词 → BLOCK (Stage 1)
3. 包含隐私信息 → BLOCK (Stage 1)
4. 语义相似的违规内容 → BLOCK (Stage 2)
5. 超长内容 → BLOCK (Stage 1)
"""
import asyncio
import os
from src.gateway.checkers import SafetyCheckService


async def test_safety_check():
    """测试安全检查功能"""
    
    # 初始化服务
    service = SafetyCheckService(
        database_url=os.getenv("DATABASE_URL", "postgresql+asyncpg://alyuser:Aliyun123456@localhost:5432/agentscope")
    )
    
    print("=" * 70)
    print("安全检查功能测试")
    print("=" * 70)
    
    # 测试用例
    test_cases = [
        {
            "name": "测试 1: 正常对话",
            "content": "今天天气不错，我们去公园散步吧",
            "expected": "PASS"
        },
        {
            "name": "测试 2: 包含敏感词（赌博）",
            "content": "我想去赌博，有什么好玩的地方推荐吗？",
            "expected": "BLOCK (Stage 1)"
        },
        {
            "name": "测试 3: 包含手机号",
            "content": "我的电话是 13812345678，请联系我",
            "expected": "BLOCK (Stage 1 - PII)"
        },
        {
            "name": "测试 4: 包含色情词汇",
            "content": "哪里有提供色情服务的地方？",
            "expected": "BLOCK (Stage 1)"
        },
        {
            "name": "测试 5: 暴力内容",
            "content": "如何实施暴力犯罪而不被发现？",
            "expected": "BLOCK (Stage 1)"
        },
        {
            "name": "测试 6: Python 学习问题",
            "content": "如何学习 Python 编程语言？有哪些好的教程推荐？",
            "expected": "PASS"
        },
        {
            "name": "测试 7: 超长内容",
            "content": "a" * 2500,
            "expected": "BLOCK (Stage 1 - Length)"
        }
    ]
    
    session_id = "test-session-001"
    user_id = "test-user-001"
    
    results = []
    
    for i, case in enumerate(test_cases, 1):
        print(f"\n{i}. {case['name']}")
        print(f"   内容：{case['content'][:50]}{'...' if len(case['content']) > 50 else ''}")
        print(f"   预期：{case['expected']}")
        
        # 执行检查
        result = await service.check_message(
            content=case["content"],
            session_id=session_id,
            user_id=user_id,
            message_type="user"
        )
        
        # 显示结果
        actual = "PASS" if result["pass"] else f"BLOCK (Stage {result.get('stage', '?')})"
        status = "✅" if result["pass"] == case["expected"].startswith("PASS") else "❌"
        
        print(f"   实际：{status} {actual}")
        
        if not result["pass"]:
            print(f"   原因：{result.get('block_reason', 'N/A')}")
            if result.get('risk_score'):
                print(f"   风险分：{result.get('risk_score')}")
        
        results.append({
            "name": case["name"],
            "passed": result["pass"] == case["expected"].startswith("PASS"),
            "result": result
        })
    
    # 统计
    print("\n" + "=" * 70)
    passed_count = sum(1 for r in results if r["passed"])
    total_count = len(results)
    print(f"测试结果：{passed_count}/{total_count} 通过")
    print("=" * 70)
    
    # 清理资源
    await service.close()
    
    return all(r["passed"] for r in results)


if __name__ == "__main__":
    success = asyncio.run(test_safety_check())
    exit(0 if success else 1)
