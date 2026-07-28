"""
PostgreSQL 持久化存储实现

用于长期记忆和用户画像的关系型存储，实现 LongTermMemory.relational_db
和 UserProfile.storage 所需的接口。
"""

from __future__ import annotations

import logging
import asyncio
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime

logger = logging.getLogger(__name__)

from sqlalchemy import (
    MetaData,
    Table,
    Column,
    String,
    Text,
    Float,
    DateTime,
    select,
    delete,
    func,
    and_,
    or_,
)
from sqlalchemy.dialects.postgresql import JSONB, insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, AsyncSession
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy import text as sa_text

from src.app.config import settings

try:
    from pgvector.sqlalchemy import Vector
    _pgvector_available = True
    logger.info("pgvector for PostgreSQL is available")
except ImportError:
    _pgvector_available = False
    logger.info("pgvector for PostgreSQL is not available (fallback to JSONB)")
    Vector = None  # type: ignore


def _retry_on_connection_error(max_retries: int = 3, delay: float = 0.5):
    """装饰器：在连接错误时重试"""
    def decorator(func):
        async def wrapper(*args, **kwargs):
            last_exception = None
            for attempt in range(max_retries):
                try:
                    return await func(*args, **kwargs)
                except (DBAPIError, OperationalError) as e:
                    last_exception = e
                    error_msg = str(e).lower()
                    # 检查是否是连接相关的错误
                    if any(keyword in error_msg for keyword in ['connection', 'closed', 'reset', 'broken']):
                        if attempt < max_retries - 1:
                            logger.warning(f"Database connection error in {func.__name__}, retrying ({attempt + 1}/{max_retries}): {e}")
                            await asyncio.sleep(delay * (attempt + 1))  # 指数退避
                            continue
                    raise
            raise last_exception
        return wrapper
    return decorator


metadata = MetaData()


# 长期记忆表
long_term_memory_table = Table(
    "intent_long_term_memory",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("user_id", String(64), index=True, nullable=False),
    Column("content", Text, nullable=False),
    Column("summary", Text, nullable=False),
    Column(
        "embedding",
        Vector(settings.EMBEDDING_DIM) if _pgvector_available else JSONB,
        nullable=True,
    ),
    Column("memory_type", String(32), index=True, nullable=False),
    Column("importance", Float, nullable=False),
    Column("timestamp", DateTime(timezone=True), index=True, nullable=False),
    Column("metadata", JSONB, nullable=False, server_default="{}"),
)


