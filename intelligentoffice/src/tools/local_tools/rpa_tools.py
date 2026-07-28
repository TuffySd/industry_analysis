"""RPA 管理相关的"高层"工具——每个流程一个工具。

这是 rpa_management skill 实际**注册到 toolkit** 的 3 个工具:

  1. query_rpa_apps(pcs_dfn_name="")
        流程一: 调 service 1 -> 渲染 markdown 表格
        LLM 拿到后直接吐出去即可

  2. execute_rpa_by_seq(context_markdown, user_reply)
        流程二: 执行统一入口。内部判定:
        - 上一轮是确认提示 + 用户肯定语气 -> 真调 service 2 执行
        - 上一轮是列表 + 用户回序号/名称 -> 命中返确认提示;
          歧义返带序号的歧义子列表
        - 无上下文 + 用户报名称 -> 内部 query 后同上
        任一步失败都返回 markdown 错误说明, LLM 不用判断

  3. query_rpa_status_by_text(text)
        流程三: 从用户原始输入提取日期区间 + 3 条规则校验 ->
        调 service 3 -> 渲染状态表格 (含 WrknSt 翻译) markdown
        任一步失败都返回 markdown 错误说明

每个工具内部已经做了 StYrd==200 校验、JSON 解析、状态码翻译、
Markdown 拼装、序号识别、FlowNo 抽取、越界判断、日期推理与校验,
LLM 不需要做任何这些事。

工具复用了:
  - rpa_format_tools.py 里的 4 个渲染/抽取辅助类
  - rpa_status_range_tool.py 里的日期工具
均为内部使用, 不再单独注册。

入参 employee_no 直接作为 SrDntfr3 透传给后端 (不需要查 uid)。
"""

from __future__ import annotations

import functools
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

import requests

from agentscope.message import TextBlock
from agentscope.tool import ToolResponse

from src.app.config import settings

try:
    # 作为包导入 (生产环境)
    from .rpa_format_tools import (
        ExtractFlowNoBySeqTool,
        RenderRpaExecResultMarkdownTool,
        RenderRpaListMarkdownTool,
        RenderRpaStatusMarkdownTool,
        _parse_rpa_table,
        _parse_user_seq,
        _match_by_name,
        _collect_name_candidates,
        render_ambiguous_rpa_md,
        extract_status_keyword,
        _REJECT_KEYWORDS,
        _strip_user_reply_decoration,
    )
    from .rpa_status_range_tool import ExtractRpaStatusRangeTool
except ImportError:
    # 直接加载 (测试 / 工具脚本)
    from rpa_format_tools import (
        ExtractFlowNoBySeqTool,
        RenderRpaExecResultMarkdownTool,
        RenderRpaListMarkdownTool,
        RenderRpaStatusMarkdownTool,
        _parse_rpa_table,
        _parse_user_seq,
        _match_by_name,
        _collect_name_candidates,
        render_ambiguous_rpa_md,
        extract_status_keyword,
        _REJECT_KEYWORDS,
        _strip_user_reply_decoration,
    )
    from rpa_status_range_tool import ExtractRpaStatusRangeTool


logger = logging.getLogger(__name__)


# Asia/Shanghai 显式偏移
_SHANGHAI_TZ = timezone(timedelta(hours=8))


def _now_timep() -> str:
    """接口要求的 17 位时间戳 yyyyMMddHHmmssSSS (北京时间)。"""
    now = datetime.now(_SHANGHAI_TZ)
    return now.strftime("%Y%m%d%H%M%S") + f"{now.microsecond // 1000:03d}"


def _md(text: str) -> ToolResponse:
    return ToolResponse(content=[TextBlock(type="text", text=text)])


def _extract_text(result) -> str:
    """从 ToolResponse 里取首块文本.

    兼容 agentscope 1.x 的 TextBlock 既可能是 dataclass / 类 (用 .text),
    也可能是 TypedDict (用 ["text"]) 的两种实现.
    """
    try:
        block = result.content[0]
    except Exception:
        return str(result)
    # TypedDict / dict
    if isinstance(block, dict):
        return str(block.get("text", ""))
    # 属性式
    return str(getattr(block, "text", "") or "")


def _truncate(s, limit: int = 1500) -> str:
    """超长日志截断, 避免污染日志文件."""
    if not isinstance(s, str):
        s = str(s)
    if len(s) <= limit:
        return s
    return s[:limit] + f"... <truncated, total {len(s)} chars>"


