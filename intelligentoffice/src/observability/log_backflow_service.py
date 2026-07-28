"""日志回流服务（zntlogback）。

OneAgent 每轮对话执行完成后，把交互日志回流到外部 zntlogback 服务：
- 主表接口 /zntlogback/skill/insertmaintbl（请求智能体即触发）
- 子表接口 /zntlogback/skill/insertsubtbl（默认 isLike=0）

两个接口共用同一对 globalId / subId，并发调用。globalId / subId 的生成规则
对照接口文档 docs/日志回流接口文档.xlsx 的 Java 伪代码（I8 / I9 单元格）复刻。

设计约束：fire-and-forget，全程异常吞掉，绝不影响对话主流程。
"""

import asyncio
import logging
import random
from datetime import datetime

import httpx

from src.app.config import settings

logger = logging.getLogger(__name__)

# 固定常量（对照接口文档与需求）
_SYSTEM_ID = "0744"  # 系统ID（4位）
_AGENT_TYPE = 4  # 智能体类型：4-知识问答
_AGENT_ID = "ZH20260514003"
_AGENT_NAME = "办公室-知识问答-智能办公助手"
_SCENE_NAME = "ZH20260514003"
# agentType=4 对应的 subId 前缀；其余类型：1-rcg 2-cpr 3-nvg 5-rpt 6-smy
_SUB_ID_PREFIX = "kqa"

_MAIN_TABLE_PATH = "/zntlogback/skill/insertmaintbl"
_SUB_TABLE_PATH = "/zntlogback/skill/insertsubtbl"


def _fmt_time(dt: datetime) -> str:
    """格式化为 yyyy-MM-dd HH:mm:ss.SSS（毫秒 3 位）。"""
    return dt.strftime("%Y-%m-%d %H:%M:%S.") + f"{dt.microsecond // 1000:03d}"


def gen_global_id(start_time: datetime) -> str:
    """全局流水号（26位）= 系统ID(4) + yyMMdd(6) + 7位随机 + HHmmssSSS(9)。

    对照接口文档 I8 单元格 getGlobalId 的 Java 伪代码。
    """
    date = start_time.strftime("%y%m%d")
    time = start_time.strftime("%H%M%S") + f"{start_time.microsecond // 1000:03d}"
    seven_code = f"{random.randint(0, 9999999):07d}"
    return _SYSTEM_ID + date + seven_code + time


def gen_sub_id(end_time: datetime) -> str:
    """子表ID = 类型前缀 + 系统ID(4) + yyyyMMddHHmmssSSS(17) + 6位随机。

    对照接口文档 I9 单元格 getServiceId 的 Java 伪代码，agentType=4 前缀为 kqa。
    """
    timestr = end_time.strftime("%Y%m%d%H%M%S") + f"{end_time.microsecond // 1000:03d}"
    six_code = f"{random.randint(0, 999999):06d}"
    return _SUB_ID_PREFIX + _SYSTEM_ID + timestr + six_code


async def report_log_backflow(
    *,
    message_id: str,
    employee_no: str,
    task_request_body: str,
    task_response_body: str,
    start_time: datetime,
    end_time: datetime,
) -> None:
    """回流主表 + 子表日志（并发）。失败仅记录 warning，不抛出。

    Args:
        message_id: 消息ID，作为主表/子表的 taskId。
        employee_no: 用户工号，作为主表 userId。
        task_request_body: 请求体（完整 JSON 字符串）。
        task_response_body: 智能体完整回复文本。
        start_time: 任务开始时间，用于生成 globalId 与 taskStartTime。
        end_time: 任务结束时间，用于生成 subId 与 taskEndTime。
    """
    try:
        global_id = gen_global_id(start_time)
        sub_id = gen_sub_id(end_time)

        # 表单请求：所有值以字符串发送
        main_payload = {
            "globalId": global_id,
            "subId": sub_id,
            "agentType": str(_AGENT_TYPE),
            "agentId": _AGENT_ID,
            "agentName": _AGENT_NAME,
            "appConverSationId": "",
            "taskId": message_id or "",
            "taskRequestBody": task_request_body or "",
            "taskResponseBody": task_response_body or "",
            "sceneName": _SCENE_NAME,
            "userId": employee_no or "",
            "taskStartTime": _fmt_time(start_time),
            "taskEndTime": _fmt_time(end_time),
        }
        sub_payload = {
            "globalId": global_id,
            "subId": sub_id,
            "agentType": str(_AGENT_TYPE),
            "taskId": message_id or "",
            "agentId": _AGENT_ID,
            "isLike": "0",
            "unLikeDescription": "",
        }

        base_url = settings.ZNTLOGBACK_BASE_URL.rstrip("/")
        async with httpx.AsyncClient(timeout=settings.ZNTLOGBACK_TIMEOUT) as client:
            main_result, sub_result = await asyncio.gather(
                client.post(base_url + _MAIN_TABLE_PATH, data=main_payload),
                client.post(base_url + _SUB_TABLE_PATH, data=sub_payload),
                return_exceptions=True,
            )

        for name, result in (("insertmaintbl", main_result), ("insertsubtbl", sub_result)):
            if isinstance(result, Exception):
                logger.warning(
                    "日志回流调用失败 | api=%s message_id=%s error=%s",
                    name,
                    message_id,
                    result,
                )
            elif result.status_code != 200:
                logger.warning(
                    "日志回流返回非200 | api=%s message_id=%s status=%s body=%s",
                    name,
                    message_id,
                    result.status_code,
                    result.text[:500],
                )
            else:
                logger.info(
                    "日志回流成功 | api=%s message_id=%s global_id=%s sub_id=%s",
                    name,
                    message_id,
                    global_id,
                    sub_id,
                )
    except Exception as exc:
        logger.warning("日志回流异常 | message_id=%s error=%s", message_id, exc)
