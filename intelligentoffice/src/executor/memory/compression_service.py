"""
记忆压缩服务

使用 LLM 压缩短期记忆，参考 AutoContextMemory 的实现
"""
from typing import List, Optional, Any
import logging
import httpx

from agentscope.message import Msg
from src.app.config import settings

logger = logging.getLogger(__name__)


class MemoryCompressionService:
    """
    记忆压缩服务
    使用 LLM 压缩短期记忆
    """
    
    def __init__(
        self,
        token_ratio: float = 0.4,
        last_keep: int = 5,
        model_name: str = settings.DASHSCOPE_MODEL,
    ):
        """
        初始化压缩服务
        
        Args:
            token_ratio: 保留的 token 比例（如 0.4 表示保留 40%）
            last_keep: 保留最近的消息数量
            model_name: 使用的模型名称
        """
        self.token_ratio = token_ratio
        self.last_keep = last_keep
        self.model_name = model_name
        self.api_key = settings.DASHSCOPE_API_KEY
    
    def compress_short_term_memory(self, messages: List[Msg]) -> str:
        """
        压缩短期记忆
        
        Args:
            messages: 短期记忆消息列表
            
        Returns:
            压缩后的摘要
        """
        if not messages:
            return ""
        
        # 如果消息数量小于 last_keep，不需要压缩
        if len(messages) <= self.last_keep:
            logger.debug(
                f"No compression needed, message count {len(messages)} <= last_keep {self.last_keep}"
            )
            return ""
        
        try:
            # 分离需要压缩的消息和保留的消息
            split_index = len(messages) - self.last_keep
            old_messages = messages[:split_index]
            recent_messages = messages[split_index:]
            
            # 生成压缩摘要
            summary = self._generate_summary(old_messages)
            
            logger.info(
                f"Compressed {len(old_messages)} messages into summary, "
                f"kept {len(recent_messages)} recent messages"
            )
            
            return summary
            
        except Exception as e:
            logger.error(f"Failed to compress memory: {e}")
            return ""
    
    def _generate_summary(self, messages: List[Msg]) -> str:
        """
        使用 LLM 生成消息摘要
        
        Args:
            messages: 需要压缩的消息列表
            
        Returns:
            生成的摘要
        """
        if not messages:
            return ""
        
        # 构建压缩 prompt
        prompt_lines = ["请将以下对话内容压缩成简洁的摘要（保留关键信息，去除冗余）：\n"]
        
        for msg in messages:
            role = msg.role.lower() if hasattr(msg, 'role') else "user"
            content = self._extract_text(msg)
            prompt_lines.append(f"[{role}] {content}")
        
        prompt_lines.extend([
            "",
            "摘要要求：",
            "1. 保留用户的核心需求和偏好",
            "2. 保留重要的对话结论",
            "3. 去除重复和冗余信息",
            "4. 使用简洁的中文表达",
            "5. 摘要长度控制在 200 字以内",
        ])
        
        prompt = "\n".join(prompt_lines)
        
        try:
            # 调用 DashScope API 生成摘要
            summary = self._call_llm(prompt)
            if summary:
                logger.debug(f"Generated summary: {summary}")
            return summary
            
        except Exception as e:
            logger.error(f"Failed to generate summary: {e}")
            return ""
    
    def _call_llm(self, prompt: str) -> str:
        """
        调用 LLM 生成响应
        
        Args:
            prompt: 提示内容
            
        Returns:
            LLM 响应文本
        """
        if not self.api_key:
            logger.warning("No API key configured for LLM")
            return ""
        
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
    
    def _extract_text(self, msg: Msg) -> str:
        """
        从消息中提取文本内容
        
        Args:
            msg: 消息对象
            
        Returns:
            提取的文本
        """
        if not msg:
            return ""
        
        content = msg.content
        if content is None:
            return ""
        
        # 如果 content 是字符串，直接返回
        if isinstance(content, str):
            return content
        
        # 如果 content 是列表（多个 block），提取文本
        if isinstance(content, list):
            texts = []
            for block in content:
                if isinstance(block, dict) and "text" in block:
                    texts.append(block["text"])
                elif hasattr(block, "text"):
                    texts.append(block.text)
            return "".join(texts)
        
        return str(content)
    
    def get_compressed_memory_summary(self, messages: List[Msg]) -> str:
        """
        获取压缩后的记忆摘要（包含摘要和最近的消息）
        
        Args:
            messages: 短期记忆消息列表
            
        Returns:
            完整的记忆摘要
        """
        if not messages:
            return ""
        
        summary_parts = []
        
        # 如果需要压缩
        if len(messages) > self.last_keep:
            compressed_summary = self.compress_short_term_memory(messages)
            if compressed_summary:
                summary_parts.append("【历史对话摘要】")
                summary_parts.append(compressed_summary)
                summary_parts.append("")
        
        # 添加最近的消息
        summary_parts.append("【最近对话】")
        start_index = max(0, len(messages) - self.last_keep)
        
        for msg in messages[start_index:]:
            role = msg.role.lower() if hasattr(msg, 'role') else "user"
            content = self._extract_text(msg)
            
            # 过滤掉 userId 标签
            import re
            content = re.sub(r"<userId>.*?</userId>", "", content).strip()
            
            if content:
                summary_parts.append(f"[{role}] {content}")
        
        return "\n".join(summary_parts)


# ========== 全局单例 ==========

_compression_service: Optional[MemoryCompressionService] = None


def get_compression_service(
    token_ratio: float = 0.4,
    last_keep: int = 5,
) -> MemoryCompressionService:
    """获取全局压缩服务实例"""
    global _compression_service
    if _compression_service is None:
        _compression_service = MemoryCompressionService(token_ratio, last_keep)
    return _compression_service
