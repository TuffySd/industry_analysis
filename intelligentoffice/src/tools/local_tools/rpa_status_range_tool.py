"""RPA 状态查询日期区间提取工具

供 rpa_management skill 的流程三使用：把用户的自然语言日期表达
（如 "28号"、"上月8号"、"1-5号"、"近三天"、"本周"、"上月28日到5日"）
**确定性地**解析成 `start_date` / `end_date`（精确到日），同时校验
service 3 接口要求的 3 条规则：

    R1: end_date >= start_date
    R2: end_date <= today
    R3: end_date - start_date <= 8 天（含首尾共 ≤ 8 天）

把日期推理从 LLM 手里拿过来，避免：
    - 月份数字看错（"5 月" 当 "6 月"）
    - "本月 / 上月" 概念混淆
    - "28 号" 当成本月还是上月不一致
    - "近 3 天" 算成 today-3 还是 today-2（含尾）
    - 月末 / 闰年 / 跨年边界

入参:
    text: 用户原始输入（含日期表达的整句话）

出参 (text):
    成功:
        "状态区间提取成功: start_date=YYYY-MM-DD, end_date=YYYY-MM-DD, days=N, "
        "description=<识别到的中文表达>"
    失败:
        "状态区间提取错误[<CODE>]: <原因 / 用户友好说明>"
        其中 CODE 取值:
            NOT_RECOGNIZED  无法识别日期表达
            NOT_REACHED     "本月还未到 N 号" 之类语义错误
            END_AFTER_TODAY 结束日期晚于今天
            START_AFTER_END 开始日期晚于结束日期
            RANGE_TOO_LONG  区间超过 8 天
            INVALID_DATE    日期无效（如 4 月 31 日、平年 2 月 29 日）

参考已有 BeijingTimeToStampTool / GenerateTimestampPairTool 实现风格。
"""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta, timezone
from typing import Optional, Tuple

from agentscope.message import TextBlock
from agentscope.tool import ToolResponse


SHANGHAI_TZ = timezone(timedelta(hours=8))
MAX_RANGE_DAYS = 8  # service 3 要求区间 ≤ 8 天（含首尾）

# 中文数字 → 阿拉伯数字（最多两位数，覆盖到 30 天就够 service 3 用）
_CN_NUM = {
    "一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
    "十一": 11, "十二": 12, "十三": 13, "十四": 14, "十五": 15,
    "十六": 16, "十七": 17, "十八": 18, "十九": 19, "二十": 20,
    "二十一": 21, "二十二": 22, "二十三": 23, "二十四": 24,
    "二十五": 25, "二十六": 26, "二十七": 27, "二十八": 28,
    "二十九": 29, "三十": 30,
}


def _cn_to_int(s: str) -> Optional[int]:
    """支持阿拉伯数字（"5"、"15"）或中文数字（"五"、"二十"）转 int。"""
    s = s.strip()
    if not s:
        return None
    if s.isdigit():
        try:
            return int(s)
        except ValueError:
            return None
    return _CN_NUM.get(s)


def _today_sh() -> date:
    """今天（北京时间，与系统时区无关）"""
    return datetime.now(SHANGHAI_TZ).date()


def _last_month_ym(today: date) -> Tuple[int, int]:
    """上月对应的 (年, 月)。"""
    if today.month == 1:
        return today.year - 1, 12
    return today.year, today.month - 1


def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    """合法日期就返回 date，否则 None。"""
    if not (1 <= month <= 12):
        return None
    max_day = calendar.monthrange(year, month)[1]
    if not (1 <= day <= max_day):
        return None
    return date(year, month, day)


def _err(code: str, msg: str) -> ToolResponse:
    return ToolResponse(
        content=[TextBlock(type="text", text=f"状态区间提取错误[{code}]: {msg}")]
    )


def _ok(start: date, end: date, description: str) -> ToolResponse:
    days = (end - start).days + 1
    text = (
        f"状态区间提取成功: "
        f"start_date={start.strftime('%Y-%m-%d')}, "
        f"end_date={end.strftime('%Y-%m-%d')}, "
        f"days={days}, "
        f"description={description}"
    )
    return ToolResponse(content=[TextBlock(type="text", text=text)])


# ---------- 各种模式的解析函数（返回 (start, end, description) 或 None） ----------


