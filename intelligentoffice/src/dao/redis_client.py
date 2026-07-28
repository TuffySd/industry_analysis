"""
Redis 集群客户端 - 提供异步 Redis Cluster 连接和数据操作
"""
import asyncio
import json
from typing import Optional, Any, List, Dict, Union

from redis.asyncio.cluster import RedisCluster
from redis.cluster import ClusterNode

from src.app.config import settings


def _strip_legacy_lib_kwargs(client: RedisCluster) -> None:
    """从源头剔除 redis-py 7.x RedisCluster 注入的废弃参数 lib_name/lib_version。

    cluster.py:1269 每次新建 Connection 时会从 ClusterNode.connection_kwargs 展开传参，
    而 Connection.__init__ 已将这两个参数标记 deprecated（要求改用 driver_info）。
    手动 pop 掉两类 dict：
      1. client.connection_kwargs（与 nodes_manager.connection_kwargs 同一引用，
         影响后续 initialize() 期间新发现节点）
      2. 已构造的 startup_nodes 各自的 connection_kwargs（初始 ping 直接走这些节点）
    """
    for key in ("lib_name", "lib_version"):
        client.connection_kwargs.pop(key, None)
        for node in client.startup_nodes:
            node.connection_kwargs.pop(key, None)


def _parse_cluster_nodes(raw: str) -> List[ClusterNode]:
    """解析 'host1:port1,host2:port2,...' 为 ClusterNode 列表"""
    nodes: List[ClusterNode] = []
    for item in (raw or "").split(","):
        item = item.strip()
        if not item:
            continue
        host, _, port = item.rpartition(":")
        nodes.append(ClusterNode(host=host, port=int(port)))
    return nodes


