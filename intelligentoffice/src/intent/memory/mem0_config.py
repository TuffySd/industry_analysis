"""
mem0 长期记忆配置 - PostgreSQL 版本

使用 mem0ai SDK + PostgreSQL + pgvector 作为向量存储

注意：mem0ai 使用 OpenAI 格式的 API，DashScope 提供 OpenAI 兼容端点
"""
import os
from typing import Dict, Any
from src.app.config import settings


def setup_dashscope_env():
    """
    设置 DashScope 环境变量
    mem0ai 的 embedder 会通过 OpenAI 客户端读取这些环境变量
    """
    # 设置 OpenAI 兼容的环境变量，让 mem0ai 的 embedder 使用 DashScope
    os.environ["OPENAI_API_KEY"] = settings.DASHSCOPE_API_KEY
    os.environ["OPENAI_BASE_URL"] = settings.DASHSCOPE_BASE_URL or "https://dashscope.aliyuncs.com/compatible-mode/v1"


def get_mem0_config(
    host: str = None,
    port: int = None,
    database: str = None,
    user: str = None,
    password: str = None,
) -> Dict[str, Any]:
    """
    获取 mem0 SDK 配置（PostgreSQL + pgvector）
    
    配置优先级：传入参数 > config.py 中的配置 > 环境变量
    
    Args:
        host: PostgreSQL 主机地址
        port: PostgreSQL 端口
        database: 数据库名
        user: 用户名
        password: 密码
        
    Returns:
        mem0 配置字典
    """
    # 使用传入参数或 config.py 中的统一 PG 配置
    pg_host = host or settings.PG_HOST
    pg_port = port or settings.PG_PORT
    pg_database = database or settings.PG_DATABASE
    pg_user = user or settings.PG_USER
    pg_password = password or settings.PG_PASSWORD
    
    # 设置 DashScope 环境变量（必须在创建 Mem0Memory 之前）
    setup_dashscope_env()
    
    config = {
        # LLM 配置 - 使用 DashScope（通义千问）
        # 通过 openai 兼容模式调用 DashScope
        "llm": {
            "provider": "openai",
            "config": {
                "model": settings.DASHSCOPE_MODEL or "qwen-turbo",  # 使用更快的模型
                # api_key 和 base_url 从环境变量读取
            }
        },
        
        # Embedding 配置 - 使用 DashScope text-embedding-v2
        # 通过环境变量 OPENAI_API_KEY 和 OPENAI_BASE_URL 自动配置
        "embedder": {
            "provider": "openai",
            "config": {
                "model": "text-embedding-v2",
                # api_key 和 base_url 从环境变量读取
            }
        },
        
        # 向量存储配置 - PostgreSQL + pgvector
        "vector_store": {
            "provider": "pgvector",
            "config": {
                "host": pg_host,
                "port": pg_port,
                "dbname": pg_database,
                "user": pg_user,
                "password": pg_password,
                "collection_name": "memories",
                "embedding_model_dims": 1536,  # text-embedding-v2 维度
            }
        },
        
        # 禁用 LLM 处理，只做 Embedding + 存储，大幅提升性能
        "custom_prompt": None,
        
        "version": "v1.1",
    }
    
    return config
