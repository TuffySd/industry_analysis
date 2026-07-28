"""
MCP Token 管理服务
负责获取和刷新内网 MCP 服务的 access_token
"""
import asyncio
import base64
import time
from typing import Optional
from datetime import datetime, timedelta
import httpx
from src.app.config import settings


class MCPTokenManager:
    """MCP Token 管理器 - 支持自动刷新"""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        token_url: str,
        refresh_before_seconds: int = 300  # 提前 5 分钟刷新
    ):
        self.client_id = client_id
        self.client_secret = client_secret
        self.token_url = token_url
        self.refresh_before_seconds = refresh_before_seconds
        
        # Token 存储
        self.access_token: Optional[str] = None
        self.token_type: str = "Bearer"
        self.expires_at: Optional[float] = None  # Unix 时间戳
        
        # 锁，避免并发刷新
        self._refresh_lock = asyncio.Lock()
        
        # 后台刷新任务
        self._refresh_task: Optional[asyncio.Task] = None

        # 注册的 headers dict 引用列表：(dict, key)
        # token 刷新后自动将 dict[key] 更新为最新 token
        self._header_refs: list[tuple[dict, str]] = []

    def _generate_auth_header(self) -> str:
        """生成 Basic Auth header"""
        credentials = f"{self.client_id}:{self.client_secret}"
        encoded = base64.b64encode(credentials.encode()).decode()
        return f"Basic {encoded}"

    async def fetch_token(self) -> dict:
        """从 OAuth2 服务获取新 token"""
        auth_header = self._generate_auth_header()
        
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                self.token_url,
                headers={
                    "Authorization": auth_header,
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                data={
                    "grant_type": "client_credentials",
                    "scope": "read write",
                },
            )
            
            response.raise_for_status()
            token_data = response.json()
            
            # 更新本地缓存
            self.access_token = token_data["access_token"]
            self.token_type = token_data.get("token_type", "Bearer")
            expires_in = token_data["expires_in"]
            self.expires_at = time.time() + expires_in
            
            print(f"✓ Token 获取成功，过期时间: {datetime.fromtimestamp(self.expires_at).strftime('%Y-%m-%d %H:%M:%S')}")
            
            # 同步更新所有注册的 headers dict
            for headers_dict, key in self._header_refs:
                headers_dict[key] = self.access_token
            if self._header_refs:
                print(f"✓ 已同步更新 {len(self._header_refs)} 个 MCP 客户端的 {key} header")
            
            return token_data

    def is_token_valid(self) -> bool:
        """检查 token 是否有效（未过期且存在）"""
        if not self.access_token or not self.expires_at:
            return False
        
        # 提前刷新：当前时间 + 刷新提前量 < 过期时间
        return time.time() + self.refresh_before_seconds < self.expires_at

    async def get_valid_token(self) -> str:
        """获取有效的 token，如果过期则自动刷新"""
        async with self._refresh_lock:
            if not self.is_token_valid():
                print(f"⚠️  Token 即将过期或不存在，正在刷新...")
                await self.fetch_token()
            else:
                import time as _time
                remaining = int(self.expires_at - _time.time())
                print(f"🔑 Token 有效，剩余时间: {remaining // 3600}h {(remaining % 3600) // 60}m")
            
            return self.access_token

    def register_header_dict(self, headers_dict: dict, key: str = "access_token") -> None:
        """注册一个 headers dict 引用，token 刷新时自动更新 dict[key]
        
        Args:
            headers_dict: HttpStatelessClient 使用的 headers 字典（传引用，不是副本）
            key: headers 中存放 token 的键名，默认为 'access_token'
        """
        self._header_refs.append((headers_dict, key))
        # 如果当前已有有效 token，立即更新
        if self.access_token:
            headers_dict[key] = self.access_token

    def get_authorization_header(self) -> str:
        """获取完整的 Authorization header 值"""
        if not self.access_token:
            raise ValueError("Token 未初始化，请先调用 get_valid_token()")
        return f"{self.token_type} {self.access_token}"

    async def _auto_refresh_loop(self):
        """后台定时刷新任务"""
        while True:
            try:
                if not self.is_token_valid():
                    print(f"🔄 定时刷新 token...")
                    await self.fetch_token()
                
                # 每分钟检查一次
                await asyncio.sleep(60)
                
            except Exception as e:
                print(f"✗ Token 自动刷新失败: {e}")
                # 失败后等待 30 秒重试
                await asyncio.sleep(30)

    async def start_auto_refresh(self):
        """启动自动刷新后台任务（非阻塞，首次获取失败不影响应用启动）"""
        if self._refresh_task is None or self._refresh_task.done():
            # 尝试立即获取一次 token，失败只打印警告，不抛出异常
            try:
                await asyncio.wait_for(self.get_valid_token(), timeout=10.0)
            except (asyncio.TimeoutError, Exception) as e:
                print(f"⚠️  Token 初始获取失败（将由后台任务重试）: {type(e).__name__}: {e}")

            # 启动后台刷新任务（无论首次是否成功都启动）
            self._refresh_task = asyncio.create_task(self._auto_refresh_loop())
            print(f"✓ Token 自动刷新任务已启动")

    async def stop_auto_refresh(self):
        """停止自动刷新任务"""
        if self._refresh_task and not self._refresh_task.done():
            self._refresh_task.cancel()
            try:
                await self._refresh_task
            except asyncio.CancelledError:
                pass
            print(f"✓ Token 自动刷新任务已停止")


# 全局 Token 管理器实例
_token_managers: dict[str, MCPTokenManager] = {}


def get_token_manager(
    name: str,
    client_id: str,
    client_secret: str,
    token_url: str = "http://10.15.108.126:5626/oauth2/token",
) -> MCPTokenManager:
    """获取或创建 Token 管理器实例
    
    Args:
        name: 管理器名称（用于区分不同的 MCP 服务）
        client_id: OAuth2 客户端 ID
        client_secret: OAuth2 客户端密钥
        token_url: Token 获取接口地址
    
    Returns:
        MCPTokenManager 实例
    """
    if name not in _token_managers:
        _token_managers[name] = MCPTokenManager(
            client_id=client_id,
            client_secret=client_secret,
            token_url=token_url,
        )
    
    return _token_managers[name]


async def init_all_token_managers():
    """初始化所有 Token 管理器（应用启动时调用）"""
    if not settings.INTERNAL_MCP_CLIENT_ID or not settings.INTERNAL_MCP_CLIENT_SECRET:
        raise RuntimeError(
            "内网 MCP OAuth2 配置不完整，请设置 INTERNAL_MCP_CLIENT_ID 和 "
            "INTERNAL_MCP_CLIENT_SECRET"
        )
    # 所有内网 MCP 服务合并为一个，共享同一个 token
    all_internal_manager = get_token_manager(
        name="all_internal_mcp",
        client_id=settings.INTERNAL_MCP_CLIENT_ID,
        client_secret=settings.INTERNAL_MCP_CLIENT_SECRET,
        token_url=settings.INTERNAL_MCP_TOKEN_URL,
    )
    await all_internal_manager.start_auto_refresh()


async def stop_all_token_managers():
    """停止所有 Token 管理器（应用关闭时调用）"""
    for manager in _token_managers.values():
        await manager.stop_auto_refresh()
