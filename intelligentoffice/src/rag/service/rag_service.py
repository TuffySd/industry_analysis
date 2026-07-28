"""
RAG 服务管理

负责扫描配置文件、实例化 Provider、将检索函数注册为 Agent Tool。
模式与 ToolService (src/tools/service/tool_service.py) 保持一致。
"""
import os
import re
import json
from typing import Optional, Any

from agentscope.tool import Toolkit, ToolResponse
from agentscope.message import TextBlock

from src.rag.providers import PROVIDER_REGISTRY, BaseRAGProvider


class RAGService:
    """RAG 知识库服务管理 - 统一管理外部知识库 Provider"""

    def __init__(self) -> None:
        self._providers: dict[str, BaseRAGProvider] = {}
        self._registered_tools: set[str] = set()
        self._rag_configs_dir = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "rag_configs",
        )

    # ===== 配置加载 =====

    @staticmethod
    def _resolve_env_vars(value: str) -> str:
        """替换字符串中的 ${VAR} 为环境变量值"""
        def _replacer(match: re.Match) -> str:
            var_name = match.group(1)
            return os.getenv(var_name, "")
        return re.sub(r"\$\{(\w+)\}", _replacer, value)

    @classmethod
    def _resolve_config_values(cls, obj: Any) -> Any:
        """递归替换配置字典中所有字符串的环境变量占位符"""
        if isinstance(obj, str):
            return cls._resolve_env_vars(obj)
        if isinstance(obj, dict):
            return {k: cls._resolve_config_values(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [cls._resolve_config_values(item) for item in obj]
        return obj

    def load_rag_configs_from_dir(self) -> list[dict[str, Any]]:
        """从 rag_configs 目录加载所有 RAG 配置文件

        Returns:
            配置条目列表，每个条目包含 name, provider, display_name, description, config
        """
        configs: list[dict[str, Any]] = []

        if not os.path.exists(self._rag_configs_dir):
            print(f"⚠️  RAG configs directory not found: {self._rag_configs_dir}")
            return configs

        for filename in sorted(os.listdir(self._rag_configs_dir)):
            if not filename.endswith(".json"):
                continue

            filepath = os.path.join(self._rag_configs_dir, filename)
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    raw = json.load(f)

                knowledge_bases = raw.get("ragKnowledgeBases", {})
                for kb_name, kb_config in knowledge_bases.items():
                    if not kb_config.get("isActive", True):
                        print(f"  ⏭️  Skipped inactive RAG config: {kb_name} from {filename}")
                        continue

                    resolved_config = self._resolve_config_values(
                        kb_config.get("config", {})
                    )

                    configs.append({
                        "name": kb_name,
                        "provider": kb_config.get("provider", ""),
                        "display_name": kb_config.get("name", kb_name),
                        "description": kb_config.get("description", ""),
                        "config": resolved_config,
                    })
                    print(f"✓ Loaded RAG config: {kb_name} from {filename}")

            except Exception as e:
                print(f"✗ Error loading RAG config {filename}: {e}")

        return configs

    # ===== 注册 =====

    async def register_rag_from_configs(self, toolkit: Toolkit) -> int:
        """从配置文件注册所有活跃的知识库检索工具

        Args:
            toolkit: AgentScope Toolkit 实例（来自 ToolService）

        Returns:
            成功注册的工具数量
        """
        configs = self.load_rag_configs_from_dir()

        registered_count = 0
        failed_configs: list[dict[str, str]] = []

        for entry in configs:
            try:
                self._register_single_knowledge_base(entry, toolkit)
                registered_count += 1
            except Exception as e:
                error_msg = str(e)
                print(f"✗ Failed to register RAG '{entry['name']}': {error_msg}")
                failed_configs.append({"name": entry["name"], "error": error_msg})

        if failed_configs:
            print(f"\n⚠️  {len(failed_configs)} 个 RAG 知识库注册失败:")
            for failed in failed_configs:
                print(f"  - {failed['name']}: {failed['error'][:100]}")

        return registered_count

    def _register_single_knowledge_base(
        self,
        entry: dict[str, Any],
        toolkit: Toolkit,
    ) -> None:
        """注册单个知识库"""
        provider_name = entry["provider"]
        kb_name = entry["name"]

        # 查找 Provider 类
        provider_cls = PROVIDER_REGISTRY.get(provider_name)
        if provider_cls is None:
            raise ValueError(
                f"未知的 provider: '{provider_name}'，"
                f"可用: {list(PROVIDER_REGISTRY.keys())}"
            )

        # 实例化 Provider
        provider = provider_cls(entry["config"])
        self._providers[kb_name] = provider

        # 构建并注册 Tool 函数
        self._build_and_register_tool(entry, provider, toolkit)

    def _build_and_register_tool(
        self,
        entry: dict[str, Any],
        provider: BaseRAGProvider,
        toolkit: Toolkit,
    ) -> None:
        """为知识库构建检索闭包并注册为 Agent Tool"""
        kb_name = entry["name"]
        func_name = f"retrieve_{kb_name}"
        description = entry["description"]
        default_top_k = entry["config"].get("defaultTopK", 5)

        if func_name in self._registered_tools:
            print(f"⚠️  RAG tool '{func_name}' already registered, skipping")
            return

        # 构建闭包 — 每次循环新建独立作用域
        _provider = provider
        _default_top_k = default_top_k

        async def _retrieve_tool(query: str, top_k: int = _default_top_k) -> ToolResponse:
            nodes = await _provider.retrieve(query, top_k=top_k)

            if not nodes:
                return ToolResponse(
                    content=[
                        TextBlock(type="text", text="未找到相关文档。可尝试调整查询关键词。")
                    ]
                )

            lines: list[str] = []
            for i, node in enumerate(nodes, 1):
                lines.append(f"[{i}] (score={node.score:.4f})\n{node.text}")

            formatted = "\n---\n".join(lines)
            return ToolResponse(
                content=[TextBlock(type="text", text=formatted)]
            )

        # 注册到 Toolkit
        toolkit.register_tool_function(
            tool_func=_retrieve_tool,
            func_name=func_name,
            func_description=description,
        )

        self._registered_tools.add(func_name)
        print(f"✓ Registered RAG tool: {func_name} ({entry['display_name']})")

    # ===== 生命周期 =====

    async def close_all_providers(self) -> None:
        """关闭所有 Provider（应用关闭时调用）"""
        for name, provider in self._providers.items():
            try:
                await provider.close()
            except Exception as e:
                print(f"⚠️  Error closing RAG provider '{name}': {e}")
        self._providers.clear()
        self._registered_tools.clear()

    # ===== 查询 =====

    def list_registered_tools(self) -> dict[str, Any]:
        """列出所有已注册的 RAG 工具"""
        return {
            "rag_tools": list(self._registered_tools),
            "total_rag_tools": len(self._registered_tools),
            "providers": list(self._providers.keys()),
        }


# ===== 单例 =====

_rag_service: Optional[RAGService] = None


async def get_rag_service() -> RAGService:
    """获取全局 RAG 服务实例"""
    global _rag_service
    if _rag_service is None:
        _rag_service = RAGService()
    return _rag_service
