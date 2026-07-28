"""时间戳对生成工具

供 todo_summary skill 使用，一次调用直接返回"今天/昨天/本周/上周"的起止
unix 秒级时间戳，LLM 不再需要自行推算日期。

入参约定:
    period_type:
        0 -> 本周（本周一 00:00:00 至 本周日 23:59:59，按 Asia/Shanghai +0800）
        1 -> 当天（今日 00:00:00 至 今日 23:59:59，按 Asia/Shanghai +0800）
        2 -> 昨天（昨日 00:00:00 至 昨日 23:59:59，按 Asia/Shanghai +0800）
        3 -> 上周（上周一 00:00:00 至 上周日 23:59:59，按 Asia/Shanghai +0800）

返回（文本）:
    成功："时间戳对生成成功: start_ts=<int>, end_ts=<int>, period=<本周|当天|昨天|上周>,
                          range=<YYYY-MM-DD HH:MM:SS> 至 <YYYY-MM-DD HH:MM:SS>"
    失败："时间戳对生成错误: <原因>"

注：返回字符串末尾会带可读时间范围便于 LLM 自检和日志排查，但 LLM 取数时只读
`start_ts=` 与 `end_ts=` 后面紧跟的数字即可。

**关键设计**：所有计算**显式锚定 Asia/Shanghai (+0800)** 时区，与部署机的系统时区
无关。即使服务器是 UTC、America/New_York 等任意时区，输出的时间戳依然代表
"北京时间的今天 / 本周"，不会偏移 N 小时。

参考已有的 BeijingTimeToStampTool / StampToBeijingTimeTool 实现风格。
"""

from datetime import datetime, timedelta, timezone

from agentscope.message import TextBlock
from agentscope.tool import ToolResponse


# 北京时间固定偏移 +08:00（中国不实行夏令时）
SHANGHAI_TZ = timezone(timedelta(hours=8))

# 周期类型 → 描述
_PERIOD_DESC = {
    0: "本周",
    1: "当天",
    2: "昨天",
    3: "上周",
}


def _today_range():
    """今日 00:00:00 ~ 23:59:59（**显式按 +0800**，与系统时区无关）"""
    now = datetime.now(SHANGHAI_TZ)
    start_dt = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end_dt = now.replace(hour=23, minute=59, second=59, microsecond=0)
    return start_dt, end_dt


def _yesterday_range():
    """昨日 00:00:00 ~ 23:59:59（+0800）"""
    yesterday = datetime.now(SHANGHAI_TZ) - timedelta(days=1)
    start_dt = yesterday.replace(hour=0, minute=0, second=0, microsecond=0)
    end_dt = yesterday.replace(hour=23, minute=59, second=59, microsecond=0)
    return start_dt, end_dt


def _this_week_range():
    """本周一 00:00:00 ~ 本周日 23:59:59（ISO 周一为起始，按 +0800）"""
    now = datetime.now(SHANGHAI_TZ)
    weekday = now.weekday()  # Monday=0..Sunday=6
    monday = now - timedelta(days=weekday)
    sunday = monday + timedelta(days=6)
    start_dt = monday.replace(hour=0, minute=0, second=0, microsecond=0)
    end_dt = sunday.replace(hour=23, minute=59, second=59, microsecond=0)
    return start_dt, end_dt


def _last_week_range():
    """上周一 00:00:00 ~ 上周日 23:59:59（+0800）"""
    now = datetime.now(SHANGHAI_TZ)
    weekday = now.weekday()  # Monday=0..Sunday=6
    # 本周一 → 再往前 7 天 = 上周一
    last_monday = now - timedelta(days=weekday + 7)
    last_sunday = last_monday + timedelta(days=6)
    start_dt = last_monday.replace(hour=0, minute=0, second=0, microsecond=0)
    end_dt = last_sunday.replace(hour=23, minute=59, second=59, microsecond=0)
    return start_dt, end_dt


class GenerateTimestampPairTool:
    """生成日报/周报所需的时间戳对工具

    入参:
        period_type:
            0 = 本周（周一 00:00 至 周日 23:59）
            1 = 当天（00:00 至 23:59）
            2 = 昨天（昨日 00:00 至 23:59）
            3 = 上周（上周一 00:00 至 上周日 23:59）
    出参:
        start_ts: 起点 unix 秒级时间戳
        end_ts:   终点 unix 秒级时间戳
    """

    name = "generate_timestamp_pair_tool"
    description = (
        "生成日报/周报所需的时间戳对。"
        "入参 0=本周（本周一 00:00 至本周日 23:59），"
        "1=当天（00:00 至 23:59），"
        "2=昨天（昨日 00:00 至 23:59），"
        "3=上周（上周一 00:00 至上周日 23:59）。"
        "返回起止两个 unix 秒级时间戳，"
        "供 todo_query_for_summary 的 filters 时间字段使用。"
    )

    @staticmethod
    def execute(period_type: int = 0) -> ToolResponse:
        # 1. 入参校验
        try:
            period_type = int(period_type)
        except (TypeError, ValueError):
            return ToolResponse(
                content=[
                    TextBlock(
                        type="text",
                        text=f"时间戳对生成错误: period_type 必须是 0/1/2/3 之一，收到 {period_type!r}",
                    )
                ]
            )

        if period_type not in (0, 1, 2, 3):
            return ToolResponse(
                content=[
                    TextBlock(
                        type="text",
                        text=f"时间戳对生成错误: period_type 仅支持 0(本周)/1(当天)/2(昨天)/3(上周)，收到 {period_type}",
                    )
                ]
            )

        # 2. 算起止 datetime
        if period_type == 0:
            start_dt, end_dt = _this_week_range()
        elif period_type == 1:
            start_dt, end_dt = _today_range()
        elif period_type == 2:
            start_dt, end_dt = _yesterday_range()
        else:  # 3
            start_dt, end_dt = _last_week_range()

        # 3. 转 unix 秒级时间戳（datetime 已显式带 +0800 时区，timestamp() 返回的
        #    是 epoch 秒，与系统时区无关）
        try:
            start_ts = int(start_dt.timestamp())
            end_ts = int(end_dt.timestamp())
        except (OverflowError, ValueError) as exc:
            return ToolResponse(
                content=[
                    TextBlock(
                        type="text",
                        text=f"时间戳对生成错误: 转换 unix 时间戳失败：{exc}",
                    )
                ]
            )

        period_cn = _PERIOD_DESC[period_type]
        range_str = (
            f"{start_dt.strftime('%Y-%m-%d %H:%M:%S')} 至 "
            f"{end_dt.strftime('%Y-%m-%d %H:%M:%S')}"
        )
        text = (
            f"时间戳对生成成功: start_ts={start_ts}, end_ts={end_ts}, "
            f"period={period_cn}, range={range_str}"
        )

        return ToolResponse(content=[TextBlock(type="text", text=text)])


def register_timestamp_pair_tool(toolkit) -> None:
    """把本工具注册到 Toolkit。

    可以单独调用，也可以把 GenerateTimestampPairTool() 加进既有
    register_time_conversion_tools 的 tools 列表里一并注册。
    """
    tool = GenerateTimestampPairTool()
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"时间戳对工具: {tool.name} ✓")