def _log_tool_call(tool_name: str):
    """装饰高层工具的 execute, 自动打两条 grep-able 日志:

        【工具调用】[name] employee_no=<工号> | <args/kwargs>
        【工具返回】[name] <output text>

    入参 / 出参超过限额自动截断 (单值 500, 出参 1500).
    支持位置参数和关键字参数 (上游 agentscope 一般用 kw, 但 *args 兜底更稳).
    """
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(self, *args, **kwargs):
            parts = [f"arg{i}={_truncate(repr(v), 500)}" for i, v in enumerate(args)]
            parts += [f"{k}={_truncate(repr(v), 500)}" for k, v in kwargs.items()]
            kw_str = " | ".join(parts)
            logger.info(
                f"【工具调用】[{tool_name}] employee_no={self.employee_no} | {kw_str}"
            )
            try:
                result = fn(self, *args, **kwargs)
            except Exception as exc:
                logger.exception(
                    f"【工具异常】[{tool_name}] employee_no={self.employee_no} | "
                    f"{type(exc).__name__}: {exc}"
                )
                raise
            text = _extract_text(result)
            logger.info(f"【工具返回】[{tool_name}] {_truncate(text, 1500)}")
            return result
        return wrapper
    return deco


def _strip_err_code(plain_err: str) -> str:
    """把工具的纯文本错误 (如 '状态区间提取错误[CODE]: msg') 剥出 msg 部分,
    保持说明书要求的简洁话术 (不加 ### ❌ 前缀)。
    """
    m = re.match(r"^[^\[]+\[[A-Z_]+\]:\s*(.+)$", plain_err, re.DOTALL)
    return m.group(1).strip() if m else plain_err


# ============================================================
# 执行前确认 (每次执行前先确认; 紧接着的"肯定语气"答复才执行,
# 拒绝/否定答复或隔轮过期 → 引导菜单)
# ============================================================
_CONFIRM_PROMPT_HEADER = "您即将执行以下处理过程，请确认："
_CONFIRM_KEYWORDS = ("确认", "提交")

# 确认场景下"肯定语气"白名单 (整句归一化后 == 其中之一才算肯定).
# 用相等判断而非子串: "好的帮我执行报表" 含 "好的" 但语义是新指令,
# 不能误触发上一轮的待确认执行。
_AFFIRM_KEYWORDS = frozenset({
    "确认", "提交", "确定", "确认执行",
    "好", "好的", "好啊", "好吧", "好嘞", "好滴", "好呀",
    "可以", "可", "行", "中", "妥", "妥了",
    "嗯", "嗯嗯", "恩", "恩恩",
    "是", "是的", "对", "对的",
    "同意", "没问题", "没毛病",
    "执行", "执行吧", "运行", "去吧", "跑吧", "运行吧",
    "ok", "okay", "yes", "y",
})

# 肯定词归一化时剥掉的尾部语气/标点 (如 "好的呀~" / "确认啦!" / "嗯。")
_AFFIRM_TRAILING = re.compile(r"[啦吧哦呀啊呢哈哟噢嘛呗了的~～。！!．.,，\s]+$")


def _is_affirmative_reply(reply: str) -> bool:
    """整句是否为"肯定执行"语气。

    归一化: 小写 + 剥尾部语气词/标点 + 剥 "一下" 尾巴, 然后整句相等匹配
    白名单。"确认啦" / "好的呀" / "确认一下" / "OK!" 都算; "好的帮我执行
    报表" 不算 (整句不相等 → 落正常分支当新指令处理)。
    """
    s = (reply or "").strip().lower()
    if not s:
        return False
    if s in _AFFIRM_KEYWORDS:
        return True
    s = _AFFIRM_TRAILING.sub("", s)
    s = re.sub(r"一下$", "", s)
    return s in _AFFIRM_KEYWORDS


# 用户在"确认提示"语境下"取消/拒绝执行"的关键词. 子串命中即视为拒绝.
# 命中后统一返回 "expired_menu" 引导菜单, 不再尝试 Branch A / B / C.
# 同时复用 _REJECT_KEYWORDS 里 "不是 / 不对 / 没有 / 都不" 等"否定"语义.
_DECLINE_KEYWORDS_FOR_CONFIRM = (
    # 标准拒绝词
    "取消", "算了", "算啦", "退出", "返回", "否",
    # "不"系拒绝
    "不要", "不执行", "不想", "不需要", "不用", "不必", "不可以", "不同意",
    # "别"系: 不用裸 "别" (易误伤"特别"/"告别"/"区别"), 用 "别+动作" 双字组合
    "别执行", "别运行", "别跑", "别启动",
    # 加 "先别" 通配, 覆盖 "先别执行" / "先别跑" / "先别动" 等
    "先别",
)


def _format_confirm_prompt(flow_no: str, pcs_dfn_name: str) -> str:
    """生成执行前的确认提示话术 (说明书指定形态)。

    用 ``\\n\\n`` 段间分隔, 让前端 markdown 渲染为多行 (单 ``\\n``
    在 CommonMark 里会被折叠成空格)。
    """
    return (
        f"{_CONFIRM_PROMPT_HEADER}\n\n"
        f"ID：`{flow_no}`\n\n"
        f"处理过程：{pcs_dfn_name}\n\n"
        "是否确认执行？（回复\"确认\"或\"提交\"以执行）"
    )


