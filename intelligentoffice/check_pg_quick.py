#!/usr/bin/env python3
"""
PostgreSQL 数据库快速查看工具
直接显示数据库中的所有表和数据
"""

import asyncio
import sys
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

# PostgreSQL 连接信息
PG_CONFIG = {
    "host": "10.33.19.45",
    "port": 5432,
    "user": "huiwen",
    "password": "Gfyu846^gy5566",
    "database": "huiwen"
}

DATABASE_URL = f"postgresql+asyncpg://{PG_CONFIG['user']}:{PG_CONFIG['password']}@{PG_CONFIG['host']}:{PG_CONFIG['port']}/{PG_CONFIG['database']}"


async def main():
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
            
            # 获取所有表
            print("\n" + "="*60)
            print("📋 数据库中的所有表")
            print("="*60)
            
            result = await conn.execute(text("""
                SELECT table_name 
                FROM information_schema.tables 
                WHERE table_schema = 'public'
                ORDER BY table_name
            """))
            tables = [row[0] for row in result.fetchall()]
            
            if not tables:
                print("  (数据库中没有表)")
            else:
                for table in tables:
                    # 获取记录数
                    count_result = await conn.execute(text(f"SELECT COUNT(*) FROM {table}"))
                    count = count_result.scalar()
                    print(f"\n📁 {table} ({count} 条记录)")
                    
                    # 获取列信息
                    col_result = await conn.execute(text(f"""
                        SELECT column_name, data_type
                        FROM information_schema.columns
                        WHERE table_name = '{table}'
                        ORDER BY ordinal_position
                    """))
                    columns = col_result.fetchall()
                    print(f"   列: {', '.join([f'{col[0]}({col[1]})' for col in columns])}")
                    
                    # 显示前5条数据
                    if count > 0:
                        data_result = await conn.execute(text(f"SELECT * FROM {table} LIMIT 5"))
                        rows = data_result.fetchall()
                        col_names = list(data_result.keys())
                        
                        print(f"   前 {len(rows)} 条数据:")
                        for i, row in enumerate(rows, 1):
                            print(f"   [{i}] ", end="")
                            items = []
                            for j, val in enumerate(row):
                                col_name = col_names[j]
                                if val is None:
                                    items.append(f"{col_name}=NULL")
                                elif isinstance(val, str):
                                    val_str = val[:40] + "..." if len(val) > 40 else val
                                    items.append(f"{col_name}='{val_str}'")
                                else:
                                    items.append(f"{col_name}={val}")
                            print(", ".join(items))
        
        await engine.dispose()
        print("\n✅ 查看完成！")
        
    except Exception as e:
        print(f"\n❌ 错误: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
