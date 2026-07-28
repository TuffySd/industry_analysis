#!/usr/bin/env python
"""
mem0ai 长期记忆调试脚本

用于验证：
1. mem0ai SDK 初始化是否成功
2. 保存记忆是否成功
3. 召回记忆是否成功
4. 查看数据库中现有的记忆数据
"""
import sys
sys.path.insert(0, "../src")

from src.intent.memory.mem0_config import get_mem0_config
from mem0 import Memory as Mem0Memory


def main():
    print("=" * 60)
    print("mem0ai 长期记忆调试")
    print("=" * 60)
    
    # 1. 初始化
    print("\n[1] 初始化 mem0ai SDK...")
    try:
        config = get_mem0_config()
        print(f"  配置: {config['vector_store']['config']['host']}:{config['vector_store']['config']['port']}")
        mem0 = Mem0Memory.from_config(config)
        print("  ✅ 初始化成功")
    except Exception as e:
        print(f"  ❌ 初始化失败: {e}")
        return
    
    # 2. 查看现有记忆
    test_user_id = "debug_test_user"
    print(f"\n[2] 查看用户 '{test_user_id}' 的现有记忆...")
    try:
        all_memories = mem0.get_all(user_id=test_user_id)
        if isinstance(all_memories, dict):
            # mem0ai 返回格式可能是 'results' 或 'memories'
            memories_list = all_memories.get('results', []) or all_memories.get('memories', [])
        else:
            memories_list = all_memories if isinstance(all_memories, list) else []
        
        print(f"  找到 {len(memories_list)} 条记忆")
        for i, m in enumerate(memories_list[:5], 1):
            if isinstance(m, dict):
                print(f"    [{i}] {m.get('memory', '')[:60]}...")
    except Exception as e:
        print(f"  ⚠️ 查看失败: {e}")
    
    # 3. 测试保存
    print(f"\n[3] 测试保存记忆...")
    test_content = "这是一条测试记忆：用户喜欢吃苹果和香蕉"
    try:
        result = mem0.add(messages=test_content, user_id=test_user_id)
        print(f"  ✅ 保存成功: {result}")
    except Exception as e:
        print(f"  ❌ 保存失败: {e}")
        import traceback
        traceback.print_exc()
        return
    
    # 4. 测试召回（精确）
    print(f"\n[4] 测试召回（精确匹配）...")
    try:
        results = mem0.search(query="苹果香蕉", user_id=test_user_id, limit=5)
        print(f"  原始返回类型: {type(results)}")
        print(f"  原始返回内容: {results}")
        
        if isinstance(results, dict):
            # mem0ai 返回格式可能是 'results' 或 'memories'
            memories = results.get('results', []) or results.get('memories', [])
        else:
            memories = results if isinstance(results, list) else []
        
        print(f"  ✅ 召回 {len(memories)} 条")
        for i, m in enumerate(memories, 1):
            if isinstance(m, dict):
                print(f"    [{i}] {m.get('memory', '')[:60]}...")
    except Exception as e:
        print(f"  ❌ 召回失败: {e}")
        import traceback
        traceback.print_exc()
    
    # 5. 测试召回（模糊）
    print(f"\n[5] 测试召回（模糊查询）...")
    try:
        results = mem0.search(query="水果", user_id=test_user_id, limit=5)
        
        if isinstance(results, dict):
            memories = results.get('results', []) or results.get('memories', [])
        else:
            memories = results if isinstance(results, list) else []
        
        print(f"  ✅ 召回 {len(memories)} 条")
        for i, m in enumerate(memories, 1):
            if isinstance(m, dict):
                print(f"    [{i}] {m.get('memory', '')[:60]}...")
    except Exception as e:
        print(f"  ❌ 召回失败: {e}")
    
    # 6. 查看真实用户的记忆（如果有）
    print(f"\n[6] 查看数据库中所有用户的记忆统计...")
    try:
        # 尝试直接查询 PostgreSQL
        import psycopg
        from src.app.config import settings
        
        conn_str = f"host={settings.PG_HOST} port={settings.PG_PORT} dbname={settings.PG_DATABASE} user={settings.PG_USER} password={settings.PG_PASSWORD}"
        
        with psycopg.connect(conn_str) as conn:
            with conn.cursor() as cur:
                # 查看表结构
                cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
                tables = cur.fetchall()
                print(f"  数据库表: {[t[0] for t in tables]}")
                
                # 查看 memories 表数据量
                if any('memories' in str(t) for t in tables):
                    cur.execute("SELECT COUNT(*) FROM memories")
                    count = cur.fetchone()[0]
                    print(f"  memories 表记录数: {count}")
                    
                    if count > 0:
                        cur.execute("SELECT id, user_id, memory FROM memories LIMIT 5")
                        rows = cur.fetchall()
                        print("  最近的记忆:")
                        for row in rows:
                            print(f"    用户: {row[1][:8] if row[1] else 'N/A'}... | 内容: {str(row[2])[:50]}...")
    except Exception as e:
        print(f"  ⚠️ 直接查询数据库失败: {e}")
    
    print("\n" + "=" * 60)
    print("调试完成")
    print("=" * 60)


if __name__ == "__main__":
    main()