def _parse_confirm_context(context_markdown: str) -> Optional[tuple[str, str]]:
    """从上一轮 assistant 输出里解析出待确认执行的 (flow_no, pcs_dfn_name)。

    必须满足:
      1. 包含 _CONFIRM_PROMPT_HEADER (说明上一轮确实是确认提示)
      2. 能从中抽出 ID 与 处理过程

    任一不满足返 None (上层会落到"失效"分支)。
    """
    if not isinstance(context_markdown, str):
        return None
    if _CONFIRM_PROMPT_HEADER not in context_markdown:
        return None
    m_id = re.search(r"ID[：:]\s*`([^`]+)`", context_markdown)
    m_name = re.search(r"处理过程[：:]\s*(.+?)\s*(?:\n|$)", context_markdown)
    if not (m_id and m_name):
        return None
    return m_id.group(1).strip(), m_name.group(1).strip()


# "执行 IE登录" → "IE登录" / "运行报表" → "报表" / "跑 X" → "X" / "启动 Y" → "Y"
def _strip_exec_verb(s: str) -> str:
    """剥掉用户输入两端的礼貌前缀 + 尾部修饰词, 得到核心 RPA 名称.

    覆盖范围 (统一调 rpa_format_tools 里的实现, 保持两处行为一致):
      前缀 (可叠加): [我想/我要]? [请]? [帮我]? (执行|运行|跑|启动|启用)
      尾缀 (可叠加): (这个|这|那个|那)? (应用|处理过程|处理|过程|流程|RPA)?
                     (呢|哈|嘛|啊|呀|吧|啦|哦|哟|噢|嗨)?

    例:
      "帮我执行 IE统一认证登录"             → "IE统一认证登录"
      "帮我执行帮我执行 IE统一认证登录这个" → "IE统一认证登录"
      "帮我执行 X 应用"                      → "X"
      "我想运行报表呢"                       → "报表"
      "X"                                    → "X" (无前后缀, 原样)
    """
    return _strip_user_reply_decoration(s)


def _post_json(url: str, body: dict, label: str) -> tuple[Optional[dict], Optional[str]]:
    """POST 一个 JSON 请求, 返回 (响应字典, 错误描述)。任一非 None。

    日志使用统一标记便于在日志文件中查找:
        【开始发起请求】 - 每次外部 POST 调用的起点
        【请求URL】     - 请求 URL
        【请求参数】     - 请求 body (JSON)
        【响应参数】     - 响应 body (JSON)
        【请求完成】     - 成功返回
        【请求异常】     - 网络 / JSON 解析失败
    grep 任意一个 marker 都能精确捞出本次请求的全貌。
    """
    body_json = json.dumps(body, ensure_ascii=False)
    logger.info(f"【开始发起请求】[{label}]")
    logger.info(f"【请求URL】[{label}] {url}")
    logger.info(f"【请求参数】[{label}] {body_json}")
    try:
        response = requests.post(
            url, json=body,
            headers={"Content-Type": "application/json"},
            timeout=30,
        )
        output = response.json()
        resp_json = json.dumps(output, ensure_ascii=False)
        logger.info(f"【响应参数】[{label}] HTTP {response.status_code} | {resp_json}")
        logger.info(f"【请求完成】[{label}]")
        return output, None
    except requests.RequestException as exc:
        logger.error(f"【请求异常】[{label}] 网络错误: {exc}")
        return None, f"网络错误: {exc}"
    except ValueError as exc:
        logger.error(f"【请求异常】[{label}] 响应非 JSON: {exc}")
        return None, f"响应非 JSON: {exc}"


# ============================================================
# 工具一: query_rpa_apps
# ============================================================
class QueryRpaAppsTool:
    """流程一: 查询当前用户 RPA 应用列表, 返回 markdown 表格 (说明书 3.1)。

    内部步骤:
        1. POST settings.RPA_LIST_URL (service 1)
        2. 校验响应 StYrd==200
        3. 渲染成 3 列 markdown 表格 (序号 / 处理过程 / ID)

    入参:
        pcs_dfn_name: 可选, 流程名模糊关键字, 留空查全部
    返回:
        说明书话术 (成功表格 / 无 RPA / 接口异常), LLM 原样输出
    """

    name = "query_rpa_apps"
    description = (
        "查询当前用户名下所有 RPA 应用, 返回 markdown 表格 (序号/处理过程/ID)。"
        "入参 pcs_dfn_name 可选 (流程名模糊关键字, 留空查全部)。"
        "工具内部已处理网络调用、StYrd 校验、JSON 解析、表格渲染、"
        "失败错误说明, LLM 直接把返回值原样输出即可。"
    )

    def __init__(self, employee_no: str) -> None:
        self.employee_no = employee_no

    @_log_tool_call("query_rpa_apps")
    def execute(self, pcs_dfn_name: str = "") -> ToolResponse:
        # 说明书 3.3 #3 类话术: 接口异常时统一回 "当前查询异常,请稍后重试"
        url = getattr(settings, "RPA_LIST_URL", "")
        if not url:
            logger.error(
                "【配置缺失】settings.RPA_LIST_URL 为空, 工具未发起任何 HTTP 请求, "
                "直接返说明书话术。请在 backend Settings 类里声明 RPA_LIST_URL, "
                "并在 .env 或环境变量里设置目标 URL。"
            )
            return _md("当前查询异常，请稍后重试")

        body = {
            "Timep": _now_timep(),
            "SrDntfr3": str(self.employee_no),
            "PcsDfnName": (pcs_dfn_name or "").strip(),
        }
        output, err = _post_json(url, body, "rpa_list")
        if err:
            logger.error(f"【返异常话术】[query_rpa_apps] 原因: {err}")
            return _md("当前查询异常，请稍后重试")

        # 复用渲染工具 (它自己会做 StYrd 校验)
        rendered = RenderRpaListMarkdownTool.execute(
            response_json=json.dumps(output, ensure_ascii=False)
        )
        # 渲染结果若是错误话术, 把后端原始响应一起打出来便于排查
        rendered_text = _extract_text(rendered)
        if "查询异常" in rendered_text:
            logger.error(
                f"【返异常话术】[query_rpa_apps] StYrd 非 200 或响应结构异常 | "
                f"raw_response={json.dumps(output, ensure_ascii=False)}"
            )
        return rendered


