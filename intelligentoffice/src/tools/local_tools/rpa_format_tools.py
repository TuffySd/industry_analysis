"""RPA 管理 skill 的纯逻辑辅助工具（无网络、无 LLM）。

把流程里"解析 JSON / 检查 StYrd / 翻译状态码 / 拼装 Markdown / 抽 FlowNo"
这些确定性的活全部从 LLM 手里拿过来，由这 4 个工具完成。

工具一: render_rpa_list_markdown
    入参: response_json (query_rpa_apps 的响应 JSON 字符串)
    出参: 拼好的 markdown 表格（含 序号 / 处理过程 / FlowNo 三列）
          或失败 markdown
    自动: 解析 JSON / 检查 StYrd == "200" / 取 LstPrcdrInfo / 拼表

工具二: extract_flow_no_by_seq
    入参: context_markdown (上一轮 assistant 输出的 RPA 列表 markdown)
          user_reply (用户本轮回复, 如 "1" / "第 2 个" / "执行 3" 等)
    出参: 成功 -> "序号提取成功: seq=N, id=xxx, pcs_dfn_name=yyy"
          失败 -> "序号提取错误[<code>]: <说明>"
    自动: 正则解析 markdown 表格 / 解析序号 / 校验越界 / 取对应 FlowNo

工具三: render_rpa_exec_result_markdown
    入参: response_json (execute_rpa_app 的响应) + pcs_dfn_name (展示用)
    出参: 成功 markdown (含 TaskId2) 或失败 markdown

工具四: render_rpa_status_markdown
    入参: response_json (query_rpa_status 的响应) + description (区间描述) +
          start_date / end_date
    出参: 拼好的 markdown 状态表格 (WrknSt 已翻译) 或空结果 / 失败 markdown

所有工具都按 "StYrd == '200'" 判定接口成功，与底层接口契约一致。
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from agentscope.message import TextBlock
from agentscope.tool import ToolResponse


# WrknSt 状态码 → (中文, 图标)
_WRKN_ST_MAP: Dict[str, Tuple[str, str]] = {
    "-1": ("待运行", "⏸️"),
    "0":  ("运行中", "🔄"),
    "1":  ("完成",   "✅"),
    "2":  ("异常",   "❌"),
    "3":  ("预警",   "⚠️"),
    "4":  ("取消",   "⊘"),
    "5":  ("停止",   "⏹️"),
}


def _ok(text: str) -> ToolResponse:
    return ToolResponse(content=[TextBlock(type="text", text=text)])


def _md_err(title: str, reason: str) -> ToolResponse:
    return _ok(f"### ❌ {title}失败\n\n失败原因：{reason}")


def _safe_json_loads(s: str) -> Tuple[Optional[Any], Optional[str]]:
    """返回 (data, error_message). 任一非 None。"""
    if not isinstance(s, str) or not s.strip():
        return None, "响应为空"
    try:
        return json.loads(s), None
    except Exception as exc:
        return None, f"响应不是合法 JSON：{exc}"


def _extract_svc_body(response_json: str) -> Tuple[Optional[Dict], Optional[str]]:
    """从原始响应 JSON 字符串里取 Body.SvcBody，并按 StYrd=="200" 判定成功。
    返回 (svc_body, error_message)。任一非 None。
    """
    data, err = _safe_json_loads(response_json)
    if err:
        return None, err
    if not isinstance(data, dict):
        return None, "响应顶层不是 JSON 对象"
    body = data.get("Body") or {}
    svc_body = body.get("SvcBody") or {}
    if not isinstance(svc_body, dict):
        return None, "响应里 Body.SvcBody 不存在或类型错误"
    st_yrd = str(svc_body.get("StYrd", ""))
    if st_yrd != "200":
        # 业务失败：取最有用的错误描述
        reason = (
            svc_body.get("ReturnInfo")
            or (body.get("RspSvcHeader") or {}).get("RetMsg")
            or f"接口返回 StYrd={st_yrd!r}"
        )
        return None, str(reason)
    return svc_body, None


# ============================================================
# 工具一：render_rpa_list_markdown
# ============================================================
class RenderRpaListMarkdownTool:
    """把 query_rpa_apps 的响应渲染成 Markdown 表格。"""

    name = "render_rpa_list_markdown"
    description = (
        "解析 query_rpa_apps 的响应 JSON 字符串, 自动校验 StYrd==200, "
        "并拼装成 Markdown 表格 (3 列: 序号 / 处理过程 / ID)。"
        "成功直接返回 markdown, 失败返回 markdown 错误说明。"
        "LLM 直接把返回值原样输出即可。"
    )

    @staticmethod
    def execute(response_json: str = "") -> ToolResponse:
        svc_body, err = _extract_svc_body(response_json)
        # 接口异常 (说明书 3.3 #3 类话术): 当前查询异常,请稍后重试
        if err:
            return _ok("当前查询异常，请稍后重试")

        rpas = svc_body.get("LstPrcdrInfo") or []
        if not isinstance(rpas, list):
            return _ok("当前查询异常，请稍后重试")

        # 说明书 3.1: 无 RPA 时的固定话术
        if len(rpas) == 0:
            return _ok("未查询到您名下的RPA处理过程，请前往浦发RPA创建RPA处理过程")

        # 3 列 markdown 表格 (用户指定的形态): 序号 / 处理过程 / FlowNo
        lines = ["已为您查询到 RPA 处理过程如下:", ""]
        lines.append("| 序号 | 处理过程 | ID |")
        lines.append("|---|---|---|")
        for i, r in enumerate(rpas, 1):
            name = (r.get("PcsDfnName") or "").strip() or "(无名称)"
            flowno = (r.get("FlowNo") or "").strip()
            lines.append(f"| {i} | {name} | `{flowno}` |")
        lines.append("")
        lines.append(
            "直接输入序号（如 `1`）或处理过程名称（如 `IE统一认证登录`），"
            "即可为您执行对应处理过程。"
        )
        return _ok("\n".join(lines))


# ============================================================
# 工具二：extract_flow_no_by_seq
# ============================================================
# 用户回复解析: "1" / "第 1 个" / "执行 2" / "跑 3" / "运行序号 4" 等
# 多选词 (说明书未支持全部执行): "全部" / "所有" / "all"。"都" 单独太宽,
# 会把"都不是"误判为多选, 因此不放进多选关键词。
# 否定词 (说明书 3.2 例: "都不是" / "不对") → 走 BAD_REPLY → 说明书固定话术。
_REJECT_KEYWORDS = (
    "不是", "不对", "都不", "不正确", "不行", "都错", "都不对",
    "没有", "没找到", "都没",
)
_MULTI_KEYWORDS = ("全部", "所有", "all", "ALL", "everyone", "every")

# 中文数字字典 (序号场景仅用 1~10 足够)
_CN_SEQ_NUM = {
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}

# 整体序号模式: 必须整段匹配, 否则不当序号 (避免名称里的 "一" / "RPA-2024"
# 被误抽成 seq):
#   <可选 第/序号/执行/跑/运行/启动 + 空白>
#   <阿拉伯数字 或 中文数字>
#   <可选 个 + 空白>
_SEQ_PATTERN = re.compile(
    r"^\s*(?:第|序号|执行|跑|运行|启动)?\s*"
    r"(\d+|[一二两三四五六七八九十])"
    r"\s*(?:个|号)?\s*$"
)


def _parse_user_seq(user_reply: str) -> Tuple[Optional[int], Optional[str]]:
    """从用户回复里解析出一个序号 (1~99)。

    只在整段输入符合序号模式时才返回 seq, 否则返回 (None, 'BAD_REPLY')
    让上层走名称匹配。这避免了把 "IE统一认证登录" 里的 "一" 当 seq=1 处理。

    返回 (seq, error_code)。任一非 None。
    """
    if not isinstance(user_reply, str) or not user_reply.strip():
        return None, "BAD_REPLY"
    text = user_reply.strip()
    # 否定词 → BAD_REPLY (说明书 3.2 固定话术) — 必须在 MULTI_SEQ 之前
    for kw in _REJECT_KEYWORDS:
        if kw in text:
            return None, "BAD_REPLY"
    # 多选词 → 暂不支持
    for kw in _MULTI_KEYWORDS:
        if kw in text:
            return None, "MULTI_SEQ"
    # 多个独立阿拉伯数字 → 多选意图 (RPA-2024 这种连号会被当 1 个数字)
    if len(re.findall(r"\d+", text)) > 1:
        return None, "MULTI_SEQ"

    m = _SEQ_PATTERN.match(text)
    if not m:
        # 不符合序号模式 → 让上层尝试名称匹配
        return None, "BAD_REPLY"

    raw = m.group(1)
    if raw.isdigit():
        n = int(raw)
        if 1 <= n <= 99:
            return n, None
        return None, "BAD_REPLY"
    n = _CN_SEQ_NUM.get(raw)
    if n is None:
        return None, "BAD_REPLY"
    return n, None


def _parse_rpa_table(context_markdown: str) -> List[Tuple[int, str, str]]:
    """从 markdown 文本里解析出 RPA 列表表格 (3 列)。
    返回 [(seq, pcs_dfn_name, flow_no), ...]

    严格模式 (防御深度):
        1. 必须先找到表头 `| 序号 | 处理过程 | FlowNo |`
        2. 紧接着必须是分隔行 `|---|---|---|`
        3. 之后连续的 `| N | name | `flow` |` 行才被当数据
        4. 一旦遇到非数据行立刻停 (不会跨段误吃)

    这样可避免 LLM 把不相关的 markdown (旧消息 / 其他三列表格)
    误传成 context_markdown 时, 抽到错的 FlowNo。
    """
    if not isinstance(context_markdown, str):
        return []

    lines = context_markdown.splitlines()
    header_re = re.compile(
        r"^\s*\|\s*序号\s*\|\s*处理过程\s*\|\s*ID\s*\|\s*$"
    )
    sep_re = re.compile(r"^\s*\|\s*-{2,}\s*\|\s*-{2,}\s*\|\s*-{2,}\s*\|\s*$")
    row_re = re.compile(
        r"^\s*\|\s*(\d{1,2})\s*\|\s*([^|]+?)\s*\|\s*`([^`]+)`\s*\|\s*$"
    )

    header_idx = -1
    for i, ln in enumerate(lines):
        if header_re.match(ln):
            header_idx = i
            break
    if header_idx < 0:
        return []
    if header_idx + 1 >= len(lines) or not sep_re.match(lines[header_idx + 1]):
        return []

    rows: List[Tuple[int, str, str]] = []
    for ln in lines[header_idx + 2:]:
        m = row_re.match(ln)
        if not m:
            break  # 一旦遇到非数据行立刻停止
        try:
            seq = int(m.group(1))
            name = m.group(2).strip()
            flow_no = m.group(3).strip()
            if seq >= 1 and flow_no:
                rows.append((seq, name, flow_no))
        except ValueError:
            break

    seen = set()
    deduped: List[Tuple[int, str, str]] = []
    for r in rows:
        if r[0] not in seen:
            seen.add(r[0])
            deduped.append(r)
    deduped.sort(key=lambda x: x[0])
    return deduped


# 礼貌前缀, 1 个或多个:
#   [那就/那/好的/好/嗯/哦]? [，,]? [我想/我要]? [请]? [帮我]? (执行/运行/跑/启动/启用)
# 用 (?:...)+ 让叠词 "帮我执行帮我执行 X" 也能剥到底.
# 填充词 (好的/那就 等) 单独出现不剥 (每个重复单元必须含动词),
# 正则回溯保证 "执行好运报表" 不会误吃名字开头的 "好".
_USER_REPLY_VERB_PREFIX = re.compile(
    r"^\s*"
    r"(?:"
    r"(?:(?:那就|那|好的|好|嗯|哦)\s*[，,。!！]*\s*)?"
    r"(?:我\s*[想要]\s*)?"
    r"(?:请\s*)?"
    r"(?:帮\s*我\s*)?"
    r"(?:执行|运行|跑|启动|启用)"
    r"\s*"
    r")+"
)

# 尾缀: 末尾的限定词 + 通用名词 + 语气词, 1 个或多个连续出现.
# 例: "...这个处理过程" / "...应用" / "...呢" / "...这个" / "...哈"
_USER_REPLY_SUFFIX = re.compile(
    r"\s*(?:"
    r"(?:这个|这|那个|那)"             # 限定词
    r"|(?:应用|处理过程|处理|过程|流程|RPA|rpa)"  # 通用名词
    r"|(?:呢|哈|嘛|啊|呀|吧|啦|哦|哟|噢|嗨)"     # 语气词
    r")+\s*$"
)


def _strip_user_reply_verb(s: str) -> str:
    """只剥礼貌前缀, 不剥尾缀."""
    if not isinstance(s, str):
        return ""
    return _USER_REPLY_VERB_PREFIX.sub("", s).strip()


def _strip_user_reply_decoration(s: str) -> str:
    """剥掉用户输入的两端修饰:
        - 前缀: [我想/我要]? [请]? [帮我]? (执行/运行/跑/启动/启用) (可叠加)
        - 尾缀: (这个/这/那个/那)? + (应用/处理过程/处理/过程/流程/RPA)? +
                (呢/哈/嘛/啊/呀/吧/啦/哦/哟) (可叠加)
    提取核心 RPA 名称.

    例:
      "帮我执行 IE统一认证登录"             → "IE统一认证登录"
      "帮我执行帮我执行 IE统一认证登录这个处理过程" → "IE统一认证登录"
      "帮我执行 IE统一认证登录应用"          → "IE统一认证登录"
      "帮我执行 IE统一认证登录处理"          → "IE统一认证登录"
      "帮我执行 IE统一认证登录这个"          → "IE统一认证登录"
      "帮我执行 IE统一认证登录呢"            → "IE统一认证登录"
      "帮我执行 IE统一认证登录哈"            → "IE统一认证登录"
    """
    if not isinstance(s, str):
        return ""
    s = _USER_REPLY_VERB_PREFIX.sub("", s)
    s = _USER_REPLY_SUFFIX.sub("", s)
    return s.strip()


# 全角括号 → 半角括号映射 (匹配前归一化, 让"邮件统计(测试)"能命中
# 后端存的"邮件统计（测试）", 反之亦然; 顺带覆盖全角方括号)
_PAREN_NORM_MAP = str.maketrans({
    "（": "(", "）": ")",
    "【": "[", "】": "]",
    "［": "[", "］": "]",
})


def _norm_for_match(s: str) -> str:
    """名称匹配前的归一化: 去全部空白 + 全角括号转半角。"""
    return re.sub(r"\s+", "", s or "").translate(_PAREN_NORM_MAP)


def _match_by_name(
    user_reply: str, rows: List[Tuple[int, str, str]]
) -> Tuple[Optional[Tuple[int, str, str]], Optional[str]]:
    """按名称从列表里匹配出唯一一个 RPA。
    匹配策略 (按优先级):
        1. 完全相等 (忽略两端空白)
        2. 用户输入是名称的子串 (如 "IE" → "IE统一认证登录")
        3. 名称是用户输入的子串 (如 "执行 IE登录" → 命中名为 "IE登录" 的 RPA)
    匹配过程忽略所有空白字符的差异, 中英文括号 () / （） 互通。

    🔧 关键改进: 先用剥掉"帮我执行/请执行/我想执行"等礼貌前缀后的版本试一遍,
    再用原始 reply 作兜底. 这样 "帮我执行 IE登录" 这种输入能直接命中 "IE登录"
    (而不是用整个"帮我执行IE登录"去找子串导致漏匹配).

    返回 (target_row, error_code)。任一非 None。
    """
    if not isinstance(user_reply, str) or not user_reply.strip():
        return None, "BAD_REPLY"

    # 候选 reply 按"剥得越狠越优先"排列, 依次尝试:
    #   1. 剥前缀 + 剥尾缀 (最干净, 最可能命中)
    #   2. 仅剥前缀 (兼容 "帮我执行 RPA名" 这种用户输入里 "名" 包含字面"应用"的边界场景)
    #   3. 原始 reply 兜底
    decoration_strip = _strip_user_reply_decoration(user_reply)
    verb_only_strip = _strip_user_reply_verb(user_reply)
    original = user_reply.strip()
    candidates: List[str] = []
    for c in (decoration_strip, verb_only_strip, original):
        if c and c not in candidates:
            candidates.append(c)

    norm_rows = [(r, _norm_for_match(r[1])) for r in rows]

    for candidate in candidates:
        norm_reply = _norm_for_match(candidate)
        if not norm_reply:
            continue

        # 1) 完全相等
        exact = [r for r, n in norm_rows if n == norm_reply and n]
        if len(exact) == 1:
            return exact[0], None
        if len(exact) > 1:
            return None, "AMBIGUOUS_NAME"

        # 2) 名称作为子串出现在用户输入里 (用户说 "执行 IE登录" → 命中)
        contained = [
            r for r, n in norm_rows
            if n and len(n) >= 2 and n in norm_reply
        ]
        if len(contained) == 1:
            return contained[0], None
        if len(contained) > 1:
            contained.sort(key=lambda r: len(r[1]), reverse=True)
            return contained[0], None

        # 3) 用户输入是名称的子串 (用户说 "IE" → 命中包含 "IE" 的所有 RPA)
        if len(norm_reply) >= 2:
            substr = [
                r for r, n in norm_rows
                if n and norm_reply in n
            ]
            if len(substr) == 1:
                return substr[0], None
            if len(substr) > 1:
                return None, "AMBIGUOUS_NAME"

    return None, "BAD_REPLY"


# ============================================================
# 歧义列表渲染 (复用 RenderRpaListMarkdown 的表头格式, 让下一轮
# Branch A 能直接 _parse_rpa_table 解析这份缩减后的列表, 用户回
# "1" 就匹配到这个歧义子集的第 1 项, 不会"撞"到上一次全量列表的
# 第 1 项, 自然实现"全量列表过期"语义.)
# ============================================================
def _collect_name_candidates(
    user_reply: str, rows: List[Tuple[int, str, str]]
) -> List[Tuple[int, str, str]]:
    """从 rows 里收集所有"按名字疑似匹配" user_reply 的候选 (可能 0/1/多)。

    与 ``_match_by_name`` 的判定规则一致 (剥礼貌词候选 + 三种子串方向),
    区别只是这里返回**全部命中**, 不在 >1 时报错。

    用途: 当上层判定 AMBIGUOUS_NAME 时, 拿到这批候选去渲染歧义列表。
    """
    if not isinstance(user_reply, str) or not user_reply.strip() or not rows:
        return []

    decoration_strip = _strip_user_reply_decoration(user_reply)
    verb_only_strip = _strip_user_reply_verb(user_reply)
    original = user_reply.strip()
    candidates: List[str] = []
    for c in (decoration_strip, verb_only_strip, original):
        if c and c not in candidates:
            candidates.append(c)

    norm_rows = [(r, _norm_for_match(r[1])) for r in rows]
    seen_flow: set = set()
    matched: List[Tuple[int, str, str]] = []

    for candidate in candidates:
        norm_reply = _norm_for_match(candidate)
        if not norm_reply:
            continue
        added_this_round = False
        for r, n in norm_rows:
            if r[2] in seen_flow:
                continue
            if not n:
                continue
            hit = (
                n == norm_reply
                or (len(n) >= 2 and n in norm_reply)
                or (len(norm_reply) >= 2 and norm_reply in n)
            )
            if hit:
                matched.append(r)
                seen_flow.add(r[2])
                added_this_round = True
        if added_this_round:
            break  # 用第一个能命中的候选, 避免不同剥法导致重复扩展

    return matched


def render_ambiguous_rpa_md(
    matches: List[Tuple[int, str, str]], keyword: str = ""
) -> str:
    """把歧义候选渲染成与 `RenderRpaListMarkdownTool` 同表头的 markdown,
    使得下一轮用户回 ``1`` 时, 上层 `_parse_rpa_table` 能解析这份缩减列表,
    Branch A 直接命中这个歧义子集 → 上一次全量列表的 seq 自动过期。

    保持表头与数据行格式严格一致:
        | 序号 | 处理过程 | ID |
        |---|---|---|
        | 1 | <name> | `<flow_no>` |

    keyword: 用户实际命中后端模糊匹配的关键字 (剥过噪音的版本). 非空时
    intro 会回显 "您输入的关键词「xxx」", 与状态查询表头同句式, 方便
    用户校对系统抽到的关键字是否符合预期。
    """
    n = len(matches)
    kw = (keyword or "").strip()
    kw = re.sub(r"\s+", " ", kw)
    if len(kw) > 80:
        kw = kw[:80] + "…"
    intro = (
        f"您输入的关键词「{kw}」匹配到 {n} 个RPA，请回复对应的序号或更具体的名称:"
        if kw
        else f"您的输入匹配到 {n} 个RPA，请回复对应的序号或更具体的名称:"
    )
    lines: List[str] = [
        intro,
        "",
        "| 序号 | 处理过程 | ID |",
        "|---|---|---|",
    ]
    for i, r in enumerate(matches, 1):
        _, name, flow_no = r
        name_disp = (name or "").strip() or "(无名称)"
        flow_disp = (flow_no or "").strip()
        lines.append(f"| {i} | {name_disp} | `{flow_disp}` |")
    return "\n".join(lines)


# ============================================================
# 状态查询关键词抽取
# ============================================================
# 把"日期/动词/客气词/通用名词/语气词"剥掉, 剩下的当 RPA 处理过程
# 名关键字, 透传给后端做 substring 匹配. 与 execute 流程的
# _strip_user_reply_decoration 思路一致, 但词表针对"查状态"场景.
#
# 各类别**长串放前面**, 避免短串先 match 把长串切碎
# (如 "查询" 必须排在 "查" 前面, 不然 "查询" 会被切成 "查"+"询").
_STATUS_NOISE_PATTERN = re.compile(
    r"(?:"
    # ---- 日期关键词 ----
    # **复合 pattern 必须排在单点 pattern 之前**, 否则 "今天" 会先
    # 把 "3号到今天" 中的 "今天" 抢走, 留下 "3号到 " 尾巴.
    # 复合 pattern 都允许前导 \s*, 防止短模式从空格之后开抢
    # "N月N日 到 N月N日"
    r"\s*\d+\s*月\s*\d+\s*[日号]\s*到\s*\d+\s*月\s*\d+\s*[日号]|"
    # "N号 到 今天/昨天/前天/大前天" (关键词右侧)
    r"\s*\d+\s*[日号]\s*到\s*(?:大前天|前天|昨天|今天|昨日|今日)|"
    # "上月N号到N号" / "N号到N号" / "上月N号" / "N号"
    r"(?:上月|本月|这个月|上个月)?\s*\d+\s*[日号](?:\s*到\s*\d+\s*[日号])?|"
    r"\d+\s*月\s*\d+\s*[日号]|"
    r"\d+\s*[-/]\s*\d+\s*[-/]\s*\d+|"
    # 单点 (放在所有复合之后)
    r"大前天|大后天|前天|后天|"
    r"今天|今日|昨天|昨日|明天|明日|"
    # 星期 N 必须排在 "本周/上周" 之前, 否则 "本周三" 会被 "本周"
    # 抢走留下 "三" 污染 keyword
    r"(?:上+|下+|本|这)?(?:周|星期|礼拜)[一二三四五六日天]|周末|"
    r"上个星期|下个星期|上一星期|下一星期|"
    r"上个月|下个月|上一月|下一月|"
    r"本周|这周|上周|下周|上星期|下星期|"
    r"本月|这个月|上月|下月|"
    # 年 / 月份 (避免 "五月份" / "2026年6月" / 裸 "5月" 污染 keyword)
    r"今年|去年|明年|前年|\d{4}\s*年|"
    r"[一二三四五六七八九十]+\s*月份?|\d+\s*月份?|"
    # 半年 / 季度 / 月初月底年初年底 (同为日期语义, 不能漏进 keyword)
    r"(?:上|下)?半年|第?[一二三四1234]\s*季度|[Qq][1-4]|"
    r"月初|月中|月底|月末|年初|年中|年底|年末|季初|季末|"
    r"(?:近|最近|过去|前)\s*[0-9一二两三四五六七八九十百]+\s*天|"
    r"(?:近|最近|过去|前)\s*一?周|"
    # ---- 查询动词 ----
    r"查询|查看|看一下|看下|看看|查|看|瞅瞅|瞅一下|瞅|"
    # ---- 状态名词 / 评价词 ----
    r"运行状态|运行情况|执行情况|执行状态|任务状态|"
    r"跑得怎么样|跑的怎么样|跑得如何|跑的如何|"
    r"跑得|跑的|怎么样|如何|状态|"
    # ---- 客气前缀 ----
    r"请帮我|帮我|请|帮|我想|我要|"
    # ---- 主语 ----
    r"我的|我|"
    # ---- 修饰 / 指代 ----
    r"相关的|相关|关于|有关|"
    r"这个|那个|这|那|"
    # ---- RPA 字面 ----
    r"RPA|rpa|Rpa|"
    # ---- 处理过程通称 ----
    r"处理过程|处理流程|应用|处理|过程|流程|任务|"
    # ---- 结构词 / 语气词 ----
    r"的|呢|哈|嘛|啊|呀|吧|啦|哦|哟"
    r")",
    flags=re.IGNORECASE,
)


def extract_status_keyword(text: str) -> str:
    """从用户原话里抽出 RPA 处理过程名关键字.

    把日期表达 / 查询动词 / 状态名词 / 客气词 / 通用名词 / 语气词
    等"噪音"通通剥掉, 剩下的当 keyword 传给后端做 substring 匹配。
    若剥光后是空串 → 视为"查全部", 返回 ""。

    多片段处理: RPA 名中段若含噪音词 (如 "对账任务跑批" 的 "任务"),
    剥完会留下带空格的多个片段 ("对账 跑批"), 整串带空格传后端做
    substring 必失败。因此含 CJK 时取**最长片段** ("对账") —— 单片段
    依然能 substring 命中原名。纯 ASCII (英文名可能真含空格) 保持原样。

    例:
        "查 IE 相关的 RPA 状态"                → "IE"
        "看一下托管的处理过程昨天跑得怎么样"  → "托管"
        "查 RPA 状态"                          → ""
        "近三天的 RPA 状态"                    → ""
        "查我的报销审核应用上月 28 号的状态"   → "报销审核"
        "查 5 月 1 日到 5 月 5 日的 RPA 运行状态" → ""
        "查 IE 状态"                           → "IE"
        "查 对账任务跑批 的状态"               → "对账" (取最长片段)
    """
    s = (text or "").strip()
    if not s:
        return ""
    s = _STATUS_NOISE_PATTERN.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip(" ，。、？！,.!?；;：:")
    if " " in s and re.search(r"[一-鿿]", s):
        fragments = s.split(" ")
        s = max(fragments, key=len)
    return s


class ExtractFlowNoBySeqTool:
    """从上一轮 RPA 列表 markdown 中, 根据用户回复 (序号或名称) 提取 FlowNo。"""

    name = "extract_flow_no_by_seq"
    description = (
        "解析上一轮 assistant 输出的 RPA 列表 markdown, "
        "结合本轮用户的短回复 (序号如 '1'/'第 2 个'/'执行 3', 或处理过程名称 "
        "如 'IE统一认证登录'/'执行报表生成'), 提取对应的 FlowNo 和 PcsDfnName。"
        "成功返回 'seq=N, id=xxx, pcs_dfn_name=yyy', "
        "失败返回 '错误[<code>]: <说明>'。"
    )

    @staticmethod
    def execute(
        context_markdown: str = "", user_reply: str = ""
    ) -> ToolResponse:
        rows = _parse_rpa_table(context_markdown)
        if not rows:
            return _ok(
                "序号提取错误[NO_LIST]: 未在上一轮对话里找到 RPA 列表表格，"
                "请先查询 RPA 列表（说『查询 RPA 应用』）"
            )

        # 第一步: 解析序号
        seq, err_code = _parse_user_seq(user_reply)

        if err_code == "MULTI_SEQ":
            return _ok(
                "序号提取错误[MULTI_SEQ]: 暂仅支持一次执行一个 RPA，"
                "请回复单个序号（如 '1'）"
            )

        # 第二步: 拿到序号 → 直接走序号匹配
        if seq is not None:
            max_seq = max(r[0] for r in rows)
            if seq < 1 or seq > max_seq:
                return _ok(
                    f"序号提取错误[OUT_OF_RANGE]: 序号 {seq} 不存在，"
                    f"当前共 {max_seq} 个 RPA，请回复 1 ~ {max_seq} 之间的序号"
                )
            target = next((r for r in rows if r[0] == seq), None)
            if not target:
                return _ok(
                    f"序号提取错误[OUT_OF_RANGE]: 找不到序号 {seq} 对应的 RPA"
                )
            _seq, name, flow_no = target
            return _ok(
                f"序号提取成功: seq={_seq}, id={flow_no}, pcs_dfn_name={name}"
            )

        # 第三步: 序号提不出来 → 尝试按名称匹配
        target, name_err = _match_by_name(user_reply, rows)
        if name_err == "AMBIGUOUS_NAME":
            return _ok(
                "序号提取错误[AMBIGUOUS_NAME]: "
                "您的输入匹配到多个RPA，请回复对应的序号或更具体的名称"
            )
        if target is not None:
            _seq, name, flow_no = target
            return _ok(
                f"序号提取成功: seq={_seq}, id={flow_no}, pcs_dfn_name={name}"
            )

        # 说明书 3.2: "都不是" / "不对" / 名称也匹不上 → 固定话术
        return _ok(
            "序号提取错误[BAD_REPLY]: 好的，请告诉我具体的RPA处理过程名称，我再帮您查询。"
        )


# ============================================================
# 工具三：render_rpa_exec_result_markdown
# ============================================================
class RenderRpaExecResultMarkdownTool:
    """把 execute_rpa_app 的响应渲染成说明书 3.2 话术（启动成功/失败）。"""

    name = "render_rpa_exec_result_markdown"
    description = (
        "解析 execute_rpa_app 的响应 JSON 字符串, 自动校验 StYrd==200, "
        "成功 → '已为您执行 X 处理过程，稍后您可查询最新处理状态'; "
        "失败 → '运行失败，请重试。'。LLM 直接把返回值原样输出即可。"
    )

    @staticmethod
    def execute(
        response_json: str = "",
        pcs_dfn_name: str = "",
        flow_no: str = "",
    ) -> ToolResponse:
        svc_body, err = _extract_svc_body(response_json)
        # 说明书 3.2: 执行失败固定话术
        if err:
            return _ok("运行失败，请重试。")

        task_id = (svc_body.get("TaskId2") or "").strip()
        if not task_id:
            return _ok("运行失败，请重试。")

        # 说明书 3.2: 执行成功固定话术
        name = (pcs_dfn_name or "").strip() or "(未提供处理过程名称)"
        return _ok(
            f"已为您执行 {name} 处理过程，稍后您可查询最新处理状态"
        )


# ============================================================
# 工具四：render_rpa_status_markdown
# ============================================================
class RenderRpaStatusMarkdownTool:
    """把 query_rpa_status 的响应渲染成 6 列状态表格（含 WrknSt 翻译）。"""

    name = "render_rpa_status_markdown"
    description = (
        "解析 query_rpa_status 的响应 JSON 字符串, 自动校验 StYrd==200, "
        "翻译 WrknSt 状态码 (-1 待运行 / 0 运行中 / 1 完成 / 2 异常 / "
        "3 预警 / 4 取消 / 5 停止), 渲染为 6 列 markdown 表格 "
        "(序号 / ID / 设计器名称 / 发起时间 / 结束时间 / 运行状态) "
        "或说明书话术 (空 / 接口异常)。LLM 直接原样输出。"
    )

    @staticmethod
    def execute(
        response_json: str = "",
        description: str = "",
        start_date: str = "",
        end_date: str = "",
        pcs_dfn_keyword: str = "",
    ) -> ToolResponse:
        svc_body, err = _extract_svc_body(response_json)
        # 说明书 3.3 #3: 接口异常固定话术
        if err:
            return _ok("当前查询异常，请稍后重试")

        flows = svc_body.get("FlowLstInfo") or []
        if not isinstance(flows, list):
            return _ok("当前查询异常，请稍后重试")

        # intro 分两种:
        #   有关键词 → "根据您输入的关键词「xxx」，..."
        #   无关键词 → "根据您输入，..."
        kw = (pcs_dfn_keyword or "").strip()
        kw = re.sub(r"\s+", " ", kw)
        if len(kw) > 80:
            kw = kw[:80] + "…"
        intro_prefix = (
            f"根据您输入的关键词「{kw}」"
            if kw
            else "根据您输入"
        )

        # 说明书 3.3 #2: 未查询到处理过程固定话术
        if len(flows) == 0:
            return _ok(f"{intro_prefix}，未查询到匹配的处理过程")

        # 6 列 markdown 表格 (用户指定的形态):
        # 序号 / ID / 设计器名称 / 发起时间 / 结束时间 / 运行状态
        lines = [
            f"{intro_prefix}，查询到 {len(flows)} 个处理过程，运行状态如下:",
            "",
            "| 序号 | ID | 设计器名称 | 发起时间 | 结束时间 | 运行状态 |",
            "|---|---|---|---|---|---|",
        ]
        for i, f in enumerate(flows, 1):
            flow_no = (f.get("FlowNo") or "").strip() or "-"
            name = (f.get("PcsDfnName") or "").strip() or "(无名称)"
            wrkn = str(f.get("WrknSt", "")).strip()
            cn, icon = _WRKN_ST_MAP.get(wrkn, (f"未知({wrkn})", "❓"))
            spst = (f.get("SpstWllTm") or "").strip() or "-"
            end = (f.get("EndTm") or "").strip() or "-"
            lines.append(
                f"| {i} | `{flow_no}` | {name} | {spst} | {end} | {icon} {cn} |"
            )
        return _ok("\n".join(lines))


# ============================================================
# 注册到 Toolkit
# ============================================================
def register_rpa_format_tools(toolkit) -> None:
    """把 4 个格式化工具注册到 Toolkit（不需要 employee_no, 纯逻辑）。"""
    tools = (
        RenderRpaListMarkdownTool(),
        ExtractFlowNoBySeqTool(),
        RenderRpaExecResultMarkdownTool(),
        RenderRpaStatusMarkdownTool(),
    )
    for tool in tools:
        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
        print(f"RPA 格式化工具: {tool.name} ✓")