def _try_range_n_to_kw(
    text: str, today: date
) -> Optional[Tuple[date, date, str]]:
    """N 号到 (今天/昨天/前天/大前天): 起点 = 最近一次该 N 号 (≤ 终点).

    例 (今天 = 6月3号):
        "3号到今天"     → 本月 3 号 (6/3) ~ 今天 (6/3), 1 天
        "28号到今天"    → 上月 28 号 (5/28) ~ 今天 (6/3), 7 天 (本月还没到 28)
        "1号到昨天"     → 本月 1 号 (6/1) ~ 昨天 (6/2), 2 天
        "5号到大前天"   → 上月 5 号 (5/5) ~ 大前天 (5/31), 27 天 → R3 拦下

    起点规则: 找最近一次 ≤ 终点的 N 号. 先看终点所在月; 若该月 N 号
    > 终点 (说明本月还没到) 或该月没有 N 号 (如 4/31) → 退到上月.

    防止误抢:
      - lookbehind `(?<![\\d月])` 阻止匹配 "5月3号到今天" / "上月25号到
        今天" 中的 N 号 (这些情况由其他 parser 处理或暂不支持).
    """
    m = re.search(
        r"(?<![\d月])(\d{1,2})\s*[日号]\s*(?:到|至|~|-|—)\s*"
        r"(大前天|前天|昨[天日]|今[天日])",
        text,
    )
    if not m:
        return None

    n = int(m.group(1))
    end_kw = m.group(2)

    end_offsets = {
        "大前天": -3, "前天": -2,
        "昨天":   -1, "昨日": -1,
        "今天":    0, "今日":  0,
    }
    end = today + timedelta(days=end_offsets[end_kw])

    # 先试 end 所在月; 不行退到上月
    start = _safe_date(end.year, end.month, n)
    if start is None or start > end:
        last_y, last_mo = _last_month_ym(end)
        start = _safe_date(last_y, last_mo, n)
        if start is None or start > end:
            return None

    norm = {"昨日": "昨天", "今日": "今天"}
    return start, end, f"{n} 号 ~ {norm.get(end_kw, end_kw)}"


def _try_keyword_range(text: str, today: date) -> Optional[Tuple[date, date, str]]:
    """关键词到关键词的区间: "昨天到今天" / "大前天到昨天" / "前天到今天" 等.

    支持的端点关键词 (与 _try_keywords 的单日关键词一致):
        大前天 (today-3) / 前天 (today-2) / 昨[天|日] (today-1) / 今[天|日] (today)

    分隔符: 到 / 至 / ~ / - / —

    必须放在 _try_keywords 之前, 否则 "昨天到今天" 会被前者抢去返单日 "昨天".

    用户写反了的情况 (如 "今天到昨天") 也会匹配, 由后续的 R1 (end>=start)
    校验拦下并报友好错误.
    """
    # 注意 alternation 顺序: 长的 ("大前天") 在前, 避免被 "前天" 截走
    kw = r"(大前天|前天|昨[天日]|今[天日])"
    m = re.search(
        rf"{kw}\s*(?:到|至|~|-|—)\s*{kw}",
        text,
    )
    if not m:
        return None

    offsets = {
        "大前天": -3,
        "前天":   -2,
        "昨天":   -1, "昨日": -1,
        "今天":    0, "今日":  0,
    }
    s_kw, e_kw = m.group(1), m.group(2)
    s_off = offsets.get(s_kw)
    e_off = offsets.get(e_kw)
    if s_off is None or e_off is None:
        return None
    start = today + timedelta(days=s_off)
    end = today + timedelta(days=e_off)
    # 规范化展示名 (昨日 → 昨天 等)
    norm = {"昨日": "昨天", "今日": "今天"}
    return start, end, f"{norm.get(s_kw, s_kw)} ~ {norm.get(e_kw, e_kw)}"


