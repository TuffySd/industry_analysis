"""
用户画像 LLM 智能提取器（v2 - 记忆聚合驱动）

基于短期记忆（最近对话）和长期记忆（相关历史）进行聚合分析，
由 LLM 结构化提取用户画像字段。完全替代规则匹配方案。
"""
import json
import time
import logging
import re
import os
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def build_memory_llm_client(api_key: str, base_url: str):
    """构造记忆链路 LLM 客户端：把 api_key 原样写入 Authorization 头，绕过 OpenAI SDK
    固定的 `Bearer {api_key}` 自动前缀。

    .env 写什么就发什么——在 .env 里写 `Bearer sk-...` 就发 Bearer，写原始 token
    就不带 Bearer。default_headers 的优先级高于 SDK 自动生成的鉴权头，会将其覆盖。
    与 one_agent.py 的 default_headers 约定一致，同一份代码即可适配不同网关。
    """
    from openai import AsyncOpenAI
    return AsyncOpenAI(
        api_key=api_key or "EMPTY",            # 仅占位，避免 SDK 在空 key 时抛错；鉴权以下方头为准
        base_url=base_url,
        default_headers={"Authorization": api_key},
    )


# 消息最小长度
_MIN_MESSAGE_LENGTH = 3


class ProfileLLMExtractor:
    """使用 LLM + 记忆聚合从用户对话中智能提取画像字段"""

    # 单次抽取最大输出 token：覆盖思考型模型（Qwen3 等）reasoning + final 的总量
    _MAX_TOKENS = 2048

    def __init__(self, api_key: str, base_url: str, model: str = "qwen-turbo"):
        """
        初始化 LLM 提取器

        Args:
            api_key: LLM API Key
            base_url: LLM API Base URL
            model: 使用的模型名称（推荐轻量模型降低成本）
        """
        self._client = build_memory_llm_client(api_key, base_url)
        self._model = model
        self._last_extract_time: Dict[str, float] = {}  # user_id -> 上次提取时间戳
        self._schema = self._load_schema()
        # 抽取冷却（秒）：同一用户两次 LLM 抽取的最小间隔，从 .env 读取（PROFILE_EXTRACT_COOLDOWN_SECONDS）
        try:
            from src.app.config import settings
        except ImportError:
            from app.config import settings
        self._cooldown_seconds = settings.PROFILE_EXTRACT_COOLDOWN_SECONDS

    @staticmethod
    def _load_schema() -> dict:
        """加载 profile_schema.json"""
        schema_path = os.path.join(
            os.path.dirname(__file__), "..", "config", "profile_schema.json"
        )
        try:
            with open(schema_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Failed to load profile schema: {e}")
            return {}

    def should_extract(self, message: str, user_id: str = "") -> bool:
        """
        判断是否需要 LLM 提取
        
        简化触发条件：
        1. 消息长度 >= 10 字符
        2. 同一用户 2 分钟冷却期
        
        Args:
            message: 用户消息
            user_id: 用户ID（用于频率限制）
            
        Returns:
            是否应触发 LLM 提取
        """
        # 条件1：消息过短
        if len(message) < _MIN_MESSAGE_LENGTH:
            return False

        # 条件2：频率限制
        if user_id:
            last_time = self._last_extract_time.get(user_id, 0)
            if time.time() - last_time < self._cooldown_seconds:
                return False

        return True

    async def extract(
        self,
        message: str,
        current_profile: Dict[str, Any],
        stm_context: List[Dict[str, Any]],
        ltm_context: List[str],
        user_id: str = ""
    ) -> Optional[Dict[str, Any]]:
        """
        调用 LLM 结构化提取画像字段（基于记忆聚合）
        
        Args:
            message: 当前用户消息
            current_profile: 当前画像数据
            stm_context: 短期记忆上下文 [{"role": "user/assistant", "content": "..."}]
            ltm_context: 长期记忆相关内容 ["记忆1内容", "记忆2内容", ...]
            user_id: 用户ID（用于频率限制记录）
            
        Returns:
            提取到的字段字典 {field_path: value}，无提取结果时返回 None
        """
        try:
            prompt = self._build_extraction_prompt(
                message, current_profile, stm_context, ltm_context
            )
            
            response = await self._client.chat.completions.create(
                model=self._model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
                max_tokens=self._MAX_TOKENS,
                extra_body={
                    "enable_thinking": False
                }
            )
            
            content = response.choices[0].message.content
            if not content:
                return None
            
            # 解析 JSON 结果
            result = self._parse_extraction_result(content)
            
            # 记录提取时间
            if user_id and result:
                self._last_extract_time[user_id] = time.time()
            
            if result:
                logger.info(
                    f"LLM extracted profile fields for user {user_id}: {list(result.keys())}"
                )
            
            return result
            
        except Exception as e:
            logger.warning(f"LLM profile extraction failed: {e}")
            return None

    def _build_extraction_prompt(
        self,
        message: str,
        current_profile: Dict[str, Any],
        stm_context: List[Dict[str, Any]],
        ltm_context: List[str]
    ) -> str:
        """构建 LLM 提取 Prompt（含记忆聚合上下文）"""
        # 从 schema 获取字段定义
        profile_fields = self._schema.get("profile_fields", {})
        
        # 构建字段说明
        field_descriptions = []
        for group_key, group_def in profile_fields.items():
            group_label = group_def.get("label", group_key)
            fields = group_def.get("fields", {})
            for field_key, field_def in fields.items():
                field_path = f"{group_key}.{field_key}"
                label = field_def.get("label", field_key)
                field_type = field_def.get("type", "string")
                field_descriptions.append(f"  - {field_path} ({label}, 类型:{field_type})")
        
        fields_text = "\n".join(field_descriptions)
        
        # 构建当前画像摘要(显式 / 候选 分段展示),仅供 LLM 理解上下文。
        # 显式区:用户已主动设置的"主画像值"(写入层保证不被 LLM 覆盖)。
        # 候选区:LLM 历史抽取的高频观察。两段都不应被当作本轮新信号重新输出
        # (见下方"抽取规则:只反映用户当前消息")。
        explicit_lines: list = []
        candidate_lines: list = []
        # 同 package import,失败属于配置/部署问题,让异常向上抛便于发现。
        from src.intent.memory.user_profile import (
            SIMPLE_LAYERED_KEY_EXPLICIT,
            SIMPLE_LAYERED_KEY_CANDIDATES,
            COMPLEX_ENTRY_FLAG_EXPLICIT,
            to_layered_simple,
            to_layered_complex,
        )

        for group_key, group_data in (current_profile or {}).items():
            if not isinstance(group_data, dict):
                continue
            group_def = profile_fields.get(group_key, {}) if isinstance(profile_fields, dict) else {}
            field_defs = group_def.get("fields", {}) if isinstance(group_def, dict) else {}
            for k, v in group_data.items():
                if not v:
                    continue
                storage = field_defs.get(k, {}).get("storage", "simple_meta")
                path = f"{group_key}.{k}"
                if storage == "complex_array_meta":
                    layered = to_layered_complex(v)
                    explicit_items = [
                        e.get("value", {}) for e in layered
                        if e.get(COMPLEX_ENTRY_FLAG_EXPLICIT) and isinstance(e.get("value"), dict)
                    ]
                    candidate_items = [
                        f"{(e.get('value') or {}).get('name', '')}({e.get('count', 1)}次)"
                        for e in layered
                        if not e.get(COMPLEX_ENTRY_FLAG_EXPLICIT)
                    ]
                    if explicit_items:
                        explicit_lines.append(f"  {path}: {explicit_items}")
                    if candidate_items:
                        candidate_lines.append(f"  {path}: [{', '.join(candidate_items[:5])}]")
                else:
                    layered = to_layered_simple(v)
                    explicit = layered.get(SIMPLE_LAYERED_KEY_EXPLICIT)
                    cands = layered.get(SIMPLE_LAYERED_KEY_CANDIDATES) or []
                    if isinstance(explicit, dict) and explicit.get("value") not in (None, ""):
                        explicit_lines.append(f"  {path}: {explicit['value']}")
                    if cands:
                        sorted_cands = sorted(cands, key=lambda x: x.get("count", 0), reverse=True)[:5]
                        items = [f"{c.get('value')}({c.get('count', 1)}次)" for c in sorted_cands if c.get("value")]
                        if items:
                            candidate_lines.append(f"  {path}: [{', '.join(items)}]")

        profile_summary_parts = []
        if explicit_lines:
            profile_summary_parts.append("[已确认 - 用户主动设置, 禁止覆盖]\n" + "\n".join(explicit_lines))
        if candidate_lines:
            profile_summary_parts.append("[观察候选 - 仅供参考, 不是用户当前偏好]\n" + "\n".join(candidate_lines))
        profile_summary = "\n".join(profile_summary_parts) if profile_summary_parts else "  （暂无画像数据）"
        
        # 构建短期记忆上下文（最近对话）
        stm_text = ""
        if stm_context:
            stm_lines = []
            for msg in stm_context[-10:]:  # 最多10条
                role = msg.get("role", "unknown")
                content = msg.get("content", "")
                if content:
                    # 截断过长消息
                    if len(content) > 200:
                        content = content[:200] + "..."
                    role_label = "用户" if role == "user" else "助手"
                    stm_lines.append(f"  [{role_label}] {content}")
            stm_text = "\n".join(stm_lines) if stm_lines else "  （无近期对话）"
        else:
            stm_text = "  （无近期对话）"
        
        # 构建长期记忆上下文
        ltm_text = ""
        if ltm_context:
            ltm_lines = []
            for i, mem in enumerate(ltm_context[:5], 1):  # 最多5条
                if len(mem) > 300:
                    mem = mem[:300] + "..."
                ltm_lines.append(f"  {i}. {mem}")
            ltm_text = "\n".join(ltm_lines)
        else:
            ltm_text = "  （无相关历史记忆）"

        prompt = f"""你是一个用户画像分析助手。基于用户的对话历史和相关记忆，分析并提取用户的偏好和习惯。

## 可用字段
{fields_text}

## 用户当前画像
{profile_summary}

## 最近对话记录（短期记忆）
{stm_text}

## 相关历史记忆（长期记忆）
{ltm_text}

## 当前用户消息
"{message}"

## 输出要求
1. 综合分析当前消息、对话历史和长期记忆，提取用户的个人信息、偏好和习惯
2. 数组字段返回本次识别到的值列表（系统会自动处理计数和频率统计）
3. 返回JSON格式："field_path": "value_or_array"
4. 如果没有可提取的信息，返回空对象 {{}}
5. 不要猜测，仅提取有明确依据的信息
6. 字段路径使用点分格式，如 "basic_info.department"

## 抽取规则:只反映用户当前消息
- 只抽取**用户当前消息**中明确表达的偏好/信息。当前消息**没提到**的字段一律留空,不要臆测。
- 用户当前消息**明确说出**某偏好时(如"申请本周信息园的晚餐"里的"信息园"),应当正常抽取该字段——
  哪怕"已确认"段落里已有不同的值。系统会把你抽到的值累加进**候选频率池**,并保证**不会覆盖**用户
  主动确认的设置(改"已确认"值只能由用户走画像修改工具完成,不归你管)。
- "已确认""观察候选"两段仅供你理解上下文。**不要**把这两段里的旧值当作本轮新信号重新输出——
  你的输出只应来自**用户当前消息**里真实出现的内容,否则会污染频率统计。

## 代理人字段抽取指引
用户在**请假**场景表达"让 XX 代我/给我代理/代理人是 XX"等含义,把人员标识抽到 `leave_preference.preferred_agent`;**优先抽工号(纯数字),仅出现姓名时可暂存姓名**。注意:就餐场景的审批人不入画像(由 ESF 接口直接返回 candidates 决定),不要抽。

## 就餐地点字段抽取指引
dining_preference.preferred_location 必须是**具体就餐点/食堂名**(如"信息园"/"浦银中心C栋"),**不要抽城市名**(用户说"我在上海办公"不应该写到这里)。

请直接返回JSON，不要添加任何解释："""

        return prompt

    def _parse_extraction_result(self, content: str) -> Optional[Dict[str, Any]]:
        """解析 LLM 返回的 JSON 结果"""
        try:
            # 尝试直接解析
            result = json.loads(content)
            if isinstance(result, dict):
                return {k: v for k, v in result.items() if v is not None and v != "" and v != []} or None
        except json.JSONDecodeError:
            pass
        
        # 尝试从 markdown code block 中提取
        match = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', content, re.DOTALL)
        if match:
            try:
                result = json.loads(match.group(1))
                if isinstance(result, dict):
                    return {k: v for k, v in result.items() if v is not None and v != "" and v != []} or None
            except json.JSONDecodeError:
                pass
        
        # 尝试提取 JSON 对象
        match = re.search(r'\{[^{}]*\}', content, re.DOTALL)
        if match:
            try:
                result = json.loads(match.group(0))
                if isinstance(result, dict):
                    return {k: v for k, v in result.items() if v is not None and v != "" and v != []} or None
            except json.JSONDecodeError:
                pass
        
        logger.warning(f"Failed to parse LLM extraction result: {content[:200]}")
        return None
