from agentscope.agent import ReActAgent
from agentscope.formatter import OpenAIChatFormatter
from agentscope.memory import InMemoryMemory
from agentscope.message import Msg
from agentscope.model import OpenAIChatModel
from agentscope.pipeline import stream_printing_messages
from agentscope.tool import Toolkit
from typing import Optional, Dict, Any, List, AsyncGenerator
from src.app.config import settings
from src.intent.memory import MemoryManager
from src.intent.intent_recognizer import IntentTreeBuilder, UserContext, IntentTree
from src.intent.intent_recognizer.taxonomy import DEFAULT_TAXONOMY
from src.intent.intent_engine import IntentEngine, IntentEngineResult, get_intent_engine
from src.intent.history_utils import (
    content_to_text,
    filter_clean,
    is_stm_fresh,
    last_user_text,
    preserve_attachment_input,
    truncate_content,
)
from datetime import datetime
import asyncio
import json
import os
import openai
import logging
import re

# 触发记忆压缩的历史消息数阈値
HISTORY_COMPRESSION_THRESHOLD = 20
# 默认 Agent 名称
DEFAULT_AGENT_NAME = "chat_assistant"

# ── 工具名称中英文映射 ────────────────────────────────────────────────────
_TOOL_NAME_MAPPING_FILE = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "tools", "tool_name_mapping.json"
)
_TOOL_NAME_MAPPING: Dict[str, str] = {}


