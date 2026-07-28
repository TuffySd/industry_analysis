"""
用户画像主动更新工具

允许用户通过自然语言修改自己的画像信息，封装为 ReActAgent 可调用的本地工具。
"""
import logging
from typing import Any, Dict, Optional

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock

logger = logging.getLogger(__name__)


class ProfileUpdateTool:
    """当用户明确要求修改自己的个人偏好或画像信息时使用此工具

    memory_manager 通过注册期闭包注入：每次 stream_reply 构造工具时根据当前
    (user_id, session_id) 从 MemoryService 拿到对应的 manager，写入实例字段；
    execute() 直接消费即可，避免按 next(iter(...)) 取错用户的隐患。
    """

    name = "update_user_profile"
    description = (
        "当用户明确要求修改自己的个人偏好、常用设置或画像信息时调用此工具。"
        "例如：修改就餐地点偏好、更新常用会议室、变更办公地点等。"
    )

    parameters = {
        "type": "object",
        "properties": {
            "user_request": {
                "type": "string",
                "description": "用户关于修改画像的原始请求文本",
            }
        },
        "required": ["user_request"],
    }

    def __init__(
        self,
        memory_manager=None,
        llm_client=None,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
    ):
        """初始化工具

        Args:
            memory_manager: MemoryManager 实例（优先使用；若为 None 则用 user_id+session_id 现取）
            llm_client: LLM 客户端（可选，不传则自动创建）
            user_id: 用户 ID，用于在 execute 期间从 MemoryService 精确拿 manager
            session_id: 会话 ID，用于在 execute 期间从 MemoryService 精确拿 manager
        """
        self._memory_manager = memory_manager
        self._llm_client = llm_client
        self._user_id = user_id
        self._session_id = session_id

    async def _resolve_memory_manager(self):
        """精确获取本请求的 memory_manager：优先用构造期注入的，其次按 (user_id, session_id) 现取。"""
        if self._memory_manager is not None:
            return self._memory_manager
        if not self._user_id or not self._session_id:
            logger.warning("ProfileUpdateTool: 缺少 user_id / session_id，无法精确定位 memory_manager")
            return None
        try:
            from src.intent.memory_service import get_memory_service
            service = await get_memory_service()
            mgr = await service.get_memory_manager(self._user_id, self._session_id)
            self._memory_manager = mgr
            return mgr
        except Exception as e:
            logger.warning("ProfileUpdateTool: 从 MemoryService 获取 memory_manager 失败: %s", e)
        return None

    async def execute(self, user_request: str, **kwargs) -> ToolResponse:
        """执行画像更新

        流程：
        1. 检查 memory_manager 是否已初始化
        2. 从 memory_manager 获取当前画像数据
        3. 创建 ProfileUpdateParser 实例并解析用户请求
        4. 如果有校验错误，返回错误提示
        5. 如果有合法更新，调用 user_profile.apply_explicit_updates 写入
        6. 构造友好的确认消息返回

        Args:
            user_request: 用户关于修改画像的原始请求文本

        Returns:
            ToolResponse 包含操作结果的中文友好提示
        """
        # --- 延迟获取 memory_manager（支持 _load_local_tools 自动注册，无需构造时传入） ---
        memory_manager = await self._resolve_memory_manager()

        # --- 前置检查 ---
        if memory_manager is None:
            logger.warning("ProfileUpdateTool: memory_manager 未初始化")
            return ToolResponse(
                content=[
                    TextBlock(
                        type="text",
                        text="抱歉，画像更新服务暂时不可用（记忆管理器未初始化），请稍后再试。",
                    )
                ]
            )

        user_profile = getattr(memory_manager, "user_profile", None)
        if user_profile is None:
            logger.warning("ProfileUpdateTool: memory_manager 中不存在 user_profile")
            return ToolResponse(
                content=[
                    TextBlock(
                        type="text",
                        text="抱歉，画像更新服务暂时不可用（用户画像未加载），请稍后再试。",
                    )
                ]
            )

        # --- 延迟创建 LLM 客户端（无需构造时传入） ---
        if self._llm_client is None:
            self._llm_client = _create_llm_client()
        if self._llm_client is None:
            logger.warning("ProfileUpdateTool: llm_client 未初始化")
            return ToolResponse(
                content=[
                    TextBlock(
                        type="text",
                        text="抱歉，画像解析服务暂时不可用（LLM 客户端未初始化），请稍后再试。",
                    )
                ]
            )

        # --- 延迟导入，避免循环依赖 ---
        try:
            from src.intent.memory.profile_update_parser import ProfileUpdateParser
        except ImportError:
            from intent.memory.profile_update_parser import ProfileUpdateParser

        # --- 解析用户请求 ---
        try:
            parser = ProfileUpdateParser(llm_client=self._llm_client)
            current_profile = user_profile.profile_data
            result = await parser.parse(user_request, current_profile)
        except Exception as e:
            logger.error(
                "ProfileUpdateTool: 解析用户请求失败, user_id=%s, error=%s",
                getattr(user_profile, "user_id", "unknown"),
                e,
            )
            return ToolResponse(
                content=[
                    TextBlock(
                        type="text",
                        text=f"抱歉，解析您的修改请求时发生错误，请重新描述或稍后再试。",
                    )
                ]
            )

        # --- 仅有错误，没有合法更新 ---
        if not result.updates and result.errors:
            error_lines = "\n".join(f"- {e}" for e in result.errors)
            logger.info(
                "ProfileUpdateTool: 解析结果无合法更新, user_id=%s, errors=%s",
                getattr(user_profile, "user_id", "unknown"),
                result.errors,
            )
            return ToolResponse(
                content=[
                    TextBlock(
                        type="text",
                        text=(
                            f"抱歉，无法完成以下修改：\n{error_lines}\n\n"
                            "请确认字段是否正确后重试，或换一种方式描述您的需求。"
                        ),
                    )
                ]
            )

        # --- 没有识别到任何更新意图 ---
        if not result.updates and not result.errors:
            logger.info(
                "ProfileUpdateTool: 未识别到画像更新意图, user_id=%s, request=%r",
                getattr(user_profile, "user_id", "unknown"),
                user_request,
            )
            return ToolResponse(
                content=[
                    TextBlock(
                        type="text",
                        text=(
                            "未能识别到需要修改的画像字段。\n"
                            "请尝试更具体地描述，例如：\u201c将我的偏好就餐地点改为浦银中心C栋\u201d。"
                        ),
                    )
                ]
            )

        # --- 应用合法更新 ---
        try:
            apply_result = await user_profile.apply_explicit_updates(result.updates)
        except Exception as e:
            logger.error(
                "ProfileUpdateTool: 应用画像更新失败, user_id=%s, error=%s",
                getattr(user_profile, "user_id", "unknown"),
                e,
            )
            return ToolResponse(
                content=[
                    TextBlock(
                        type="text",
                        text=f"抱歉，保存画像信息时发生错误，请稍后再试。",
                    )
                ]
            )

        success_items = apply_result.get("success", [])
        failed_items = apply_result.get("failed", [])

        logger.info(
            "ProfileUpdateTool: 画像更新完成, user_id=%s, success=%d, failed=%d, parse_errors=%d",
            getattr(user_profile, "user_id", "unknown"),
            len(success_items),
            len(failed_items),
            len(result.errors),
        )

        # --- 构造返回消息 ---
        return ToolResponse(
            content=[
                TextBlock(
                    type="text",
                    text=_build_response_message(
                        success_items=success_items,
                        failed_items=failed_items,
                        parse_errors=result.errors,
                        updates=result.updates,
                    ),
                )
            ]
        )