def _try_keywords(text: str, today: date) -> Optional[Tuple[date, date, str]]:
    """关键词单日：今天/昨天/前天/大前天 / 关键词区间：本周/上周。

    未来时间词 (明天/后天/大后天/下周/下月) 也在这里识别并返回未来日期,
    让 R2 (end <= today) 校验自然拦截, 返回说明书话术
    "处理过程运行状态的查询仅支持当天及以前" —— 而不是落到
    NOT_RECOGNIZED 静默查全部。
    """
    # 未来词必须先于过去词检查 ("大后天" 含 "后天"; 顺序从长到短)
    if "大后天" in text:
        d = today + timedelta(days=3)
        return d, d, "大后天"
    if "后天" in text:
        d = today + timedelta(days=2)
        return d, d, "后天"
    if "明天" in text or "明日" in text:
        d = today + timedelta(days=1)
        return d, d, "明天"
    if "下周" in text or "下星期" in text or "下一周" in text:
        this_monday = today - timedelta(days=today.weekday())
        next_monday = this_monday + timedelta(days=7)
        next_sunday = next_monday + timedelta(days=6)
        return next_monday, next_sunday, "下周"
    if "下月" in text or "下个月" in text:
        nm_first = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
        return nm_first, nm_first, "下月"

    if "大前天" in text:
        d = today - timedelta(days=3)
        return d, d, "大前天"
    if "前天" in text:
        d = today - timedelta(days=2)
        return d, d, "前天"
    if "昨天" in text or "昨日" in text:
        d = today - timedelta(days=1)
        return d, d, "昨天"
    if "今天" in text or "今日" in text:
        return today, today, "今天"
    # 区间：本周 / 上周
    if "本周" in text or "这周" in text:
        monday = today - timedelta(days=today.weekday())
        return monday, today, "本周（{} ~ {}）".format(
            monday.strftime("%Y-%m-%d"), today.strftime("%Y-%m-%d")
        )
    if "上周" in text or "上星期" in text or "上一周" in text:
        this_monday = today - timedelta(days=today.weekday())
        last_monday = this_monday - timedelta(days=7)
        last_sunday = last_monday + timedelta(days=6)
        return last_monday, last_sunday, "上周（{} ~ {}）".format(
            last_monday.strftime("%Y-%m-%d"), last_sunday.strftime("%Y-%m-%d")
        )
    return None


def _try_recent_n_days(text: str, today: date) -> Optional[Tuple[date, date, str]]:
    """近/最近/过去/前 N 天（含今天，共 N 天）"""
    # 近一周 / 最近一周 → 7 天
    if re.search(r"(?:近|最近|过去|前)\s*一?周", text):
        return today - timedelta(days=6), today, "近一周（7 天）"

    m = re.search(
        r"(?:近|最近|过去|前)\s*([0-9]+|一|两|二|三|四|五|六|七|八|九|十|"
        r"十一|十二|十三|十四|十五|十六|十七|十八|十九|二十|"
        r"二十一|二十二|二十三|二十四|二十五|二十六|二十七|二十八|二十九|三十)\s*天",
        text,
    )
    if m:
        n = _cn_to_int(m.group(1))
        if n is None or n < 1:
            return None
        return today - timedelta(days=n - 1), today, f"近 {n} 天"
    return None


def _try_range_M_D_to_M_D(text: str, today: date) -> Optional[Tuple[date, date, str]]:
    """M 月 D 日到 M 月 D 日（本年）；含简写 "M 月 D 日到 D 日"（隐式同月）"""
    # 优先匹配两端都有"月"
    m = re.search(
        r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]"
        r"\s*(?:到|至|~|-|—)\s*"
        r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]",
        text,
    )
    if m:
        start = _safe_date(today.year, int(m.group(1)), int(m.group(2)))
        end = _safe_date(today.year, int(m.group(3)), int(m.group(4)))
        if not start or not end:
            return None
        return start, end, f"{m.group(1)}月{m.group(2)}日 ~ {m.group(3)}月{m.group(4)}日"
    # 简写"M 月 D 日到 D 日"（第二端省略"月"，隐式同月）
    m = re.search(
        r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]"
        r"\s*(?:到|至|~|-|—)\s*"
        r"(\d{1,2})\s*[日号](?!\s*月)",
        text,
    )
    if not m:
        return None
    month = int(m.group(1))
    start = _safe_date(today.year, month, int(m.group(2)))
    end = _safe_date(today.year, month, int(m.group(3)))
    if not start or not end:
        return None
    return start, end, f"{month}月{m.group(2)}-{m.group(3)}日"


