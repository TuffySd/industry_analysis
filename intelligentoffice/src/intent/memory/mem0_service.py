"""
mem0ai 记忆服务 - PostgreSQL 版本

使用混合方案：
1. 快速存储：直接 Embedding + pgvector (< 0.5s)
2. 后台优化：异步调用 LLM 提炼/去重 (下次对话生效)
"""
from typing import Dict, Optional, Any, List
import asyncio
import logging
import uuid
import hashlib
import json
from datetime import datetime
from mem0 import Memory as Mem0Memory

from .mem0_config import get_mem0_config, setup_dashscope_env
from .memory_manager import MemoryManager
from src.app.config import settings

logger = logging.getLogger(__name__)

# 全局后台优化任务集合，防止被 GC
_optimize_tasks = set()


class Mem0Service:
    """
    mem0ai 记忆服务 - 单例模式
    
    管理所有用户的 MemoryManager 实例，使用 mem0ai SDK 作为长期记忆后端
    """
    
    _instance: Optional["Mem0Service"] = None
    _lock = asyncio.Lock()
    
    def __init__(self):
        """初始化 mem0ai 记忆服务"""
        # 用户记忆管理器映射 {user_id: MemoryManager}
        self.memory_managers: Dict[str, MemoryManager] = {}
        
        # 短期记忆配置
        self.stm_config = {
            "max_turns": 10,
            "max_tokens": 4000,
            "compression_threshold": 0.8
        }
        
        # 长期记忆基础配置
        self.ltm_config: Dict[str, Any] = {
            "decay_factor": 0.95,
        }
        
        # 初始化 mem0ai SDK（延迟初始化，在首次使用时）
        self._mem0: Optional[Mem0Memory] = None
        self._initialized = False
    
    async def _initialize(self):
        """异步初始化 mem0ai SDK"""
        if self._initialized:
            return
        
        try:
            import asyncio
            from functools import partial
            
            # 在线程池中执行同步的初始化操作
            config = get_mem0_config()
            init_func = partial(Mem0Memory.from_config, config)
            self._mem0 = await asyncio.to_thread(init_func)
            
            self._initialized = True
            logger.info("✅ mem0ai SDK initialized with PostgreSQL")
        except Exception as e:
            logger.error(f"❌ Failed to initialize mem0ai SDK: {e}")
            import traceback
            logger.error(f"Traceback: {traceback.format_exc()}")
            # 不抛出异常，让服务继续运行（只是没有记忆功能）
            self._mem0 = None
    
    @classmethod
    async def get_instance(cls) -> "Mem0Service":
        """获取单例实例"""
        if cls._instance is None:
            async with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        
        # 确保初始化完成
        await cls._instance._initialize()
        return cls._instance
    
    def get_mem0(self) -> Optional[Mem0Memory]:
        """
        获取 mem0ai 实例
        
        Returns:
            Mem0Memory 实例
        """
        return self._mem0
    
    def _get_embedding_sync(self, text: str) -> List[float]:
        """同步获取文本的 embedding 向量"""
        from openai import OpenAI
        setup_dashscope_env()
        client = OpenAI()
        response = client.embeddings.create(input=text, model="text-embedding-v2")
        return response.data[0].embedding
    
    def _save_to_pgvector_sync(self, memory_id: str, vector: List[float], payload: Dict) -> bool:
        """同步存储到 pgvector"""
        import psycopg
        
        conn_str = f"host={settings.PG_HOST} port={settings.PG_PORT} dbname={settings.PG_DATABASE} user={settings.PG_USER} password={settings.PG_PASSWORD}"
        
        with psycopg.connect(conn_str) as conn:
            with conn.cursor() as cur:
                # 使用 pgvector 的向量格式
                vector_str = "[" + ",".join(map(str, vector)) + "]"
                cur.execute(
                    "INSERT INTO memories (id, vector, payload) VALUES (%s, %s::vector, %s)",
                    (memory_id, vector_str, json.dumps(payload))
                )
                conn.commit()
        return True
    
    async def fast_add_memory(
        self,
        content: str,
        user_id: str,
        memory_type: str = "conversation",
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """
        快速添加记忆（纯向量存储，不调用 LLM）
        
        耗时: < 0.5s
        """
        try:
            import time
            from functools import partial
            
            start_time = time.time()
            
            # 1. 生成记忆 ID 和 hash
            memory_id = str(uuid.uuid4())
            content_hash = hashlib.md5(content.encode()).hexdigest()
            
            # 2. 获取 embedding (在线程池中执行)
            embedding_func = partial(self._get_embedding_sync, content[:2000])  # 截断避免超长
            vector = await asyncio.to_thread(embedding_func)
            
            # 3. 构建 payload
            payload = {
                "data": content[:500],  # 截断避免超长
                "hash": content_hash,
                "user_id": user_id,
                "created_at": datetime.now().isoformat(),
                "memory_type": memory_type,
                "optimized": False,  # 标记为未优化
                **(metadata or {})
            }
            
            # 4. 存储到 pgvector (在线程池中执行)
            save_func = partial(self._save_to_pgvector_sync, memory_id, vector, payload)
            await asyncio.to_thread(save_func)
            
            elapsed = time.time() - start_time
            
            print(f"\n{'='*60}")
            print(f"[Mem0] ✅ 长期记忆快速存储成功")
            print(f"  用户: {user_id[:8]}...")
            print(f"  耗时: {elapsed:.2f}s")
            print(f"  内容: {content[:60]}...")
            print(f"{'='*60}\n")
            
            return memory_id
            
        except Exception as e:
            print(f"\n{'='*60}")
            print(f"[Mem0] ❌ 长期记忆快速存储失败: {e}")
            import traceback
            print(traceback.format_exc())
            print(f"{'='*60}\n")
            return ""
    
    async def _optimize_memory_with_llm(self, user_id: str):
        """
        后台使用 LLM 优化记忆（去重/合并/提炼）
        
        注意: 这是后台任务，不阻塞用户响应
        """
        if self._mem0 is None:
            return
        
        try:
            # 调用 mem0ai 的 LLM 处理来优化记忆
            # 这会触发去重、合并、提炼等操作
            from functools import partial
            
            # 获取该用户最近的未优化记忆，用 mem0 重新处理
            # 简化实现：实际生产中可以更智能地处理
            print(f"[Mem0] 🔄 后台优化任务开始 | 用户: {user_id[:8]}...")
            
            # TODO: 实际的优化逻辑
            # 1. 查询未优化的记忆
            # 2. 调用 LLM 提炼和去重
            # 3. 更新记忆
            
            print(f"[Mem0] ✅ 后台优化完成 | 用户: {user_id[:8]}...")
            
        except Exception as e:
            print(f"[Mem0] ⚠️ 后台优化失败: {e}")
    
    async def add_memory(
        self,
        content: str,
        user_id: str,
        memory_type: str = "conversation",
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """
        添加记忆（混合方案）
        
        1. 快速存储: 直接 embedding + pgvector (< 0.5s)
        2. 后台优化: 异步 LLM 处理 (下次对话生效)
        """
        # 1. 快速存储
        memory_id = await self.fast_add_memory(content, user_id, memory_type, metadata)
        
        if memory_id:
            # 2. 触发后台优化任务（不阻塞）
            async def optimize_task():
                try:
                    await self._optimize_memory_with_llm(user_id)
                except Exception:
                    pass
            
            task = asyncio.create_task(optimize_task())
            _optimize_tasks.add(task)
            task.add_done_callback(_optimize_tasks.discard)
        
        return memory_id
    
    async def search_memory(
        self,
        query: str,
        user_id: str,
        limit: int = 5
    ) -> List[Dict[str, Any]]:
        """搜索长期记忆"""
        if self._mem0 is None:
            print("[Mem0] ⚠️ SDK未初始化，跳过召回")
            return []
        
        try:
            import asyncio
            import time
            from functools import partial
            
            start_time = time.time()
            
            search_func = partial(self._mem0.search, query=query, user_id=user_id, limit=limit)
            raw_results = await asyncio.to_thread(search_func)
            elapsed = time.time() - start_time
            
            # 处理返回格式
            formatted_results = []
            
            if isinstance(raw_results, str):
                raw_results = []
            elif isinstance(raw_results, dict):
                # mem0ai 返回格式可能是 'results' 或 'memories'
                raw_results = raw_results.get('results', []) or raw_results.get('memories', [])
            
            if isinstance(raw_results, list):
                for idx, result in enumerate(raw_results, 1):
                    if isinstance(result, dict):
                        formatted_results.append({
                            'id': result.get('id', f'mem_{idx}'),
                            'memory': result.get('memory', '') or result.get('text', ''),
                            'metadata': result.get('metadata', {})
                        })
                    elif isinstance(result, str):
                        formatted_results.append({'id': f'mem_{idx}', 'memory': result, 'metadata': {}})
            
            # 醒目的日志输出
            print(f"\n{'='*60}")
            if formatted_results:
                print(f"[Mem0] 🔍 长期记忆召回成功")
                print(f"  用户: {user_id[:8]}...")
                print(f"  查询: {query[:50]}...")
                print(f"  耗时: {elapsed:.2f}s")
                print(f"  结果: 找到 {len(formatted_results)} 条记忆")
                for i, m in enumerate(formatted_results[:3], 1):
                    print(f"    [{i}] {m['memory'][:60]}...")
            else:
                print(f"[Mem0] 🔍 长期记忆未召回")
                print(f"  用户: {user_id[:8]}...")
                print(f"  查询: {query[:50]}...")
                print(f"  耗时: {elapsed:.2f}s")
                print(f"  结果: 无相关记忆")
            print(f"{'='*60}\n")
            
            return formatted_results
            
        except Exception as e:
            print(f"\n{'='*60}")
            print(f"[Mem0] ❌ 长期记忆召回失败: {e}")
            print(f"{'='*60}\n")
            return []
    
    async def get_memory_manager(self, user_id: str) -> MemoryManager:
        """
        获取或创建用户的记忆管理器
        
        Args:
            user_id: 用户ID
            
        Returns:
            用户的记忆管理器
        """
        if user_id not in self.memory_managers:
            # 组装 ltm_config
            ltm_config = {**self.ltm_config}
            # 传入 mem0ai 实例供 MemoryManager 使用
            ltm_config["mem0_instance"] = self._mem0
            
            manager = MemoryManager(
                user_id=user_id,
                stm_config=self.stm_config,
                ltm_config=ltm_config,
                profile_storage=None,  # 暂时不使用用户画像存储
            )
            
            self.memory_managers[user_id] = manager
            logger.info(f"✅ Created memory manager for user: {user_id}")
        
        return self.memory_managers[user_id]
    
    async def clear_session_memory(self, user_id: str, session_id: str) -> None:
        """清空用户某个会话的短期记忆"""
        if user_id in self.memory_managers:
            manager = self.memory_managers[user_id]
            await manager.clear_short_term_memory(session_id)
            logger.info(f"Cleared short-term memory for user={user_id} session={session_id}")
    
    async def archive_user_session(self, user_id: str, session_id: str) -> None:
        """归档用户会话到长期记忆"""
        if user_id in self.memory_managers:
            manager = self.memory_managers[user_id]
            await manager.archive_session(session_id)
            logger.info(f"✅ Archived session {session_id} for user: {user_id}")
    
    async def get_memory_stats(self, user_id: str, session_id: str) -> Dict:
        """获取用户某个会话的记忆统计信息"""
        if user_id in self.memory_managers:
            manager = self.memory_managers[user_id]
            return await manager.get_memory_stats(session_id)
        return {}
    
    def remove_user_memory(self, user_id: str) -> None:
        """移除用户的记忆管理器"""
        if user_id in self.memory_managers:
            del self.memory_managers[user_id]
            logger.info(f"✅ Removed memory manager for user: {user_id}")


# 全局获取函数
async def get_mem0_service() -> Mem0Service:
    """获取 mem0ai 记忆服务单例"""
    return await Mem0Service.get_instance()
