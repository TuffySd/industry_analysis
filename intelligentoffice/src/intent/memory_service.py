"""
记忆管理服务

管理所有 (user_id, session_id) 维度的 MemoryManager 实例，提供单例访问。
新增：基于 DashScope 的 ProfileLLMExtractor 单例，由所有 MemoryManager 共享。
"""

from typing import Dict, Optional, Any, Tuple, List
import asyncio
import logging
from src.intent.memory import MemoryManager
from src.intent.memory.user_profile import UserProfile
from src.app.config import settings

logger = logging.getLogger(__name__)

# 延迟导入 PostgreSQL 相关模块
_pg_available = False
try:
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
    from src.intent.memory.pg_storage import (
        PostgresMemoryRelationalDB,
        PostgresUserProfileStorage,
    )
    _pg_available = True
except ImportError as e:
    logger.warning(f"PostgreSQL storage not available: {e}. Using in-memory storage.")


class MemoryService:
    """
    记忆服务 - 单例模式

    管理所有 (user_id, session_id) 维度的 MemoryManager 实例。
    """

    _instance: Optional["MemoryService"] = None
    _lock = asyncio.Lock()

    def __init__(self):
        """初始化记忆服务"""
        # 记忆管理器映射 {(user_id, session_id): MemoryManager}
        self.memory_managers: Dict[Tuple[str, str], MemoryManager] = {}

        # 短期记忆配置
        self.stm_config = {
            "max_turns": 10,
            "max_tokens": 4000,
            "compression_threshold": 0.8,
            "ttl_seconds": settings.STM_REDIS_TTL_SECONDS,
        }

        # 长期记忆配置
        self.ltm_config = {
            "decay_factor": 0.95,
        }

        # PostgreSQL 存储（可选）
        self.pg_engine: Optional[Any] = None
        self.pg_session_factory: Optional[Any] = None
        self.relational_db: Optional[Any] = None
        self.profile_storage: Optional[Any] = None

        if _pg_available:
            try:
                # 优先复用 failover_manager 的活跃引擎与会话工厂，
                # 保证主备切换后长期记忆/用户画像读写自动跟随切换。
                # 降级场景（failover_manager 不可用）才自建独立引擎。
                try:
                    from src.dao.database import (
                        failover_manager as _failover_manager,
                        active_engine as _active_engine,
                        AsyncSessionLocal as _active_session_maker,
                    )
                except ImportError:
                    _failover_manager = None

                if _failover_manager is not None:
                    # 使用动态代理而非按值捕获，保证主备切换后长期记忆/用户画像
                    # 读写自动跟随活跃库（按值捕获会被钉死在初始化时的引擎上）。
                    self.pg_engine = _active_engine
                    self.pg_session_factory = _active_session_maker
                    logger.info("Memory service reusing failover_manager engine (HA-aware, dynamic)")
                else:
                    self.pg_engine = create_async_engine(
                        settings.database_url,
                        echo=False,
                        pool_size=5,
                        max_overflow=10,
                        pool_pre_ping=True,
                        pool_recycle=3600,
                        pool_timeout=30,
                    )
                    self.pg_session_factory = async_sessionmaker(
                        self.pg_engine,
                        class_=AsyncSession,
                        expire_on_commit=False,
                    )
                    logger.info("Memory service using standalone engine (no HA)")

                self.relational_db = PostgresMemoryRelationalDB(
                    engine=self.pg_engine,
                    session_factory=self.pg_session_factory,
                )
                self.profile_storage = PostgresUserProfileStorage(
                    engine=self.pg_engine,
                    session_factory=self.pg_session_factory,
                )
                logger.info("PostgreSQL storage initialized successfully")
            except Exception as e:
                logger.warning(f"Failed to initialize PostgreSQL storage: {e}")
        else:
            logger.info("Running without PostgreSQL storage (asyncpg not installed)")

        # LLM 画像抽取器（单例，所有 MemoryManager 共享）
        self._llm_extractor = self._build_llm_extractor()

        # 长期记忆向量化客户端（单例）；本地开发时通过 mv 切到 embedding_client.py
        self._embedding_client = self._build_embedding_client()

    @staticmethod
    def _build_embedding_client():
        """构造 EmbeddingClient 单例。失败返回 None，LTM 自动降级为纯关键词检索。"""
        try:
            from src.intent.memory.embedding_client import EmbeddingClient
            client = EmbeddingClient()
            logger.info(
                "Embedding client enabled (module=%s)",
                type(client).__module__,
            )
            return client
        except Exception as e:
            logger.warning(f"Failed to initialize EmbeddingClient: {e}")
            return None

    @staticmethod
    def _build_llm_extractor():
        """根据配置构造 ProfileLLMExtractor 单例。"""
        if not settings.ENABLE_PROFILE_LLM_EXTRACTION:
            logger.info("Profile LLM extraction disabled (ENABLE_PROFILE_LLM_EXTRACTION=false)")
            return None
        if not settings.DASHSCOPE_API_KEY:
            logger.warning("Profile LLM extraction skipped: DASHSCOPE_API_KEY not set")
            return None
        api_key = settings.DASHSCOPE_API_KEY.strip()
        try:
            from src.intent.memory.profile_llm_extractor import ProfileLLMExtractor
            extractor = ProfileLLMExtractor(
                api_key=api_key,
                base_url=settings.DASHSCOPE_BASE_URL,
                model=settings.DASHSCOPE_MODEL,
            )
            logger.info(
                "Profile LLM extractor enabled (model=%s, base_url=%s)",
                settings.DASHSCOPE_MODEL,
                settings.DASHSCOPE_BASE_URL,
            )
            return extractor
        except Exception as e:
            logger.warning(f"Failed to initialize ProfileLLMExtractor: {e}")
            return None

    @classmethod
    async def get_instance(cls) -> "MemoryService":
        """获取单例实例"""
        if cls._instance is None:
            async with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    async def get_memory_manager(
        self,
        user_id: str,
        session_id: Optional[str] = None,
    ) -> MemoryManager:
        """
        获取或创建 (user_id, session_id) 的记忆管理器。

        Args:
            user_id: 用户 ID
            session_id: 会话 ID（必填；为兼容旧调用，传 None 时返回该 user 任意一个 manager 并 warning）

        Returns:
            MemoryManager 实例
        """
        # 旧签名兼容：仅传 user_id 时，返回该用户已存在的任意 manager
        if session_id is None:
            for (uid, _sid), mgr in self.memory_managers.items():
                if uid == user_id:
                    logger.warning(
                        "get_memory_manager called without session_id; "
                        "returning existing manager for user=%s (session=%s). "
                        "Please migrate caller to pass session_id explicitly.",
                        user_id, _sid,
                    )
                    return mgr
            # 无任何 session 时构造一个 default session
            session_id = "default"
            logger.warning(
                "get_memory_manager called without session_id for user=%s; "
                "creating fresh manager with session_id='default'",
                user_id,
            )

        key = (user_id, session_id)
        if key in self.memory_managers:
            return self.memory_managers[key]

        # 首次使用时初始化表结构（如果 PG 可用）
        pg_ready = False
        if self.relational_db is not None:
            pg_ready = await self.relational_db.init_models()
            if not pg_ready:
                logger.warning(
                    "Falling back to in-memory storage for user=%s session=%s",
                    user_id, session_id,
                )

        ltm_config = {**self.ltm_config}
        if self.relational_db is not None and pg_ready:
            ltm_config["relational_db"] = self.relational_db

        manager = MemoryManager(
            user_id=user_id,
            session_id=session_id,
            stm_config=self.stm_config,
            ltm_config=ltm_config,
            profile_storage=self.profile_storage if pg_ready else None,
            llm_extractor=self._llm_extractor,
            embedding_client=self._embedding_client,
        )

        # 从 PG 加载历史画像（覆盖 MemoryManager 构造时的空白 UserProfile）
        if pg_ready and self.profile_storage is not None:
            try:
                manager.user_profile = await UserProfile.load(user_id, self.profile_storage)
            except Exception as exc:
                logger.warning(
                    "Failed to load profile from PG for user=%s: %s; using empty profile",
                    user_id, exc,
                )

        self.memory_managers[key] = manager
        logger.info("Created memory manager for user=%s session=%s", user_id, session_id)
        return manager

    async def clear_session_memory(self, user_id: str, session_id: str) -> None:
        """清空指定 (user_id, session_id) 的短期记忆"""
        key = (user_id, session_id)
        if key in self.memory_managers:
            manager = self.memory_managers[key]
            await manager.clear_short_term_memory()
            logger.info("Cleared short-term memory for user=%s session=%s", user_id, session_id)

    async def archive_user_session(self, user_id: str, session_id: str) -> None:
        """归档指定 (user_id, session_id) 的会话到长期记忆"""
        key = (user_id, session_id)
        if key in self.memory_managers:
            manager = self.memory_managers[key]
            await manager.archive_session(session_id)
            logger.info("Archived session for user=%s session=%s", user_id, session_id)

    async def get_memory_stats(
        self,
        user_id: str,
        session_id: Optional[str] = None,
    ) -> Dict:
        """获取指定 (user_id, session_id) 的记忆统计信息"""
        if session_id is None:
            # 兼容：取该用户的任意一个 manager
            for (uid, _sid), mgr in self.memory_managers.items():
                if uid == user_id:
                    return await mgr.get_memory_stats()
            return {}
        key = (user_id, session_id)
        if key in self.memory_managers:
            return await self.memory_managers[key].get_memory_stats()
        return {}

    def remove_user_memory(self, user_id: str) -> None:
        """移除某用户全部 session 的记忆管理器（如用户登出）"""
        keys_to_remove: List[Tuple[str, str]] = [
            k for k in self.memory_managers if k[0] == user_id
        ]
        for k in keys_to_remove:
            del self.memory_managers[k]
        if keys_to_remove:
            logger.info(
                "Removed %d memory manager(s) for user=%s",
                len(keys_to_remove), user_id,
            )


# 全局获取函数
async def get_memory_service() -> MemoryService:
    """获取记忆服务单例"""
    return await MemoryService.get_instance()