def _try_range_lastmonth_to_thismonth(
    text: str, today: date
) -> Optional[Tuple[date, date, str]]:
    """显式 "上月 N 到 本月 M"（文本里必须明确出现"本月" / "本个月"）。

    若文本里没有"本月"二字，则**不匹配**，让 _try_range_lastmonth_internal
    处理为"上月 N 到 上月 M"（双上月）。
    """
    m = re.search(
        r"上[个]?月\s*(\d{1,2})\s*[日号]"
        r"\s*(?:到|至|~|-|—)\s*"
        r"本[个]?月\s*(\d{1,2})\s*[日号]",
        text,
    )
    if not m:
        return None
    last_y, last_mo = _last_month_ym(today)
    start = _safe_date(last_y, last_mo, int(m.group(1)))
    end = _safe_date(today.year, today.month, int(m.group(2)))
    if not start or not end:
        return None
    return start, end, f"上月 {m.group(1)} 日 ~ 本月 {m.group(2)} 日"


def _try_range_lastmonth_internal(
    text: str, today: date
) -> Optional[Tuple[date, date, str]]:
    """"上月 N 到 M 号"（无"本月"标记 → 默认双上月）。

    覆盖几种写法（"日/号" 在两侧都可选）：
      - "上月25号到30号"       → 上月 25 ~ 上月 30
      - "上月25号到上月30号"   → 上月 25 ~ 上月 30（显式双上月）
      - "上月1到5号"           → 上月 1 ~ 上月 5 （第一个数字省略"日/号"）
      - "上月1号到5"           → 上月 1 ~ 上月 5
      - "上月1到5"             → 上月 1 ~ 上月 5
    """
    if "本月" in text or "本个月" in text:
        # 跨月场景已被上一个解析器（_try_range_lastmonth_to_thismonth）处理
        return None
    # 优先匹配显式"上月 N 到上月 M"（避免第二个"上月"被忽略导致退化为单日）
    m = re.search(
        r"上[个]?月\s*(\d{1,2})\s*[日号]?"
        r"\s*(?:到|至|~|-|—)\s*"
        r"上[个]?月\s*(\d{1,2})\s*[日号]?",
        text,
    )
    if not m:
        # 简写"上月 N 到 M (号)" — 两侧"日/号"都可选, 只要 N/到/M 模式即可
        m = re.search(
            r"上[个]?月\s*(\d{1,2})\s*[日号]?"
            r"\s*(?:到|至|~|-|—)\s*"
            r"(\d{1,2})\s*[日号]?",
            text,
        )
    if not m:
        return None
    last_y, last_mo = _last_month_ym(today)
    start = _safe_date(last_y, last_mo, int(m.group(1)))
    end = _safe_date(last_y, last_mo, int(m.group(2)))
    if not start or not end:
        return None
    return start, end, f"上月 {m.group(1)}-{m.group(2)} 日"


def _try_range_thismonth_n_to_m(
    text: str, today: date
) -> Optional[Tuple[date, date, str]]:
    """本月 N 号 到 M 号 / "1-5 号" / "N 号到 M 号"（隐式本月）"""
    # 优先匹配显式 "本月 N 号 到 M 号"
    m = re.search(
        r"本[个]?月\s*(\d{1,2})\s*[日号]?\s*"
        r"(?:到|至|~|-|—)\s*"
        r"(\d{1,2})\s*[日号]",
        text,
    )
    if not m:
        # 匹配纯数字区间 "N-M 号" / "N 到 M 号" / "N 号到 M 号"
        # 注意不能把"上月 N 到 M 号"匹配进来（已被前一个解析器拿走）
        if "上月" not in text and "上个月" not in text:
            m = re.search(
                r"(?<![年月\d])(\d{1,2})\s*(?:号|日)?\s*"
                r"(?:到|至|~|-|—)\s*"
                r"(\d{1,2})\s*[日号]",
                text,
            )
    if not m:
        return None
    start = _safe_date(today.year, today.month, int(m.group(1)))
    end = _safe_date(today.year, today.month, int(m.group(2)))
    if not start or not end:
        return None
    return start, end, f"本月 {m.group(1)}-{m.group(2)} 日"