# ============================================================
# 工具二: execute_rpa_by_seq
# ============================================================
class ExecuteRpaBySeqTool:
    """流程二: 执行 RPA 的统一入口。内部按上下文 + 用户回复自动判定:

    0. 上一轮是"确认提示" + 用户整句肯定语气 (确认/提交/确定/好的/可以/
       嗯/是的/OK 等) → 真正调 exec 接口;
       拒绝/否定语气 (取消/算了/不要/不是/不对 等) → 引导菜单
    A. 上一轮有 RPA 列表 markdown, 用户回 "1" / 名称 → 命中 → 返确认提示;
       名称命中多个 → 返带序号的歧义子列表 (下一轮序号以它为准)
    B. 没有上一轮列表, 用户回名称 "执行 X" → 工具内部先 query 再匹配:
        - 唯一命中/唯一候选 → 返确认提示
        - 多个候选 → 返带序号的歧义子列表
        - 0 个 → 提示未匹配
    C. 没有上一轮列表, 用户只回了纯序号 "1" → 提示先查列表

    任何执行都必须先经过"确认提示 → 用户肯定语气"两步, 工具绝不跳过确认
    直接调 exec 接口。
    """

    name = "execute_rpa_by_seq"
    description = (
        "执行 RPA 的统一入口 (含执行前确认机制)。内部自动判定: "
        "(0) 上一轮是确认提示+用户肯定答复 (确认/提交/好的/可以等) → 真正执行; "
        "用户拒绝 (取消/不要/算了等) → 返引导菜单; "
        "(A) 上一轮有 RPA 列表, 用户回序号/名称 → 命中返确认提示, "
        "歧义返带序号的候选子列表; "
        "(B) 无上一轮列表, 用户回名称 → 工具内部先调 query 拿列表再匹配, "
        "唯一候选返确认提示, 多个候选返歧义子列表; "
        "(C) 无上一轮列表, 用户只回纯序号 → 提示先查列表。"
        "入参: context_markdown=上一轮 assistant 完整输出 (可空), "
        "user_reply=本轮用户回复 (序号/名称/确认或拒绝答复)。"
        "工具内部已处理确认判定、query/exec 网络调用、StYrd 校验、话术渲染, "
        "LLM 直接把返回值原样输出即可。"
    )

    def __init__(self, employee_no: str) -> None:
        self.employee_no = employee_no

    @_log_tool_call("execute_rpa_by_seq")
    def execute(
        self, context_markdown: str = "", user_reply: str = ""
    ) -> ToolResponse:
        # Path 0: 确认场景判定.
        #   - 上一轮含确认提示头 + 用户整句是"肯定语气" (确认/提交/确定/好的/
        #     可以/嗯/是的/OK/执行吧 等, 见 _AFFIRM_KEYWORDS) → 真正调 exec.
        #   - 上一轮含确认提示头 + 用户"取消/拒绝/否定"语气 → 引导菜单.
        #   - 用户说肯定词但上一轮没有确认提示 (过期/隔轮) → 引导菜单
        #     (有列表上下文的非 确认/提交 肯定词除外, 落 Branch A 引导).
        # 其它情况落 Branch A / B / C 正常流程.
        reply_stripped = (user_reply or "").strip()
        has_confirm_header = _CONFIRM_PROMPT_HEADER in (context_markdown or "")
        is_affirm = _is_affirmative_reply(reply_stripped)
        contains_confirm_kw = any(
            kw in reply_stripped for kw in _CONFIRM_KEYWORDS
        )

        expired_menu = _md(
            "您好，请问您具体想要做什么呢？\n\n"
            "- 如果想**执行某个RPA**，请告诉我序号（如 1）或处理过程名称\n"
            "- 如果想**查询RPA运行状态**，请说明时间范围"
            "（如 \"查昨天的状态\"、\"查近3天的状态\"等）\n"
            "- 如果想**查询其他RPA应用**，请告诉我关键字"
            "（如 \"查IE相关的RPA\"）\n\n"
            "请告诉我您的具体需求，我会帮您处理。"
        )

        if has_confirm_header:
            # 拒绝优先于肯定: "好的不要执行了" 这类混合句按拒绝处理
            contains_decline = any(
                kw in reply_stripped
                for kw in _REJECT_KEYWORDS + _DECLINE_KEYWORDS_FOR_CONFIRM
            )
            if contains_decline:
                return expired_menu

            if is_affirm:
                parsed = _parse_confirm_context(context_markdown)
                if parsed is not None:
                    flow_no, pcs_dfn_name = parsed
                    return self._call_exec_and_render(
                        flow_no=flow_no, pcs_dfn_name=pcs_dfn_name
                    )
                # 提示头检测到但抽不出 ID/处理过程 → 当失效处理
                return expired_menu

            if contains_confirm_kw:
                # 含"确认/提交"子串但整句不是肯定语气 (如 "确认个啥") → 失效
                return expired_menu
            # 其余 (如直接报新的 RPA 名) → 落 Branch A / B / C

        elif is_affirm:
            # 无确认提示头时的肯定词:
            #   - "确认"/"提交" → 一律失效菜单 (历史约定)
            #   - 其他肯定词 ("好的"/"嗯" 等): 若上一轮有列表, 落 Branch A
            #     让其回 "请告诉我具体名称" 引导; 完全无上下文 → 失效菜单,
            #     避免 Branch B 拿 "好的" 当 RPA 名去查接口.
            if reply_stripped in _CONFIRM_KEYWORDS:
                return expired_menu
            if not _parse_rpa_table(context_markdown):
                return expired_menu

        # 上下文里能解析出 RPA 列表 → Branch A (在该列表里匹配)
        ctx_rows = _parse_rpa_table(context_markdown)
        if ctx_rows:
            return self._execute_in_existing_list(context_markdown, user_reply)

        # 上下文里没有列表 → Branch B / C
        return self._query_then_execute(user_reply)

    # ---------- Branch A: 既有列表里匹配 ----------
    def _execute_in_existing_list(
        self, context_markdown: str, user_reply: str
    ) -> ToolResponse:
        ext = _extract_text(ExtractFlowNoBySeqTool.execute(
            context_markdown=context_markdown, user_reply=user_reply
        ))
        if not ext.startswith("序号提取成功"):
            # 用户输入的名字命中了列表里多个 RPA → 不再回纯文案,
            # 把命中的子集渲染成带序号的歧义列表 (与全量列表同表头).
            # 下一轮用户回 "1" 时, _parse_rpa_table 会优先解析这份缩减
            # 列表, 上一次全量列表的 seq 自动过期.
            if "[AMBIGUOUS_NAME]" in ext:
                ctx_rows = _parse_rpa_table(context_markdown)
                matches = _collect_name_candidates(user_reply, ctx_rows)
                if len(matches) >= 2:
                    # 回显剥过噪音后的 keyword, 让用户看到系统实际搜的是什么
                    kw_disp = (
                        _strip_user_reply_decoration(user_reply)
                        or (user_reply or "").strip()
                    )
                    return _md(render_ambiguous_rpa_md(matches, keyword=kw_disp))
            return _md(_strip_err_code(ext))

        # \b word boundary 防御未来协议里加 "valid=" / "said=" 等带 id 词尾的
        # 字段被误抓 (当前协议只有 seq=/id=/pcs_dfn_name=, 暂无此风险但加固)
        m_flow = re.search(r"\bid=(\S+?)(?:,|$)", ext)
        m_name = re.search(r"pcs_dfn_name=(.+)$", ext)
        if not m_flow or not m_name:
            logger.error(
                f"【返异常话术】[execute_rpa_by_seq] 序号工具返回格式异常: {ext!r}"
            )
            return _md("运行失败，请重试。")
        return _md(_format_confirm_prompt(
            flow_no=m_flow.group(1).strip(),
            pcs_dfn_name=m_name.group(1).strip(),
        ))

    # ---------- Branch B / C: 无列表时, 工具自己 query 再匹配 ----------
    def _query_then_execute(self, user_reply: str) -> ToolResponse:
        # 优先级 0: 否定/无效回复 ("都不是" / "不对" / "不行" 等)
        # → 说明书 3.2 固定话术, 不能让"都不是"被当成 RPA 名拿去查接口
        text = (user_reply or "").strip()
        for kw in _REJECT_KEYWORDS:
            if kw in text:
                return _md(
                    "好的，请告诉我具体的RPA处理过程名称，我再帮您查询。"
                )

        # C: 只回了纯序号但上下文无列表 → 提示先查列表
        seq, seq_err = _parse_user_seq(user_reply)
        if seq is not None:
            return _md(
                "尚未查询 RPA 处理过程列表, 请先说『查询 RPA 处理过程』, "
                "再回复序号执行。"
            )
        if seq_err == "MULTI_SEQ":
            return _md("暂仅支持一次执行一个 RPA, 请回复单个序号或名称。")
        # BAD_REPLY 不在此处直接拒绝; 可能是有效名称, 继续走 B

        # B: 把"执行/运行/跑/启动"等动词前缀剥掉, 取剩下的当 keyword
        keyword = _strip_exec_verb(user_reply) or user_reply.strip()
        if not keyword:
            return _md("好的，请告诉我具体的RPA处理过程名称，我再帮您查询。")

        # B1: 调 list 接口, 让 backend 先做模糊过滤
        url = getattr(settings, "RPA_LIST_URL", "")
        if not url:
            logger.error(
                "【配置缺失】settings.RPA_LIST_URL 为空 (Branch B 内部 query), "
                "工具未发起任何 HTTP 请求。请检查 Settings 类与 .env 里的 RPA_LIST_URL。"
            )
            return _md("当前查询异常，请稍后重试")
        body = {
            "Timep": _now_timep(),
            "SrDntfr3": str(self.employee_no),
            "PcsDfnName": keyword,
        }
        output, err = _post_json(url, body, "rpa_list_for_exec")
        if err:
            logger.error(
                f"【返异常话术】[execute_rpa_by_seq] Branch B query 阶段失败: {err}"
            )
            return _md("当前查询异常，请稍后重试")

        list_md = _extract_text(RenderRpaListMarkdownTool.execute(
            response_json=json.dumps(output, ensure_ascii=False)
        ))

        # B2: 区分 render 工具的三类返回:
        #   (a) "...查询异常..."       → StYrd != 200 / 响应非 JSON, 原样返
        #   (b) "未查询到您名下..."    → 0 条结果, 改用 keyword-specific 引导
        #   (c) "已为您查询到 RPA 处理过程如下:..." → 真成功, 继续解析
        # 之前 bug: (a)/(b) 都会让下面 _parse_rpa_table 解析失败 → rows=[] →
        # 错误地用"未匹配"话术覆盖了真正的接口异常话术。
        if "查询异常" in list_md:
            logger.error(
                f"【返异常话术】[execute_rpa_by_seq] Branch B query StYrd 非 200 | "
                f"raw_response={json.dumps(output, ensure_ascii=False)}"
            )
            return _md(list_md)
        # B2': keyword 查 0 条 → 兜底全量再查一次 + 本地 _match_by_name.
        # 解决用户输入里带白名单外的尾巴 (如 "...登录abc12随便什么") 时,
        # backend 用整串 PcsDfnName 模糊匹配也匹不上的问题. 全量查 + 本地
        # _match_by_name 利用 candidates(剥前缀剥尾缀 / 仅剥前缀 / 原始)
        # 的 contained 子串检查能命中.
        if not list_md.startswith("已为您查询到 RPA 处理过程如下:"):
            fb_body = {
                "Timep": _now_timep(),
                "SrDntfr3": str(self.employee_no),
                "PcsDfnName": "",  # 全量
            }
            fb_output, fb_err = _post_json(url, fb_body, "rpa_list_for_exec_fallback")
            if not fb_err:
                fb_list_md = _extract_text(RenderRpaListMarkdownTool.execute(
                    response_json=json.dumps(fb_output, ensure_ascii=False)
                ))
                if fb_list_md.startswith("已为您查询到 RPA 处理过程如下:"):
                    fb_rows = _parse_rpa_table(fb_list_md)
                    if fb_rows:
                        target, name_err = _match_by_name(user_reply, fb_rows)
                        if target is not None:
                            _seq, name, flow_no = target
                            return _md(_format_confirm_prompt(
                                flow_no=flow_no, pcs_dfn_name=name
                            ))
                        if name_err == "AMBIGUOUS_NAME":
                            matches = _collect_name_candidates(
                                user_reply, fb_rows
                            )
                            if len(matches) >= 2:
                                return _md(
                                    render_ambiguous_rpa_md(matches, keyword=keyword)
                                )
                            return _md(
                                "您的输入匹配到多个RPA，请回复对应的序号或更具体的名称"
                            )
            # 全量也没救 → 用 keyword-specific 未匹配
            return _md(
                f"未匹配到您名下名为『{keyword}』的 RPA 处理过程。\n\n"
                "请回复其他名称, 或说『查询 RPA 处理过程』查看您的全部 RPA 处理过程列表。"
            )

        rows = _parse_rpa_table(list_md)
        if not rows:
            # 兜底: list_md 表面看是成功格式但解析失败 (理论上不该发生)
            logger.error(
                f"【返异常话术】[execute_rpa_by_seq] _parse_rpa_table 解析成功格式的 "
                f"list_md 仍返空, 可能 markdown 渲染格式被改了 | "
                f"list_md={_truncate(list_md, 1000)!r}"
            )
            return _md("当前查询异常，请稍后重试")

        # B3: 名称匹配 - 用 _match_by_name (含剥前后缀候选 + contained 子串)
        target, name_err = _match_by_name(user_reply, rows)
        if target is not None:
            _seq, name, flow_no = target
            return _md(_format_confirm_prompt(flow_no=flow_no, pcs_dfn_name=name))

        # B4: 多个候选 → 把 backend keyword 过滤后的候选渲染成带序号的歧义列表
        # (与全量列表同表头, 下一轮 _parse_rpa_table 会以这份缩减列表为准,
        #  全量列表的 seq 自动过期). 即使 _match_by_name 返了 BAD_REPLY,
        # rows 仍是按 keyword 过滤出来的相关候选, 显示给用户做选择。
        if len(rows) >= 2:
            return _md(render_ambiguous_rpa_md(rows, keyword=keyword))

        # B5: rows 只有 1 条 (backend 按 keyword 过滤后唯一候选) →
        # 即使本地核名子串没对上, 候选也只有它一个, 直接出确认提示
        # 让用户决定执行与否, 不再绕一轮"改名引导"。
        _seq, name, flow_no = rows[0]
        return _md(_format_confirm_prompt(flow_no=flow_no, pcs_dfn_name=name))

    # ---------- 共用: 调 exec API + 渲染结果话术 ----------
    def _call_exec_and_render(self, flow_no: str, pcs_dfn_name: str) -> ToolResponse:
        url = getattr(settings, "RPA_EXEC_URL", "")
        if not url:
            logger.error(
                "【配置缺失】settings.RPA_EXEC_URL 为空, 工具未发起任何 HTTP 请求。"
                "请检查 Settings 类与 .env 里的 RPA_EXEC_URL。"
            )
            return _md("运行失败，请重试。")
        body = {
            "Timep": _now_timep(),
            "SrDntfr3": str(self.employee_no),
            "FlowNo": flow_no,
        }
        output, err = _post_json(url, body, "rpa_exec")
        if err:
            logger.error(
                f"【返异常话术】[execute_rpa_by_seq] exec 阶段网络/JSON 失败: {err}"
            )
            return _md("运行失败，请重试。")
        rendered = RenderRpaExecResultMarkdownTool.execute(
            response_json=json.dumps(output, ensure_ascii=False),
            pcs_dfn_name=pcs_dfn_name,
            flow_no=flow_no,
        )
        rendered_text = _extract_text(rendered)
        if "运行失败" in rendered_text:
            logger.error(
                f"【返异常话术】[execute_rpa_by_seq] exec StYrd 非 200 或缺 TaskId2 | "
                f"flow_no={flow_no} pcs_dfn_name={pcs_dfn_name!r} | "
                f"raw_response={json.dumps(output, ensure_ascii=False)}"
            )
        return rendered


