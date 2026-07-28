import asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
from src.common.core.security import get_password_hash
from src.app.config import settings
import logging


# =============================================================================
# 内部工具函数
# =============================================================================

def _build_engine(url: str):
    return create_async_engine(
        url,
        echo=False,
        pool_size=settings.PG_POOL_SIZE,
        max_overflow=settings.PG_MAX_OVERFLOW,
        pool_pre_ping=True,
        pool_recycle=3600,
    )


def _build_session_factory(eng):
    return async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)


# =============================================================================
# 主备自动切换管理器
# =============================================================================

class FailoverManager:
    """数据库主备自动切换管理器。

    业务层全程通过 AsyncSessionLocal / get_db() 使用，对主备切换无感知。

    工作模式：
    - 开机时同时建立主、备库引擎（异步连接池）
    - 后台周期性探测当前主库 SELECT 1；连续失败 >= threshold 时连接备库执行 pg_promote
    - 备库提升成功后切换应用数据源，并将后续健康探测目标改为新主库
    - PG_HOST_STANDBY 留空时健康探测不启动，仅使用主库
    """

    def __init__(self):
        # ---------- 主库引擎（必存）----------
        self._primary_engine = _build_engine(settings.database_url)
        self._primary_session = _build_session_factory(self._primary_engine)

        # ---------- 备库引擎（可选，PG_HOST_STANDBY 留空时为 None）----------
        _standby_url = settings.standby_database_url
        if _standby_url:
            self._standby_engine = _build_engine(_standby_url)
            self._standby_session = _build_session_factory(self._standby_engine)
        else:
            self._standby_engine = None
            self._standby_session = None

        # ---------- 当前活跃节点（默认主库）----------
        self._active_engine = self._primary_engine
        self._active_session = self._primary_session
        self._is_using_primary: bool = True

        # ---------- 当前需要探测的主库 ----------
        self._current_primary_engine = self._primary_engine
        self._current_primary_host = settings.PG_HOST

        # ---------- 健康探测状态 ----------
        self._failure_count: int = 0
        self._check_task: asyncio.Task | None = None
        self._promote_lock = asyncio.Lock()
        self._enabled: bool = self._standby_engine is not None
        self._threshold: int = settings.DB_FAILOVER_THRESHOLD
        self._interval: int = settings.DB_FAILOVER_CHECK_INTERVAL
        self._auto_recovery: bool = settings.DB_FAILOVER_AUTO_RECOVERY

    # ------------------------------------------------------------------
    # 属性访问（始终返回当前活跃节点）
    # ------------------------------------------------------------------

    @property
    def engine(self):
        """Returns current active engine (primary or standby)."""
        return self._active_engine

    @property
    def session_maker(self):
        """Returns current active async_sessionmaker (primary or standby)."""
        return self._active_session

    # ------------------------------------------------------------------
    # 健康探测生命周期
    # ------------------------------------------------------------------

    async def start_health_check(self):
        """App 启动时调用；无备库配置时静默跳过。"""
        if not self._enabled:
            logging.info(
                f"\u2139️  DB Failover: PG_HOST_STANDBY not configured, "
                f"HA disabled (single primary mode)."
            )
            return
        self._check_task = asyncio.create_task(self._health_check_loop())
        logging.info(
            f"\u2705  DB Failover enabled: "
            f"primary={settings.PG_HOST}, standby={settings.PG_HOST_STANDBY} | "
            f"threshold={self._threshold} failures, "
            f"interval={self._interval}s, "
            f"auto_recovery={self._auto_recovery}"
        )

    async def stop_health_check(self):
        """App 关闭时调用；取消后台探测任务。"""
        if self._check_task and not self._check_task.done():
            self._check_task.cancel()
            try:
                await self._check_task
            except asyncio.CancelledError:
                pass
        self._check_task = None
        logging.info("🛑  DB Failover: health check stopped.")

    # ------------------------------------------------------------------
    # 内部探测逻辑
    # ------------------------------------------------------------------

    async def _health_check_loop(self):
        while True:
            await asyncio.sleep(self._interval)
            await self._probe_primary()

    async def _probe_primary(self):
        """SELECT 1 探测当前主库；连续失败 >= threshold 时触发备库提升。"""
        try:
            async with self._current_primary_engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            # 当前主库健康，重置失败计数
            if self._failure_count > 0:
                logging.info(
                    f"\u2705  DB Failover: current primary back healthy "
                    f"({self._current_primary_host}, previous failures: "
                    f"{self._failure_count})"
                )
            self._failure_count = 0
            # 仅在尚未发生提升时保留原自动恢复语义
            if (
                not self._is_using_primary
                and self._auto_recovery
                and self._current_primary_engine is self._primary_engine
            ):
                await self._switch_to("primary")
        except Exception as exc:
            self._failure_count += 1
            logging.info(
                f"\u26a0️  DB Failover: current primary probe failed "
                f"({self._current_primary_host}) "
                f"[{self._failure_count}/{self._threshold}]: {exc}"
            )
            if self._failure_count >= self._threshold:
                if self._is_using_primary:
                    await self._promote_standby_and_switch()
                else:
                    logging.info(
                        f"\u26a0️  DB Failover: promoted primary unreachable "
                        f"({self._current_primary_host}); no standby target configured."
                    )

    async def _promote_standby_and_switch(self):
        """主库异常时使用 pg_promote 专用账号直连备库执行提升，成功后切换数据源。"""
        if not self._standby_engine:
            logging.info("\u26a0️  DB Failover: standby engine not available, promotion skipped.")
            return

        # pg_promote 专用账号（需超级用户权限），写死在此处避免污染配置
        _PROMOTE_USER = settings.PG_PROMOTE_USER
        _PROMOTE_PASSWORD = settings.PG_PROMOTE_PASSWORD
        port = settings.PG_PORT_STANDBY or settings.PG_PORT

        async with self._promote_lock:
            if not self._is_using_primary:
                return
            # 使用 asyncpg 直连备库执行 pg_promote（一次性连接，无连接池开销）
            promoted = False
            try:
                import asyncpg
                conn = await asyncpg.connect(
                    host=settings.PG_HOST_STANDBY,
                    port=port,
                    user=_PROMOTE_USER,
                    password=_PROMOTE_PASSWORD,
                    database=settings.PG_DATABASE,
                    command_timeout=70,
                )
                try:
                    promoted = await conn.fetchval(
                        "SELECT pg_promote(wait => true, wait_seconds => 60)"
                    )
                finally:
                    try:
                        await conn.close()
                    except Exception as close_exc:
                        logging.info(f"\u26a0️  DB Failover: conn.close() failed (ignored): {close_exc}")


            except Exception as exc:
                err_msg = str(exc).lower()
                # ★ 修复2：备库已完成提升（"not in recovery"），视为成功，强制切换
                if "recovery is not in progress" in err_msg or \
                    "not in standby mode" in err_msg or \
                    "already a primary" in err_msg:
                    logging.info(
                        "\u2139️  DB Failover: standby already promoted "
                        f"({settings.PG_HOST_STANDBY}), forcing switch."
                    )
                    promoted = True
                else:
                    logging.info(f"\u274c  DB Failover: promotion execution error: {exc}")

            # ★ 修复3：判断逻辑移至 try-except 外部，无论 close() 是否异常都能执行
            if promoted is True or promoted == True:  # noqa: E712 防止 asyncpg 类型意外
                logging.info("\u2705  DB Failover: promotion confirmed, switching to standby...")
                await self._switch_to("standby")
            else:
                logging.info(
                    f"\u26a0️  DB Failover: promotion skipped or timed out "
                    f"(result: {promoted!r}); standby may still be promoting."
                )

    async def _switch_to(self, target: str):
        if target == "standby" and self._standby_engine:
            self._active_engine = self._standby_engine
            self._active_session = self._standby_session
            self._current_primary_engine = self._standby_engine
            self._current_primary_host = settings.PG_HOST_STANDBY
            self._is_using_primary = False
            self._failure_count = 0
            logging.info(
                f"\U0001f501  DB Failover: switched to promoted STANDBY "
                f"({settings.PG_HOST_STANDBY}); health checks now target new primary."
            )
        elif target == "primary":
            self._active_engine = self._primary_engine
            self._active_session = self._primary_session
            self._current_primary_engine = self._primary_engine
            self._current_primary_host = settings.PG_HOST
            self._is_using_primary = True
            self._failure_count = 0
            logging.info(
                f"\U0001f501  DB Failover: recovered — switched back to PRIMARY "
                f"({settings.PG_HOST})"
            )

    # ------------------------------------------------------------------
    # 运维查询接口
    # ------------------------------------------------------------------

    @property
    def status(self) -> dict:
        """Returns current failover status (for /health or admin endpoints)."""
        return {
            "ha_enabled": self._enabled,
            "active_node": "primary" if self._is_using_primary else "standby",
            "primary_host": settings.PG_HOST,
            "standby_host": settings.PG_HOST_STANDBY or None,
            "current_primary_host": self._current_primary_host,
            "failure_count": self._failure_count,
            "threshold": self._threshold,
        }


