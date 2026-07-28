"""
短期记忆模块

存储当前会话窗口内的交互信息，用于维持对话连贯性。

存储后端：Redis（list + string，key 维度为 `user_id + session_id`）
降级策略：Redis 不可达时降级到进程内 deque/字符串，恢复后自动切回 Redis
TTL：sliding expiration，默认 24h（由 `STM_REDIS_TTL_SECONDS` 控制）
"""

from typing import List, Dict, Any, Optional, Tuple
from collections import deque
from datetime import datetime
import asyncio
import json
import logging
import time

from src.dao.redis_client import redis_client as _redis

logger = logging.getLogger(__name__)


# Redis key 前缀
_MSGS_KEY_PREFIX = "stm:msgs"
_SUMMARY_KEY_PREFIX = "stm:summary"

# 探活相关
_REDIS_PING_TIMEOUT = 0.5       # 探活超时 0.5s
_REDIS_RECHECK_COOLDOWN = 60.0  # 失败后冷却 60s 再重新探活


class Message:
    """消息对象"""

    def __init__(
        self,
        role: str,
        content: str,
        timestamp: Optional[datetime] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        self.role = role
        self.content = content
        self.timestamp = timestamp or datetime.now()
        self.metadata = metadata or {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "role": self.role,
            "content": self.content,
            "timestamp": self.timestamp.isoformat(),
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Message":
        ts_raw = data.get("timestamp")
        timestamp = datetime.fromisoformat(ts_raw) if ts_raw else None
        return cls(
            role=data["role"],
            content=data["content"],
            timestamp=timestamp,
            metadata=data.get("metadata") or {},
        )

    def estimate_tokens(self) -> int:
        """估算token数（中文1字=1token，英文4字符=1token）"""
        cn_chars = sum(1 for c in self.content if '一' <= c <= '鿿')
        en_chars = len(self.content) - cn_chars
        return cn_chars + (en_chars // 4)


class STMBackend:
    """短期记忆 Redis 后端 + 进程内 fallback。

    进程级单例：探活状态、冷却、内存 fallback 需跨请求保持
    （每次请求都构造新的 ShortTermMemory wrapper，状态不能放在 wrapper 上）。
    """

    def __init__(self) -> None:
        self._redis_ok: Optional[bool] = None
        self._last_failed_at: float = 0.0
        # 内存 fallback：(user_id, session_id) -> deque(json_str), summary
        self._mem_msgs: Dict[Tuple[str, str], deque] = {}
        self._mem_summary: Dict[Tuple[str, str], str] = {}

    # ── 探活 ──────────────────────────────────────────────

    async def _redis_alive(self) -> bool:
        client = _redis.client
        if client is None:
            self._redis_ok = False
            return False

        if self._redis_ok is False and (
            time.monotonic() - self._last_failed_at < _REDIS_RECHECK_COOLDOWN
        ):
            return False

        try:
            await asyncio.wait_for(client.ping(), timeout=_REDIS_PING_TIMEOUT)
            if self._redis_ok is not True:
                logger.info("[STMBackend] Redis ping ok, using Redis")
            self._redis_ok = True
            return True
        except Exception as exc:
            if self._redis_ok is not False:
                logger.warning(
                    "[STMBackend] Redis ping failed (%s: %r), fallback to in-process"
                    " (cooldown=%ss)",
                    type(exc).__name__, exc, int(_REDIS_RECHECK_COOLDOWN),
                )
            self._redis_ok = False
            self._last_failed_at = time.monotonic()
            return False

    # ── Key 拼装 ──────────────────────────────────────────

    @staticmethod
    def msgs_key(user_id: str, session_id: str) -> str:
        return f"{_MSGS_KEY_PREFIX}:{user_id}:{session_id}"

    @staticmethod
    def summary_key(user_id: str, session_id: str) -> str:
        return f"{_SUMMARY_KEY_PREFIX}:{user_id}:{session_id}"

    # ── 数据操作 ──────────────────────────────────────────

    async def append_message(
        self,
        user_id: str,
        session_id: str,
        message: Message,
        max_keep: int,
        ttl: int,
    ) -> None:
        payload = json.dumps(message.to_dict(), ensure_ascii=False)
        if await self._redis_alive():
            try:
                client = _redis.client
                key = self.msgs_key(user_id, session_id)
                await client.rpush(key, payload)
                # 仅保留最近 max_keep 条
                await client.ltrim(key, -max_keep, -1)
                await client.expire(key, ttl)
                return
            except Exception as exc:
                logger.warning("[STMBackend] Redis append failed: %s", exc)
                # 落到内存兜底
        dq = self._mem_msgs.setdefault((user_id, session_id), deque(maxlen=max_keep))
        if dq.maxlen != max_keep:
            # 配置发生变化时重建 deque
            new_dq = deque(dq, maxlen=max_keep)
            self._mem_msgs[(user_id, session_id)] = new_dq
            dq = new_dq
        dq.append(payload)

    async def get_messages(
        self,
        user_id: str,
        session_id: str,
    ) -> List[Message]:
        raws: List[str] = []
        if await self._redis_alive():
            try:
                client = _redis.client
                raws = await client.lrange(self.msgs_key(user_id, session_id), 0, -1)
            except Exception as exc:
                logger.warning("[STMBackend] Redis lrange failed: %s", exc)
                raws = []
        if not raws:
            dq = self._mem_msgs.get((user_id, session_id))
            if dq:
                raws = list(dq)
        messages: List[Message] = []
        for raw in raws:
            try:
                messages.append(Message.from_dict(json.loads(raw)))
            except Exception as exc:
                logger.warning("[STMBackend] decode message failed: %s", exc)
        return messages

    async def get_summary(self, user_id: str, session_id: str) -> Optional[str]:
        if await self._redis_alive():
            try:
                client = _redis.client
                value = await client.get(self.summary_key(user_id, session_id))
                if value is not None:
                    return value
            except Exception as exc:
                logger.warning("[STMBackend] Redis get summary failed: %s", exc)
        return self._mem_summary.get((user_id, session_id))

    async def set_summary(
        self,
        user_id: str,
        session_id: str,
        summary: str,
        ttl: int,
    ) -> None:
        if await self._redis_alive():
            try:
                client = _redis.client
                await client.setex(self.summary_key(user_id, session_id), ttl, summary)
                return
            except Exception as exc:
                logger.warning("[STMBackend] Redis set summary failed: %s", exc)
        self._mem_summary[(user_id, session_id)] = summary

    async def replace_messages(
        self,
        user_id: str,
        session_id: str,
        messages: List[Message],
        ttl: int,
    ) -> None:
        """覆盖整段消息（用于压缩后只保留最近 N 条）。"""
        if await self._redis_alive():
            try:
                client = _redis.client
                key = self.msgs_key(user_id, session_id)
                await client.delete(key)
                if messages:
                    payloads = [
                        json.dumps(m.to_dict(), ensure_ascii=False) for m in messages
                    ]
                    await client.rpush(key, *payloads)
                    await client.expire(key, ttl)
                return
            except Exception as exc:
                logger.warning("[STMBackend] Redis replace failed: %s", exc)
        dq = deque(maxlen=max(len(messages), 1))
        for m in messages:
            dq.append(json.dumps(m.to_dict(), ensure_ascii=False))
        self._mem_msgs[(user_id, session_id)] = dq

    async def clear(self, user_id: str, session_id: str) -> None:
        if await self._redis_alive():
            try:
                client = _redis.client
                await client.delete(
                    self.msgs_key(user_id, session_id),
                    self.summary_key(user_id, session_id),
                )
            except Exception as exc:
                logger.warning("[STMBackend] Redis clear failed: %s", exc)
        self._mem_msgs.pop((user_id, session_id), None)
        self._mem_summary.pop((user_id, session_id), None)


# 进程级 STMBackend 单例
_backend = STMBackend()


def get_stm_backend() -> STMBackend:
    return _backend


class ShortTermMemory:
    """
    短期记忆管理器（thin wrapper）

    身份绑定：(user_id, session_id)。状态存于 Redis（不可达时降级到进程内存）。
    """

    def __init__(
        self,
        user_id: str,
        session_id: str,
        max_turns: int = 10,
        max_tokens: int = 4000,
        compression_threshold: float = 0.8,
        llm_client=None,
        ttl_seconds: int = 86400,
    ):
        self.user_id = user_id
        self.session_id = session_id
        self.max_turns = max_turns
        self.max_tokens = max_tokens
        self.compression_threshold = compression_threshold
        self.llm_client = llm_client
        self.ttl_seconds = ttl_seconds
        self._max_keep = max_turns * 2  # user + assistant 各一条
        self._backend = _backend

    # ===== 读写 =====

    async def add(self, message: Message) -> None:
        await self._backend.append_message(
            self.user_id, self.session_id, message,
            max_keep=self._max_keep, ttl=self.ttl_seconds,
        )
        # 检查 token 阈值；超出则触发压缩
        total = await self._estimate_total_tokens()
        if total > int(self.max_tokens * self.compression_threshold):
            await self._compress()

    async def add_from_dict(
        self,
        role: str,
        content: str,
        metadata: Optional[Dict] = None,
    ) -> None:
        await self.add(Message(role=role, content=content, metadata=metadata))

    async def get_context(self, include_summary: bool = True) -> List[Dict[str, Any]]:
        context: List[Dict[str, Any]] = []
        if include_summary:
            summary = await self._backend.get_summary(self.user_id, self.session_id)
            if summary:
                context.append({
                    "role": "system",
                    "content": f"[历史对话摘要] {summary}",
                })
        messages = await self._backend.get_messages(self.user_id, self.session_id)
        context.extend(m.to_dict() for m in messages)
        return context

    async def get_last_message(self) -> Optional[Message]:
        messages = await self._backend.get_messages(self.user_id, self.session_id)
        return messages[-1] if messages else None

    async def get_last_n_messages(self, n: int) -> List[Message]:
        messages = await self._backend.get_messages(self.user_id, self.session_id)
        return messages[-n:] if n > 0 else []

    async def get_messages_raw(self) -> List[Message]:
        """供 stats / archive 使用，返回原始 Message 列表（不含摘要）。"""
        return await self._backend.get_messages(self.user_id, self.session_id)

    async def has_summary(self) -> bool:
        return bool(
            await self._backend.get_summary(self.user_id, self.session_id)
        )

    async def clear(self) -> None:
        await self._backend.clear(self.user_id, self.session_id)

    # ===== 压缩 =====

    async def _estimate_total_tokens(self) -> int:
        messages = await self._backend.get_messages(self.user_id, self.session_id)
        total = sum(m.estimate_tokens() for m in messages)
        summary = await self._backend.get_summary(self.user_id, self.session_id)
        if summary:
            total += len(summary) // 2  # 粗略估算
        return total

    async def _compress(self) -> None:
        """
        压缩早期对话：保留最近 3 轮（6 条），更早的生成摘要。
        """
        messages = await self._backend.get_messages(self.user_id, self.session_id)
        if len(messages) <= 3:
            return

        recent = messages[-6:]
        old = messages[:-6]
        if not old:
            return

        if self.llm_client:
            summary = self._generate_summary(old)
        else:
            summary = self._simple_summary(old)

        existing = await self._backend.get_summary(self.user_id, self.session_id)
        merged = f"{existing}\n{summary}" if existing else summary
        await self._backend.set_summary(
            self.user_id, self.session_id, merged, ttl=self.ttl_seconds,
        )
        await self._backend.replace_messages(
            self.user_id, self.session_id, recent, ttl=self.ttl_seconds,
        )

    def _generate_summary(self, messages: List[Message]) -> str:
        conversation = "\n".join(f"{m.role}: {m.content}" for m in messages)
        prompt = f"""请对以下金融对话进行简要摘要，保留关键信息（金融实体、数字、决策）：

{conversation}

摘要要求：
1. 提取股票代码、基金名称、金额等关键金融实体
2. 保留用户意图和重要决策
3. 删除寒暄和无关内容
4. 控制在100字以内

摘要："""
        try:
            response = self.llm_client.generate(prompt)
            return response.strip()
        except Exception as exc:
            logger.warning("LLM 摘要生成失败: %s", exc)
            return self._simple_summary(messages)

    @staticmethod
    def _simple_summary(messages: List[Message]) -> str:
        keywords: List[str] = []
        for m in messages:
            if any(k in m.content for k in ("股票", "基金", "理财")):
                keywords.append(m.content[:50])
        if keywords:
            return f"早期对话涉及: {'; '.join(keywords[:3])}"
        return f"早期对话共{len(messages)}条消息"

    # ===== 实体抽取（纯函数，不依赖状态）=====

    @staticmethod
    def extract_financial_entities(text: str) -> Dict[str, List[str]]:
        import re
        entities = {
            "stock_codes": re.findall(r'\b\d{6}\b', text),
            "amounts": re.findall(r'\d+\.?\d*[万亿]?元', text),
            "dates": [],
            "keywords": [
                kw for kw in ("买入", "卖出", "持仓", "盈亏", "风险", "收益")
                if kw in text
            ],
        }
        return entities

    # ===== 导出 / 恢复 =====

    async def to_json(self) -> str:
        messages = await self._backend.get_messages(self.user_id, self.session_id)
        summary = await self._backend.get_summary(self.user_id, self.session_id)
        data = {
            "user_id": self.user_id,
            "session_id": self.session_id,
            "messages": [m.to_dict() for m in messages],
            "compressed_summary": summary,
            "config": {
                "max_turns": self.max_turns,
                "max_tokens": self.max_tokens,
                "ttl_seconds": self.ttl_seconds,
            },
        }
        return json.dumps(data, ensure_ascii=False, indent=2)

    @classmethod
    async def from_json(
        cls,
        json_str: str,
        llm_client=None,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> "ShortTermMemory":
        data = json.loads(json_str)
        config = data.get("config", {})
        uid = user_id or data.get("user_id")
        sid = session_id or data.get("session_id")
        if not uid or not sid:
            raise ValueError("ShortTermMemory.from_json 需要 user_id 和 session_id")

        stm = cls(
            user_id=uid,
            session_id=sid,
            max_turns=config.get("max_turns", 10),
            max_tokens=config.get("max_tokens", 4000),
            ttl_seconds=config.get("ttl_seconds", 86400),
            llm_client=llm_client,
        )

        backend = stm._backend
        # 先清空再灌入，保证幂等
        await backend.clear(uid, sid)
        msgs = [Message.from_dict(md) for md in data.get("messages", [])]
        if msgs:
            await backend.replace_messages(uid, sid, msgs, ttl=stm.ttl_seconds)
        summary = data.get("compressed_summary")
        if summary:
            await backend.set_summary(uid, sid, summary, ttl=stm.ttl_seconds)
        return stm
