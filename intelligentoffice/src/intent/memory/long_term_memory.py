"""
长期记忆模块

存储跨会话的重要信息，形成用户的"金融知识库"
结构化存储 + 关键词检索
"""

from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime, timedelta, timezone
import json
import re
import logging
from dataclasses import dataclass, asdict

logger = logging.getLogger(__name__)


@dataclass
class MemoryRecord:
    """记忆记录"""
    id: str
    user_id: str
    content: str
    summary: str
    embedding: Optional[List[float]]
    memory_type: str  # conversation/transaction/preference/insight
    importance: float  # 0-1，重要性评分
    timestamp: datetime
    metadata: Dict[str, Any]
    
    def to_dict(self) -> Dict[str, Any]:
        """转换为字典"""
        data = asdict(self)
        data['timestamp'] = self.timestamp.isoformat()
        return data
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MemoryRecord":
        """从字典创建"""
        data['timestamp'] = datetime.fromisoformat(data['timestamp'])
        return cls(**data)


class LongTermMemory:
    """
    长期记忆管理器
    
    特点：
    - 持久化存储
    - 向量化语义检索
    - 按需加载
    - 时间衰减机制
    """
    
    def __init__(
        self,
        user_id: str,
        vector_db=None,
        relational_db=None,
        embedding_client=None,
        decay_factor: float = 0.95
    ):
        """
        初始化长期记忆
        
        Args:
            user_id: 用户ID
            vector_db: 向量数据库客户端
            relational_db: 关系数据库客户端
            embedding_client: 文本向量化客户端
            decay_factor: 时间衰减因子（每天）
        """
        self.user_id = user_id
        self.vector_db = vector_db
        self.relational_db = relational_db
        self.embedding_client = embedding_client
        self.decay_factor = decay_factor
        
        # 在线缓存（最近访问的记忆）
        self.cache: Dict[str, MemoryRecord] = {}
        self.cache_max_size = 100
        
    async def save_memory(
        self,
        content: str,
        memory_type: str = "conversation",
        importance: float = 0.5,
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """
        保存记忆
        
        Args:
            content: 记忆内容
            memory_type: 记忆类型
            importance: 重要性评分
            metadata: 元数据
            
        Returns:
            记忆ID
        """
        # 入口去重：与最近 20 条缓存内容做 Jaccard 比较，命中即跳过
        if self._is_duplicate(content):
            logger.debug("LTM duplicate detected, skip save: %s", content[:60])
            return ""

        # 生成摘要（增强版：保留首两句 + 关键金融实体）
        summary = await self._generate_summary(content)

        # 不再生成向量：embedding 列固定为 null
        record = MemoryRecord(
            id=self._generate_id(),
            user_id=self.user_id,
            content=content,
            summary=summary,
            embedding=None,
            memory_type=memory_type,
            importance=importance,
            timestamp=datetime.now(),
            metadata=metadata or {}
        )
        
        # 异步保存到数据库
        await self._save_to_databases(record)
        
        # 更新缓存
        self._update_cache(record)
        
        return record.id
    
    async def retrieve_memories(
        self,
        query: str,
        top_k: int = 5,
        memory_types: Optional[List[str]] = None,
        time_range: Optional[Tuple[datetime, datetime]] = None,
        min_importance: float = 0.0
    ) -> List[MemoryRecord]:
        """
        检索记忆
        
        Args:
            query: 查询文本
            top_k: 返回top K个结果
            memory_types: 记忆类型过滤
            time_range: 时间范围过滤
            min_importance: 最小重要性阈值
            
        Returns:
            记忆记录列表
        """
        # 仅走关键词检索
        all_results: List[MemoryRecord] = []
        if self.relational_db:
            all_results = await self._keyword_search(
                query,
                top_k=top_k,
                memory_types=memory_types,
                time_range=time_range,
            )
        
        # 过滤和排序
        filtered = [
            r for r in all_results
            if r.importance >= min_importance
        ]
        
        # 应用时间衰减评分
        scored = self._apply_time_decay_scoring(filtered)
        
        # 排序并返回top K
        scored.sort(key=lambda x: x[1], reverse=True)
        return [record for record, score in scored[:top_k]]
    
    async def get_memory_by_id(self, memory_id: str) -> Optional[MemoryRecord]:
        """根据ID获取记忆"""
        # 先查缓存
        if memory_id in self.cache:
            return self.cache[memory_id]
        
        # 查数据库
        if self.relational_db:
            record = await self._fetch_from_db(memory_id)
            if record:
                self._update_cache(record)
                return record
        
        return None
    
    async def update_memory(
        self,
        memory_id: str,
        content: Optional[str] = None,
        importance: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> bool:
        """更新记忆"""
        record = await self.get_memory_by_id(memory_id)
        if not record:
            return False
        
        # 更新字段
        if content is not None:
            record.content = content
            record.summary = await self._generate_summary(content)
            record.embedding = None
        
        if importance is not None:
            record.importance = importance
        
        if metadata is not None:
            record.metadata.update(metadata)
        
        # 保存到数据库
        await self._save_to_databases(record)
        self._update_cache(record)
        
        return True
    
    async def delete_memory(self, memory_id: str) -> bool:
        """删除记忆"""
        if self.relational_db:
            await self._delete_from_db(memory_id)

        if memory_id in self.cache:
            del self.cache[memory_id]

        return True
    
    async def get_memory_statistics(self) -> Dict[str, Any]:
        """获取记忆统计信息"""
        if not self.relational_db:
            return {}

        try:
            # 直接委托给关系数据库实现（如 PostgreSQL）
            stats = await self.relational_db.get_stats(self.user_id)
            return stats
        except Exception as e:
            print(f"获取记忆统计信息失败: {e}")
            return {
                "total_count": 0,
                "by_type": {},
                "avg_importance": 0.0,
                "date_range": None,
            }
    
    # ===== 私有方法 =====
    
    def _generate_id(self) -> str:
        """生成记忆ID"""
        import uuid
        return f"mem_{uuid.uuid4().hex[:16]}"
    
    async def _generate_summary(self, content: str) -> str:
        """生成内容摘要（委托给增强摘要实现）"""
        return await self._generate_summary_enhanced(content)

    async def _generate_summary_enhanced(self, content: str) -> str:
        """
        增强摘要：保留前 2 个完整句子，超过 150 字才触发，否则原文返回。

        相比旧实现「直接 content[:100]+'...'」的优势：按句末标点切，避免句子被截断。
        """
        if len(content) <= 150:
            return content

        # 按 中/英 句末标点分句（保留分隔符与前一句拼回）
        sentences = re.split(r'([。？！?!])', content)
        full_sentences: List[str] = []
        for i in range(0, len(sentences) - 1, 2):
            full_sentences.append(sentences[i] + sentences[i + 1])
        if len(sentences) % 2 == 1 and sentences[-1].strip():
            full_sentences.append(sentences[-1])

        summary_parts = full_sentences[:2] if full_sentences else [content[:150]]
        return ''.join(summary_parts)

    def _is_duplicate(self, content: str, threshold: float = 0.7) -> bool:
        """
        基于字符级 bigram 的 Jaccard 相似度判断与缓存重复

        与缓存里最近 20 条记录比对，任一相似度 > threshold 即视为重复。
        """
        if not self.cache:
            return False

        def _bigrams(text: str) -> set:
            text = text.strip()
            if len(text) < 2:
                return {text}
            return {text[i:i + 2] for i in range(len(text) - 1)}

        new_bigrams = _bigrams(content)
        if not new_bigrams:
            return False

        recent_records = list(self.cache.values())[-20:]
        for record in recent_records:
            existing_bigrams = _bigrams(record.content)
            if not existing_bigrams:
                continue
            intersection = new_bigrams & existing_bigrams
            union = new_bigrams | existing_bigrams
            similarity = len(intersection) / len(union) if union else 0.0
            if similarity > threshold:
                return True

        return False
    
    async def _save_to_databases(self, record: MemoryRecord) -> None:
        """保存到关系数据库"""
        if self.relational_db:
            await self._save_to_relational_db(record)
    
    async def _save_to_relational_db(self, record: MemoryRecord) -> None:
        """保存到关系数据库"""
        try:
            await self.relational_db.save_memory(record.to_dict())
        except Exception as e:
            print(f"关系库保存失败: {e}")
    
    async def _keyword_search(
        self,
        query: str,
        top_k: int,
        memory_types: Optional[List[str]],
        time_range: Optional[Tuple[datetime, datetime]]
    ) -> List[MemoryRecord]:
        """关键词检索"""
        if not self.relational_db:
            return []
        
        try:
            results = await self.relational_db.search_memories(
                user_id=self.user_id,
                query=query,
                top_k=top_k,
                memory_types=memory_types,
                time_range=time_range
            )
            
            return [MemoryRecord.from_dict(r) for r in results]
        except Exception as e:
            print(f"关键词检索失败: {e}")
            return []
    
    def _apply_time_decay_scoring(
        self,
        records: List[MemoryRecord]
    ) -> List[Tuple[MemoryRecord, float]]:
        """
        应用时间衰减评分
        
        评分公式：score = importance * (decay_factor ^ days_ago)
        """
        # PG 拿出的 timestamp 带 timezone，统一以 UTC 计算避免 naive/aware 减法报错
        now = datetime.now(timezone.utc)
        scored = []

        for record in records:
            ts = record.timestamp
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            days_ago = max(0, (now - ts).days)
            decay = self.decay_factor ** days_ago
            score = record.importance * decay
            scored.append((record, score))

        return scored
    
    def _update_cache(self, record: MemoryRecord) -> None:
        """更新缓存"""
        self.cache[record.id] = record
        
        # LRU淘汰
        if len(self.cache) > self.cache_max_size:
            # 简单实现：删除最旧的
            oldest_id = min(self.cache.keys(), key=lambda k: self.cache[k].timestamp)
            del self.cache[oldest_id]
    
    async def _fetch_from_db(self, memory_id: str) -> Optional[MemoryRecord]:
        """从数据库获取记忆"""
        if not self.relational_db:
            return None
        
        try:
            data = await self.relational_db.get_memory(memory_id)
            if data:
                return MemoryRecord.from_dict(data)
        except Exception as e:
            print(f"数据库查询失败: {e}")
        
        return None
    
    async def _delete_from_db(self, memory_id: str) -> None:
        """从关系数据库删除"""
        try:
            await self.relational_db.delete_memory(memory_id)
        except Exception as e:
            print(f"关系库删除失败: {e}")