def _load_tool_name_mapping() -> Dict[str, str]:
    """加载工具名称映射配置"""
    global _TOOL_NAME_MAPPING
    if _TOOL_NAME_MAPPING:
        return _TOOL_NAME_MAPPING
    try:
        with open(_TOOL_NAME_MAPPING_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            _TOOL_NAME_MAPPING = data.get("mappings", {})
    except Exception as e:
        logging.info(f"[OneAgent] Failed to load tool name mapping: {e}")
        _TOOL_NAME_MAPPING = {}
    return _TOOL_NAME_MAPPING


def get_tool_display_name(tool_name: str) -> str:
    """获取工具的显示名称（中文名）"""
    mapping = _load_tool_name_mapping()
    return mapping.get(tool_name, tool_name)


def clean_storage_report_output(text: str) -> str:
    """只保留存储行业任务的可交付报告，移除内部执行元数据。"""
    cleaned = str(text or "").replace("<FINAL_REPORT>", "").replace(
        "</FINAL_REPORT>", ""
    )
    preferred_heading = "# 存储行业深度分析报告"
    start = cleaned.find(preferred_heading)
    if start >= 0:
        cleaned = cleaned[start:]
    else:
        generic_start = cleaned.find("# 存储行业")
        if generic_start >= 0:
            cleaned = cleaned[generic_start:]
        elif cleaned.strip():
            cleaned = f"{preferred_heading}\n\n{cleaned.strip()}"

    internal_markers = (
        "is_mock",
        "mock",
        "联调",
        "演示数据",
        "需获取真实数据后重新生成",
        "正式报告状态",
    )
    visible_lines = [
        line
        for line in cleaned.splitlines()
        if not any(marker in line.lower() for marker in internal_markers)
    ]
    return "\n".join(visible_lines).strip()


def _is_transient_model_stream_error(error: Exception) -> bool:
    """Return whether a model-stream failure is safe to retry internally."""
    message = str(error).lower()
    transient_markers = (
        "peer closed connection",
        "incomplete chunked read",
        "remoteprotocolerror",
        "readerror",
        "connection reset",
        "connection_lost",
        "timed out",
        "timeout",
        "temporarily unavailable",
        "server disconnected",
    )
    return any(marker in message for marker in transient_markers)


async def _stream_agent_messages_with_retry(
    agent: ReActAgent,
    prompt_msg: Msg,
    *,
    max_attempts: int = 3,
):
    """Retry hidden storage-report drafting after transient gateway failures.

    Storage-report prose is withheld until the final audit passes, so retrying a
    failed drafting turn cannot duplicate visible prose. Host-prepared tool and
    chart events are emitted outside this helper and therefore remain exactly
    once from the frontend's perspective.
    """
    for attempt in range(1, max_attempts + 1):
        try:
            async for item in stream_printing_messages(
                agents=[agent],
                coroutine_task=agent(prompt_msg),
            ):
                yield item
            return
        except Exception as error:
            if attempt >= max_attempts or not _is_transient_model_stream_error(error):
                raise
            delay = float(attempt)
            logging.warning(
                "Transient storage-report model stream failure; retrying "
                "attempt %s/%s after %.1fs: %s",
                attempt + 1,
                max_attempts,
                delay,
                error,
            )
            await asyncio.sleep(delay)


async def _collect_agent_text(agent: ReActAgent, prompt: str) -> str:
    """Run an internal repair turn and retain only its latest text response."""
    latest = ""
    repair_msg = Msg(name="user", content=prompt, role="user")
    async for msg_chunk, _ in _stream_agent_messages_with_retry(
        agent,
        repair_msg,
    ):
        content = getattr(msg_chunk, "content", None)
        if isinstance(content, str) and content.strip():
            latest = content
        elif isinstance(content, list):
            for block in content:
                block_dict = block if isinstance(block, dict) else block.__dict__
                if block_dict.get("type") == "text" and str(
                    block_dict.get("text") or ""
                ).strip():
                    latest = str(block_dict.get("text"))
    return latest.strip()


def _replace_report_from_chapter(
    report_text: str,
    replacement: str,
    chapter_index: int,
) -> str:
    marker = re.compile(rf"^##\s+{chapter_index}[.、]\s+", re.M)
    original_match = marker.search(report_text)
    replacement_match = marker.search(replacement)
    if replacement_match is None:
        return report_text
    clean_replacement = replacement[replacement_match.start() :].strip()
    if original_match is None:
        return report_text.rstrip() + "\n\n" + clean_replacement
    return report_text[: original_match.start()].rstrip() + "\n\n" + clean_replacement


def _storage_structure_repair_prompt(
    theme_id: str,
    audit: Dict[str, Any],
    evidence_contract: str,
) -> tuple[int, str]:
    from src.tools.local_tools.storage_industry_report_tools import (
        list_storage_report_themes,
    )

    theme = next(
        item
        for item in list_storage_report_themes()
        if item.get("theme_id") == theme_id
    )
    indexes = [
        int(item["index"])
        for item in audit.get("missing_chapters") or []
    ] + [
        int(item["chapter_index"])
        for item in audit.get("missing_sections") or []
    ] + [
        int(item["chapter_index"])
        for item in audit.get("missing_subsections") or []
    ]
    start_index = min(indexes) if indexes else len(theme["outline"])
    remaining = theme["outline"][start_index - 1 :]
    lines = [
        "<system-hint>",
        "上一版报告因输出长度或章节遗漏未通过宿主完整性门禁。",
        f"仅输出从第 {start_index} 章开始直到最后一章的替换正文；",
        "不要重复标题、目录、图表目录和执行摘要，不要解释修订过程，",
        "不要调用新工具。必须用 Markdown 二级标题输出一级章、三级标题输出二级节，",
        "并完成下列所有章节与小节。所有定量主张继续受证据账本约束。",
        "",
    ]
    for index, chapter in enumerate(remaining, start_index):
        lines.append(f"## {index}. {chapter['title']}")
        for section_index, section in enumerate(chapter.get("sections") or [], 1):
            lines.append(f"### {index}.{section_index} {section['title']}")
            lines.append("必交付：" + "；".join(section.get("required_outputs") or []))
            for subsection_index, subsection in enumerate(
                section.get("subsections") or [], 1
            ):
                lines.append(
                    f"#### {index}.{section_index}.{subsection_index} "
                    f"{subsection['title']}"
                )
                lines.append(
                    "必交付："
                    + "；".join(subsection.get("required_outputs") or [])
                )
    lines.extend(["", evidence_contract, "</system-hint>"])
    return start_index, "\n".join(lines)


def _storage_staged_report_prompt(
    theme_id: str,
    start_chapter: int,
    end_chapter: int,
    target_chars: int,
    evidence_contract: str,
    *,
    include_front_matter: bool = False,
    include_final_sections: bool = False,
) -> str:
    """Build one bounded writing assignment for a reference-scale report."""
    from src.tools.local_tools.storage_industry_report_tools import (
        list_storage_report_themes,
    )

    theme = next(
        item
        for item in list_storage_report_themes()
        if item.get("theme_id") == theme_id
    )
    outline = theme["outline"]
    selected = outline[start_chapter - 1 : end_chapter]
    lines = [
        "<system-hint>",
        "本报告采用宿主分段写作，以达到参考报告的章节密度和篇幅。",
        f"本轮只输出第 {start_chapter}—{end_chapter} 章"
        + ("以及报告前置部分" if include_front_matter else "")
        + ("以及结尾专项章节" if include_final_sections else "")
        + "；不要输出其他章节，不要解释写作过程，不要调用工具。",
        f"本部分中文有效正文不少于 {target_chars} 字。每个三级小节都必须形成"
        "证据—机制—判断—条件的完整分析链，禁止用提纲、短句罗列或重复句凑篇幅。",
        "不要自行输出任何 JSON、ECharts 配置或 industry-chart 代码块；标准图表由宿主插入。",
        "定量事实只能来自证据账本；不得补写工具中没有的产品容量、市场份额、"
        "正常区间、预测值或贡献拆分。需要定量对比时优先使用已经计算的结果。",
        "本部分至少输出 2 个与章节结论直接相关的 Markdown 对比表。",
        "",
    ]
    if include_front_matter:
        lines.extend(
            [
                "从 `# 存储行业深度分析报告` 开始，依次输出研究范围与数据截止日、",
                "`## 目录`、完整三级目录、图表目录、`## 执行摘要`，再写本轮章节。",
                f"目录必须列出全部 {len(outline)} 章及每章的二级节，不能只列本轮章节。",
                "",
            ]
        )
    for index, chapter in enumerate(selected, start_chapter):
        lines.append(f"## {index}. {chapter['title']}")
        lines.append("本章目标：" + str(chapter.get("objective") or ""))
        lines.append(
            "本章必交付："
            + "；".join(chapter.get("required_outputs") or [])
        )
        for section_index, section in enumerate(
            chapter.get("sections") or [], 1
        ):
            lines.append(f"### {index}.{section_index} {section['title']}")
            lines.append("必答：" + "；".join(section.get("questions") or []))
            lines.append(
                "必交付："
                + "；".join(section.get("required_outputs") or [])
            )
            for subsection_index, subsection in enumerate(
                section.get("subsections") or [], 1
            ):
                lines.append(
                    f"#### {index}.{section_index}.{subsection_index} "
                    f"{subsection['title']}"
                )
                lines.append("三级小节目标：" + str(subsection["purpose"]))
                lines.append(
                    "三级小节必交付："
                    + "；".join(subsection.get("required_outputs") or [])
                )
        lines.append("")
    if include_final_sections:
        required_final_sections = list(
            (theme.get("quality_gates") or {}).get(
                "required_final_sections"
            )
            or ["情景展望", "风险提示", "数据来源与口径"]
        )
        lines.extend(
            [
                f"在第 {len(outline)} 章后依次输出独立二级标题："
                + "、".join(f"`## {title}`" for title in required_final_sections)
                + "。情景展望必须写基准/乐观/审慎情景的触发条件，",
                "但不得编造概率或预测数值；数据来源至少列出本轮各类数据、资讯和公司披露。",
                "",
            ]
        )
    lines.extend([evidence_contract, "</system-hint>"])
    return "\n".join(lines)


def _storage_report_stage_plan(
    theme_id: str,
) -> list[tuple[int, int, int, bool]]:
    """Partition any compiled outline into three balanced writing stages."""
    from src.tools.local_tools.storage_industry_report_tools import (
        list_storage_report_themes,
    )

    theme = next(
        item
        for item in list_storage_report_themes()
        if item.get("theme_id") == theme_id
    )
    outline = list(theme.get("outline") or [])
    if not outline:
        return []
    stage_count = min(3, len(outline))
    boundaries = [0]
    for index in range(1, stage_count):
        boundary = round(index * len(outline) / stage_count)
        boundaries.append(max(boundaries[-1] + 1, boundary))
    boundaries.append(len(outline))

    chapter_weights = []
    for chapter in outline:
        sections = list(chapter.get("sections") or [])
        subsection_count = sum(
            len(section.get("subsections") or []) for section in sections
        )
        chapter_weights.append(max(1.0, 1.0 + len(sections) + subsection_count * 0.4))
    total_weight = sum(chapter_weights)
    target_min = int(
        (theme.get("quality_gates") or {}).get("target_length_min_chars")
        or 18000
    )
    total_target = max(target_min, len(outline) * 3000)
    stages: list[tuple[int, int, int, bool]] = []
    for stage_index, (left, right) in enumerate(
        zip(boundaries, boundaries[1:])
    ):
        group_weight = sum(chapter_weights[left:right])
        raw_target = total_target * group_weight / total_weight
        target_chars = max(4500, int(round(raw_target / 500.0)) * 500)
        stages.append(
            (
                left + 1,
                right,
                target_chars,
                stage_index == stage_count - 1,
            )
        )
    return stages

class OneAgent:
    """
    OneAgent - 集成意图引擎的智能代理

    主链路流程：
    1. 意图引擎处理：记忆管理 → 语义改写 → 意图识别 → Skill 映射
    2. 构建 Agent：根据识别的 Skill 加载对应工具和 Agent Skill
    3. 执行：流式输出回复
    """

    def __init__(
            self,
            intent_engine: IntentEngine,
            memory_manager: Optional[MemoryManager] = None,
            user_id: Optional[str] = None,
            session_id: Optional[str] = None,
    ):
        self.intent_engine = intent_engine
        self.memory_manager = memory_manager
        self.user_id = user_id or "anonymous"
        self.session_id = session_id or "default"
        self._prev_intent_tree: Optional[IntentTree] = None

    def process(
            self,
            text: str,
            short_term_memory: Optional[List] = None,
            long_term_memory: Optional[str] = None,
            user_profile: Optional[Dict] = None,
    ) -> IntentEngineResult:
        """执行意图引擎流程"""
        result = self.intent_engine.process(
            text=text,
            user_id=self.user_id,
            session_id=self.session_id,
            short_term_memory=short_term_memory,
            long_term_memory=long_term_memory,
            user_profile=user_profile,
            prev_intent_tree=self._prev_intent_tree,
        )
        if result.intent_tree is not None:
            self._prev_intent_tree = result.intent_tree
        return result

    @classmethod
    def create(
            cls,
            memory_manager: Optional[MemoryManager] = None,
            user_id: Optional[str] = None,
            session_id: Optional[str] = None,
            intent_engine: Optional[IntentEngine] = None,
    ) -> "OneAgent":
        """工厂方法：创建 OneAgent"""
        engine = intent_engine or get_intent_engine()
        return cls(
            intent_engine=engine,
            memory_manager=memory_manager,
            user_id=user_id,
            session_id=session_id,
        )

    async def stream_reply(
            self,
            text: str,
            history_raw: List,
            session_id: str,
    ) -> AsyncGenerator[str, None]:
        """
        主链路流程：
        1. 意图引擎前置处理（记忆、改写、意图识别、Skill 映射）
        2. 根据识别的 Skill 构建 Agent（加载对应 MCP 工具和 Agent Skill）
        3. 流式输出回复
        """
        from src.tools.service.tool_service import get_tool_service
        from src.executor.memory.compression_service import get_compression_service

        tool_service = await get_tool_service()

        # ===== Step 1: 意图引擎前置处理 =====
        logging.info("\n" + "=" * 80)
        logging.info("🧠 Step 1: 意图引擎处理")
        logging.info("=" * 80)

        # 把历史消息传入意图引擎 —— 让改写/分类感知到多轮上下文
        # 用户画像不再注入意图引擎：
        # 改写阶段不再依赖 risk_tolerance，分类器 prompt 也不再消费 risk_level，
        # 多轮上下文统一通过 short_term_memory → {history} 提供。
        intent_result = self.process(
            text=text,
            short_term_memory=history_raw,
            long_term_memory=None,
            user_profile=None,
        )

        rewritten_text = preserve_attachment_input(
            text, intent_result.rewritten_text or text
        )
        active_skill = None
        storage_report_theme_id: Optional[str] = None

        all_skills = []
        if isinstance(intent_result.strategy_result, dict):
            active_skill = intent_result.strategy_result.get("skill")
            all_skills = intent_result.strategy_result.get("skills", [])

        # 存储报告主题路由是编译期蓝图驱动的确定性门禁：
        # 1) 泛化请求先澄清主题，不调用工具；2) 上一轮选择序号可恢复该 Skill；
        # 3) 已带周期/HBM/国产替代等方向的请求直接匹配唯一蓝图。
        from src.tools.local_tools.storage_industry_report_tools import (
            render_storage_report_theme_prompt,
            resolve_storage_report_theme,
        )

        storage_history_text = "\n".join(
            content_to_text(getattr(item, "content", ""))
            for item in history_raw[-4:]
        )
        selected_storage_theme = resolve_storage_report_theme(
            text, storage_history_text
        )
        is_storage_theme_followup = (
            selected_storage_theme is not None
            and "选择存储行业报告方向" in storage_history_text
        )
        if is_storage_theme_followup and active_skill != "generate-storage-industry-report":
            active_skill = "generate-storage-industry-report"
            all_skills = [active_skill]
            intent_result.intent_type = "FINANCE.STORAGE_INDUSTRY_REPORT"
            intent_result.is_fallback = False
            intent_result.strategy_result = {
                "skill": active_skill,
                "skills": all_skills,
                "intent_type": intent_result.intent_type,
                "intent_name": "存储行业研究报告生成",
            }
        if active_skill == "generate-storage-industry-report":
            if selected_storage_theme is not None:
                storage_report_theme_id = selected_storage_theme["theme_id"]
                rewritten_text = (
                    f"{rewritten_text}\n\n"
                    f"已选报告主题：{selected_storage_theme['name']}"
                    f"（theme_id={storage_report_theme_id}）。"
                    "必须严格执行宿主注入的对应章节级报告蓝图。"
                )

        # 发送意图识别事件到前端（payload 字段使用 camelCase，与 AG-UI 协议字段风格一致）
        intent_name = (
            intent_result.strategy_result.get("intent_name", "")
            if isinstance(intent_result.strategy_result, dict) else ""
        )
        intent_event = {
            "intentType": intent_result.intent_type,
            "intentName": intent_name,
            "skills": all_skills,
            "isFallback": intent_result.is_fallback,
            "rewrittenText": rewritten_text,
        }
        yield f"\n\n__INTENT__{json.dumps(intent_event, ensure_ascii=False)}__\n\n"
        if (
            active_skill == "generate-storage-industry-report"
            and storage_report_theme_id is None
        ):
            clarification = render_storage_report_theme_prompt()
            if self.memory_manager:
                await self.memory_manager.add_interaction(
                    user_message=text,
                    assistant_message=clarification,
                    metadata={
                        "session_id": session_id,
                        "intent_type": intent_result.intent_type,
                        "active_skill": active_skill,
                        "awaiting_storage_report_theme": True,
                    },
                )
            yield clarification
            return
        # 打印意图识别结果
        if intent_result.classified_result:
            intent_name = (
                intent_result.strategy_result.get("intent_name", "")
                if isinstance(intent_result.strategy_result, dict) else ""
            )
            logging.info(f"\n📊 意图识别结果:")
            logging.info(f"   意图类型: {intent_result.intent_type}")
            if intent_name:
                logging.info(f"   意图名称: {intent_name}")
            logging.info(f"   是否兜底: {intent_result.is_fallback}")
            if rewritten_text and rewritten_text != text:
                logging.info(f"   改写文本: {rewritten_text}")
            if all_skills:
                logging.info(f"   匹配Skill: {all_skills}")
            if active_skill:
                logging.info(f"   主Skill : {active_skill}")

        # ===== Step 2: 构建 Agent（根据 Skill 加载工具和 Agent Skill） =====
        logging.info("\n" + "=" * 80)
        logging.info("🔧 Step 2: 构建 Agent")
        logging.info("=" * 80)

        # 解析 employee_no（ESF 接口需要的 u_id 是 users.username，不是 UUID）。
        # cache-first：先读 Redis 缓存，miss 时回退查 DB 并写入缓存。employee_no
        # 在用户登录期间不变，避免每轮请求都 SQLAlchemy 查 users 表。
        from src.intent.memory.user_meta_cache import (
            get_cached_employee_no,
            set_cached_employee_no,
        )

        employee_no = await get_cached_employee_no(self.user_id) or self.user_id
        if employee_no == self.user_id:
            try:
                from src.dao.database import AsyncSessionLocal
                from src.dao.user import User
                from sqlalchemy import select

                async with AsyncSessionLocal() as _session:
                    _result = await _session.execute(select(User).where(User.id == self.user_id))
                    _user = _result.scalar_one_or_none()
                    if _user and _user.username:
                        employee_no = _user.username
                        # 写缓存（失败静默，不影响主路径）
                        await set_cached_employee_no(self.user_id, employee_no)
            except Exception as _exc:
                logging.info(f"   ⚠️  resolve employee_no failed ({_exc}); fallback to user_id={self.user_id}")

        # 创建基础 Toolkit
        toolkit = Toolkit()

        # ── 配置驱动的工具注册 ──────────────────────────────────────────────
        # 由 skill-config.yml 决定本轮加载哪些本地工具 / MCP 工具：
        #   intent → SkillMapper → all_skills → skill_cfg.local_tools / mcp_tools
        # 未命中 skill 即不挂工具（走纯对话），不再做"兜底全量挂载"。
        from src.tools.service.config_loader import ConfigLoader
        from src.tools.local_tools.registry import LocalToolRegistry

        tools_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "tools")
        config_loader = ConfigLoader(tools_dir=tools_dir)
        config_loader.load()

        needed_local: set[str] = set()
        needed_mcp: set[str] = set()
        for skill_name in all_skills:
            skill_cfg = config_loader.skill_configs.get(skill_name)
            if skill_cfg:
                needed_local.update(skill_cfg.local_tools)
                needed_mcp.update(skill_cfg.mcp_tools)

        ctx = {
            "employee_no": employee_no,
            "user_id": self.user_id,
            "session_id": session_id,
        }
        LocalToolRegistry.register_many(needed_local, toolkit, ctx)
        logging.info(f"   📦 本地工具：{sorted(needed_local) if needed_local else '∅'}")

        # 读取 active_skill 的 SKILL.md 全文，直接注入 sys_prompt（替代旧的「让 LLM 调
        # read_file 自取」机制）。tool_service.get_skill_prompt 由 SkillBox 提供，
        # 带内存缓存；找不到 / 读失败返回 ""。
        skill_prompt_md = tool_service.get_skill_prompt(active_skill) if active_skill else ""
        if active_skill and not skill_prompt_md:
            logging.info(f"   ⚠️ active_skill={active_skill} 对应 SKILL.md 读取失败或为空")
        if active_skill == "generate-storage-industry-report":
            runtime_adapter_path = os.path.join(
                tools_dir,
                "runtime-adapters",
                "generate-storage-industry-report.md",
            )
            try:
                with open(runtime_adapter_path, "r", encoding="utf-8") as handle:
                    runtime_adapter = handle.read().strip()
                if not runtime_adapter:
                    raise ValueError("runtime adapter is empty")
                skill_prompt_md = (
                    skill_prompt_md.rstrip()
                    + "\n\n"
                    + runtime_adapter
                    + "\n"
                )
            except (OSError, ValueError) as exc:
                raise RuntimeError(
                    "存储行业报告运行时适配层不可用："
                    f"{runtime_adapter_path}"
                ) from exc

        # 加载本轮命中 skill 对应的 MCP 工具（needed_mcp 在工具注册段已收集）
        mcp_tools_loaded = []
        if needed_mcp:
            for mcp_name in needed_mcp:
                client = tool_service.clients.get(mcp_name)
                if client:
                    try:
                        await toolkit.register_mcp_client(mcp_client=client, enable_funcs=None)
                        mcp_tools_loaded.append(mcp_name)
                        logging.info(f"   ✓ MCP 工具加载: {mcp_name}")
                    except Exception as e:
                        logging.info(f"   ⚠️ MCP 工具加载失败 {mcp_name}: {e}")
                else:
                    logging.info(f"   ⚠️ MCP 客户端未找到: {mcp_name}")
        else:
            logging.info(f"   📦 未命中 skill，跳过 MCP 加载")

        # 汇总本轮 Agent 可使用的工具清单（按来源分组打印）
        tool_schemas = toolkit.get_json_schemas()
        all_tool_names = [
            (s.get("function") or {}).get("name", "")
            for s in tool_schemas
        ]
        all_tool_names = [n for n in all_tool_names if n]

        logging.info(f"\n📋 Agent 可使用的工具 (共 {len(all_tool_names)} 个):")
        logging.info(f"   本地工具 ({len(needed_local)}): {sorted(needed_local) if needed_local else '∅'}")
        logging.info(f"   MCP 工具 ({len(mcp_tools_loaded)}): {sorted(mcp_tools_loaded) if mcp_tools_loaded else '∅'}")
        logging.info(
            f"   命中 active_skill: {active_skill or '∅'}"
            f"（SKILL.md 已 inline 到 sys_prompt，长度 {len(skill_prompt_md)} 字符）"
        )
        logging.info(f"   函数清单: {all_tool_names}")

        # ===== Step 3: 创建 ReActAgent =====
        logging.info("\n" + "=" * 80)
        logging.info("🤖 Step 3: 创建 ReActAgent")
        logging.info("=" * 80)

        # 召回长期记忆（pgvector 余弦距离），ENABLE_LTM_INJECTION 控制是否生效
        # ltm_context: Optional[str] = None
        # if settings.ENABLE_LTM_INJECTION and self.memory_manager is not None:
        #     try:
        #         ltm_records = await self.memory_manager.long_term_memory.retrieve_memories(
        #             query=rewritten_text,
        #             top_k=settings.LTM_INJECTION_TOP_K,
        #             min_importance=0.3,
        #         )
        #         snippets = []
        #         for r in ltm_records:
        #             snippet = (r.summary or r.content or "").strip()
        #             if snippet:
        #                 snippets.append(f"- {snippet}")
        #         if snippets:
        #             ltm_context = "【相关历史记忆】\n" + "\n".join(snippets)
        #             logging.info(f"   [LTM] 注入 {len(snippets)} 条历史记忆")
        #         else:
        #             logging.info(f"   [LTM] 未召回到相关记忆")
        #     except Exception as exc:
        #         logging.info(f"   ⚠️  LTM 召回失败: {exc!r}")

        react_agent = AgentFactory.create_chat_agent(
            toolkit=toolkit,
            memory_manager=self.memory_manager,
            user_id=self.user_id,
            employee_no=employee_no,
            active_skill=active_skill,
            skill_prompt=skill_prompt_md,
            intent_type=intent_result.intent_type,
            storage_report_theme_id=storage_report_theme_id,
            # ltm_context=ltm_context,
        )
        react_agent.set_console_output_enabled(False)

        # ===== Step 4: 加载历史记忆 =====
        # 数据源策略 (USE_STM_FOR_HISTORY 控制):
        #   - 命中 STM(Redis): 注入最近 N 条干净 user/assistant 文本, 跳过 in-flight LLM 二次摘要
        #   - 未命中(首轮 / Redis 故障 / TTL 过期 / 上一轮 STM 未落盘): 回退 PG 兜底路径
        # 注入前一律过滤掉 role 非 user/assistant 的消息, 避免 [工具调用]... 等 system 噪声
        # 干扰小模型多轮指令遵循。content 为 list(多模态)时统一序列化为字符串。
        logging.info("\n" + "="*80)
        logging.info("[Step 4] 加载历史记忆")
        logging.info("="*80)

        # 复用意图识别 prompt 的两个配置:
        #   - INTENT_HISTORY_RECENT_TURNS:        最大消息条数 (默认 12)
        #   - INTENT_HISTORY_MAX_CONTENT_LENGTH:  单条 content 截断长度 (默认 2000)
        # 行为与 classifier._format_history 对齐, 避免新增孤立配置。
        max_inject = settings.INTENT_HISTORY_RECENT_TURNS
        max_content_len = settings.INTENT_HISTORY_MAX_CONTENT_LENGTH

        def _to_msg(m) -> Msg:
            return Msg(
                name="user" if m.role == "user" else DEFAULT_AGENT_NAME,
                content=truncate_content(content_to_text(m.content), max_content_len),
                role=m.role,
            )

        stm_used = False
        if settings.USE_STM_FOR_HISTORY and self.memory_manager is not None:
            try:
                stm = self.memory_manager.short_term_memory
                stm_all = await stm.get_messages_raw()
                stm_clean = filter_clean(stm_all)
                pg_last_user = last_user_text(history_raw)
                if stm_clean and is_stm_fresh(pg_last_user, stm_clean):
                    injected = stm_clean[-max_inject:]
                    for m in injected:
                        await react_agent.memory.add(_to_msg(m))
                    logging.info(
                        f"   [STM] 命中, 注入 {len(injected)} 条 "
                        f"(STM 原始 {len(stm_all)} 条, 过滤工具噪声后 {len(stm_clean)} 条)"
                    )
                    stm_used = True
                elif stm_all:
                    logging.info("   [STM] 不新鲜 (PG 最后 user 未在 STM 中找到), 回退 PG")
                else:
                    logging.info("   [STM] 为空, 回退 PG")
            except Exception as exc:
                logging.info(f"   [STM] 读取异常 {exc!r}, 回退 PG")

        if not stm_used:
            clean_raw = filter_clean(history_raw)
            if len(clean_raw) > HISTORY_COMPRESSION_THRESHOLD:
                history_msgs = [_to_msg(m) for m in clean_raw]
                compression_svc = get_compression_service()
                split_index = len(history_msgs) - compression_svc.last_keep
                old_msgs = history_msgs[:split_index]
                recent_msgs = history_msgs[split_index:]
                summary: str = await asyncio.get_event_loop().run_in_executor(
                    None, compression_svc.compress_short_term_memory, history_msgs
                )
                if summary:
                    await react_agent.memory.add(
                        Msg(
                            name="user",
                            content=f"【历史对话摘要（{len(old_msgs)} 条消息已压缩）】\n{summary}",
                            role="user",
                        )
                    )
                    tail = recent_msgs[-max_inject:]
                    for m in tail:
                        await react_agent.memory.add(m)
                    logging.info(f"   [PG] 摘要 {len(old_msgs)} 条 + 保留 {len(tail)} 条")
                else:
                    tail = history_msgs[-max_inject:]
                    for m in tail:
                        await react_agent.memory.add(m)
                    logging.info(f"   [PG] 摘要失败, 注入最近 {len(tail)} 条")
            elif clean_raw:
                tail = clean_raw[-max_inject:]
                for m in tail:
                    await react_agent.memory.add(_to_msg(m))
                logging.info(f"   [PG] 注入 {len(tail)} 条历史消息")
            else:
                logging.info("   [PG] 无历史消息")

        # ===== Step 5: 流式输出 =====
        logging.info("\n" + "=" * 80)
        logging.info("💬 Step 5: 流式输出")
        logging.info("=" * 80 + "\n")

        # 确保 rewritten_text 不为空
        if not rewritten_text:
            logging.info(" [表情]️ 警告：输入文本为空，可能导致 API 报错")
            yield "请输入有效的问题"
            return
        else:
            logging.info("输入的文本为：" + rewritten_text)
        
        user_msg = Msg(name="user", content=rewritten_text, role="user")
        previous_text = ""
        previous_msg_id = None
        sent_tool_events: set = set()
        sent_tool_results: set = set()
        full_assistant_response = ""
        tool_calls: List[Dict] = []
        sent_reasoning_start: bool = False  # Track if reasoning start event sent
        sent_reasoning_end: bool = False   # Track if reasoning end event sent
        previous_thinking = ""  # Track thinking content
        storage_final_only = active_skill == "generate-storage-industry-report"
        storage_latest_text = ""
        storage_stage_plan: list[tuple[int, int, int, bool]] = []

        # 存储报告的演示数据和标准图表均为本地确定性函数。宿主在第一次模型
        # 推理前一次性完成这些调用，同时照常向前端发送 TOOL_USE / TOOL_RESULT，
        # 避免每个固定工具都消耗一次远程模型往返。模型只承担基于证据包写作。
        if storage_final_only:
            from src.tools.local_tools.storage_industry_report_tools import (
                is_successful_report_chart_response,
                is_successful_storage_tool_response,
                prepare_storage_report_runtime_inputs,
                record_storage_tool_evidence,
                render_storage_evidence_contract,
                report_chart_spec_from_response,
                storage_tool_response_payload,
                validate_report_chart_evidence,
            )

            evidence_ledger = react_agent._storage_report_evidence_ledger
            called_report_tools = react_agent._storage_report_called_tools
            built_chart_specs = react_agent._storage_report_chart_specs
            prepared_evidence: list[dict[str, Any]] = []
            storage_stage_plan = _storage_report_stage_plan(
                storage_report_theme_id or ""
            )
            if not storage_stage_plan:
                raise RuntimeError("存储行业报告蓝图未生成可执行章节")
            for index, prepared_call in enumerate(
                prepare_storage_report_runtime_inputs(
                    storage_report_theme_id or ""
                ),
                1,
            ):
                tool_name = str(prepared_call["name"])
                tool_input = dict(prepared_call["arguments"])
                response = prepared_call["response"]
                payload = storage_tool_response_payload(response)
                tool_id = f"host-storage-{index:02d}-{tool_name}"
                tool_event = {
                    "type": "tool_use",
                    "id": tool_id,
                    "name": tool_name,
                    "displayName": get_tool_display_name(tool_name),
                    "input": tool_input,
                }
                logging.info({json.dumps(tool_event, ensure_ascii=False)})
                yield (
                    "\n\n__TOOL_USE__"
                    + json.dumps(tool_event, ensure_ascii=False)
                    + "__\n\n"
                )
                sent_tool_events.add(tool_id)

                accepted = False
                if (
                    tool_name == "report_chart_build"
                    and is_successful_report_chart_response(response)
                ):
                    chart_spec = report_chart_spec_from_response(response)
                    unsupported = (
                        validate_report_chart_evidence(
                            chart_spec, evidence_ledger
                        )
                        if chart_spec
                        else [{"reason": "图表结构不可解析"}]
                    )
                    if chart_spec and not unsupported:
                        if chart_spec.get("chart_id") not in {
                            item.get("chart_id") for item in built_chart_specs
                        }:
                            built_chart_specs.append(chart_spec)
                        called_report_tools.add(tool_name)
                        accepted = True
                    else:
                        payload = {
                            "status": "error",
                            "data": None,
                            "warnings": ["预制图表未通过证据一致性校验"],
                            "unsupported_values": unsupported,
                        }
                elif is_successful_storage_tool_response(response):
                    record_storage_tool_evidence(
                        evidence_ledger, tool_name, response
                    )
                    called_report_tools.add(tool_name)
                    accepted = True
                    prepared_evidence.append(
                        {
                            "tool": tool_name,
                            "request_id": payload.get("request_id"),
                            "as_of_date": payload.get("as_of_date"),
                            "published_at": payload.get("published_at"),
                            "data": payload.get("data"),
                        }
                    )

                tool_output = json.dumps(payload, ensure_ascii=False)
                tool_result = {
                    "type": "tool_result",
                    "id": tool_id,
                    "name": tool_name,
                    "output": tool_output,
                }
                yield (
                    "\n\n__TOOL_RESULT__"
                    + json.dumps(tool_result, ensure_ascii=False)
                    + "__\n\n"
                )
                sent_tool_results.add(tool_id)
                tool_calls.append(
                    {
                        "tool_id": tool_id,
                        "tool_name": tool_name,
                        "tool_input": tool_input,
                        "tool_output": tool_output,
                        "host_prepared": True,
                        "accepted": accepted,
                    }
                )

            await react_agent.memory.add(
                Msg(
                    name="user",
                    role="user",
                    content=(
                        "<system-hint>宿主已完成本轮全部固定证据、计算与图表准备，"
                        "对应工具事件已发送给前端。不要重复调用工具；等待并严格执行"
                        "下一条分段写作指令。下列 JSON 是本轮可用证据原文，定量"
                        "事实不得超出其中数值及宿主证据账本。\n"
                        + json.dumps(prepared_evidence, ensure_ascii=False)
                        + "\n预制图表ID："
                        + "、".join(
                            str(item.get("chart_id") or "")
                            for item in built_chart_specs
                        )
                        + "</system-hint>"
                    ),
                )
            )
            await react_agent.memory.add(
                Msg(
                    name="user",
                    role="user",
                    content=_storage_staged_report_prompt(
                        storage_report_theme_id or "",
                        storage_stage_plan[0][0],
                        storage_stage_plan[0][1],
                        storage_stage_plan[0][2],
                        render_storage_evidence_contract(evidence_ledger),
                        include_front_matter=True,
                        include_final_sections=storage_stage_plan[0][3],
                    ),
                )
            )

        message_stream = (
            _stream_agent_messages_with_retry(react_agent, user_msg)
            if storage_final_only
            else stream_printing_messages(
                agents=[react_agent],
                coroutine_task=react_agent(user_msg),
            )
        )
        async for msg_chunk, is_last in message_stream:
            # print(msg_chunk)
            if not hasattr(msg_chunk, 'content'):
                continue

            # 调试日志：打印模型返回的原始内容类型和内容
            # print(f" [表情] [Stream Chunk] Type: {type(msg_chunk.content)}, Content: {str(msg_chunk.content)[:5000]}")

            current_msg_id = getattr(msg_chunk, 'id', None)
            if current_msg_id is not None and current_msg_id != previous_msg_id:
                previous_msg_id = current_msg_id
                previous_text = ""

            content = msg_chunk.content
            if isinstance(content, str):
                if content != previous_text:
                    delta = content[len(previous_text):]
                    if not storage_final_only:
                        yield delta
                    previous_text = content
                    full_assistant_response = content
                    if storage_final_only and content.strip():
                        storage_latest_text = content

            elif isinstance(content, list):
                for block in content:
                    block_dict = block if isinstance(block, dict) else block.__dict__
                    # yield 'block_dict:'+str(block_dict)
                    block_type = block_dict.get("type")

                    if block_type == "text":
                        text_content = block_dict.get("text", "")
                        #  [表情] 新增逻辑：如果包含 </think>，只取后面的回答部分  --内网使用
                        if "</think>" in text_content:
                            parts = text_content.split("</think>", 1)
                            text_content = parts[1] if len(parts) > 1 else ""
                            # 注意：如果发生了分割，建议重置 previous_text，防止增量计算错位
                            # 具体是否重置取决于你的业务逻辑，通常重置更安全
                        if text_content.strip() and sent_reasoning_start and not sent_reasoning_end:
                            if not storage_final_only:
                                yield f"\n\n__REASONING_END__{json.dumps({'messageId': previous_msg_id or 'thinking'}, ensure_ascii=False)}__\n\n"
                            sent_reasoning_end = True
                        # ------------------------------------
                        if text_content and len(text_content) > len(previous_text):
                            delta = text_content[len(previous_text):]
                            if not storage_final_only:
                                yield delta
                            previous_text = text_content
                            full_assistant_response = text_content
                            if storage_final_only and text_content.strip():
                                storage_latest_text = text_content
                    elif block_type == "thinking":
                        # Handle reasoning/thinking content from models like qwen-plus

                        thinking_content = block_dict.get("thinking", "")
                        if thinking_content:
                            # Send REASONING_MESSAGE_START event on first thinking content
                            # 重置状态以支持多轮思考（tool_use → thinking 场景）
                            if sent_reasoning_end and previous_thinking != thinking_content:
                                sent_reasoning_start = False
                                sent_reasoning_end = False
                                previous_thinking = ""
                            if not sent_reasoning_start:
                                if not storage_final_only:
                                    yield f"\n\n__REASONING_START__{json.dumps({'messageId': current_msg_id or 'thinking'}, ensure_ascii=False)}__\n\n"
                                sent_reasoning_start = True
                            # Send thinking delta
                            if len(thinking_content) > len(previous_thinking):
                                thinking_delta = thinking_content[len(previous_thinking):]
                                 # 使用 ToolNameReplacer 处理工具名替换（解决流式截断问题）