def _try_single_full_date(text: str, today: date) -> Optional[Tuple[date, date, str]]:
    """YYYY-MM-DD / YYYY/MM/DD / YYYY 年 M 月 D 日 / YYYY.MM.DD"""
    m = re.search(
        r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*[日号]?", text
    )
    if not m:
        return None
    d = _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    if not d:
        return None
    return d, d, d.strftime("%Y-%m-%d")


def _try_single_M_D(text: str, today: date) -> Optional[Tuple[date, date, str]]:
    """M 月 D 日（隐式本年）"""
    m = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]", text)
    if not m:
        return None
    d = _safe_date(today.year, int(m.group(1)), int(m.group(2)))
    if not d:
        return None
    return d, d, f"本年 {m.group(1)} 月 {m.group(2)} 日"


def _try_single_last_month_n(
    text: str, today: date
) -> Optional[Tuple[date, date, str]]:
    """上月 N 号 / 上月 N 日"""
    m = re.search(r"上[个]?月\s*(\d{1,2})\s*[日号]", text)
    if not m:
        return None
    last_y, last_mo = _last_month_ym(today)
    d = _safe_date(last_y, last_mo, int(m.group(1)))
    if not d:
        return None
    return d, d, f"上月 {m.group(1)} 日"


def _try_single_this_month_n(
    text: str, today: date
) -> Optional[Tuple[date, date, str]]:
    """本月 N 号 (显式) / N 号 (隐式本月) — 含"本月未到 N 号"语义检查"""
    explicit_this_month = bool(re.search(r"本[个]?月", text))
    # 显式 "本月 N 号"
    m = re.search(r"本[个]?月\s*(\d{1,2})\s*[日号]", text)
    if not m:
        # 隐式纯 "N 号" / "N 日"（不能跟到/至/~/-，避免误吃区间）
        m = re.search(
            r"(?<![年月\d个本上下])(\d{1,2})\s*[日号](?!\s*(?:到|至|~|-|—))",
            text,
        )
        if m and "上月" in text or "上个月" in text or "下月" in text or "下个月" in text:
            return None  # 留给其他解析器
    if not m:
        return None
    n = int(m.group(1))
    d = _safe_date(today.year, today.month, n)
    if not d:
        return None
    desc_prefix = "本月" if explicit_this_month else "本月（隐式）"
    return d, d, f"{desc_prefix} {n} 日"


def _try_bare_month_keyword(
    text: str, today: date
) -> Optional[Tuple[date, date, str]]:
    """裸"上月" / "本月"（不带任何具体日期数字）→ 整月区间。

    例: "查询上月的应用状态" / "看一下本月 RPA 跑得怎么样"
    返回:
      - "上月" → (上月1号, 上月最后一天)
      - "本月" → (本月1号, today)

    本解析器放在 _PARSERS 最后, 兜底用 — 只有当其他更具体的 parser
    都没匹配时才轮到它. 这样: "上月 5 号" 仍走 _try_single_last_month_n,
    "上月 5 到 10" 仍走区间解析器, 不会被本解析器抢走。

    匹配后的区间通常会超过 8 天, 后续 R3 规则会拦下并返
    "查询区间 N 天超过 8 天上限..." 错误, 比"无法识别"更友好。
    """
    if "上月" in text or "上个月" in text:
        last_y, last_mo = _last_month_ym(today)
        last_day = calendar.monthrange(last_y, last_mo)[1]
        start = date(last_y, last_mo, 1)
        end = date(last_y, last_mo, last_day)
        return start, end, (
            f"上月（{start.strftime('%Y-%m-%d')} ~ {end.strftime('%Y-%m-%d')}）"
        )
    if "本月" in text or "本个月" in text:
        start = date(today.year, today.month, 1)
        end = today  # 不能超过今天 (R2 隐式遵守)
        return start, end, (
            f"本月（{start.strftime('%Y-%m-%d')} ~ {end.strftime('%Y-%m-%d')}）"
        )
    return None


