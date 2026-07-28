"""
Query 改写服务

基于长短期记忆和用户标签对用户查询进行改写，使其更完整和准确
"""
import logging
import os
from typing import Any, Optional
import httpx

from agentscope.message import Msg

from .memory_context import MemoryContext
from src.app.config import settings


logger = logging.getLogger(__name__)


QUERY_REWRITE_PROMPT = """你是一个查询改写专家。你的任务是根据用户的上下文信息，将用户的查询改写得更完整、更准确。

【用户标签信息】
{user_tags_info}

【长期记忆（最近5条）】
{long_term_memory_info}

【短期记忆（最近3条对话）】
{short_term_memory_info}

【原始查询】
{original_query}

【改写规则】
1. 如果查询中缺少必要信息，从用户标签、长期记忆或短期记忆中补充
2. 保持查询的原始意图，不要改变用户想问的内容
3. 如果查询已经很完整，不需要改写，则直接返回原查询
4. 改写后的查询应该简洁明了，避免冗余信息
5. 如果查询中包含代词（如"它"、"这个"、"那个"），根据上下文替换为具体内容

【输出格式】
只输出改写后的查询，不要包含任何其他解释或说明。"""


class QueryRewriteService:
    """
    Query 改写服务
    基于长短期记忆和用户标签对用户查询进行改写
    """
    
    def __init__(
        self, 
        model_name: str = "qwen-max",
        api_key: Optional[str] = None,
    ):
        """
        初始化改写服务
        
        Args:
            model_name: 用于改写的模型名称
            api_key: API 密钥（可选，默认从环境变量获取）
        """
        self.model_name = model_name
        self.api_key = api_key or os.getenv("DASHSCOPE_API_KEY", "")
    
    def rewrite_query(
        self, 
        original_query: str, 
        memory_context: Optional[MemoryContext]
    ) -> str:
        """
        改写查询
        
        Args:
            original_query: 原始查询
            memory_context: 记忆上下文
            
        Returns:
            改写后的查询
        """
        if not original_query or not original_query.strip():
            return original_query
        
        if memory_context is None or not self.api_key:
            return original_query
        
        try:
            # 构建上下文信息
            user_tags_info = self._build_user_tags_info(memory_context)
            long_term_memory_info = self._build_long_term_memory_info(memory_context)
            short_term_memory_info = self._build_short_term_memory_info(memory_context)
            
            # 构建改写 prompt
            prompt = QUERY_REWRITE_PROMPT.format(
                user_tags_info=user_tags_info,
                long_term_memory_info=long_term_memory_info,
                short_term_memory_info=short_term_memory_info,
                original_query=original_query,
            )
            
            # 调用 LLM 进行改写
            rewritten_query = self._call_llm(prompt)
            
            if rewritten_query:
                logger.info(f"Query rewritten: '{original_query}' -> '{rewritten_query}'")
                return rewritten_query
            
            return original_query
            
        except Exception as e:
            logger.error(f"Failed to rewrite query: {e}")
            return original_query
    
    def _call_llm(self, prompt: str) -> str:
        """
        调用 LLM 生成响应
        
        Args:
            prompt: 提示内容
            
        Returns:
            LLM 响应文本
        """
        try:
            llm_url = settings.LLM_URL
            response = httpx.post(
                llm_url,
                headers={
                    "Authorization": f"{self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.model_name,
                    "messages": [
                            {"role": "user", "content": prompt}
                    ]
                },
                timeout=30.0,
            )
            
            if response.status_code == 200:
                data = response.json()
                # 兼容 OpenAI 格式
                text = data.get("choices", [{}])[0].get("message", {}).get("content", "")
                return text.strip()
            else:
                logger.error(f"LLM API error: {response.status_code} - {response.text}")
                return ""
                
        except Exception as e:
            logger.error(f"LLM API call failed: {e}")
            return ""
    
    def _build_user_tags_info(self, memory_context: MemoryContext) -> str:
        """构建用户标签信息"""
        tags = memory_context.get_user_tags()
        if not tags:
            return "（无用户标签）"
        
        lines = [f"- {key}: {value}" for key, value in tags.items()]
        return "\n".join(lines)
    
    def _build_long_term_memory_info(self, memory_context: MemoryContext) -> str:
        """构建长期记忆信息"""
        memories = memory_context.search_long_term_memory("", 5)
        if not memories:
            return "（无长期记忆）"
        
        lines = [f"{i+1}. {record.content}" for i, record in enumerate(memories)]
        return "\n".join(lines)
    
    def _build_short_term_memory_info(self, memory_context: MemoryContext) -> str:
        """构建短期记忆信息"""
        messages = memory_context.get_short_term_messages()
        if not messages:
            return "（无短期记忆）"
        
        # 获取最近3条对话
        recent = messages[-3:]
        
        lines = []
        for msg in recent:
            role = msg.role if hasattr(msg, 'role') else 'unknown'
            content = msg.content if isinstance(msg.content, str) else str(msg.content)
            lines.append(f"{role}: {content}")
        
        return "\n".join(lines)