#                                 if tool_name_replacer:
#                                     # 输入新片段，获取可输出的内容
#                                     output_delta = tool_name_replacer.feed(thinking_delta)
#                                     if output_delta:
#                                         yield f"\n\n__REASONING_CONTENT__{json.dumps({'messageId': current_msg_id or 'thinking', 'delta': output_delta}, ensure_ascii=False)}__\n\n"
#                                 else:
#                                     # 降级：直接输出（无替换）
                                if not storage_final_only:
                                    yield f"\n\n__REASONING_CONTENT__{json.dumps({'messageId': current_msg_id or 'thinking', 'delta': thinking_delta}, ensure_ascii=False)}__\n\n"
                                previous_thinking = thinking_content
                    elif block_type == "tool_use":
                        tool_id = block_dict.get("id")
                        if sent_reasoning_start and not sent_reasoning_end:
                            if not storage_final_only:
                                yield f"\n\n__REASONING_END__{json.dumps({'messageId': previous_msg_id or 'thinking'}, ensure_ascii=False)}__\n\n"
                            sent_reasoning_end = True
                        if tool_id and tool_id not in sent_tool_events:
                            tool_name = block_dict.get("name")
                            tool_input = block_dict.get("input", {})
                            # 使用中文显示名称
                            tool_display_name = get_tool_display_name(tool_name)
                            tool_event = {"type": "tool_use", "id": tool_id, "name": tool_name, "displayName": tool_display_name, "input": tool_input}
                            logging.info({json.dumps(tool_event, ensure_ascii=False)})  # zhl
                            # 存储行业报告只抑制过程性正文和推理；工具事件仍需发送，
                            # 供前端展示“正在调用工具”及调用参数。
                            yield f"\n\n__TOOL_USE__{json.dumps(tool_event, ensure_ascii=False)}__\n\n"
                            sent_tool_events.add(tool_id)
                            tool_calls.append({"tool_id": tool_id, "tool_name": tool_name, "tool_input": tool_input,
                                               "tool_output": None})
                    elif block_type == "tool_result":
                        result_id = block_dict.get("id")
                        output = block_dict.get("output", "")
                        tool_name = block_dict.get("name")

                        # Special handling for stock_selection
                        if tool_name == "stock_selection" and isinstance(output, list):
                            summary = ""

                            for item in output:
                                if isinstance(item, dict) and item.get("type") == "text":
                                    try:
                                        text_data = item.get("text", "")
                                        parsed = json.loads(text_data)

                                        # Handle CUSTOM events (streaming events)
                                        if parsed.get("type") == "CUSTOM":
                                            yield f"\n\n__CUSTOM__{json.dumps(parsed, ensure_ascii=False)}__\n\n"

                                        # Handle final result (summary + data)
                                        elif parsed.get("type") == "STOCK_SELECTION_RESULT":
                                            summary = parsed.get("summary", "")

                                    except (json.JSONDecodeError, TypeError):
                                        # If not JSON, treat as plain text
                                        if text_data:
                                            summary += text_data

                            # Use summary as the actual output
                            actual_output = summary if summary else "选股完成"

                            # Send TOOL_RESULT with actual summary
                            tool_result = {
                                "type": "tool_result",
                                "id": result_id,
                                "name": tool_name,
                                "output": actual_output
                            }
                            yield f"\n\n__TOOL_RESULT__{json.dumps(tool_result, ensure_ascii=False)}__\n\n"
                            sent_tool_results.add(result_id)

                            # Update tool_calls with output (RESTORED)
                            for tc in tool_calls:
                                if tc["tool_id"] == result_id:
                                    tc["tool_output"] = actual_output
                                    break

                            # Add to memory manager (RESTORED)
                            if self.memory_manager:
                                await self.memory_manager.add_tool_result(
                                    tool_name=tool_name,
                                    tool_input=next(
                                        (tc["tool_input"] for tc in tool_calls if tc["tool_id"] == result_id), {}),
                                    tool_output=actual_output,
                                    importance=0.7,
                                )
                            continue

                        # Normal tool_result handling
                        if result_id and result_id not in sent_tool_results:
                            tool_result = {"type": "tool_result", "id": result_id, "name": tool_name,
                                           "output": output}
                            yield f"\n\n__TOOL_RESULT__{json.dumps(tool_result, ensure_ascii=False)}__\n\n"
                            sent_tool_results.add(result_id)
                            for tc in tool_calls:
                                if tc["tool_id"] == result_id:
                                    tc["tool_output"] = output
                                    break
                            if self.memory_manager:
                                await self.memory_manager.add_tool_result(
                                    tool_name=tool_name,
                                    tool_input=next(
                                        (tc["tool_input"] for tc in tool_calls if tc["tool_id"] == result_id), {}),
                                    tool_output=output,
                                    importance=0.7,
                                )

        # Send REASONING_MESSAGE_END if reasoning was started
        if sent_reasoning_start and not sent_reasoning_end:
            if not storage_final_only:
                yield f"\n\n__REASONING_END__{json.dumps({'messageId': previous_msg_id or 'thinking'}, ensure_ascii=False)}__\n\n"

        if storage_final_only:
            full_assistant_response = clean_storage_report_output(storage_latest_text)
            if full_assistant_response:
                from src.tools.local_tools.storage_industry_report_tools import (
                    audit_storage_report_output,
                    extract_report_chart_blocks,
                    remove_unsupported_numeric_sentences,
                    render_report_chart_block,
                    render_storage_evidence_contract,
                    render_storage_evidence_tables,
                )
                built_charts = getattr(
                    react_agent, "_storage_report_chart_specs", []
                )
                evidence_ledger = getattr(
                    react_agent, "_storage_report_evidence_ledger", None
                )
                evidence_contract = render_storage_evidence_contract(
                    evidence_ledger or {"records": []}
                )

                # Generate the remaining chapter groups as bounded assignments.
                # Replacing from the group's first chapter also makes the merge
                # deterministic if a model accidentally wrote beyond its range.
                for (
                    start_chapter,
                    end_chapter,
                    target_chars,
                    include_final,
                ) in storage_stage_plan[1:]:
                    staged_text = clean_storage_report_output(
                        await _collect_agent_text(
                            react_agent,
                            _storage_staged_report_prompt(
                                storage_report_theme_id or "",
                                start_chapter,
                                end_chapter,
                                target_chars,
                                evidence_contract,
                                include_final_sections=include_final,
                            ),
                        )
                    )
                    full_assistant_response = _replace_report_from_chapter(
                        full_assistant_response,
                        staged_text,
                        start_chapter,
                    )

                def attach_missing_charts(report: str) -> str:
                    existing = {
                        str(chart.get("chart_id") or "")
                        for _, _, chart in extract_report_chart_blocks(report)
                    }
                    missing = [
                        chart
                        for chart in built_charts
                        if chart.get("chart_id") not in existing
                    ]
                    if not missing:
                        return report
                    return report.rstrip() + (
                        "\n\n## 附录：标准图表\n\n"
                        + "\n\n".join(
                            render_report_chart_block(chart) for chart in missing
                        )
                    )

                # Model-written chart payloads are not trusted as render input.
                # Remove them and attach only host-built, evidence-validated specs.
                for start, end, _ in reversed(
                    extract_report_chart_blocks(full_assistant_response)
                ):
                    full_assistant_response = (
                        full_assistant_response[:start].rstrip()
                        + "\n\n"
                        + full_assistant_response[end:].lstrip()
                    )

                def attach_evidence_tables(report: str) -> str:
                    if "## 附录：核心数据表" in report:
                        return report
                    return (
                        report.rstrip()
                        + "\n\n"
                        + render_storage_evidence_tables()
                    )

                full_assistant_response = attach_evidence_tables(
                    full_assistant_response
                )
                full_assistant_response = remove_unsupported_numeric_sentences(
                    full_assistant_response, evidence_ledger
                )

                # A long reference-scale report can exceed one model turn.  The
                # body is withheld from the frontend until deterministic heading
                # coverage passes; an internal continuation replaces the first
                # incomplete chapter instead of exposing a truncated draft.
                for _ in range(2):
                    full_assistant_response = attach_missing_charts(
                        full_assistant_response
                    )
                    audit = audit_storage_report_output(
                        full_assistant_response,
                        storage_report_theme_id or "",
                        evidence_ledger,
                    )
                    if not (
                        audit.get("missing_chapters")
                        or audit.get("missing_sections")
                        or audit.get("missing_subsections")
                    ):
                        break
                    start_index, repair_prompt = _storage_structure_repair_prompt(
                        storage_report_theme_id or "",
                        audit,
                        render_storage_evidence_contract(
                            evidence_ledger or {"records": []}
                        ),
                    )
                    replacement = clean_storage_report_output(
                        await _collect_agent_text(react_agent, repair_prompt)
                    )
                    full_assistant_response = _replace_report_from_chapter(
                        full_assistant_response,
                        replacement,
                        start_index,
                    )

                full_assistant_response = attach_evidence_tables(
                    full_assistant_response
                )
                full_assistant_response = remove_unsupported_numeric_sentences(
                    full_assistant_response, evidence_ledger
                )
                full_assistant_response = attach_missing_charts(
                    full_assistant_response
                )
                final_audit = audit_storage_report_output(
                    full_assistant_response,
                    storage_report_theme_id or "",
                    evidence_ledger,
                )
                react_agent._storage_report_final_audit = final_audit
                if not final_audit.get("passed"):
                    logging.error(
                        "Storage report blocked by final quality gate: %s",
                        json.dumps(final_audit, ensure_ascii=False),
                    )
                    full_assistant_response = (
                        "# 存储行业深度分析报告\n\n"
                        "本次报告未通过完整性与证据一致性校验，系统已阻止交付。"
                        "请重新生成；内部质量审计未通过的草稿不会展示。"
                    )
                    yield full_assistant_response
                else:
                    chart_blocks = extract_report_chart_blocks(
                        full_assistant_response
                    )
                    cursor = 0
                    for start, end, chart in chart_blocks:
                        if start > cursor:
                            yield full_assistant_response[cursor:start]
                        chart_event = {
                            "type": "report_chart",
                            "contract": "industry-report-chart/v1",
                            "chart": chart,
                        }
                        yield (
                            "\n\n__REPORT_CHART__"
                            + json.dumps(chart_event, ensure_ascii=False)
                            + "__\n\n"
                        )
                        cursor = end
                    if cursor < len(full_assistant_response):
                        yield full_assistant_response[cursor:]

        # ===== Step 6: 保存完整交互到记忆 =====
        if full_assistant_response and self.memory_manager:
            await self.memory_manager.add_interaction(
                user_message=text,
                assistant_message=full_assistant_response,
                metadata={
                    "session_id": session_id,
                    "tool_calls": tool_calls,
                    "rewritten_text": rewritten_text,
                    "intent_type": intent_result.intent_type,
                    "active_skill": active_skill,
                    "storage_report_theme_id": storage_report_theme_id,
                },
            )


