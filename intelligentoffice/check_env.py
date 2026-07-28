#!/usr/bin/env python3
"""
环境配置检查脚本
用于验证 API Key 和其他配置是否正确设置
"""
import os
from dotenv import load_dotenv

# 加载 .env 文件
load_dotenv()

def check_config():
    """检查配置"""
    print("=" * 60)
    print("环境配置检查")
    print("=" * 60)
    
    # 检查 DashScope API Key
    api_key = os.getenv("DASHSCOPE_API_KEY", "")
    if api_key:
        print(f"✓ DASHSCOPE_API_KEY: 已配置 (前8位: {api_key[:8]}...)")
    else:
        print("✗ DASHSCOPE_API_KEY: 未配置")
    
    # 检查其他配置
    configs = {
        "LLM_PROVIDER": os.getenv("LLM_PROVIDER", "dashscope"),
        "DASHSCOPE_MODEL": os.getenv("DASHSCOPE_MODEL", "qwen3.5-plus"),
        "DATABASE_URL": os.getenv("DATABASE_URL", "postgresql+asyncpg://alyuser:Aliyun123456@localhost:5432/agentscope"),
    }
    
    print("\n其他配置:")
    for key, value in configs.items():
        print(f"  {key}: {value}")
    
    print("\n" + "=" * 60)
    
    # 检查权限
    if not api_key:
        print("\n⚠️  警告: DASHSCOPE_API_KEY 未配置!")
        print("请在 backend/.env 文件中设置:")
        print("DASHSCOPE_API_KEY=your-api-key-here")
        return False
    
    print("\n✓ 配置检查通过!")
    return True

if __name__ == "__main__":
    check_config()
