"""
RAG 外部知识库 API 网关模块

通过配置文件驱动，将各平台（百炼、点金等）的知识库检索能力
注册为 Agent Tool，Agent 可自主决定何时调用检索。
"""
from .service.rag_service import RAGService, get_rag_service

__all__ = ["RAGService", "get_rag_service"]