# =============================================================================
# 全局单例初始化
# =============================================================================
if settings.PG_HOST_STANDBY:
    logging.info(
        f"🗡️  DB Failover: standby configured @ "
        f"{settings.PG_HOST_STANDBY}:"
        f"{settings.PG_PORT_STANDBY or settings.PG_PORT}/{settings.PG_DATABASE}"
    )

failover_manager = FailoverManager()


# =============================================================================
# 透明代理：外部直接 import AsyncSessionLocal 的模块无需修改
# =============================================================================

class _DynamicSessionMaker:
    """轻量级代理封装。

    始终委托给 failover_manager.session_maker，
    保证备库切换后所有 AsyncSessionLocal() 调用均得到正确的连接。
    """

    def __call__(self, *args, **kwargs):
        return failover_manager.session_maker(*args, **kwargs)


AsyncSessionLocal = _DynamicSessionMaker()


class _DynamicEngine:
    """轻量级 engine 代理。

    所有属性访问（begin / connect / dispose 等）始终转发给
    failover_manager.engine（当前活跃库引擎），保证持有 engine 引用的模块
    （如 memory_service）在主备切换后也跟随切换，不会被钉死在初始化时的引擎上。
    """

    def __getattr__(self, name):
        return getattr(failover_manager.engine, name)


active_engine = _DynamicEngine()


# =============================================================================
# ORM 基类
# =============================================================================

class Base(DeclarativeBase):
    pass


# =============================================================================
# 对外公共接口（与原来保持完全兼容）
# =============================================================================

async def get_db() -> AsyncSession:
    """FastAPI 依赖注入入口；始终使用当前活跃库。"""
    async with failover_manager.session_maker() as session:
        yield session


async def init_db():
    """App 启动时调用：建表 + 初始化默认管理员账号。"""
    async with failover_manager.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Create default admin user if not exists
    async with failover_manager.session_maker() as session:
        from src.dao.user import User
        from sqlalchemy import select

        result = await session.execute(select(User).where(User.username == "admin"))
        existing_admin = result.scalar_one_or_none()

        if not existing_admin:
            import uuid
            admin_user = User(
                id=str(uuid.uuid4()),
                username="admin",
                email="admin@example.com",
                hashed_password=get_password_hash("000000"),
            )
            session.add(admin_user)
            await session.commit()
            logging.info("✓ Default admin user created (username: admin, password: 000000)")
        else:
            logging.info("✓ Admin user already exists")