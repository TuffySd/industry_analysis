"""
RAG Provider 注册表

新增 Provider 时，在此文件中导入并添加到 PROVIDER_REGISTRY 即可。
"""
from .base import BaseRAGProvider, RAGNode
# from .bailian import BailianProvider
# from .dianjin import DianjinProvider

# Provider 名称 -> Provider 类的映射
# 配置文件中的 "provider" 字段值必须匹配此表中的 key
PROVIDER_REGISTRY: dict[str, type[BaseRAGProvider]] = {
    # "bailian": BailianProvider,
    # "dianjin": DianjinProvider,
}

__all__ = [
    "BaseRAGProvider",
    "RAGNode",
    # "BailianProvider",
    # "DianjinProvider",
    "PROVIDER_REGISTRY",
]
