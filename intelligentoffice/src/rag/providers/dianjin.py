"""
通义点金 (Dianjin) 知识库 Provider

对接通义点金的 recallDocument API，通过 httpx 调用 REST 接口实现知识库检索。
参考: DianjinClient.java 实现
"""
from typing import Any

import httpx

from .base import BaseRAGProvider, RAGNode


class DianjinProvider(BaseRAGProvider):
    """通义点金知识库检索 Provider

    配置项 (config):
        endpoint: API 端点，默认 https://dianjin.fis.aliyuncs.com
        libraryId: 知识库 ID（必填）
        apiKey: API Key（必填）
        defaultTopK: 默认返回条数，默认 10
        scoreThreshold: 分数阈值，低于此分数的结果将被过滤（可选）
        searchFilters: 额外的搜索过滤条件（可选）
    """

    def __init__(self, config: dict[str, Any]) -> None:
        super().__init__(config)

        self.endpoint = config.get("endpoint", "https://dianjin.fis.aliyuncs.com")
        self.library_id = config["libraryId"]
        self.api_key = config["apiKey"]
        self.default_top_k = config.get("defaultTopK", 10)
        self.score_threshold = config.get("scoreThreshold")
        self.search_filters = config.get("searchFilters", {})

        self._client = httpx.AsyncClient(timeout=60.0)

    async def retrieve(
        self,
        query: str,
        top_k: int | None = None,
        **kwargs: Any,
    ) -> list[RAGNode]:
        """调用点金 recallDocument API 检索知识库

        Args:
            query: 检索查询文本
            top_k: 返回结果数量，正常情况可以不用上送，默认使用配置中的 defaultTopK
            **kwargs: 额外参数
                - title: 按文件名筛选（会先调用 filterDocument 获取 docId 列表）
                - docIdList: 直接指定文档 ID 列表
                - 其他字段将合并到 filters 中

        Returns:
            检索结果列表

        Raises:
            RuntimeError: API 调用失败
        """
        url = f"{self.endpoint}/api/library/recallDocument"
        effective_top_k = top_k or self.default_top_k

        # Build filters
        filters: dict[str, Any] = {"libraryId": self.library_id}

        # Merge configured search filters
        if self.search_filters:
            filters.update(self.search_filters)

        # Merge kwargs into filters
        filters.update(kwargs)

        # Handle title-based filtering (calls filterDocument API first)
        if "title" in filters:
            title = filters.pop("title")
            doc_ids = await self._filter_by_filename(title)
            filters["docIdList"] = doc_ids

        # Build request body
        body: dict[str, Any] = {
            "query": query,
            "topK": effective_top_k,
            "filters": [filters],  # Dianjin expects filters as a list
        }

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        try:
            response = await self._client.post(url, json=body, headers=headers)
        except httpx.TimeoutException as e:
            raise RuntimeError(f"点金知识库检索超时 (60s): {url}") from e

        if response.status_code != 200:
            error_text = response.text[:500]
            raise RuntimeError(
                f"点金知识库检索失败 (HTTP {response.status_code}): {error_text}"
            )

        data = response.json()
        chunk_list = data.get("data", {}).get("chunkList", [])

        results: list[RAGNode] = []
        for chunk in chunk_list:
            score = chunk.get("score", 0.0)

            # Apply score threshold filtering
            if self.score_threshold is not None and score < self.score_threshold:
                continue

            # Build metadata from chunk fields
            metadata: dict[str, Any] = {}
            if chunk.get("chunkId"):
                metadata["chunkId"] = chunk["chunkId"]
            if chunk.get("docId"):
                metadata["docId"] = chunk["docId"]
            if chunk.get("libraryId"):
                metadata["libraryId"] = chunk["libraryId"]
            if chunk.get("libraryName"):
                metadata["libraryName"] = chunk["libraryName"]
            if chunk.get("title"):
                metadata["title"] = chunk["title"]
            if chunk.get("fileType"):
                metadata["fileType"] = chunk["fileType"]
            if chunk.get("chunkType"):
                metadata["chunkType"] = chunk["chunkType"]
            if chunk.get("preChunkId"):
                metadata["preChunkId"] = chunk["preChunkId"]
            if chunk.get("nextChunkId"):
                metadata["nextChunkId"] = chunk["nextChunkId"]
            # Merge chunkMeta into metadata
            if chunk.get("chunkMeta"):
                metadata.update(chunk["chunkMeta"])

            results.append(
                RAGNode(
                    score=score,
                    text=chunk.get("chunkText", ""),
                    metadata=metadata,
                )
            )

        return results

    async def _filter_by_filename(self, title: str) -> list[str]:
        """根据文件名筛选文档，返回 docId 列表

        调用点金 filterDocument API。

        Args:
            title: 文件名（支持模糊匹配）

        Returns:
            匹配的文档 ID 列表
        """
        url = f"{self.endpoint}/api/library/filterDocument"

        body = {
            "libraryId": self.library_id,
            "title": title,
            "page": 1,
            "pageSize": 100,  # 暂时固定获取前100条
        }

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        try:
            response = await self._client.post(url, json=body, headers=headers)
        except httpx.TimeoutException as e:
            raise RuntimeError(f"点金 filterDocument 超时: {url}") from e

        if response.status_code != 200:
            error_text = response.text[:500]
            raise RuntimeError(
                f"点金 filterDocument 失败 (HTTP {response.status_code}): {error_text}"
            )

        data = response.json()
        records = data.get("data", {}).get("records", [])

        return [rec.get("docId") for rec in records if rec.get("docId")]

    async def close(self) -> None:
        """关闭 HTTP 客户端"""
        await self._client.aclose()