# 解析器列表（按优先级排，先匹配的胜出）
# 注意：区间解析器要在单日解析器之前，避免 "1-5号" 被单日 "1号" 拿走
_PARSERS = [
    _try_keyword_range,                  # 昨天到今天/前天到今天/大前天到昨天 等 (必须先于 _try_keywords)
    _try_range_n_to_kw,                  # 3号到今天/28号到今天/1号到昨天 等 (必须先于 _try_keywords)
    _try_keywords,                       # 今天/昨天/.../本周/上周
    _try_recent_n_days,                  # 近 N 天 / 最近一周
    _try_range_lastmonth_to_thismonth,   # 上月 N 到本月 M（必须含"本月"二字）
    _try_range_lastmonth_internal,       # 上月 N 到 M 号（默认双上月）
    _try_range_M_D_to_M_D,               # 5 月 1 日 到 5 月 5 日
    _try_range_thismonth_n_to_m,         # 本月 N 到 M / 1-5 号
    _try_single_full_date,               # 2026-05-28
    _try_single_M_D,                     # 5 月 28 日
    _try_single_last_month_n,            # 上月 28 日
    _try_single_this_month_n,            # 本月 28 日 / 28 号（隐式本月）
    _try_bare_month_keyword,             # 裸"上月" / "本月" (兜底, 会被 R3 拦)
]


# ============================================================
# 工具类
# ============================================================


class ExtractRpaStatusRangeTool:
    """从用户输入提取 RPA 运行状态查询的日期区间（精确到日）。

    包含三条业务规则的预校验:
        R1: end_date >= start_date
        R2: end_date <= today
        R3: end_date - start_date <= 8 天（含首尾共 ≤ 8 天）

    任一规则违反，返回对应错误码 + 用户友好说明。
    """

    name = "extract_rpa_status_range"
    description = (
        "从用户输入的自然语言里提取 RPA 运行状态查询的日期区间，精确到日。"
        "支持: 单日(今天/昨天/前天/N号/M月D日/上月N号/YYYY-MM-DD)、"
        "区间(本周/上周/近N天/M月D到M月D/上月N到本月M/N-M号)。"
        "同时校验 3 条规则: end>=start、end<=today、区间≤8天。"
        "返回 start_date 与 end_date（YYYY-MM-DD），或错误码+说明。"
    )

    @staticmethod
    def execute(text: str = "") -> ToolResponse:
        if not isinstance(text, str) or not text.strip():
            return _err("NOT_RECOGNIZED", "用户输入为空，无法识别日期表达")

        today = _today_sh()

        # 依次尝试各解析器
        parsed: Optional[Tuple[date, date, str]] = None
        for parser in _PARSERS:
            try:
                parsed = parser(text, today)
            except Exception:
                parsed = None
            if parsed is not None:
                break

        if parsed is None:
            return _err(
                "NOT_RECOGNIZED",
                "未识别到日期表达，请使用如：今天 / 昨天 / 28 号 / "
                "上月 8 号 / 1-5 号 / 5 月 1 日到 5 月 5 日 / 近 3 天 / 本周 / 上周",
            )

        start, end, description = parsed

        # 友好语义校验：隐式"N 号"且本月未到 N 号
        # 触发条件：start == end 且 month == today.month 且 day > today.day
        # 且描述里含"本月"（说明确实在指本月）
        if (
            start == end
            and start.year == today.year
            and start.month == today.month
            and start.day > today.day
            and "本月" in description
        ):
            return _err(
                "NOT_REACHED",
                f"本月（{today.year}-{today.month:02d}）还未到 {start.day} 号"
                f"，今天是 {today.day} 号",
            )

        # 业务规则 R2: end <= today (说明书 3.3 #4 固定话术)
        if end > today:
            return _err(
                "END_AFTER_TODAY",
                "处理过程运行状态的查询仅支持当天及以前",
            )

        # 业务规则 R1: end >= start
        if end < start:
            return _err(
                "START_AFTER_END",
                f"开始日期 {start.strftime('%Y-%m-%d')} 晚于结束日期 "
                f"{end.strftime('%Y-%m-%d')}，请重新指定区间",
            )

        # 业务规则 R3: 区间 ≤ 8 天
        days = (end - start).days + 1
        if days > MAX_RANGE_DAYS:
            return _err(
                "RANGE_TOO_LONG",
                "处理过程运行状态的查询时间跨度不可超过8天",
            )

        return _ok(start, end, description)


def register_rpa_status_range_tool(toolkit) -> None:
    """把 ExtractRpaStatusRangeTool 注册到 Toolkit。"""
    tool = ExtractRpaStatusRangeTool()
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"RPA 工具: {tool.name} ✓")