class RedisClient:
    """Redis Cluster 异步客户端"""

    def __init__(self):
        self.client: Optional[RedisCluster] = None

    async def connect(self):
        """创建 Redis 集群连接"""
        nodes = _parse_cluster_nodes(settings.REDIS_CLUSTER_NODES)
        if not nodes:
            raise RuntimeError("REDIS_CLUSTER_NODES is empty")

        kwargs: Dict[str, Any] = {
            "startup_nodes": nodes,
            "decode_responses": True,
            "socket_connect_timeout": 1,
            "socket_timeout": 1,
        }
        if settings.REDIS_USERNAME:
            kwargs["username"] = settings.REDIS_USERNAME
        if settings.REDIS_PASSWORD:
            kwargs["password"] = settings.REDIS_PASSWORD

        self.client = RedisCluster(**kwargs)
        _strip_legacy_lib_kwargs(self.client)

        await asyncio.wait_for(self.client.ping(), timeout=1)
        endpoints = ",".join(f"{n.host}:{n.port}" for n in nodes)
        print(f"Redis cluster connected: [{endpoints}]")

    async def close(self):
        """关闭 Redis 集群连接"""
        if self.client:
            await self.client.aclose()
            print("Redis connection closed")

    # ==================== 字符串操作 ====================

    async def set(self, key: str, value: Any, expire: int = 0) -> bool:
        """
        设置键值
        :param key: 键
        :param value: 值（支持字符串、数字、字典、列表，字典和列表会自动 JSON 序列化）
        :param expire: 过期时间（秒），0 表示永不过期
        :return: 是否成功
        """
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        if expire > 0:
            return await self.client.setex(key, expire, value)
        return await self.client.set(key, value)

    async def get(self, key: str, default: Any = None) -> Any:
        """
        获取键值
        :param key: 键
        :param default: 默认值
        :return: 值，如果不存在返回 default
        """
        value = await self.client.get(key)
        if value is None:
            return default
        
        # 尝试 JSON 反序列化
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return value

    async def delete(self, key: str) -> int:
        """
        删除键
        :param key: 键
        :return: 删除的键数量
        """
        return await self.client.delete(key)

    async def exists(self, key: str) -> bool:
        """
        检查键是否存在
        :param key: 键
        :return: 是否存在
        """
        return await self.client.exists(key) > 0

    async def expire(self, key: str, seconds: int) -> bool:
        """
        设置键的过期时间
        :param key: 键
        :param seconds: 过期秒数
        :return: 是否成功
        """
        return await self.client.expire(key, seconds)

    async def ttl(self, key: str) -> int:
        """
        获取键的剩余过期时间
        :param key: 键
        :return: 剩余秒数，-1 表示永不过期，-2 表示键不存在
        """
        return await self.client.ttl(key)

    # ==================== 哈希操作 ====================

    async def hset(self, key: str, field: str, value: Any) -> int:
        """
        设置哈希字段
        :param key: 哈希键
        :param field: 字段名
        :param value: 字段值（字典和列表会自动 JSON 序列化）
        :return: 新增字段数
        """
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        return await self.client.hset(key, field, value)

    async def hget(self, key: str, field: str, default: Any = None) -> Any:
        """
        获取哈希字段值
        :param key: 哈希键
        :param field: 字段名
        :param default: 默认值
        :return: 字段值
        """
        value = await self.client.hget(key, field)
        if value is None:
            return default
        
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return value

    async def hgetall(self, key: str) -> Dict[str, Any]:
        """
        获取哈希所有字段
        :param key: 哈希键
        :return: 字段字典
        """
        data = await self.client.hgetall(key)
        result = {}
        for field, value in data.items():
            try:
                result[field] = json.loads(value)
            except (json.JSONDecodeError, TypeError):
                result[field] = value
        return result

    async def hdel(self, key: str, field: str) -> int:
        """
        删除哈希字段
        :param key: 哈希键
        :param field: 字段名
        :return: 删除的字段数
        """
        return await self.client.hdel(key, field)

    async def hexists(self, key: str, field: str) -> bool:
        """
        检查哈希字段是否存在
        :param key: 哈希键
        :param field: 字段名
        :return: 是否存在
        """
        return await self.client.hexists(key, field)

    # ==================== 列表操作 ====================

    async def lpush(self, key: str, *values: Any) -> int:
        """
        从左侧推入列表
        :param key: 列表键
        :param values: 值列表
        :return: 列表长度
        """
        serialized = [json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v) for v in values]
        return await self.client.lpush(key, *serialized)

    async def rpush(self, key: str, *values: Any) -> int:
        """
        从右侧推入列表
        :param key: 列表键
        :param values: 值列表
        :return: 列表长度
        """
        serialized = [json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v) for v in values]
        return await self.client.rpush(key, *serialized)

    async def lpop(self, key: str) -> Optional[Any]:
        """
        从左侧弹出列表元素
        :param key: 列表键
        :return: 元素值
        """
        value = await self.client.lpop(key)
        if value is None:
            return None
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return value

    async def rpop(self, key: str) -> Optional[Any]:
        """
        从右侧弹出列表元素
        :param key: 列表键
        :return: 元素值
        """
        value = await self.client.rpop(key)
        if value is None:
            return None
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return value

    async def lrange(self, key: str, start: int = 0, end: int = -1) -> List[Any]:
        """
        获取列表范围元素
        :param key: 列表键
        :param start: 起始索引
        :param end: 结束索引
        :return: 元素列表
        """
        values = await self.client.lrange(key, start, end)
        result = []
        for v in values:
            try:
                result.append(json.loads(v))
            except (json.JSONDecodeError, TypeError):
                result.append(v)
        return result

    async def llen(self, key: str) -> int:
        """
        获取列表长度
        :param key: 列表键
        :return: 列表长度
        """
        return await self.client.llen(key)

    # ==================== 集合操作 ====================

    async def sadd(self, key: str, *members: Any) -> int:
        """
        添加集合成员
        :param key: 集合键
        :param members: 成员列表
        :return: 新增成员数
        """
        serialized = [json.dumps(m, ensure_ascii=False) if isinstance(m, (dict, list)) else str(m) for m in members]
        return await self.client.sadd(key, *serialized)

    async def smembers(self, key: str) -> set:
        """
        获取集合所有成员
        :param key: 集合键
        :return: 成员集合
        """
        members = await self.client.smembers(key)
        result = set()
        for m in members:
            try:
                result.add(json.loads(m))
            except (json.JSONDecodeError, TypeError):
                result.add(m)
        return result

    async def srem(self, key: str, *members: Any) -> int:
        """
        移除集合成员
        :param key: 集合键
        :param members: 成员列表
        :return: 移除的成员数
        """
        serialized = [json.dumps(m, ensure_ascii=False) if isinstance(m, (dict, list)) else str(m) for m in members]
        return await self.client.srem(key, *serialized)

    async def sismember(self, key: str, member: Any) -> bool:
        """
        检查成员是否在集合中
        :param key: 集合键
        :param member: 成员
        :return: 是否存在
        """
        serialized = json.dumps(member, ensure_ascii=False) if isinstance(member, (dict, list)) else str(member)
        return await self.client.sismember(key, serialized)

    # ==================== 通用工具方法 ====================

    async def set_json(self, key: str, data: Union[dict, list], expire: int = 0) -> bool:
        """
        存储 JSON 数据
        :param key: 键
        :param data: 字典或列表
        :param expire: 过期时间（秒）
        :return: 是否成功
        """
        return await self.set(key, data, expire)

    async def get_json(self, key: str, default: Any = None) -> Any:
        """
        获取 JSON 数据
        :param key: 键
        :param default: 默认值
        :return: 解析后的 JSON 数据
        """
        return await self.get(key, default)

    async def cache_with_expire(self, key: str, data: Any, expire: int = 300) -> bool:
        """
        带过期时间的缓存（默认5分钟）
        :param key: 缓存键
        :param data: 缓存数据
        :param expire: 过期时间（秒），默认300秒
        :return: 是否成功
        """
        return await self.set(key, data, expire)

    async def get_or_set(self, key: str, default_factory, expire: int = 0) -> Any:
        """
        获取或设置缓存
        :param key: 缓存键
        :param default_factory: 默认值工厂函数（异步）
        :param expire: 过期时间
        :return: 缓存值
        """
        value = await self.get(key)
        if value is None:
            value = await default_factory()
            await self.set(key, value, expire)
        return value

    async def flushdb(self) -> bool:
        """
        清空当前数据库（慎用！）
        :return: 是否成功
        """
        return await self.client.flushdb()

    async def keys(self, pattern: str = "*") -> List[str]:
        """
        查找匹配的键
        :param pattern: 匹配模式
        :return: 键列表
        """
        return await self.client.keys(pattern)


# 全局 Redis 客户端实例
redis_client = RedisClient()


async def get_redis_client() -> RedisClient:
    """获取 Redis 客户端（用于依赖注入）"""
    return redis_client
