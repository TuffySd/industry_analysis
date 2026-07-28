"""
百炼 (Bailian) 知识库 Provider

对接阿里云百炼的 Retrieve API，通过官方 SDK 实现知识库检索。
SDK: alibabacloud-bailian20231229
API 文档: https://help.aliyun.com/zh/model-studio/api-bailian-2023-12-29-retrieve
"""
from typing import Any

from alibabacloud_bailian20231229.client import Client as BailianClient
from alibabacloud_bailian20231229 import models as bailian_models
from alibabacloud_tea_openapi import models as open_api_models

from .base import BaseRAGProvider, RAGNode


class BailianProvider(BaseRAGProvider):
    """百炼知识库检索 Provider（SDK 版本）

    配置项 (config):
        endpoint: API 端点，默认 https://bailian.cn-beijing.aliyuncs.com
        workspaceId: 工作空间 ID（必填）
        indexId: 知识库索引 ID（必填）
        accessKeyId: 阿里云 AccessKey ID（必填）
        accessKeySecret: 阿里云 AccessKey Secret（必填）
        defaultTopK: 默认向量检索 top_k，默认 5
        rerankTopN: rerank 后返回条数，默认 5
        enableReranking: 是否启用 rerank，默认 true
        rerankMinScore: rerank 最低分数阈值（可选）
    """

    def __init__(self, config: dict[str, Any]) -> None:
        super().__init__(config)

        # 从 endpoint 中提取 host（去掉 https://）
        endpoint = config.get("endpoint", "https://bailian.cn-beijing.aliyuncs.com")
        if endpoint.startswith("https://"):
            endpoint = endpoint[8:]
        elif endpoint.startswith("http://"):
            endpoint = endpoint[7:]
        region_id = config.get("regionId", "cn-beijing")

        self.workspace_id = config["workspaceId"]
        self.index_id = config["indexId"]
        self.default_top_k = config.get("defaultTopK", 5)
        self.rerank_top_n = config.get("rerankTopN", 5)
        self.enable_reranking = config.get("enableReranking", True)
        self.rerank_min_score = config.get("rerankMinScore")

        sdk_config = open_api_models.Config(
            access_key_id=config["accessKeyId"],
            access_key_secret=config["accessKeySecret"],
            endpoint=endpoint,
            region_id=region_id,
            protocol="HTTPS",     # 显式指定使用 HTTPS
            read_timeout=30000,   # ms
            connect_timeout=10000,
            disable_http_2=True,  # 禁用 HTTP/2，避免潜在的兼容性问题
        )
        self._client = BailianClient(sdk_config)

    async def retrieve(
        self,
        query: str,
        top_k: int = 5,
        **kwargs: Any,
    ) -> list[RAGNode]:
        """调用百炼 Retrieve API 检索知识库

        Args:
            query: 检索查询文本
            top_k: 向量检索返回条数，默认使用配置中的 defaultTopK
            **kwargs: 额外参数，将直接传入 RetrieveRequest 构造

        Returns:
            检索结果列表

        Raises:
            RuntimeError: API 调用失败
        """
        # NOTE: SDK 将 Python bool True 序列化为 "True" 而非 "true"，导致 API 400 错误
        # 解决方案：只在需要关闭 reranking 时传递 enable_reranking=False
        # 服务端默认 enable_reranking=true，所以不传时使用默认值即可
        request = bailian_models.RetrieveRequest(
            index_id=self.index_id,
            query=query,
            dense_similarity_top_k=top_k or self.default_top_k,
            # 只有显式禁用时才传 False，否则不传（使用服务端默认 true）
            enable_reranking=None,
            rerank_top_n=self.rerank_top_n,
            rerank_min_score=self.rerank_min_score,
            **kwargs,
        )

        try:
            response = await self._client.retrieve_async(
                self.workspace_id, request
            )
        except Exception as e:
            raise RuntimeError(
                f"百炼知识库检索失败: {e}"
            ) from e

        body = response.body
        if not body or not body.success:
            msg = body.message if body else "empty response"
            raise RuntimeError(f"百炼知识库检索失败: {msg}")

        nodes = body.data.nodes if body.data and body.data.nodes else []

        results: list[RAGNode] = []
        for node in nodes:
            results.append(
                RAGNode(
                    score=node.score or 0.0,
                    text=node.text or "",
                    metadata=node.metadata or {},
                )
            )

        return results

    async def close(self) -> None:
        """SDK Client 无需显式关闭，保留接口兼容"""