# ===== 辅助函数 =====

def _build_response_message(
    success_items: list,
    failed_items: list,
    parse_errors: list,
    updates: list,
) -> str:
    """构造用户友好的中文确认消息

    Args:
        success_items: apply_explicit_updates 返回的成功列表
        failed_items: apply_explicit_updates 返回的失败列表
        parse_errors: ProfileUpdateParser 的校验错误列表
        updates: 通过校验的更新列表（含 reason）

    Returns:
        用户可读的中文结果消息
    """
    # 构建 field_path -> reason 映射（用于提示原因）
    reason_map: Dict[str, str] = {
        u.get("field_path", ""): u.get("reason", "")
        for u in updates
    }

    parts = []

    # 成功部分
    if success_items:
        lines = []
        for item in success_items:
            field_path = item.get("field_path", "")
            new_value = item.get("new_value", "")
            # 从字段路径提取可读名称（取最后一个 . 后的部分）
            field_label = field_path.split(".")[-1] if field_path else field_path
            lines.append(f"- {field_label}: {new_value}")
        parts.append("已成功更新您的画像信息：\n" + "\n".join(lines))

    # 写入失败部分（apply 阶段）
    if failed_items:
        lines = [f"- {item.get('field_path', '未知字段')}: {item.get('error', '未知错误')}" for item in failed_items]
        parts.append("以下字段更新失败：\n" + "\n".join(lines))

    # 解析校验错误部分
    if parse_errors:
        lines = [f"- {e}" for e in parse_errors]
        parts.append("以下修改请求无法识别或不合法：\n" + "\n".join(lines))

    if not parts:
        return "画像更新已处理，但未发生任何变更。"

    message = "\n\n".join(parts)

    # 末尾友好提示
    if success_items:
        message += "\n\n如有误请告知我修改。"

    return message


