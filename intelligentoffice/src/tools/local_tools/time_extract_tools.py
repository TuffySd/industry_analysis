"""
时间提取本地工具

time_extract_tools：接收 LLM 已推算好的 start_datetime / end_datetime（字符串格式），
负责计算 timestamp、weekday 并输出标准 JSON 结构。适用于 SKILL 由模型推算、工具负责格式化的场景。
支持过去和未来时间输入。
"""

import json
from datetime import datetime

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock


# ===== 常量 =====
WEEKDAY_CN = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]


def _parse_datetime_str(dt_str: str) -> datetime:
    """解析时间字符串，支持多种常见格式。

    支持格式：
    - "YYYY-MM-DD HH:MM:SS"
    - "YYYY-MM-DD HH:MM"
    - "YYYY-MM-DD"
    - "YYYY/MM/DD HH:MM:SS"
    - "YYYY-MM-DDTHH:MM:SS"
    """
    if not dt_str:
        raise ValueError("时间字符串不能为空")

    dt_str = dt_str.strip().replace("/", "-").replace("T", " ")
    formats = [
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
    ]
    for fmt in formats:
        try:
            return datetime.strptime(dt_str, fmt)
        except ValueError:
            continue
    raise ValueError(f"无法解析时间字符串: {dt_str}")


def time_extract_tools(
    original: str,
    start_datetime: str,
    end_datetime: str,
) -> ToolResponse:
    """接收 LLM 推算好的起止时间字符串，计算 timestamp 与 weekday 后返回标准 JSON。

    适用场景：host 端 LLM 已基于 current_time 推算出具体的起止时间，仅需本工具负责时间戳/星期
    计算与格式化输出，保证返回结果的准确性（避免模型手算时间戳/星期出错）。

    Args:
        original (str): 用户原始时间表达（保留口语原文）。
        start_datetime (str): 起始时间，格式 "YYYY-MM-DD HH:MM:SS"。
            - 精确时间：与 end_datetime 相同。
            - 模糊时间：当日/周/月起点，始于 00:00:00。
        end_datetime (str): 结束时间，格式 "YYYY-MM-DD HH:MM:SS"。
            - 精确时间：与 start_datetime 相同。
            - 模糊时间：当日/周/月终点，终于 23:59:59。

    Returns:
        ToolResponse: 包含标准 JSON 结果，结构如下：
        {
            "status": "success",
            "current_time": "YYYY-MM-DD HH:MM:SS",
            "current_weekday": "星期 X",
            "times": [
                {
                    "original": original,
                    "start_datetime": ...,
                    "start_weekday": ...,
                    "start_timestamp": ...,
                    "end_datetime": ...,
                    "end_weekday": ...,
                    "end_timestamp": ...
                }
            ]
        }
    """
    try:
        now = datetime.now()
        start_dt = _parse_datetime_str(start_datetime)
        end_dt = _parse_datetime_str(end_datetime)

        if end_dt < start_dt:
            payload = {
                "status": "fail",
                "current_time": now.strftime("%Y-%m-%d %H:%M:%S"),
                "current_weekday": WEEKDAY_CN[now.weekday()],
                "message": f"end_datetime ({end_datetime}) 不能早于 start_datetime ({start_datetime})",
            }
            return ToolResponse(
                content=[TextBlock(type="text", text=json.dumps(payload, ensure_ascii=False))]
            )

        payload = {
            "status": "success",
            "current_time": now.strftime("%Y-%m-%d %H:%M:%S"),
            "current_weekday": WEEKDAY_CN[now.weekday()],
            "times": [
                {
                    "original": original,
                    "start_datetime": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "start_weekday": WEEKDAY_CN[start_dt.weekday()],
                    "start_timestamp": int(start_dt.timestamp()),
                    "end_datetime": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "end_weekday": WEEKDAY_CN[end_dt.weekday()],
                    "end_timestamp": int(end_dt.timestamp()),
                }
            ],
        }
        return ToolResponse(
            content=[TextBlock(type="text", text=json.dumps(payload, ensure_ascii=False))]
        )
    except Exception as e:
        now = datetime.now()
        payload = {
            "status": "fail",
            "current_time": now.strftime("%Y-%m-%d %H:%M:%S"),
            "current_weekday": WEEKDAY_CN[now.weekday()],
            "message": f"时间处理异常: {str(e)}",
        }
        return ToolResponse(
            content=[TextBlock(type="text", text=json.dumps(payload, ensure_ascii=False))]
        )


def register_tools(toolkit) -> None:
    """标准注册入口，供 ToolService._load_local_tools 动态调用。"""
    toolkit.register_tool_function(
        tool_func=time_extract_tools,
        func_name="time_extract_tools",
        func_description=(
            "接收已推算好的 start_datetime、end_datetime（格式 'YYYY-MM-DD HH:MM:SS'），"
            "计算 Unix 时间戳、星期并返回标准 JSON 结果。"
            "精确时间 start_datetime == end_datetime；模糊时间 start 为当日/周/月起点的 00:00:00，end 为 23:59:59。"
            "调用者（LLM）须先基于当前时间推算出具体起止时间再传入。"
        ),
    )
    print("   🕐 时间提取工具: time_extract_tools ✓")