# 用户画像表
user_profile_table = Table(
    "intent_user_profile",
    metadata,
    Column("user_id", String(64), primary_key=True),
    Column("profile_data", JSONB, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)


class PostgresMemoryRelationalDB:
    """长期记忆的 PostgreSQL 关系库实现

    需要实现的接口与 LongTermMemory 约定：
    - save_memory(record: Dict[str, Any]) -> None
    - search_memories(user_id: str, query: str, top_k: int,
                      memory_types: Optional[List[str]],
                      time_range: Optional[Tuple[datetime, datetime]]) -> List[Dict[str, Any]]
    - get_memory(memory_id: str) -> Optional[Dict[str, Any]]
    - delete_memory(memory_id: str) -> None
    - get_stats(user_id: str) -> Dict[str, Any]
    """

    def __init__(self, engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]):
        self._engine = engine
        self._session_factory = session_factory

    @_retry_on_connection_error(max_retries=3, delay=0.5)
    async def init_models(self) -> bool:
        """创建表结构（如不存在）。返回是否成功。"""
        try:
            async with self._engine.begin() as conn:
                # 先尝试启用 pgvector 扩展（需要超级用户权限；失败不影响 JSONB 兜底）
                if _pgvector_available:
                    try:
                        await conn.execute(sa_text("CREATE EXTENSION IF NOT EXISTS vector"))
                    except Exception as ext_err:
                        logger.warning(f"Failed to create pgvector extension (may need superuser): {ext_err}")
                await conn.run_sync(metadata.create_all)
            logger.info("PostgreSQL memory tables initialized successfully")
            return True
        except Exception as e:
            logger.warning(
                f"Failed to create memory tables (insufficient privileges?): {e}\n"
                f"Tip: Run 'GRANT CREATE ON SCHEMA public TO <user>;' in PostgreSQL."
            )
            return False

    @_retry_on_connection_error(max_retries=3, delay=0.5)
    async def save_memory(self, record: Dict[str, Any]) -> None:
        """插入或更新记忆记录。"""
        # 兼容 MemoryRecord.to_dict() 返回的 timestamp 字段
        ts = record.get("timestamp")
        if isinstance(ts, str):
            try:
                record["timestamp"] = datetime.fromisoformat(ts)
            except ValueError:
                record["timestamp"] = datetime.utcnow()

        stmt = pg_insert(long_term_memory_table).values(
            id=record["id"],
            user_id=record["user_id"],
            content=record["content"],
            summary=record.get("summary", ""),
            embedding=record.get("embedding"),
            memory_type=record.get("memory_type", "conversation"),
            importance=float(record.get("importance", 0.5)),
            timestamp=record["timestamp"],
            metadata=record.get("metadata", {}),
        )

        update_values = {
            "user_id": stmt.excluded.user_id,
            "content": stmt.excluded.content,
            "summary": stmt.excluded.summary,
            "embedding": stmt.excluded.embedding,
            "memory_type": stmt.excluded.memory_type,
            "importance": stmt.excluded.importance,
            "timestamp": stmt.excluded.timestamp,
            "metadata": stmt.excluded.metadata,
        }

        stmt = stmt.on_conflict_do_update(index_elements=[long_term_memory_table.c.id], set_=update_values)

        async with self._session_factory() as session:
            async with session.begin():
                await session.execute(stmt)

    @_retry_on_connection_error(max_retries=3, delay=0.5)
    async def search_memories(
        self,
        user_id: str,
        query: str,
        top_k: int,
        memory_types: Optional[List[str]] = None,
        time_range: Optional[Tuple[datetime, datetime]] = None,
    ) -> List[Dict[str, Any]]:
        """按关键词搜索记忆。"""
        conditions = [long_term_memory_table.c.user_id == user_id]

        if memory_types:
            conditions.append(long_term_memory_table.c.memory_type.in_(memory_types))

        if time_range:
            start, end = time_range
            conditions.append(long_term_memory_table.c.timestamp >= start)
            conditions.append(long_term_memory_table.c.timestamp <= end)

        like_pattern = f"%{query}%"
        text_filter = or_(
            long_term_memory_table.c.content.ilike(like_pattern),
            long_term_memory_table.c.summary.ilike(like_pattern),
        )

        stmt = (
            select(long_term_memory_table)
            .where(and_(*conditions, text_filter))
            .order_by(long_term_memory_table.c.timestamp.desc())
            .limit(top_k)
        )

        async with self._session_factory() as session:
            result = await session.execute(stmt)
            rows = result.fetchall()

        return [self._row_to_record(row) for row in rows]

    @_retry_on_connection_error(max_retries=3, delay=0.5)
    async def vector_search(
        self,
        user_id: str,
        query_vector: List[float],
        top_k: int = 5,
        memory_types: Optional[List[str]] = None,
        time_range: Optional[Tuple[datetime, datetime]] = None,
    ) -> List[Dict[str, Any]]:
        """使用 pgvector 的 cosine_distance SQL 运算符做向量相似度检索。

        pgvector 不可用时返回空列表，由 LongTermMemory 自动降级到关键词检索。
        """
        if not _pgvector_available:
            return []

        conditions = [
            long_term_memory_table.c.user_id == user_id,
            long_term_memory_table.c.embedding.isnot(None),
        ]
        if memory_types:
            conditions.append(long_term_memory_table.c.memory_type.in_(memory_types))
        if time_range:
            start, end = time_range
            conditions.append(long_term_memory_table.c.timestamp >= start)
            conditions.append(long_term_memory_table.c.timestamp <= end)

        distance = long_term_memory_table.c.embedding.cosine_distance(query_vector)
        stmt = (
            select(long_term_memory_table, distance.label("distance"))
            .where(and_(*conditions))
            .order_by(distance)
            .limit(top_k)
        )

        async with self._session_factory() as session:
            result = await session.execute(stmt)
            rows = result.fetchall()

        return [self._row_to_record(row) for row in rows]

    @_retry_on_connection_error(max_retries=3, delay=0.5)
    async def get_memory(self, memory_id: str) -> Optional[Dict[str, Any]]:
        """根据 ID 获取记忆。"""
        stmt = select(long_term_memory_table).where(long_term_memory_table.c.id == memory_id)

        async with self._session_factory() as session:
            result = await session.execute(stmt)
            row = result.fetchone()

        return self._row_to_record(row) if row else None

    @_retry_on_connection_error(max_retries=3, delay=0.5)
    async def delete_memory(self, memory_id: str) -> None:
        """删除记忆记录。"""
        stmt = delete(long_term_memory_table).where(long_term_memory_table.c.id == memory_id)

        async with self._session_factory() as session:
            async with session.begin():
                await session.execute(stmt)

    @_retry_on_connection_error(max_retries=3, delay=0.5)
    async def get_stats(self, user_id: str) -> Dict[str, Any]:
        """获取用户的长期记忆统计信息。"""
        async with self._session_factory() as session:
            # 总数
            total_stmt = select(func.count()).where(long_term_memory_table.c.user_id == user_id)
            total_count = (await session.execute(total_stmt)).scalar_one()

            # 按类型统计
            by_type_stmt = (
                select(long_term_memory_table.c.memory_type, func.count())
                .where(long_term_memory_table.c.user_id == user_id)
                .group_by(long_term_memory_table.c.memory_type)
            )
            by_type_result = await session.execute(by_type_stmt)
            by_type = {row.memory_type: row.count_1 for row in by_type_result.fetchall()}

            # 平均重要性
            avg_stmt = select(func.avg(long_term_memory_table.c.importance)).where(
                long_term_memory_table.c.user_id == user_id
            )
            avg_importance = (await session.execute(avg_stmt)).scalar_one()

            # 时间范围
            range_stmt = select(
                func.min(long_term_memory_table.c.timestamp),
                func.max(long_term_memory_table.c.timestamp),
            ).where(long_term_memory_table.c.user_id == user_id)
            min_ts, max_ts = (await session.execute(range_stmt)).one()

        date_range: Optional[Tuple[str, str]] = None
        if min_ts and max_ts:
            date_range = (min_ts.isoformat(), max_ts.isoformat())

        return {
            "total_count": int(total_count or 0),
            "by_type": by_type,
            "avg_importance": float(avg_importance) if avg_importance is not None else 0.0,
            "date_range": date_range,
        }

    @staticmethod
    def _row_to_record(row: Any) -> Dict[str, Any]:
        data = dict(row._mapping)
        ts = data.get("timestamp")
        if isinstance(ts, datetime):
            data["timestamp"] = ts.isoformat()
        # 向量检索 SELECT 会附带 distance 列，剥离避免污染 MemoryRecord 字段
        data.pop("distance", None)
        # pgvector 取出来是 numpy array，转 list 兼容 MemoryRecord.from_dict
        emb = data.get("embedding")
        if emb is not None and not isinstance(emb, list):
            try:
                data["embedding"] = list(emb)
            except (TypeError, ValueError):
                data["embedding"] = None
        return data