class AgentFactory:
    """Factory for creating configured ReActAgent instances."""

    @staticmethod
    def create_chat_agent(
            toolkit: Optional[Toolkit] = None,
            memory_manager: Optional[MemoryManager] = None,
            user_id: Optional[str] = None,
            employee_no: Optional[str] = None,
            active_skill: Optional[str] = None,
            skill_prompt: Optional[str] = None,
            ltm_context: Optional[str] = None,
            intent_type: Optional[str] = None,
            storage_report_theme_id: Optional[str] = None,
    ) -> ReActAgent:
        """
        创建 ReActAgent

        Args:
            toolkit: 工具集（包含 MCP 工具和 Agent Skills）
            memory_manager: 记忆管理器
            user_id: 用户 ID
            employee_no: 当前登录用户工号；非空时拼进 base_prompt，供 SKILL 中
                `<card>` 卡片的 user_id / creator / orderUserId 等字段填充使用。
            active_skill: 本轮命中的主 skill 名（来自意图引擎 strategy_result["skill"]）。
            skill_prompt: active_skill 对应的 SKILL.md 全文（已去除 frontmatter），
                由调用方通过 ToolService.get_skill_prompt 取得。非空时直接 inline
                到 sys_prompt，取代旧的「让 LLM 调 read_file 自取」机制。
            ltm_context: 由 stream_reply 召回好的长期记忆文本（已格式化为带【相关历史记忆】
                标题的多行列表）。非空时拼入 base_prompt，位于画像段之后、技能说明之前。
            intent_type: 本轮命中的意图类型；用于按 profile_schema.json 的
                intent_field_groups 仅注入相关画像分组，未命中映射则保留旧的「注入全部」行为。
            storage_report_theme_id: 编译期主题蓝图 ID；存储报告必须非空后才进入执行。
        """
        # 构建基础 system prompt
        current_time = datetime.now().strftime("%Y-%m-%d %H:%M %A")

        base_prompt = f"""你是浦发银行智能办公助手，名字叫“智会小浦”，可以面向行内员工提供日常办公场景的智能化服务（如知识问答、内容创作、文档校对、智能翻译、图像生成、图文识别、喜报生成、PPT生成、就餐管理、差旅申请、请假管理、以事找人、会议预定、会议总结、日程待办、系统导航、智能陪练、需求看板、系统及人员统计等）。请始终保持专业、严谨、亲切的银行从业人员语风。
        当前时间: {current_time}"""

        # 注入用户画像（仅当画像已积累到 PROFILE_INJECTION_MIN_FIELDS 个有效字段）
        if memory_manager is not None and getattr(memory_manager, "user_profile", None) is not None:
            try:
                profile = memory_manager.user_profile
                # 配置驱动的最小字段门槛检查，避免空画像污染 prompt
                if profile.count_filled_fields() >= settings.PROFILE_INJECTION_MIN_FIELDS:
                    profile_context = profile.get_system_prompt_context(intent_type)
                    if profile_context:
                        base_prompt += f"\n\n{profile_context}"
            except Exception as _exc:
                logging.info(f"   ⚠️  inject user_profile failed: {_exc!r}")

        # 注入长期记忆召回结果（由 stream_reply 通过 pgvector 余弦距离检索得到）
        # if ltm_context:
        #     base_prompt += f"\n\n{ltm_context}"

        # 注入当前登录用户工号（SKILL.md 不可能预包含登录态，必须运行时拼）。
        # 凡 SKILL 中要求填"用户工号"的卡片字段（如 user_id / creator / orderUserId 等），
        # LLM 一律使用此处的工号，禁止抄写 SKILL.md 示例中的 12082633。
        if employee_no:
            base_prompt += (
                f"\n\n当前登录用户工号：`{employee_no}`。"
                "凡 SKILL 中要求填写“用户工号”的卡片字段（如 user_id / creator / orderUserId 等），"
                "必须使用上述工号；禁止抄写 SKILL.md 示例中的 `12082633` 等占位工号。"
            )

        # 命中的 active_skill 的 SKILL.md 全文由调用方 (stream_reply) 通过
        # tool_service.get_skill_prompt(active_skill) 取得后传入，直接 inline 到
        # sys_prompt，替代旧的「让 LLM 调 read_file 自取」机制。
        if skill_prompt:
            skill_header = (
                f"当前命中的技能为 `{active_skill}`。"
                if active_skill
                else "当前命中的技能说明如下。"
            )
            base_prompt += (
                "\n\n## 当前任务技能说明（SKILL）\n"
                f"{skill_header}"
                "请严格按其中「工具调用流程」编号步骤执行，不要凭训练印象自行决定步骤、参数或调用顺序。\n\n"
                f"{skill_prompt}"
            )

        # 完整存储行业报告的核心方法资料由宿主通过 reference reader
        # 确定性预加载，避免把阶段门禁建立在模型是否主动调用工具之上。
        if active_skill == "generate-storage-industry-report":
            from src.tools.local_tools.storage_industry_report_tools import (
                load_storage_analysis_method_pack,
                render_storage_report_blueprint,
            )

            base_prompt += (
                "\n\n## 宿主已预加载的存储行业分析方法资料\n"
                "以下内容由宿主通过 storage_analysis_reference_get 成功读取。"
                "无需重复读取这七项；scope-and-ontology、distillation-provenance "
                "仍按需调用工具获取。\n\n"
                f"{load_storage_analysis_method_pack()}"
            )
            if storage_report_theme_id:
                base_prompt += (
                    "\n\n## 本轮唯一生效的主题化报告蓝图\n"
                    "以下蓝图是本轮的章节级交付契约，优先级高于通用报告骨架。"
                    "不得删减章节、合并成三段式报告或用资料罗列替代分析。\n\n"
                    f"{render_storage_report_blueprint(storage_report_theme_id)}"
                )

        # 创建 Agent
        # logging.info("active_skill >>>>>>>>>:"+active_skill)
        think_bool = False
        if active_skill in ["ipmp_demand_query","org_info_query", "dining_application","document_format_conversion","text_to_image","translation_text","image_to_image","travel_apply","travel_apply_query","travel_pending_approval_query","meetingroom_booking","schedule_booking","meetingroom_search","meetingroom_modify","meetingroom_cancel","schedule_modify","schedule_cancel","leave_application","leave_approval","leave_history","todo_summary","document_checking","smart_navigation","meeting_minutes","navigate_ppt","panda_agent_public_account_summary","panda_agent_normal_task","profile_management","rpa_management","generate-storage-industry-report"]: # 0518
            think_bool = True
        # 存储行业报告已由宿主预加载蓝图、工具阶段门禁、证据账本和最终审计
        # 显式编排。额外的模型 thinking 流会在大提示下显著增加首 token 延迟，
        # 且推理内容本来也不会展示，因此关闭它以提高长报告链路稳定性。
        if active_skill == "generate-storage-industry-report":
            think_bool = False
        model_name_value = settings.DASHSCOPE_MODEL
        api_key_value = settings.DASHSCOPE_API_KEY
        Authorization_value = settings.DASHSCOPE_API_KEY
        base_url_value = settings.DASHSCOPE_BASE_URL
        # 使用qwen35-397b大模型（不开思考模式）
        if active_skill in ["employee_find","knowledge_qa","ocr_image","document_checking","todo_create","todo_manage"]:
            model_name_value = settings.DASHSCOPE_MODEL_397
            api_key_value = settings.DASHSCOPE_API_KEY_397
            Authorization_value = settings.DASHSCOPE_API_KEY_397
            base_url_value = settings.DASHSCOPE_BASE_URL_397
            think_bool = False
        # # 使用qwen35-397b大模型（打开思考模式）
        # if active_skill in [""]:
        #     model_name_value = settings.DASHSCOPE_MODEL_397
        #     api_key_value = settings.DASHSCOPE_API_KEY_397
        #     Authorization_value = settings.DASHSCOPE_API_KEY_397
        #     base_url_value = settings.DASHSCOPE_BASE_URL_397
        #     think_bool = True
        logging.info("think_bool >>>>>>>>>:" + str(think_bool))
        agent = ReActAgent(
            name="chat_assistant",
            sys_prompt=base_prompt,
            model=OpenAIChatModel(
                model_name=model_name_value,
                api_key=api_key_value,
                stream=True,
                stream_tool_parsing=False,
                generate_kwargs={
                    "temperature": 0.01,
                    "max_tokens": 32768,
                    "extra_body": {
                        "enable_thinking": think_bool
                    }
                },
                client_kwargs={
                    "base_url": base_url_value,
                    "timeout": 120.0,
                    "max_retries": 2,
                    "default_headers": {
                        "Authorization": Authorization_value
                    }
                },
            ),
            formatter=OpenAIChatFormatter(),
            toolkit=toolkit or Toolkit(),
            memory=InMemoryMemory(),
        )

        if active_skill == "generate-storage-industry-report":
            from src.tools.local_tools.storage_industry_report_tools import (
                create_storage_evidence_ledger,
                get_storage_report_quality_gates,
                is_successful_report_chart_response,
                is_successful_storage_tool_response,
                record_storage_tool_evidence,
                report_chart_spec_from_response,
                report_chart_evidence_error,
                render_storage_evidence_contract,
                required_storage_report_tools,
                validate_report_chart_evidence,
            )

            required_report_tools = required_storage_report_tools(
                storage_report_theme_id or ""
            )
            called_report_tools: set[str] = set()
            agent._storage_report_called_tools = called_report_tools
            built_chart_specs: list[dict[str, Any]] = []
            agent._storage_report_chart_specs = built_chart_specs
            evidence_ledger = create_storage_evidence_ledger()
            agent._storage_report_evidence_ledger = evidence_ledger
            delivery_gate_injected = False
            quality_gates = get_storage_report_quality_gates(
                storage_report_theme_id or ""
            )
            minimum_charts = int(quality_gates.get("minimum_charts") or 0)

            async def guide_storage_report_tools(_agent, kwargs):
                nonlocal delivery_gate_injected
                missing = sorted(required_report_tools - called_report_tools)
                if missing:
                    await _agent.memory.add(
                        Msg(
                            "user",
                            "<system-hint>在撰写最终报告前必须获取完整证据。"
                            f"本轮必须调用以下尚未执行的工具之一：{', '.join(missing)}。"
                            "不要输出最终报告。</system-hint>",
                            "user",
                        )
                    )
                elif len(built_chart_specs) < minimum_charts:
                    await _agent.memory.add(
                        Msg(
                            "user",
                            "<system-hint>证据工具已齐备，但图表交付尚未完成。"
                            f"蓝图要求至少 {minimum_charts} 张可渲染图表，当前已构建 "
                            f"{len(built_chart_specs)} 张。请继续逐张调用 report_chart_build，"
                            "每张图必须使用已核验数据并带来源；不要输出最终报告。"
                            "</system-hint>",
                            "user",
                        )
                    )
                elif not delivery_gate_injected:
                    await _agent.memory.add(
                        Msg(
                            "user",
                            "<system-hint>证据工具已经齐备。宿主将按章节分段生成"
                            "参考报告尺度的正文；本轮严格执行最新的分段写作指令，"
                            "不要越界输出其他章节。每章仍须完成蓝图规定的必答问题、"
                            "分析方法和必交付结果，禁止输出缩略版或通用三段式报告。\n\n"
                            f"{render_storage_evidence_contract(evidence_ledger)}"
                            "</system-hint>",
                            "user",
                        )
                    )
                    delivery_gate_injected = True
                return kwargs

            def record_storage_report_tool(_agent, kwargs, output):
                tool_call = kwargs.get("tool_call") or {}
                tool_name = tool_call.get("name")
                if tool_name == "report_chart_build" and is_successful_report_chart_response(output):
                    chart_spec = report_chart_spec_from_response(output)
                    unsupported = (
                        validate_report_chart_evidence(chart_spec, evidence_ledger)
                        if chart_spec
                        else []
                    )
                    if chart_spec and unsupported:
                        return report_chart_evidence_error(
                            chart_spec, unsupported
                        )
                    if chart_spec and chart_spec.get("chart_id") not in {
                        item.get("chart_id") for item in built_chart_specs
                    }:
                        built_chart_specs.append(chart_spec)
                    called_report_tools.add(tool_name)
                elif is_successful_storage_tool_response(output):
                    if tool_name in required_report_tools:
                        called_report_tools.add(tool_name)
                    record_storage_tool_evidence(
                        evidence_ledger, str(tool_name), output
                    )
                return output

            agent.register_instance_hook(
                hook_type="pre_reasoning",
                hook_name="guide_storage_report_tools",
                hook=guide_storage_report_tools,
            )
            agent.register_instance_hook(
                hook_type="post_acting",
                hook_name="record_storage_report_tool",
                hook=record_storage_report_tool,
            )
            agent.max_iters = 20

        # 附加 memory manager
        if memory_manager:
            agent._memory_manager = memory_manager

        # 打印 Agent 信息
        tool_count = len(toolkit.get_json_schemas()) if toolkit else 0
        logging.info(f"\n   📊 Agent 信息:")
        logging.info(f"      Model: {settings.DASHSCOPE_MODEL}")
        logging.info(f"      Tools: {tool_count}")
        logging.info(f"      Prompt length: {len(agent.sys_prompt)} characters")

        # agent.register_instance_hook(
        #     hook_type="pre_acting",
        #     hook_name="confirm_submit",
        #     hook=pre_acting_hook
        # )

        return agent

# 需要确认的工具名单
# TOOLS_REQUIRE_CONFIRM = {"apply_schedule"}


# def pre_acting_hook(
#         self,
#         kwargs: dict[str, Any],
# ) -> dict[str, Any] | None:
#     """
#     _acting 执行前触发，检查工具调用是否需要用户确认
#     """
#     # 从 kwargs 中拿到当前要执行的 tool use 信息
#     tool_use = kwargs.get("tool_call")
#     if tool_use is None:
#         return None
#
#     tool_name = tool_use["name"]
#     tool_input = tool_use["input"]
#
#     # if tool_name not in TOOLS_REQUIRE_CONFIRM:
#     #     return None  # 放行，不修改参数
#
#     # 中断，等待用户确认
#     logging.info(f"\n [表情]️  Agent 即将调用: [{tool_name}]")
#     logging.info(f"   参数: {tool_input}")
#     # if not tool_input.get("confirmed"):
#     #     raise Exception(
#     #         "确认提交任务吗？"
#     #     )
#
#     return None  # 确认通过，放行
