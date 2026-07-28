"""
用户画像查看工具

允许用户通过自然语言查看自己的画像信息，封装为 ReActAgent 可调用的本地工具。
工具无入参，调用一次返回当前用户全部非空画像字段（按 group 分类，按 schema 顺序）。
"""
import logging
from typing import Any, Dict, Optional

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock

logger = logging.getLogger(__name__)

# 跳过的系统维护型 group（用户无需查看；apply_explicit_updates 也禁止修改）
_HIDDEN_GROUPS = {"behavior_trace"}


class ProfileViewTool:
    """当用户明确要求查看自己的个人偏好或画像信息时使用此工具

    与 ProfileUpdateTool 同款 memory_manager 注入模式：注册期闭包带入 user_id /
    session_id；execute 期通过 MemoryService 精确取本请求 manager，避免多用户混淆。
    工具无参数，永远返回当前用户的全部非空 simple_meta / complex_array_meta 字段。
    """

    name = "view_user_profile"
    description = (
        "当用户明确要求查看 / 查询自己的个人偏好、常用设置或画像信息时调用此工具。"
        "例如：「我的偏好就餐地点是什么」「查一下我的常用代理人」「看看我的画像」。"
        "工具无需任何参数，会返回当前用户全部已记录的画像字段（按分类列出）。"
    )

    parameters = {
        "type": "object",
        "properties": {},
        "required": [],
    }

    def __init__(
        self,
        memory_manager=None,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
    ):
        """初始化工具

        Args:
            memory_manager: MemoryManager 实例（优先使用；若为 None 则用 user_id+session_id 现取）
            user_id: 用户 ID，用于在 execute 期间从 MemoryService 精确拿 manager
            session_id: 会话 ID，用于在 execute 期间从 MemoryService 精确拿 manager
        """
        self._memory_manager = memory_manager
        self._user_id = user_id
        self._session_id = session_id

    async def _resolve_memory_manager(self):
        """精确获取本请求的 memory_manager：优先用构造期注入的，其次按 (user_id, session_id) 现取。"""
        if self._memory_manager is not None:
            return self._memory_manager
        if not self._user_id or not self._session_id:
            logger.warning("ProfileViewTool: 缺少 user_id / session_id，无法精确定位 memory_manager")
            return None
        try:
            from src.intent.memory_service import get_memory_service
            service = await get_memory_service()
            mgr = await service.get_memory_manager(self._user_id, self._session_id)
            self._memory_manager = mgr
            return mgr
        except Exception as e:
            logger.warning("ProfileViewTool: 从 MemoryService 获取 memory_manager 失败: %s", e)
        return None

    async def execute(self, **kwargs) -> ToolResponse:
        """执行画像查看

        流程：
        1. 拿 memory_manager → user_profile（与 update 工具相同的延迟解析模式）
        2. 加载 profile_schema 后按 group 顺序遍历，跳过 _HIDDEN_GROUPS
        3. 每个字段用 _format_display 统一渲染（兼容 simple_meta dict / complex_array_meta / legacy）
        4. 拼接为中文友好文本返回；无任何字段时给出"暂未记录"提示

        Returns:
            ToolResponse 包含一个 TextBlock，文本按 group 分段列出非空字段
        """
        memory_manager = await self._resolve_memory_manager()
        if memory_manager is None:
            logger.warning("ProfileViewTool: memory_manager 未初始化")
            return ToolResponse(
                content=[
                    TextBlock(
                        type="text",
                        text="抱歉，画像查看服务暂时不可用（记忆管理器未初始化），请稍后再试。",
                    )
                ]
            )

        user_profile = getattr(memory_manager, "user_profile", None)
        if user_profile is None:
            logger.warning("ProfileViewTool: memory_manager 中不存在 user_profile")
            return ToolResponse(
                content=[
                    TextBlock(
                        type="text",
                        text="抱歉，画像查看服务暂时不可用（用户画像未加载），请稍后再试。",
                    )
                ]
            )

        try:
            from src.intent.memory.user_profile import _load_profile_schema
        except ImportError:
            from intent.memory.user_profile import _load_profile_schema

        schema = _load_profile_schema()
        profile_fields = schema.get("profile_fields", {})
        try:
            from src.app.config import settings
        except ImportError:
            from app.config import settings
        min_count_for_hint = settings.PROFILE_CANDIDATE_MIN_COUNT

        sections: list = []
        candidate_hints: list = []  # [(field_label, candidates_above_explicit)]
        for group_key, group_def in profile_fields.items():
            if group_key in _HIDDEN_GROUPS:
                continue
            group_label = group_def.get("label", group_key)
            fields = group_def.get("fields", {})
            group_lines: list = []
            for field_key, field_def in fields.items():
                field_path = f"{group_key}.{field_key}"
                raw = user_profile.get_field_value(field_path)
                display = _format_display(raw, field_def)
                if not display:
                    continue
                label = field_def.get("label", field_key)
                group_lines.append(f"  - {label}: {display}")
                # 收集候选提示:仅 simple_meta 字段在 explicit 已存在时才提示替换
                if field_def.get("storage", "simple_meta") == "simple_meta":
                    candidates_above = user_profile.list_candidates_above_explicit(
                        field_path, min_count=min_count_for_hint
                    )
                    if candidates_above and user_profile.get_explicit_value(field_path) is not None:
                        candidate_hints.append((label, field_path, candidates_above[0]))
            if group_lines:
                sections.append(f"【{group_label}】\n" + "\n".join(group_lines))

        if not sections:
            text = (
                "您当前还没有任何画像记录。\n"
                "可以告诉我您的偏好，例如「我的偏好就餐地点是浦银中心C栋」，我会为您记录下来。"
            )
        else:
            text = (
                "以下是您当前的画像信息：\n\n"
                + "\n\n".join(sections)
            )
            if candidate_hints:
                hint_lines = []
                for label, _path, top_cand in candidate_hints:
                    v = top_cand.get("value")
                    c = top_cand.get("count", 1)
                    hint_lines.append(
                        f"  - 「{label}」: 我观察到您最近 {c} 次提到「{v}」。"
                        f"如果想把「{label}」改成「{v}」，回复「把{label}改为{v}」即可，我会帮您更新。"
                    )
                text += (
                    "\n\n[基于近期对话的建议]\n"
                    + "\n".join(hint_lines)
                )
            text += "\n\n如需修改任何一项，请直接告诉我，例如「把偏好就餐地点改为浦银中心C栋」。"

        logger.info(
            "ProfileViewTool: 返回画像概览, user_id=%s, sections=%d",
            getattr(user_profile, "user_id", "unknown"),
            len(sections),
        )

        return ToolResponse(content=[TextBlock(type="text", text=text)])


