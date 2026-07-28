"""
记忆管理器

协调短期记忆、长期记忆和用户画像，实现异步压缩和零感知记忆管理。
短期记忆基于 Redis 异步存储，长期记忆支持 PG + 向量数据库。
"""

from typing import Dict, Any, Optional, List
import asyncio
from datetime import datetime, timezone

from loguru import logger

from .short_term_memory import ShortTermMemory, Message
from .long_term_memory import LongTermMemory, MemoryRecord
from .user_profile import (
    UserProfile,
    SIMPLE_LAYERED_KEY_CANDIDATES,
    COMPLEX_ENTRY_FLAG_EXPLICIT,
    to_layered_simple,
    to_layered_complex,
)


class MemoryManager:
    """
    记忆管理器
    
    核心功能：
    1. 异步压缩：并行处理短期记忆和长期记忆更新
    2. 在线/离线记忆配合：维护压缩的在线记忆和完整的离线记忆
    3. 零感知记忆管理：不影响主流程执行速度
    4. 短期记忆基于 Redis，支持多实例共享和自动降级
    """
    
    def __init__(
        self,
        user_id: str,
        session_id: str,
        redis_client=None,
        stm_config: Optional[Dict[str, Any]] = None,
        ltm_config: Optional[Dict[str, Any]] = None,
        profile_storage=None,
        llm_client=None,
        embedding_client=None,
        llm_extractor=None
    ):
        """
        初始化记忆管理器
        
        Args:
            user_id: 用户ID
            session_id: 会话ID
            redis_client: Redis 异步客户端实例
            stm_config: 短期记忆配置
            ltm_config: 长期记忆配置
            profile_storage: 用户画像存储
            llm_client: LLM客户端
            embedding_client: 向量化客户端
            llm_extractor: 用户画像 LLM 智能提取器（可选）
        """
        self.user_id = user_id
        self.session_id = session_id

        # 用户画像 LLM 提取器
        self._llm_extractor = llm_extractor
        
        # 初始化三大模块
        stm_config = stm_config or {}
        # ShortTermMemory 不接 redis_client（内部通过 get_stm_backend() 单例获取），
        # 入参的 redis_client 仅作为签名兼容占位，构造时忽略
        self.short_term_memory = ShortTermMemory(
            user_id=user_id,
            session_id=session_id,
            max_turns=stm_config.get("max_turns", 10),
            max_tokens=stm_config.get("max_tokens", 4000),
            compression_threshold=stm_config.get("compression_threshold", 0.8),
            ttl_seconds=stm_config.get("ttl_seconds", 7200),
            llm_client=llm_client,
        )
        
        ltm_config = ltm_config or {}
        self.long_term_memory = LongTermMemory(
            user_id=user_id,
            vector_db=ltm_config.get("vector_db"),
            relational_db=ltm_config.get("relational_db"),
            embedding_client=embedding_client,
            decay_factor=ltm_config.get("decay_factor", 0.95)
        )
        
        self.user_profile = UserProfile(user_id, storage=profile_storage)
        
        # 异步任务队列
        self.pending_tasks: List[asyncio.Task] = []
        
        # 并发控制：信号量限制最大并发后台任务数
        self._task_semaphore = asyncio.Semaphore(10)
        
        # 任务队列深度上限
        self._max_pending_tasks = 20
        
        # 监控指标
        self._metrics = {
            "tasks_created": 0,
            "tasks_completed": 0,
            "tasks_failed": 0,
            "ltm_saves": 0,
            "profile_updates": 0,
        }
        
    # ===== 并发控制与监控 =====
    
    async def _run_with_semaphore(self, coro):
        """使用信号量限制并发"""
        async with self._task_semaphore:
            return await coro
    
    def _create_managed_task(self, coro, task_name: str = "") -> Optional[asyncio.Task]:
        """
        创建受管理的后台任务（带信号量限制、队列深度检查和完成回调）
        
        Args:
            coro: 要执行的协程
            task_name: 任务名称（用于日志）
            
        Returns:
            创建的 Task 对象，如果队列已满则返回 None
        """
        if len(self.pending_tasks) >= self._max_pending_tasks:
            logger.warning(f"后台任务队列已满({self._max_pending_tasks})，丢弃新任务: {task_name}")
            return None
        
        task = asyncio.create_task(self._run_with_semaphore(coro))
        task.add_done_callback(self._task_done_callback)
        self.pending_tasks.append(task)
        self._metrics["tasks_created"] += 1
        return task
    
    def _task_done_callback(self, task: asyncio.Task):
        """任务完成回调"""
        self._metrics["tasks_completed"] += 1
        if task.cancelled():
            pass
        elif task.exception():
            self._metrics["tasks_failed"] += 1
            logger.error(f"后台任务异常: {task.exception()}")
        # 从 pending 列表移除
        if task in self.pending_tasks:
            self.pending_tasks.remove(task)
    
    def get_metrics(self) -> Dict[str, Any]:
        """获取监控指标"""
        return {
            **self._metrics,
            "pending_tasks_count": len(self.pending_tasks),
            "semaphore_available": self._task_semaphore._value,
        }
    
    # ===== 核心接口 =====
    
    async def add_interaction(
        self,
        user_message: str,
        assistant_message: str,
        metadata: Optional[Dict[str, Any]] = None
    ) -> None:
        """
        添加一轮交互
        
        Phase1-1: 直接将消息写入短期记忆（Redis）
        Phase1-2: 异步处理长期记忆
        
        Args:
            user_message: 用户消息
            assistant_message: 助手回复
            metadata: 元数据（如工具调用信息）
        """
        # Phase1-1: 立即更新短期记忆（异步 Redis）
        await self.short_term_memory.add_from_dict("user", user_message, metadata)
        await self.short_term_memory.add_from_dict("assistant", assistant_message, metadata)
        
        # Phase1-2: 异步处理长期记忆（不阻塞主流程）
        self._create_managed_task(
            self._async_process_long_term_memory(user_message, assistant_message, metadata),
            task_name="process_long_term_memory"
        )
        
        # 更新用户画像（异步）
        self._create_managed_task(
            self._async_update_profile(user_message, metadata),
            task_name="update_profile"
        )
    
    async def add_tool_result(
        self,
        tool_name: str,
        tool_input: Dict[str, Any],
        tool_output: Any,
        importance: float = 0.7
    ) -> None:
        """
        添加工具调用结果
        
        Args:
            tool_name: 工具名称
            tool_input: 工具输入
            tool_output: 工具输出
            importance: 重要性评分
        """
        # 格式化工具结果
        result_text = f"[工具调用] {tool_name}\n输入: {tool_input}\n输出: {tool_output}"
        
        # qiumu for pufa-yinhang 为了保证每次对话都能使用read-file读取技能文件，暂不将工具调用结果写入短期记忆，避免污染对话上下文
        # # 立即添加到短期记忆（异步 Redis）
        # await self.short_term_memory.add_from_dict(
        #     "system",
        #     result_text,
        #     {"type": "tool_result", "tool_name": tool_name}
        # )
        
        # 异步保存到离线记忆数据库
        self._create_managed_task(
            self._async_save_tool_result(tool_name, tool_input, tool_output, importance),
            task_name="save_tool_result"
        )
    
    async def get_context_for_agent(
        self,
        query: Optional[str] = None,
        include_profile: bool = True,
        retrieve_ltm: bool = True
    ) -> Dict[str, Any]:
        """
        获取Agent所需的完整上下文
        
        Phase2: 组装短期记忆 + 长期记忆 + 用户画像
        
        Args:
            query: 当前查询（用于检索相关长期记忆）
            include_profile: 是否包含用户画像
            retrieve_ltm: 是否检索长期记忆
            
        Returns:
            完整上下文字典
        """
        context = {}
        
        # 短期记忆（在线记忆，从 Redis 获取）
        context["short_term_messages"] = await self.short_term_memory.get_context()
        
        # 长期记忆（按需检索）
        if retrieve_ltm and query:
            ltm_records = await self.long_term_memory.retrieve_memories(
                query=query,
                top_k=5,
                min_importance=0.5
            )
            context["long_term_memories"] = [
                {"summary": r.summary, "content": r.content, "timestamp": r.timestamp}
                for r in ltm_records
            ]
        else:
            context["long_term_memories"] = []
        
        # 用户画像
        if include_profile:
            context["user_profile"] = self.user_profile.get_system_prompt_context()
        
        return context
    
    async def retrieve_offline_memory(
        self,
        query: str,
        memory_types: Optional[List[str]] = None
    ) -> List[MemoryRecord]:
        """
        检索离线原始记忆（用于特定工具）
        
        Args:
            query: 查询文本
            memory_types: 记忆类型过滤
            
        Returns:
            原始记忆记录列表
        """
        return await self.long_term_memory.retrieve_memories(
            query=query,
            top_k=10,
            memory_types=memory_types,
            min_importance=0.0  # 不过滤
        )
    
    async def wait_pending_tasks(self) -> None:
        """等待所有挂起的异步任务完成"""
        if self.pending_tasks:
            await asyncio.gather(*self.pending_tasks, return_exceptions=True)
            self.pending_tasks.clear()
    
    # ===== 记忆清理 =====
    
    async def clear_short_term_memory(self) -> None:
        """清空短期记忆（如会话结束），异步操作 Redis"""
        await self.short_term_memory.clear()
    
    async def archive_session(self, session_id: str) -> None:
        """
        归档当前会话到长期记忆
        
        Args:
            session_id: 会话ID
        """
        # 获取当前短期记忆（从 Redis）
        messages = await self.short_term_memory.get_context(include_summary=True)
        
        # 生成会话摘要
        conversation_text = "\n".join([
            f"{msg['role']}: {msg['content']}" for msg in messages
        ])
        
        # 保存到长期记忆
        await self.long_term_memory.save_memory(
            content=conversation_text,
            memory_type="conversation",
            importance=0.6,
            metadata={"session_id": session_id}
        )
        
        # 清空短期记忆
        await self.clear_short_term_memory()
    
    # ===== 统计与分析 =====
    
    async def get_memory_stats(self) -> Dict[str, Any]:
        """获取记忆统计信息"""
        # 短期记忆统计（从 Redis 获取）
        messages = await self.short_term_memory.get_context(include_summary=False)
        has_summary = await self.short_term_memory.has_summary()
        stm_stats = {
            "message_count": len(messages),
            "has_summary": has_summary,
        }
        
        ltm_stats = await self.long_term_memory.get_memory_statistics()
        
        profile_stats = {
            "risk_level": self.user_profile.get_field_value("risk_style.risk_level"),
            "interests_count": len(self.user_profile.get_field_value("investment_preference.watch_sectors") or []),
            "tags_count": len(self.user_profile.tags)
        }
        
        return {
            "short_term": stm_stats,
            "long_term": ltm_stats,
            "profile": profile_stats
        }
    
    # ===== 私有异步方法 =====
    
    async def _async_process_long_term_memory(
        self,
        user_message: str,
        assistant_message: str,
        metadata: Optional[Dict[str, Any]]
    ) -> None:
        """
        异步处理长期记忆
        
        包括：
        1. 判断是否值得长期保存
        2. 提取关键事实
        3. 生成摘要并保存
        """
        try:
            # 画像沉淀通道强制 question_only:
            # 助手回复(尤其工具卡片渲染结果,如就餐地点候选/默认审批人)若被写入 LTM,
            # 下一轮 LLM 画像抽取会把"助手返回过的内容"误判为"用户高频偏好",反噬画像。
            # MEMORY_SAVE_MODE 仍保留供未来非画像归档场景使用。
            full_content = f"用户: {user_message}"

            # 判断重要性
            importance = self._evaluate_importance(user_message, assistant_message, metadata)

            # 如果重要性较高，保存到长期记忆
            if importance >= 0.3:
                await self.long_term_memory.save_memory(
                    content=full_content,
                    memory_type="conversation",
                    importance=importance,
                    metadata={
                        **(metadata or {}),
                        "save_mode": "question_only",
                    }
                )
                self._metrics["ltm_saves"] += 1
        except Exception as e:
            logger.error(f"长期记忆处理失败: {e}")
    
    async def _async_save_tool_result(
        self,
        tool_name: str,
        tool_input: Dict[str, Any],
        tool_output: Any,
        importance: float
    ) -> None:
        """
        异步保存工具结果到离线数据库
        
        保存为 <工具执行摘要, 原始工具返回结果> 键值对
        """
        try:
            # 生成工具执行摘要
            summary = f"执行工具 {tool_name}，输入参数: {list(tool_input.keys())}"
            
            # 保存到长期记忆
            await self.long_term_memory.save_memory(
                content=str(tool_output),
                memory_type="tool_result",
                importance=importance,
                metadata={
                    "tool_name": tool_name,
                    "tool_input": tool_input,
                    "summary": summary
                }
            )
            self._metrics["ltm_saves"] += 1
        except Exception as e:
            logger.error(f"工具结果保存失败: {e}")
    
    async def _async_update_profile(
        self,
        user_message: str,
        metadata: Optional[Dict[str, Any]]
    ) -> None:
        """
        异步更新用户画像 — LLM + 记忆聚合驱动

        完全由 LLM 驱动画像沉淀，聚合短期记忆（最近对话）和
        长期记忆（相关历史）作为上下文输入。
        """
        try:
            # 用户级锁，防止多会话并发更新同一画像
            if not hasattr(self.user_profile, '_update_lock'):
                self.user_profile._update_lock = asyncio.Lock()
            async with self.user_profile._update_lock:
                # 1. 更新活跃度
                self.user_profile.update_activity()

                # 2. LLM 画像沉淀（仅当 extractor 可用且通过触发条件）
                if self._llm_extractor:
                    if self._llm_extractor.should_extract(user_message, user_id=self.user_id):
                        # 聚合短期记忆上下文(最近10条 user 消息);剔除 assistant 与 system,
                        # 避免助手回复里的卡片渲染内容被 LLM 当成"用户偏好"反向学习。
                        stm_context = await self.short_term_memory.get_last_n_messages(20)
                        stm_dicts = [
                            {"role": m.role, "content": m.content}
                            for m in stm_context
                            if getattr(m, "role", "") == "user"
                        ][-10:]

                        # 聚合长期记忆上下文（相关5条记忆）
                        ltm_context = []
                        if self.long_term_memory:
                            try:
                                memories = await self.long_term_memory.retrieve_memories(
                                    query=user_message, top_k=5, min_importance=0.3
                                )
                                ltm_context = [m.content for m in memories]
                            except Exception as e:
                                logger.warning(f"LTM retrieve failed during profile update: {e}")

                        # 调用 LLM 提取
                        updates = await self._llm_extractor.extract(
                            message=user_message,
                            current_profile=self.user_profile.profile_data,
                            stm_context=stm_dicts,
                            ltm_context=ltm_context,
                            user_id=self.user_id
                        )

                        if updates:
                            self._apply_profile_updates(updates)

                # 3. 保存画像
                await self.user_profile.save()
                self._metrics["profile_updates"] += 1
        except Exception as e:
            logger.error(f"用户画像更新失败: {e}")

    @staticmethod
    def _utc_now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _parse_simple_extraction(raw_value: Any):
        """解析 LLM 抽取输入,返回标量值;无效返回 None。"""
        if isinstance(raw_value, dict) and "value" in raw_value:
            return raw_value.get("value")
        if isinstance(raw_value, list):
            return next((v for v in raw_value if v not in (None, "", [], {})), None)
        return raw_value

    def _apply_simple_meta_update(self, field_path: str, raw_value: Any) -> None:
        """simple_meta 字段写入:仅更新 candidates 池,永不动 explicit。

        - 同 value 存在 → count++, last_seen=now
        - 新 value → 追加到 candidates
        - candidates 按 count 倒序保持
        - explicit 子层完全不读写;由 apply_explicit_updates 独占维护
        """
        new_scalar = self._parse_simple_extraction(raw_value)
        if new_scalar is None or (isinstance(new_scalar, str) and not new_scalar.strip()):
            return
        if isinstance(new_scalar, str):
            new_scalar = new_scalar.strip()

        layered = to_layered_simple(self.user_profile.get_field_value(field_path))
        cands: List[Dict[str, Any]] = list(layered.get(SIMPLE_LAYERED_KEY_CANDIDATES) or [])
        now = self._utc_now_iso()

        hit = next(
            (c for c in cands if isinstance(c, dict) and c.get("value") == new_scalar),
            None,
        )
        if hit is not None:
            hit["count"] = hit.get("count", 1) + 1
            hit["last_seen"] = now
        else:
            cands.append({"value": new_scalar, "count": 1, "last_seen": now})
        cands.sort(key=lambda x: x.get("count", 0) if isinstance(x, dict) else 0, reverse=True)
        # 候选池硬上限,避免长尾膨胀
        if len(cands) > 20:
            cands = cands[:20]
        layered[SIMPLE_LAYERED_KEY_CANDIDATES] = cands

        self.user_profile.set_field_value(field_path, layered)

    def _apply_complex_array_update(self, field_path: str, raw_value: Any, profile_fields: Dict[str, Any]) -> None:
        """complex_array_meta 字段写入:仅维护候选 entries(is_explicit=False),
        永不动 is_explicit=True 的 explicit entries。

        - 同 primary_key 已存在(无论 explicit/candidate) → count++, last_used=now;
          explicit entry 仍保持 is_explicit=True(LLM 观察累积只是补强,不撤销用户钦点)
        - 新 primary_key → 追加,is_explicit=False
        """
        if not isinstance(raw_value, list) or not raw_value:
            return

        parts = field_path.split(".", 1)
        if len(parts) != 2:
            return
        field_def = profile_fields.get(parts[0], {}).get("fields", {}).get(parts[1], {})
        pk = field_def.get("primary_key", "name")

        layered = to_layered_complex(self.user_profile.get_field_value(field_path))
        now = self._utc_now_iso()

        by_pk: Dict[Any, Dict[str, Any]] = {
            entry["value"].get(pk): entry
            for entry in layered
            if isinstance(entry, dict)
            and isinstance(entry.get("value"), dict)
            and entry["value"].get(pk)
        }

        for item in raw_value:
            if not isinstance(item, dict):
                continue
            item_pk = item.get(pk)
            if not item_pk:
                continue
            if item_pk in by_pk:
                entry = by_pk[item_pk]
                entry["count"] = entry.get("count", 1) + 1
                entry["last_used"] = now
                # 仅补全缺失次要字段,不改 explicit 已确认的取值
                for k, v in item.items():
                    if v and not entry["value"].get(k):
                        entry["value"][k] = v
            else:
                new_entry = {
                    "value": dict(item),
                    "count": 1,
                    "last_used": now,
                    COMPLEX_ENTRY_FLAG_EXPLICIT: False,
                }
                layered.append(new_entry)
                by_pk[item_pk] = new_entry

        # explicit 在前,候选在后(各自 count 倒序)
        layered.sort(
            key=lambda e: (
                0 if e.get(COMPLEX_ENTRY_FLAG_EXPLICIT) else 1,
                -int(e.get("count", 0) or 0),
            )
        )
        self.user_profile.set_field_value(field_path, layered)

    def _apply_profile_updates(self, updates: Dict[str, Any]) -> None:
        """根据 schema storage 分发应用画像更新(新元信息形态合并语义)。

        - simple_meta: 单 dict {value, count, last_used, source, confidence, evidence}
          · 新建/同值累积/不同值覆盖三分支
          · LLM 误给 list → 取首项;给完整 dict → 解析 meta
          · 写入前 lazy 迁移 legacy(string/list-of-str/counted-array)
        - complex_array_meta: array of dict-with-meta
          · 按 primary_key 合并 count++,新键追加

        Args:
            updates: LLM 提取的字段更新 {field_path: value}
        """
        if not updates:
            return
        profile_fields = self.user_profile._schema.get("profile_fields", {})

        for field_path, raw_value in updates.items():
            storage = self._get_field_storage(field_path, profile_fields)
            if storage == "complex_array_meta":
                self._apply_complex_array_update(field_path, raw_value, profile_fields)
            else:
                self._apply_simple_meta_update(field_path, raw_value)

        logger.debug(
            f"Applied {len(updates)} profile updates for user {self.user_id}"
        )

    @staticmethod
    def _get_field_storage(field_path: str, schema_fields: Dict[str, Any]) -> str:
        """从 schema 获取 storage 分类(默认 simple_meta)。"""
        parts = field_path.split(".", 1)
        if len(parts) != 2:
            return "simple_meta"
        group_def = schema_fields.get(parts[0], {})
        field_def = group_def.get("fields", {}).get(parts[1], {})
        return field_def.get("storage", "simple_meta")

    @staticmethod
    def _get_field_type(field_path: str, schema_fields: Dict[str, Any]) -> str:
        """
        从 schema 获取字段类型

        Args:
            field_path: 点分路径，如 "dining_preference.preferred_location"
            schema_fields: profile_fields schema 定义

        Returns:
            字段类型字符串，如 "string", "array", "integer", "enum"
            未找到时默认返回 "string"
        """
        parts = field_path.split(".")
        if len(parts) < 2:
            return "string"

        group_key = parts[0]
        field_key = parts[1]

        group_def = schema_fields.get(group_key, {})
        fields = group_def.get("fields", {})
        field_def = fields.get(field_key, {})

        return field_def.get("type", "string")
    
    def _evaluate_importance(
        self,
        user_message: str,
        assistant_message: str,
        metadata: Optional[Dict[str, Any]]
    ) -> float:
        """
        评估消息重要性，使用 schema 中的 importance_rules
        
        Args:
            user_message: 用户消息
            assistant_message: 助手回复
            metadata: 元数据
            
        Returns:
            重要性评分 (0-1)
        """
        importance = 0.3  # 基础分
        
        # 尝试加载 importance_rules
        try:
            from src.intent.memory.user_profile import _load_profile_schema
            schema = _load_profile_schema()
            rules = schema.get("importance_rules", {})
            
            # 检查高优先级关键词
            high_keywords = rules.get("high", {}).get("intent_keywords", [])
            if any(kw in user_message for kw in high_keywords):
                importance = max(importance, rules["high"]["threshold"])
            
            # 检查中优先级关键词
            medium_keywords = rules.get("medium", {}).get("intent_keywords", [])
            if any(kw in user_message for kw in medium_keywords):
                importance = max(importance, rules["medium"]["threshold"])
        except Exception:
            pass
        
        # 金融实体加分
        entities = self.short_term_memory.extract_financial_entities(user_message)
        if entities:
            importance = min(importance + 0.15, 1.0)
        
        # 工具调用加分
        if metadata and metadata.get("type") == "tool_result":
            importance = min(importance + 0.1, 1.0)
        
        return importance
    
    # ===== 导出与恢复 =====
    
    async def export_all(self) -> Dict[str, Any]:
        """导出所有记忆数据"""
        return {
            "user_id": self.user_id,
            "session_id": self.session_id,
            "short_term_memory": await self.short_term_memory.to_json(),
            "user_profile": self.user_profile.to_json(),
            "export_time": datetime.now().isoformat()
        }
    
    @classmethod
    async def restore_from_export(
        cls,
        data: Dict[str, Any],
        redis_client=None,
        ltm_config: Optional[Dict[str, Any]] = None,
        llm_client=None,
        embedding_client=None
    ) -> "MemoryManager":
        """从导出数据恢复"""
        user_id = data["user_id"]
        session_id = data.get("session_id", "default")
        
        manager = cls(
            user_id=user_id,
            session_id=session_id,
            redis_client=redis_client,
            ltm_config=ltm_config,
            llm_client=llm_client,
            embedding_client=embedding_client
        )
        
        # 恢复短期记忆（当前 STM.from_json 是 async classmethod，无 redis_client 入参）
        manager.short_term_memory = await ShortTermMemory.from_json(
            data["short_term_memory"],
            llm_client=llm_client,
            user_id=user_id,
            session_id=session_id,
        )

        # 恢复用户画像
        if isinstance(data.get("user_profile"), str):
            manager.user_profile = UserProfile.from_json(data["user_profile"])
        elif isinstance(data.get("user_profile"), dict):
            manager.user_profile = UserProfile.from_dict(data["user_profile"])
        
        return manager