def register_tools(
    toolkit,
    memory_manager=None,
    llm_client=None,
    user_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> None:
    """标准注册入口，由 registry 包装层调用。

    所有参数都是可选；缺失时 execute() 会按 (user_id, session_id) 从 MemoryService 现取 manager，
    LLM 客户端由 _create_llm_client() 现创建。

    Args:
        toolkit: AgentScope Toolkit 实例
        memory_manager: 本请求的 MemoryManager 实例（可选）
        llm_client: LLM 客户端实例（可选）
        user_id / session_id: 本请求的标识，用于 execute 期间精确定位 manager
    """
    register_profile_update_tool(
        toolkit,
        memory_manager=memory_manager,
        llm_client=llm_client,
        user_id=user_id,
        session_id=session_id,
    )


def _create_llm_client():
    """创建 LLM 客户端（与 ProfileLLMExtractor 同源约定：原样透传 .env 的 Authorization，绕过 OpenAI SDK 的自动 Bearer）"""
    try:
        from src.app.config import settings
        from src.intent.memory.profile_llm_extractor import build_memory_llm_client
        return build_memory_llm_client(
            (settings.DASHSCOPE_API_KEY or "").strip(),
            settings.DASHSCOPE_BASE_URL,
        )
    except Exception as e:
        logger.warning("创建 LLM 客户端失败: %s", e)
        return None


def register_profile_update_tool(
    toolkit,
    memory_manager=None,
    llm_client=None,
    user_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> None:
    """注册画像更新工具到 Toolkit

    Args:
        toolkit: AgentScope Toolkit 实例
        memory_manager: MemoryManager 实例（可选；推荐传入精确的本请求 manager）
        llm_client: LLM 客户端实例（可选，不传则自动创建）
        user_id / session_id: 当 memory_manager 为 None 时，execute 期间据此从 MemoryService 精确拿 manager
    """
    tool = ProfileUpdateTool(
        memory_manager=memory_manager,
        llm_client=llm_client,
        user_id=user_id,
        session_id=session_id,
    )
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=ProfileUpdateTool.name,
        func_description=ProfileUpdateTool.description,
    )
    print(f"   🧠 用户画像更新工具: {ProfileUpdateTool.name} ✓")
