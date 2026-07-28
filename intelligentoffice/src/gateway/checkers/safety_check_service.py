"""
安全检查服务 - 协调两级检查流程

功能：
- 加载安全策略（从 PostgreSQL）
- 执行 Stage 1 规则过滤
- 执行 Stage 2 向量召回
- 保存检查日志（异步后台任务）
"""
import asyncio
from datetime import datetime
from typing import Dict, Any, Optional
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy import text
import uuid

from .rule_filter_checker import RuleFilterChecker
from .vector_recall_checker import VectorRecallChecker


class SafetyCheckService:
    """安全检查服务"""
    
    def __init__(
        self,
        database_url: str,
        redis_client=None
    ):
        """
        初始化安全检查服务
        
        Args:
            database_url: PostgreSQL 连接 URL（统一数据库）
            redis_client: Redis 客户端（可选，用于缓存策略）
        """
        self.database_url = database_url
        self.redis = redis_client
        
        # PostgreSQL 引擎（策略读取 + 日志写入 + 向量召回共用）
        self.engine = create_async_engine(database_url)
        self.session_factory = async_sessionmaker(
            bind=self.engine,
            class_=AsyncSession,
            expire_on_commit=False
        )
        
        # 向量召回检查器（复用同一 PG）
        self.vector_checker = VectorRecallChecker(database_url)
        
        # 策略缓存
        self._policy_cache: Dict[str, dict] = {}
    
    async def close(self):
        """关闭数据库连接"""
        await self.engine.dispose()
        await self.vector_checker.close()
    
    async def check_message(
        self,
        content: str,
        session_id: str,
        user_id: str,
        message_type: str = "user",  # user/assistant
        policy_id: str = None
    ) -> Dict[str, Any]:
        """
        检查消息内容
        
        Args:
            content: 消息内容
            session_id: 会话 ID
            user_id: 用户 ID
            message_type: 消息类型（user/assistant）
            policy_id: 指定策略 ID（可选）
            
        Returns:
            {
                "pass": bool,
                "result": str,  # pass/warn/block/filtered/error
                "risk_score": int,
                "block_reason": str,
                "stages": {
                    "stage_1": {...},
                    "stage_2": {...}
                },
                "log_id": str
            }
        """
        log_id = str(uuid.uuid4())
        start_time = datetime.now()
        
        try:
            # 1. 获取策略
            if not policy_id:
                policy_id = await self._get_default_policy_id()
            
            policy = await self._load_policy(policy_id)
            if not policy:
                return {
                    "pass": True,
                    "result": "error",
                    "block_reason": "未找到安全策略",
                    "log_id": log_id
                }
            
            # 2. Stage 1: 规则过滤
            stage1_result = await self._check_stage1(content, policy["rules"])
            
            if not stage1_result["pass"]:
                # Stage 1 拦截，直接返回
                result = {
                    "pass": False,
                    "result": "block" if policy["action"] == "block" else "warn",
                    "risk_score": 90,
                    "block_reason": stage1_result.get("block_reason"),
                    "stage": 1,
                    "matcher": stage1_result.get("matcher"),
                    "matched_rules": stage1_result.get("matched_rules"),
                    "log_id": log_id
                }
                
                # 异步保存日志
                asyncio.create_task(self._save_check_log(
                    log_id=log_id,
                    session_id=session_id,
                    user_id=user_id,
                    policy_id=policy_id,
                    original_content=content,
                    result=result["result"],
                    risk_score=result["risk_score"],
                    violation_details={
                        "stage": 1,
                        "matcher": result.get("matcher"),
                        "matched_rules": result.get("matched_rules")
                    }
                ))
                
                return result
            
            # 3. Stage 2: 向量召回
            stage2_result = await self._check_stage2(
                content, 
                policy_id=policy_id
            )
            
            if not stage2_result["pass"]:
                # Stage 2 拦截
                result = {
                    "pass": False,
                    "result": "block" if policy["action"] == "block" else "warn",
                    "risk_score": stage2_result.get("risk_score", 70),
                    "block_reason": stage2_result.get("block_reason"),
                    "stage": 2,
                    "similar_rules": stage2_result.get("similar_rules"),
                    "log_id": log_id
                }
                
                # 异步保存日志
                asyncio.create_task(self._save_check_log(
                    log_id=log_id,
                    session_id=session_id,
                    user_id=user_id,
                    policy_id=policy_id,
                    original_content=content,
                    result=result["result"],
                    risk_score=result["risk_score"],
                    violation_details={
                        "stage": 2,
                        "similar_rules": result.get("similar_rules")
                    }
                ))
                
                return result
            
            # All stages passed
            result = {
                "pass": True,
                "result": "pass",
                "risk_score": 0,
                "log_id": log_id,
                "stages": {
                    "stage_1": stage1_result,
                    "stage_2": stage2_result
                }
            }
            
            # 异步保存日志（正常通过）
            asyncio.create_task(self._save_check_log(
                log_id=log_id,
                session_id=session_id,
                user_id=user_id,
                policy_id=policy_id,
                original_content=content,
                result="pass",
                risk_score=0,
                violation_details={}
            ))
            
            return result
            
        except Exception as e:
            # 异常时默认放行
            print(f"[SafetyCheckService] Error: {e}")
            return {
                "pass": True,
                "result": "error",
                "block_reason": f"安全检查异常：{str(e)}",
                "log_id": log_id
            }
    
    async def _check_stage1(self, content: str, rules: dict) -> Dict[str, Any]:
        """执行 Stage 1 检查"""
        checker = RuleFilterChecker(rules)
        return await checker.check(content)
    
    async def _check_stage2(
        self, 
        content: str, 
        policy_id: str = None
    ) -> Dict[str, Any]:
        """执行 Stage 2 检查"""
        return await self.vector_checker.check(
            content=content,
            policy_id=policy_id
        )
    
    async def _load_policy(self, policy_id: str) -> Optional[dict]:
        """
        加载安全策略
        
        # 优先从 Redis 缓存读取，没有则查 PostgreSQL
        """
        # 尝试从 Redis 读取
        if self.redis:
            cached = await self.redis.get(f"safety:policy:{policy_id}")
            if cached:
                import json
                return json.loads(cached)
        
        # 从 PostgreSQL 读取
        async with self.session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT id, name, rules, severity, action, is_active
                    FROM safety_policies
                    WHERE id = :id AND is_active = true
                """),
                {"id": policy_id}
            )
            row = result.fetchone()
            
            if not row:
                return None
            
            policy = {
                "id": row.id,
                "name": row.name,
                "rules": row.rules if isinstance(row.rules, dict) else eval(row.rules),
                "severity": row.severity,
                "action": row.action,
                "is_active": row.is_active
            }
            
            # 写入 Redis 缓存
            if self.redis:
                import json
                await self.redis.setex(
                    f"safety:policy:{policy_id}",
                    3600,  # TTL 1 小时
                    json.dumps(policy, ensure_ascii=False)
                )
            
            return policy
    
    async def _get_default_policy_id(self) -> str:
        """获取默认策略 ID"""
        # 优先查找 is_default=true 的策略
        async with self.session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT id FROM safety_policies
                    WHERE is_default = true AND is_active = true
                    LIMIT 1
                """)
            )
            row = result.fetchone()
            
            if row:
                return row.id
            
            # 否则返回第一个启用的策略
            result = await session.execute(
                text("""
                    SELECT id FROM safety_policies
                    WHERE is_active = true
                    ORDER BY priority DESC
                    LIMIT 1
                """)
            )
            row = result.fetchone()
            
            return row.id if row else "policy-default-001"
    
    async def _save_check_log(
        self,
        log_id: str,
        session_id: str,
        user_id: str,
        policy_id: str,
        original_content: str,
        result: str,
        risk_score: int,
        violation_details: dict
    ):
        """异步保存检查日志到 PostgreSQL"""
        try:
            async with self.session_factory() as session:
                await session.execute(
                    text("""
                        INSERT INTO safety_check_logs (
                            id, session_id, user_id, policy_id,
                            original_content, result, risk_score,
                            violation_details, created_at
                        ) VALUES (
                            :id, :session_id, :user_id, :policy_id,
                            :original_content, :result, :risk_score,
                            :violation_details, NOW()
                        )
                    """),
                    {
                        "id": log_id,
                        "session_id": session_id,
                        "user_id": user_id,
                        "policy_id": policy_id,
                        "original_content": original_content[:500],  # 截断长文本
                        "result": result,
                        "risk_score": risk_score,
                        "violation_details": str(violation_details)
                    }
                )
                await session.commit()
        except Exception as e:
            print(f"[SafetyCheckService] Failed to save log: {e}")
