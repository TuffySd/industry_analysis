#!/usr/bin/env python
"""
mem0ai 保存性能分析脚本

分步骤测量各环节耗时：
1. Embedding API 调用
2. PostgreSQL 连接
3. 向量写入
"""
import sys
import time
sys.path.insert(0, "../src")

from src.app.config import settings


def test_embedding_speed():
    """测试 Embedding API 速度"""
    print("\n[1] 测试 DashScope Embedding API 速度...")
    
    import os
    os.environ["OPENAI_API_KEY"] = settings.DASHSCOPE_API_KEY
    os.environ["OPENAI_BASE_URL"] = settings.DASHSCOPE_BASE_URL or "https://dashscope.aliyuncs.com/compatible-mode/v1"
    
    from openai import OpenAI
    client = OpenAI()
    
    test_text = "这是一条测试记忆：用户喜欢吃苹果和香蕉，经常在周末去公园散步"
    
    # 预热
    print("  预热中...")
    client.embeddings.create(input=test_text, model="text-embedding-v2")
    
    # 测试 3 次
    times = []
    for i in range(3):
        start = time.time()
        client.embeddings.create(input=test_text, model="text-embedding-v2")
        elapsed = time.time() - start
        times.append(elapsed)
        print(f"  第 {i+1} 次: {elapsed:.3f}s")
    
    avg = sum(times) / len(times)
    print(f"  平均耗时: {avg:.3f}s")
    return avg


def test_postgres_speed():
    """测试 PostgreSQL 连接和写入速度"""
    print("\n[2] 测试 PostgreSQL 连接速度...")
    
    import psycopg
    
    conn_str = f"host={settings.PG_HOST} port={settings.PG_PORT} dbname={settings.PG_DATABASE} user={settings.PG_USER} password={settings.PG_PASSWORD}"
    
    # 测试连接速度
    times = []
    for i in range(3):
        start = time.time()
        conn = psycopg.connect(conn_str)
        elapsed = time.time() - start
        conn.close()
        times.append(elapsed)
        print(f"  连接 {i+1}: {elapsed:.3f}s")
    
    avg = sum(times) / len(times)
    print(f"  平均连接耗时: {avg:.3f}s")
    
    # 测试简单写入速度
    print("\n[3] 测试 PostgreSQL 简单写入速度...")
    with psycopg.connect(conn_str) as conn:
        with conn.cursor() as cur:
            # 创建测试表
            cur.execute("""
                CREATE TABLE IF NOT EXISTS perf_test (
                    id SERIAL PRIMARY KEY,
                    content TEXT,
                    created_at TIMESTAMP DEFAULT NOW()
                )
            """)
            conn.commit()
            
            times = []
            for i in range(3):
                start = time.time()
                cur.execute("INSERT INTO perf_test (content) VALUES (%s)", ("测试内容",))
                conn.commit()
                elapsed = time.time() - start
                times.append(elapsed)
                print(f"  写入 {i+1}: {elapsed:.3f}s")
            
            # 清理
            cur.execute("DROP TABLE perf_test")
            conn.commit()
    
    avg = sum(times) / len(times)
    print(f"  平均写入耗时: {avg:.3f}s")
    return avg


def test_mem0_add_speed():
    """测试 mem0ai add 完整流程速度"""
    print("\n[4] 测试 mem0ai add() 完整流程速度...")
    
    from src.intent.memory.mem0_config import get_mem0_config
    from mem0 import Memory as Mem0Memory
    
    config = get_mem0_config()
    
    # 初始化
    print("  初始化 mem0ai...")
    start = time.time()
    mem0 = Mem0Memory.from_config(config)
    init_time = time.time() - start
    print(f"  初始化耗时: {init_time:.3f}s")
    
    # 测试 add
    test_content = "这是一条性能测试记忆：用户询问了关于股票投资的问题"
    
    times = []
    for i in range(3):
        start = time.time()
        mem0.add(messages=test_content, user_id="perf_test_user")
        elapsed = time.time() - start
        times.append(elapsed)
        print(f"  add() {i+1}: {elapsed:.3f}s")
    
    avg = sum(times) / len(times)
    print(f"  平均 add() 耗时: {avg:.3f}s")
    return avg


def main():
    print("=" * 60)
    print("mem0ai 保存性能分析")
    print("=" * 60)
    
    results = {}
    
    try:
        results['embedding'] = test_embedding_speed()
    except Exception as e:
        print(f"  ❌ Embedding 测试失败: {e}")
        results['embedding'] = None
    
    try:
        results['postgres'] = test_postgres_speed()
    except Exception as e:
        print(f"  ❌ PostgreSQL 测试失败: {e}")
        results['postgres'] = None
    
    try:
        results['mem0_add'] = test_mem0_add_speed()
    except Exception as e:
        print(f"  ❌ mem0ai add 测试失败: {e}")
        import traceback
        traceback.print_exc()
        results['mem0_add'] = None
    
    # 汇总
    print("\n" + "=" * 60)
    print("性能分析汇总")
    print("=" * 60)
    
    if results.get('embedding'):
        print(f"  Embedding API:     {results['embedding']:.3f}s")
    if results.get('postgres'):
        print(f"  PostgreSQL 连接:   {results['postgres']:.3f}s")
    if results.get('mem0_add'):
        print(f"  mem0.add() 完整:   {results['mem0_add']:.3f}s")
    
    print("\n瓶颈分析:")
    if results.get('mem0_add') and results.get('embedding'):
        if results['embedding'] > 0.5:
            print("  ⚠️ Embedding API 较慢，可能是网络延迟或 DashScope 服务响应慢")
        if results.get('postgres') and results['postgres'] > 0.1:
            print("  ⚠️ PostgreSQL 连接较慢，可能是网络到阿里云 RDS 延迟")
        
        # 计算 mem0 内部开销
        overhead = results['mem0_add'] - results['embedding'] - (results.get('postgres', 0) or 0)
        if overhead > 0.5:
            print(f"  ⚠️ mem0ai 内部处理开销: {overhead:.3f}s")
    
    print("=" * 60)


if __name__ == "__main__":
    main()
