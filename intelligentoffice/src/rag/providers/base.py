"""
RAG Provider 抽象基类

定义统一的外部知识库检索接口，各平台 Provider 继承此基类实现具体的 API 调用逻辑。
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class RAGNode:
    """单条检索结果"""

    score: float
    """相关性分数"""

    text: str
    """检索到的文本内容"""

    metadata: dict[str, Any] = field(default_factory=dict)
    """元数据（文档ID、来源等）"""


class BaseRAGProvider(ABC):
    """外部知识库 Provider 抽象基类

    每个 Provider 对接一个平台的知识库检索 API（如百炼、点金等），
    负责将统一的 retrieve 调用转换为平台特定的 HTTP 请求。
    """

    def __init__(self, config: dict[str, Any]) -> None:
        """初始化 Provider

        Args:
            config: 已完成环境变量替换的配置字典
        """
        self.config = config

    @abstractmethod
    async def retrieve(
        self,
        query: str,
        top_k: int = 5,
        **kwargs: Any,
    ) -> list[RAGNode]:
        """从外部知识库检索相关文档

        Args:
            query: 检索查询文本
            top_k: 返回结果数量
            **kwargs: 平台特定的额外参数

        Returns:
            检索结果列表
        """

    async def close(self) -> None:
        """关闭 Provider 持有的资源（如 HTTP 客户端）

        子类按需覆写。默认空操作。
        """