# ============================================================
# 工具三: query_rpa_status_by_text
# ============================================================
class QueryRpaStatusByTextTool:
    """流程三: 从用户原始输入提取日期区间, 校验 3 条规则, 查询 RPA 运行状态。

    说明书 3.3 对应。

    内部步骤:
        1. extract_rpa_status_range(text) 提取 start_date/end_date/description
             - NOT_RECOGNIZED (无日期) → 传空 BegTm/EndTm 查全部
             - END_AFTER_TODAY → 说明书话术 "处理过程运行状态的查询仅支持当天及以前"
             - 其他规则错 → 友好说明 (区间过长 / 本月未到 N 号等)
        2. 调 service 3 (POST settings.RPA_STATUS_URL)
        3. 校验响应 StYrd==200, 翻译 WrknSt 状态码, 渲染 6 列 markdown 表格
             (序号 / ID / 设计器名称 / 发起时间 / 结束时间 / 运行状态)
        4. 空结果 → "根据您输入(的关键词「xxx」)，未查询到匹配的处理过程"
           接口异常 → "当前查询异常，请稍后重试"

    入参:
        text: 必传, 用户原始输入整句话 (含日期表达, 如 "近三天的 RPA 状态")
    返回:
        说明书话术, LLM 原样输出
    """

    name = "query_rpa_status_by_text"
    description = (
        "查询 RPA 运行状态: 从用户原始输入中自动提取日期区间 + 处理过程名关键字, "
        "校验 3 条业务规则 (end>=start、end<=today、区间≤8天), "
        "通过后查询该区间内匹配的 RPA 执行记录, 返回 markdown 状态表格 "
        "(含 WrknSt 状态码翻译)。"
        "入参: text=用户原始输入整句话 (必传)。"
        "工具内部会自动剥掉日期/查询动词/状态名词/客气词等噪音, "
        "把剩下的当 RPA 名关键字传给后端做 substring 模糊匹配; "
        "若剥光后为空, 则查全部。"
        "LLM **不需要也不应当**自己抽关键字, 整句原文传给 text 即可。"
        "工具内部已处理日期解析、关键字抽取、规则校验、网络调用、StYrd 校验、"
        "状态码翻译、表格渲染, LLM 直接把返回值原样输出即可。"
    )

    def __init__(self, employee_no: str) -> None:
        self.employee_no = employee_no

    @_log_tool_call("query_rpa_status_by_text")
    def execute(self, text: str = "", pcs_dfn_name: str = "") -> ToolResponse:
        # 0. 处理过程名关键字: 工具内部抽取, **不再依赖** LLM 传 pcs_dfn_name.
        #    pcs_dfn_name 仅作 LLM 显式覆盖通道 (一般传空); 工具优先用它,
        #    否则从 text 里剥噪音抽 keyword.
        explicit_kw = (pcs_dfn_name or "").strip()
        if explicit_kw:
            # LLM 显式给了 → 仍剥一次防御性的噪音, 容错 "IE 相关的" 这种宽抽
            keyword = extract_status_keyword(explicit_kw) or explicit_kw
        else:
            keyword = extract_status_keyword(text)

        # 1. 提取日期区间
        #    - 成功 → 走该区间
        #    - NOT_RECOGNIZED (未提到日期) → 查全部, BegTm/EndTm 传空字符串
        #    - 其他错误码 (NOT_REACHED / END_AFTER_TODAY / RANGE_TOO_LONG 等)
        #      → 返回说明书话术 (END_AFTER_TODAY 已对齐 3.3 #4)
        ext = _extract_text(ExtractRpaStatusRangeTool.execute(text=text))

        start_date = ""
        end_date = ""
        description = ""

        if ext.startswith("状态区间提取成功"):
            m_sd = re.search(r"start_date=(\d{4}-\d{2}-\d{2})", ext)
            m_ed = re.search(r"end_date=(\d{4}-\d{2}-\d{2})", ext)
            m_desc = re.search(r"description=(.+)$", ext)
            if not (m_sd and m_ed and m_desc):
                logger.error(
                    f"【返异常话术】[query_rpa_status_by_text] 日期工具返回格式异常: {ext!r}"
                )
                return _md("当前查询异常，请稍后重试")
            start_date = m_sd.group(1)
            end_date = m_ed.group(1)
            description = m_desc.group(1).strip()
        elif "[NOT_RECOGNIZED]" in ext:
            # 用户没说时间 → 查全部, 空 BegTm/EndTm
            pass
        else:
            # 已是说明书话术 (如 END_AFTER_TODAY → "处理过程运行状态的查询仅支持当天及以前")
            return _md(_strip_err_code(ext))

        # 2. 查询状态接口 (说明书 3.3 #3: 接口异常 → 当前查询异常,请稍后重试)
        url = getattr(settings, "RPA_STATUS_URL", "")
        if not url:
            logger.error(
                "【配置缺失】settings.RPA_STATUS_URL 为空, 工具未发起任何 HTTP 请求。"
                "请检查 Settings 类与 .env 里的 RPA_STATUS_URL。"
            )
            return _md("当前查询异常，请稍后重试")
        body = {
            "Timep": _now_timep(),
            "SrDntfr3": str(self.employee_no),
            "PcsDfnName": keyword,
            "BegTm": start_date,
            "EndTm": end_date,
        }
        output, err = _post_json(url, body, "rpa_status")
        if err:
            logger.error(f"【返异常话术】[query_rpa_status_by_text] 原因: {err}")
            return _md("当前查询异常，请稍后重试")

        # 3. 渲染状态表格 (6 列 markdown, 含说明书的固定标题/空话术)
        #    把抽出的关键字透传给渲染层:
        #      有 → intro 变 "根据您输入的关键词「xxx」，..."
        #      无 → intro 变 "根据您输入，..."
        rendered = RenderRpaStatusMarkdownTool.execute(
            response_json=json.dumps(output, ensure_ascii=False),
            description=description,
            start_date=start_date,
            end_date=end_date,
            pcs_dfn_keyword=keyword,
        )
        rendered_text = _extract_text(rendered)
        if "查询异常" in rendered_text:
            logger.error(
                f"【返异常话术】[query_rpa_status_by_text] StYrd 非 200 或响应异常 | "
                f"raw_response={json.dumps(output, ensure_ascii=False)}"
            )
        return rendered


# ============================================================
# 注册到 Toolkit
# ============================================================
def register_rpa_tools(toolkit, employee_no: str) -> None:
    """rpa_management skill 注册三个高层工具:

      query_rpa_apps             流程一 (查询列表 + 渲染)
      execute_rpa_by_seq         流程二 (抽 FlowNo + 执行 + 渲染)
      query_rpa_status_by_text   流程三 (抽日期 + 查状态 + 渲染)

    用法:
        from src.tools.local_tools.rpa_tools import register_rpa_tools
        register_rpa_tools(my_toolkit, employee_no="12040308")

    内部辅助类 (RenderRpa* / ExtractFlowNoBySeq* / ExtractRpaStatusRange*)
    保留在各自文件里供本工具或别的 skill 复用, 不需要 LLM 直接调,
    因此不通过本函数注册。
    """
    tools = (
        QueryRpaAppsTool(employee_no),
        ExecuteRpaBySeqTool(employee_no),
        QueryRpaStatusByTextTool(employee_no),
    )
    for tool in tools:
        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
        print(f"RPA 工具: {tool.name} ✓")
