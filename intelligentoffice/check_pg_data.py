#!/usr/bin/env python3
"""
PostgreSQL 数据库查看工具
用于连接和查看 huiwen 数据库中的数据
"""

import asyncio
import sys
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy import text, inspect
from tabulate import tabulate

# PostgreSQL 连接信息
PG_CONFIG = {
    "host": "10.33.19.45",
    "port": 5432,
    "user": "huiwen",
    "password": "Gfyu846^gy5566",
    "database": "huiwen"
}

# 构建连接字符串
DATABASE_URL = f"postgresql+asyncpg://{PG_CONFIG['user']}:{PG_CONFIG['password']}@{PG_CONFIG['host']}:{PG_CONFIG['port']}/{PG_CONFIG['database']}"


async def get_tables(engine):
    """获取数据库中的所有表"""
    async with engine.connect() as conn:
        result = await conn.execute(text("""
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema = 'public'
            ORDER BY table_name
        """))
        tables = [row[0] for row in result.fetchall()]
        return tables


async def get_table_columns(engine, table_name):
    """获取表的列信息"""
    async with engine.connect() as conn:
        result = await conn.execute(text(f"""
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_name = '{table_name}'
            ORDER BY ordinal_position
        """))
        columns = result.fetchall()
        return columns


async def get_table_data(engine, table_name, limit=10):
    """获取表中的数据"""
    async with engine.connect() as conn:
        result = await conn.execute(text(f"SELECT * FROM {table_name} LIMIT {limit}"))
        rows = result.fetchall()
        columns = result.keys()
        return columns, rows


async def get_table_count(engine, table_name):
    """获取表的记录数"""
    async with engine.connect() as conn:
        result = await conn.execute(text(f"SELECT COUNT(*) FROM {table_name}"))
        count = result.scalar()
        return count


async def show_menu(engine):
    """显示交互式菜单"""
    while True:
        print("\n" + "="*60)
        print("PostgreSQL 数据库查看工具 - huiwen")
        print("="*60)
        print("\n1. 查看所有表")
        print("2. 查看表结构")
        print("3. 查看表数据")
        print("4. 执行自定义 SQL")
        print("5. 查看记忆相关表数据")
        print("0. 退出")
        print("-"*60)
        
        choice = input("\n请选择操作 (0-5): ").strip()
        
        if choice == "0":
            print("再见！")
            break
            
        elif choice == "1":
            print("\n📋 数据库中的所有表：")
            tables = await get_tables(engine)
            if tables:
                for i, table in enumerate(tables, 1):
                    count = await get_table_count(engine, table)
                    print(f"  {i}. {table} ({count} 条记录)")
            else:
                print("  (数据库中没有表)")
                
        elif choice == "2":
            tables = await get_tables(engine)
            if not tables:
                print("\n数据库中没有表")
                continue
                
            print("\n📋 可用表：")
            for i, table in enumerate(tables, 1):
                print(f"  {i}. {table}")
            
            table_name = input("\n请输入表名: ").strip()
            if table_name not in tables:
                print(f"❌ 表 '{table_name}' 不存在")
                continue
                
            columns = await get_table_columns(engine, table_name)
            print(f"\n📊 表 '{table_name}' 的结构：")
            headers = ["列名", "数据类型", "是否可空"]
            data = [[col[0], col[1], col[2]] for col in columns]
            print(tabulate(data, headers=headers, tablefmt="grid"))
            
        elif choice == "3":
            tables = await get_tables(engine)
            if not tables:
                print("\n数据库中没有表")
                continue
                
            print("\n📋 可用表：")
            for i, table in enumerate(tables, 1):
                print(f"  {i}. {table}")
            
            table_name = input("\n请输入表名: ").strip()
            if table_name not in tables:
                print(f"❌ 表 '{table_name}' 不存在")
                continue
                
            limit = input("显示记录数 (默认 10): ").strip()
            limit = int(limit) if limit.isdigit() else 10
            
            columns, rows = await get_table_data(engine, table_name, limit)
            
            if rows:
                print(f"\n📊 表 '{table_name}' 的数据 (前 {len(rows)} 条)：")
                # 截断长文本以便显示
                data = []
                for row in rows:
                    row_data = []
                    for val in row:
                        if val is None:
                            row_data.append("NULL")
                        elif isinstance(val, str) and len(val) > 50:
                            row_data.append(val[:50] + "...")
                        else:
                            row_data.append(str(val))
                    data.append(row_data)
                print(tabulate(data, headers=columns, tablefmt="grid", maxcolwidths=50))
            else:
                print(f"\n表 '{table_name}' 中没有数据")
                
        elif choice == "4":
            sql = input("\n请输入 SQL 查询 (SELECT 语句): ").strip()
            if not sql.lower().startswith("select"):
                print("❌ 只允许执行 SELECT 查询")
                continue
                
            try:
                async with engine.connect() as conn:
                    result = await conn.execute(text(sql))
                    rows = result.fetchall()
                    if rows:
                        columns = result.keys()
                        data = [[str(val)[:50] + "..." if isinstance(val, str) and len(str(val)) > 50 else str(val) for val in row] for row in rows]
                        print(f"\n📊 查询结果 ({len(rows)} 条)：")
                        print(tabulate(data, headers=columns, tablefmt="grid", maxcolwidths=50))
                    else:
                        print("\n查询结果为空")
            except Exception as e:
                print(f"❌ 查询失败: {e}")
                
        elif choice == "5":
            # 快速查看记忆相关表
            memory_tables = ["intent_long_term_memory", "intent_user_profile"]
            for table_name in memory_tables:
                try:
                    count = await get_table_count(engine, table_name)
                    print(f"\n📊 表 '{table_name}' ({count} 条记录)：")
                    if count > 0:
                        columns, rows = await get_table_data(engine, table_name, 5)
                        data = []
                        for row in rows:
                            row_data = []
                            for val in row:
                                if val is None:
                                    row_data.append("NULL")
                                elif isinstance(val, str) and len(val) > 50:
                                    row_data.append(val[:50] + "...")
                                else:
                                    row_data.append(str(val))
                            data.append(row_data)
                        print(tabulate(data, headers=columns, tablefmt="grid", maxcolwidths=50))
                except Exception as e:
                    print(f"  表不存在或无法访问: {e}")
                    
        else:
            print("❌ 无效的选择")


async def main():
    """主函数"""
    print("🔌 正在连接 PostgreSQL 数据库...")
    print(f"   主机: {PG_CONFIG['host']}:{PG_CONFIG['port']}")
    print(f"   数据库: {PG_CONFIG['database']}")
    print(f"   用户: {PG_CONFIG['user']}")
    
    try:
        engine = create_async_engine(DATABASE_URL, echo=False)
        
        # 测试连接
        async with engine.connect() as conn:
            result = await conn.execute(text("SELECT version()"))
            version = result.scalar()
            print(f"\n✅ 连接成功！")
            print(f"📌 PostgreSQL 版本: {version}")
        
        # 显示菜单
        await show_menu(engine)
        
        await engine.dispose()
        
    except Exception as e:
        print(f"\n❌ 连接失败: {e}")
        sys.exit(1)


if __name__ == "__main__":
    try:
        from tabulate import tabulate
    except ImportError:
        print("正在安装 tabulate...")
        import subprocess
        subprocess.check_call([sys.executable, "-m", "pip", "install", "tabulate", "-q"])
        from tabulate import tabulate
    
    asyncio.run(main())