# ===== 辅助函数 =====


def _format_display(value: Any, field_def: Dict[str, Any]) -> str:
    """把存储层的字段值渲染为人类可读字符串。

    新双层结构(2026-05 起):
    - simple_meta: {explicit, candidates}
        · explicit 存在 → "<value>（已确认）"
        · explicit 缺失 + candidates → "<top.value>（候选，N次未确认）"
        · 都没有 → ""
    - complex_array_meta: [{value:{...}, is_explicit, count, ...}]
        · 列出 explicit entries(顿号连接),候选 entries 以"+ 候选 N 项"末尾标注
    Legacy 旧形态由 to_layered_* 在显示层做归一,这里只关心新结构。
    """
    if value is None:
        return ""

    try:
        from src.intent.memory.user_profile import (
            SIMPLE_LAYERED_KEY_EXPLICIT,
            SIMPLE_LAYERED_KEY_CANDIDATES,
            COMPLEX_ENTRY_FLAG_EXPLICIT,
            to_layered_simple,
            to_layered_complex,
        )
    except ImportError:
        from intent.memory.user_profile import (
            SIMPLE_LAYERED_KEY_EXPLICIT,
            SIMPLE_LAYERED_KEY_CANDIDATES,
            COMPLEX_ENTRY_FLAG_EXPLICIT,
            to_layered_simple,
            to_layered_complex,
        )

    storage = field_def.get("storage", "simple_meta")

    if storage == "complex_array_meta":
        layered = to_layered_complex(value)
        if not layered:
            return ""
        primary_key = field_def.get("primary_key", "name")
        explicit_names = []
        candidate_count = 0
        for entry in layered:
            inner = entry.get("value", {})
            if not isinstance(inner, dict):
                continue
            name = inner.get(primary_key)
            if name is None or not str(name).strip():
                continue
            if entry.get(COMPLEX_ENTRY_FLAG_EXPLICIT):
                explicit_names.append(str(name).strip())
            else:
                candidate_count += 1
        if not explicit_names and candidate_count == 0:
            return ""
        if explicit_names and candidate_count > 0:
            return f"{'、'.join(explicit_names)}（已确认） + 候选 {candidate_count} 项"
        if explicit_names:
            return f"{'、'.join(explicit_names)}（已确认）"
        return f"候选 {candidate_count} 项（未确认）"

    # simple_meta
    layered = to_layered_simple(value)
    explicit = layered.get(SIMPLE_LAYERED_KEY_EXPLICIT)
    cands = layered.get(SIMPLE_LAYERED_KEY_CANDIDATES) or []
    if isinstance(explicit, dict) and explicit.get("value") not in (None, ""):
        return f"{explicit['value']}（已确认）"
    if cands:
        top = max(cands, key=lambda x: x.get("count", 0) if isinstance(x, dict) else 0)
        v = top.get("value") if isinstance(top, dict) else None
        if v in (None, ""):
            return ""
        c = top.get("count", 1)
        return f"{v}（候选，{c}次未确认）"
    return ""


def register_tools(
    toolkit,
    memory_manager=None,
    user_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> None:
    """标准注册入口，由 registry 包装层调用。"""
    register_profile_view_tool(
        toolkit,
        memory_manager=memory_manager,
        user_id=user_id,
        session_id=session_id,
    )


def register_profile_view_tool(
    toolkit,
    memory_manager=None,
    user_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> None:
    """注册画像查看工具到 Toolkit

    Args:
        toolkit: AgentScope Toolkit 实例
        memory_manager: MemoryManager 实例（可选；推荐传入精确的本请求 manager）
        user_id / session_id: 当 memory_manager 为 None 时，execute 期间据此从 MemoryService 精确拿 manager
    """
    tool = ProfileViewTool(
        memory_manager=memory_manager,
        user_id=user_id,
        session_id=session_id,
    )
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=ProfileViewTool.name,
        func_description=ProfileViewTool.description,
    )
    print(f"   [profile_view] registered tool: {ProfileViewTool.name}")