class PostgresUserProfileStorage:
    """用户画像的 PostgreSQL 存储实现。

    需要实现的接口与 UserProfile 约定：
    - save_profile(profile: Dict[str, Any]) -> None
    - load_profile(user_id: str) -> Optional[Dict[str, Any]]
    """

    def __init__(self, engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]):
        self._engine = engine
        self._session_factory = session_factory

    @_retry_on_connection_error(max_retries=3, delay=0.5)
    async def save_profile(self, profile: Dict[str, Any]) -> None:
        user_id = profile["user_id"]
        now = datetime.utcnow()

        stmt = pg_insert(user_profile_table).values(
            user_id=user_id,
            profile_data=profile,
            updated_at=now,
        )

        stmt = stmt.on_conflict_do_update(
            index_elements=[user_profile_table.c.user_id],
            set_={
                "profile_data": stmt.excluded.profile_data,
                "updated_at": stmt.excluded.updated_at,
            },
        )

        async with self._session_factory() as session:
            async with session.begin():
                await session.execute(stmt)

    @_retry_on_connection_error(max_retries=3, delay=0.5)
    async def load_profile(self, user_id: str) -> Optional[Dict[str, Any]]:
        stmt = select(user_profile_table.c.profile_data).where(user_profile_table.c.user_id == user_id)

        async with self._session_factory() as session:
            result = await session.execute(stmt)
            row = result.fetchone()

        if not row:
            return None

        profile_data = row.profile_data
        # 确保 user_id 字段存在
        profile_data.setdefault("user_id", user_id)
        return profile_data
