import asyncio
import base64
import concurrent
import os
import platform
import re
import subprocess
import threading
import time
import uuid
import json
import logging
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
load_dotenv(override=False)

import requests
import httpx
from src.app.config import settings
from agentscope.tool import ToolResponse
from agentscope.message import TextBlock
from datetime import datetime


def _parse_time_str(time_str: str) -> Optional[int]:
    """将自然语言时间字符串解析为 Unix 时间戳"""
    time_str = time_str.strip()
    formats = [
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%Y年%m月%d日",
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d %H:%M:%S",
        "%Y年%m月%d日 %H:%M:%S",
        "%Y-%m",
        "%Y/%m",
        "%Y年%m月",
    ]
    for fmt in formats:
        try:
            dt = datetime.strptime(time_str, fmt)
            return int(time.mktime(dt.timetuple()))
        except ValueError:
            continue
    return None


def register_meeting_minutes_tools(toolkit) -> None:
    """
    将会议纪要生成相关本地工具注册到 Toolkit。
    """

    toolkit.register_tool_function(
        tool_func=query_schedule_meetings,
        func_name="query_schedule_meetings",
        func_description="""
    查询用户时间范围内已开智能记录的线上会议日程。

    参数：
    - account: 用户工号（字符串，必填）
    - beginTime: 开始时间（整数，Unix时间戳秒），与 beginTimeStr 二选一
    - endTime: 结束时间（整数，Unix时间戳秒），与 endTimeStr 二选一
    - beginTimeStr: 开始时间字符串，支持格式如 "2024-05-01"、"2024年5月1日"、"2024/5/1" 等，与 beginTime 二选一
    - endTimeStr: 结束时间字符串，支持格式如 "2024-05-31"、"2024年5月31日"、"2024/5/31" 等，与 endTime 二选一

    返回：日程列表，包含id、subject、date、period、startTime、endTime等字段
    """,
    )
    print("   [注册] query_schedule_meetings")

    toolkit.register_tool_function(
        tool_func=query_meeting_list,
        func_name="query_meeting_list",
        func_description="""
    查询某日程下所有已开智能记录会议列表。

    参数：
    - inviteId: 会议邀请ID（字符串，必填）
    - account: 用户工号（字符串，必填）

    返回：会议列表，包含conf_id、conf_begin_time、conf_end_time等字段
    """,
    )
    print("   [注册] query_meeting_list")

    toolkit.register_tool_function(
        tool_func=timestamp_to_beijing_time,
        func_name="timestamp_to_beijing_time",
        func_description="""
    将13位毫秒级时间戳或10位秒级时间戳转换为北京时间字符串。

    参数：
    - timestamp: 时间戳（整数，必填），支持13位毫秒级或10位秒级时间戳
    - is_millisecond: 是否为毫秒级时间戳（布尔值，默认True）

    返回：北京时间的格式化字符串，格式如 "2026-05-19 15:00:00"
    """,
    )
    print("   [注册] timestamp_to_beijing_time")

    toolkit.register_tool_function(
        tool_func=get_meeting_transcript,
        func_name="get_meeting_transcript",
        func_description="""
    获取某场会议的智能记录文本。

    参数：
    - account: 用户工号（字符串，必填）
    - cid: 会议ID/ConfID（字符串，必填）
    - confClass: 会议类型（整数，固定值1，必填）
    - scheduleId: 日程ID（整数，必填）
    - startOffset: 起始偏移（整数，默认0）
    - endOffset: 结束偏移（整数，默认0）
    - sort: 排序方式（字符串，固定值"+start_timestamp"）
    - pageSize: 每页大小（整数，默认600）

    返回：会议的智能记录文本内容
    """,
    )
    print("   [注册] get_meeting_transcript")

    toolkit.register_tool_function(
        tool_func=generate_meeting_minutes_image,
        func_name="generate_meeting_minutes_image",
        func_description="""
    会议纪要展示页面生成：将 markdown 格式的会议纪要内容通过 LLM 智能分析，
    动态生成企业风格、模块化的 HTML 展示页面。保存到服务器并返回 URL。
    **页面打开后自动将内容转为图片形式展示**，用户无需手动点击下载按钮即可看到最终图片效果。
    模块数量和类型由会议内容决定，
    可包含标题区、摘要、卡片网格、结论、行动项等灵活模块。
    调用时机：用户在已有 markdown 会议纪要正文之后，明确说
    "按照上述内容，请帮我生成会议纪要图片"等指令时调用。
    必传参数：markdown_content（字符串），即上文已确认的完整 markdown 会议纪要正文，
    不要做删减、改写、摘要。
    返回 JSON 格式：{"url": "真实图片URL", "title": "会议标题"}；
    失败时返回 {"error": "..."}。
    **图片会自动上传到对象存储，返回真实可用的 URL。**
    """,
    )
    print("   [注册] generate_meeting_minutes_image")

    toolkit.register_tool_function(
        tool_func=get_schedule_with_meetings,
        func_name="get_schedule_with_meetings",
        func_description="""
    查询日程及其下的智能记录会议列表（自动从videoUrl提取inviteId）。

    本工具会：
    1. 调用查询有开启智能记录的日程列表接口
    2. 自动从返回的videoUrl中提取?id=后面的inviteId
    3. 调用查询单日程下智能记录列表接口获取会议详情
    4. 返回整合后的完整数据

    参数：
    - account: 用户工号（字符串，必填）
    - beginTime: 开始时间（整数，Unix时间戳秒），与 beginTimeStr 二选一
    - endTime: 结束时间（整数，Unix时间戳秒），与 endTimeStr 二选一
    - beginTimeStr: 开始时间字符串，支持格式如 "2024-05-01"、"2024年5月1日"、"2024/5/1" 等，与 beginTime 二选一
    - endTimeStr: 结束时间字符串，支持格式如 "2024-05-31"、"2024年5月31日"、"2024/5/31" 等，与 endTime 二选一

    返回：日程列表，每个日程包含其下的会议详情（conf_id、conf_begin_time等）
    """,
    )
    print("   [注册] get_schedule_with_meetings")


def _extract_video_id(videoUrl: str) -> str:
    """从videoUrl中提取id参数"""
    if not videoUrl:
        return ""
    match = re.search(r'[?&]id=([^&]+)', videoUrl)
    return match.group(1) if match else ""


def get_schedule_with_meetings(account: str, beginTime: int, endTime: int, **kwargs) -> ToolResponse:
    """
    整合查询日程和会议列表的工具，自动从videoUrl提取inviteId并查询会议详情
    注意：beginTime 和 endTime 必须传入时间戳（整数），禁止传入日期字符串
    """
    logger.info("[get_schedule_with_meetings] ========== 开始整合查询日程和会议列表 ==========")
    logger.info(f"[get_schedule_with_meetings] 原始入参 - beginTime: {beginTime}, endTime: {endTime}")

    if beginTime is None or endTime is None:
        return ToolResponse(content=[TextBlock(type="text", text="beginTime 和 endTime 不能为空，必须传入时间戳（整数），请先调用 beijing_to_timestamp_tool 转换")])

    from datetime import datetime
    begin_time_readable = datetime.fromtimestamp(beginTime).strftime('%Y-%m-%d %H:%M:%S') if beginTime else None
    end_time_readable = datetime.fromtimestamp(endTime).strftime('%Y-%m-%d %H:%M:%S') if endTime else None
    logger.info(f"[get_schedule_with_meetings] 转换后时间 - beginTime: {beginTime} ({begin_time_readable}), endTime: {endTime} ({end_time_readable})")

    time_range_seconds = endTime - beginTime
    time_range_days = time_range_seconds / 86400
    logger.info(f"[get_schedule_with_meetings] 查询时间范围: {time_range_days:.2f} 天 ({time_range_seconds} 秒)")
    if time_range_seconds > 60 * 86400:
        logger.warning(f"[get_schedule_with_meetings] 查询时间范围超过60天限制")
        return ToolResponse(content=[TextBlock(type="text", text=f"查询时间范围超过60天限制，当前范围: {time_range_days:.2f} 天")])

    current_timestamp = int(datetime.now().timestamp())
    if endTime > current_timestamp:
        logger.warning(f"[get_schedule_with_meetings] endTime 不能查询未来时间，自动调整为当前时间")
        endTime = current_timestamp

    url = f"{settings.MEETING_API_BASE_URL}/workflow/api/meeting/inner/listHasRecording"
    headers = {
        "Content-Type": "application/json",
        "account": account,
        "ak": "meetingsummary1234"
    }
    payload = {
        "type": 0,
        "timeZone": 8,
        "showMe": 0,
        "pageNumber": 1,
        "pageSize": 3000,
        "beginTime": beginTime,
        "endTime": endTime
    }

    try:
        response = requests.post(url, headers=headers, json=payload, timeout=30)
        result = response.json()
        logger.info(f"[get_schedule_with_meetings] 日程列表查询完成: {result}")
    except Exception as e:
        logger.error(f"[get_schedule_with_meetings] 日程列表查询失败: {str(e)}")
        return ToolResponse(content=[TextBlock(type="text", text=f"查询失败: {str(e)}")])

    schedules = result.get("data", []) if isinstance(result, dict) else []
    if not schedules:
        return ToolResponse(content=[TextBlock(type="text", text=str({"schedules": [], "message": "当前时间范围内没有找到开启智能记录的日程"}))])

    enriched_schedules = []
    for idx, schedule in enumerate(schedules):
        video_url = schedule.get("videoUrl", "")
        invite_id = _extract_video_id(video_url)

        schedule_info = {
            "seq": idx + 1,
            "id": schedule.get("id"),
            "scheduleId": schedule.get("id"),
            "subject": schedule.get("subject"),
            "date": schedule.get("date"),
            "period": schedule.get("period"),
            "startTime": schedule.get("startTime"),
            "endTime": schedule.get("endTime"),
            "videoUrl": video_url,
            "inviteId": invite_id,
            "confId": schedule.get("confId"),
            "meetings": []
        }

        if invite_id:
            try:
                meeting_url = f"{settings.MEETING_API_BASE_URL}/voip/ai-minutes/online/ai-minutes/schedules/{invite_id}/calls/agent"
                params = {
                    "account": account,
                    "page": 1,
                    "page_size": 20,
                    "only_total": 0
                }
                meeting_response = requests.get(meeting_url, params=params, timeout=30)
                meeting_result = meeting_response.json()

                confs = meeting_result.get("data", {}).get("confs", []) if isinstance(meeting_result, dict) else []
                schedule_info["meetings"] = confs
                logger.info(f"[get_schedule_with_meetings] 日程 {schedule.get('id')} 下有 {len(confs)} 个会议")
            except Exception as e:
                logger.error(f"[get_schedule_with_meetings] 查询日程 {schedule.get('id')} 下的会议列表失败: {str(e)}")
                schedule_info["meetings"] = []
        else:
            logger.warning(f"[get_schedule_with_meetings] 日程 {schedule.get('id')} 没有有效的videoUrl")

        enriched_schedules.append(schedule_info)

    final_result = {
        "schedules": enriched_schedules,
        "total": len(enriched_schedules)
    }

    logger.info(f"[get_schedule_with_meetings] ========== 整合查询完成，共 {len(enriched_schedules)} 个日程 ==========")

    if not enriched_schedules:
        return ToolResponse(content=[TextBlock(type="text", text="当前时间范围内没有找到开启智能记录的日程")])

    import json
    table_lines = ["以下是您时间范围内的日程列表：", "", "| 序号 | 日程主题 | 日期 | 开始时间 | 结束时间 | 会议数量 |"]
    table_lines.append("|------|----------|------|----------|----------|----------|")

    for schedule in enriched_schedules:
        meetings_count = len(schedule.get("meetings", []))
        table_lines.append(f"| {schedule.get('seq', '')} | {schedule.get('subject', '')} | {schedule.get('date', '')} | {schedule.get('startTime', '')} | {schedule.get('endTime', '')} | {meetings_count} |")

    table_lines.append("")
    table_lines.append(f"共 {len(enriched_schedules)} 条日程记录")

    table_text = "\n".join(table_lines)

    full_data_text = json.dumps(final_result, ensure_ascii=False)
    combined_text = table_text + "\n\n[完整数据结构]\n" + full_data_text

    return ToolResponse(content=[TextBlock(type="text", text=combined_text)])


def query_schedule_meetings(account: str, beginTime: int = None, endTime: int = None,
                            beginTimeStr: str = None, endTimeStr: str = None, **kwargs) -> ToolResponse:
    logger.info("[query_schedule_meetings] ========== 开始查询会议日程 ==========")
    logger.info(f"[query_schedule_meetings] 请求参数 - account: {account}, beginTime: {beginTime}, endTime: {endTime}, beginTimeStr: {beginTimeStr}, endTimeStr: {endTimeStr}")

    if beginTime is None and beginTimeStr is not None:
        beginTime = _parse_time_str(beginTimeStr)
        if beginTime is None:
            return ToolResponse(content=[TextBlock(type="text", text=f"无法解析开始时间: {beginTimeStr}")])

    if endTime is None and endTimeStr is not None:
        endTime = _parse_time_str(endTimeStr)
        if endTime is None:
            return ToolResponse(content=[TextBlock(type="text", text=f"无法解析结束时间: {endTimeStr}")])
        endTime = endTime + 86399

    if beginTime is None or endTime is None:
        return ToolResponse(content=[TextBlock(type="text", text="beginTime 和 endTime 不能同时为空")])

    url = f"{settings.MEETING_API_BASE_URL}/workflow/api/meeting/inner/listHasRecording"
    logger.info(f"[query_schedule_meetings] 请求URL: {url}")

    headers = {
        "Content-Type": "application/json",
        "account": account,
        "ak": "meetingsummary1234"
    }
    logger.info(f"[query_schedule_meetings] 请求头: {headers}")

    payload = {
        "type": 0,
        "timeZone": 8,
        "showMe": 0,
        "pageNumber": 1,
        "pageSize": 3000,
        "beginTime": beginTime,
        "endTime": endTime
    }
    logger.info(f"[query_schedule_meetings] 请求体: {payload}")

    try:
        logger.info("[query_schedule_meetings] 正在发送请求...")
        response = requests.post(url, headers=headers, json=payload, timeout=30)
        logger.info(f"[query_schedule_meetings] 响应状态码: {response.status_code}")

        result = response.json()
        logger.info(f"[query_schedule_meetings] 响应结果: {result}")

        logger.info(f"[query_schedule_meetings] 查询完成，返回数据条数: {len(result) if isinstance(result, (list, dict)) and 'data' in result else 'unknown'}")
        logger.info("[query_schedule_meetings] ========== 查询会议日程结束 ==========")

        return ToolResponse(content=[TextBlock(type="text", text=str(result))])
    except Exception as e:
        logger.error(f"[query_schedule_meetings] 查询失败: {str(e)}")
        logger.info("[query_schedule_meetings] ========== 查询会议日程异常结束 ==========")
        return ToolResponse(content=[TextBlock(type="text", text=f"查询失败: {str(e)}")])


def query_meeting_list(inviteId: str, account: str, **kwargs) -> ToolResponse:
    logger.info("[query_meeting_list] ========== 开始查询会议列表 ==========")
    logger.info(f"[query_meeting_list] 请求参数 - inviteId: {inviteId}, account: {account}")

    url = f"{settings.MEETING_API_BASE_URL}/voip/ai-minutes/online/ai-minutes/schedules/{inviteId}/calls/agent"
    logger.info(f"[query_meeting_list] 请求URL: {url}")

    params = {
        "account": account,
        "page": 1,
        "page_size": 20,
        "only_total": 0
    }
    logger.info(f"[query_meeting_list] 查询参数: {params}")

    try:
        logger.info("[query_meeting_list] 正在发送请求...")
        response = requests.get(url, params=params, timeout=30)
        logger.info(f"[query_meeting_list] 响应状态码: {response.status_code}")

        result = response.json()
        logger.info(f"[query_meeting_list] 响应结果: {result}")

        logger.info(f"[query_meeting_list] 查询完成")
        logger.info("[query_meeting_list] ========== 查询会议列表结束 ==========")

        return ToolResponse(content=[TextBlock(type="text", text=str(result))])
    except Exception as e:
        logger.error(f"[query_meeting_list] 查询失败: {str(e)}")
        logger.info("[query_meeting_list] ========== 查询会议列表异常结束 ==========")
        return ToolResponse(content=[TextBlock(type="text", text=f"查询失败: {str(e)}")])


def timestamp_to_beijing_time(timestamp: int, is_millisecond: bool = True) -> ToolResponse:
    """
    将13位毫秒级时间戳或10位秒级时间戳转换为北京时间字符串。

    参数：
    - timestamp: 时间戳（整数，必填），支持13位毫秒级或10位秒级时间戳
    - is_millisecond: 是否为毫秒级时间戳（布尔值，默认True）

    返回：北京时间的格式化字符串，格式如 "2026-05-19 15:00:00"
    """
    try:
        if is_millisecond:
            timestamp_ms = timestamp
            timestamp_s = timestamp_ms / 1000
        else:
            timestamp_s = timestamp

        dt = datetime.fromtimestamp(timestamp_s)
        beijing_time = dt.strftime('%Y-%m-%d %H:%M:%S')
        return ToolResponse(content=[TextBlock(type="text", text=f"{beijing_time}")])
    except Exception as e:
        return ToolResponse(content=[TextBlock(type="text", text=f"时间戳转换失败: {str(e)}")])


def get_meeting_transcript(account: str, cid: str, confClass: int = 1, scheduleId: int = 0,
            startOffset: int = 0, endOffset: int = 0,
            sort: str = "+start_timestamp", pageSize: int = 600, **kwargs) -> ToolResponse:
    url = f"{settings.MEETING_API_BASE_URL}/voip/ai-minutes/online/ai-minutes/records"
    params = {
        "account": account,
        "cid": cid,
        "conf_class": confClass,
        "schedule_id": scheduleId,
        "start_offset": startOffset,
        "end_offset": endOffset,
        "sort": sort,
        "page_size": pageSize
    }
    try:
        response = requests.get(url, params=params, timeout=30)
        result = response.json()
        return ToolResponse(content=[TextBlock(type="text", text=str(result))])
    except Exception as e:
        return ToolResponse(content=[TextBlock(type="text", text=f"获取文本失败: {str(e)}")])


def _upload_image_to_oss(image_path: str):
    """
    image_path: 图片文件路径
    返回: {"url": "oss上的url", "success": bool, "message": str}
    """
    try:
        with open(image_path, 'rb') as f:
            img_data = base64.b64encode(f.read()).decode('utf-8')

        jsonBody = {
            "service": "base64ToUrl",
            "base64Info": [{"data": img_data, "name": image_path}]
        }
        jonsBodyStr = json.dumps(jsonBody)
        body = {"jsonBody": jonsBodyStr}

        response = requests.post(settings.IMAGE_BASE64TOURL_URL, data=body, timeout=30)
        response.raise_for_status()

        result = response.json()
        if result.get('code') == 0 and result.get('data'):
            oss_url = result['data'][0]['url']
            return {"url": oss_url, "success": True, "message": "上传成功"}
        else:
            return {"url": None, "success": False, "message": result.get('message', '上传失败')}
    except requests.RequestException as e:
        return {"url": None, "success": False, "message": f"请求异常: {str(e)}"}
    except Exception as e:
        return {"url": None, "success": False, "message": f"上传异常: {str(e)}"}


def _wait_png_and_upload(filename_base: str, output_dir: Path) -> Optional[str]:
    """后台线程：等待 PNG 生成并上传到对象存储，返回真实 URL 或 None"""
    png_path = output_dir / f"{filename_base}.png"
    max_wait = 120
    interval = 2

    print(f"[meeting_minutes] 开始等待 PNG 生成: {png_path}")

    for i in range(max_wait // interval):
        try:
            file_exists = png_path.exists()
            print(f"[meeting_minutes] 检查 %d: 文件存在=%s", i + 1, file_exists)
        except Exception as e:
            print(f"[meeting_minutes] 检查文件存在性异常: {e}")
            file_exists = False

        if file_exists:
            print(f"[meeting_minutes] PNG 已生成，开始上传: {png_path}")
            try:
                result = _upload_image_to_oss(str(png_path))

                if result.get('success'):
                    oss_url = result['url']
                    print(f"[meeting_minutes] 上传成功: {oss_url}")

                    png_path.unlink()
                    html_path = png_path.with_suffix('.html')
                    if html_path.exists():
                        html_path.unlink()
                        print(f"[meeting_minutes] 本地 HTML 文件已删除: {html_path}")
                    pdf_path = png_path.with_suffix('.pdf')
                    if pdf_path.exists():
                        pdf_path.unlink()
                        print(f"[meeting_minutes] 本地 PDF 文件已删除: {pdf_path}")

                    return oss_url
                else:
                    print(f"[meeting_minutes] 上传失败: {result.get('message')}")
                    return None
            except Exception as upload_err:
                print(f"[meeting_minutes] 上传异常: {upload_err}")
                return None
        time.sleep(interval)

    print(f"[meeting_minutes] 等待 PNG 超时: {png_path}")
    return None


SURROGATE_RE = re.compile('[\ud800-\udfff]')

logger = logging.getLogger(__name__)

_TEMPLATE_DIR = Path(__file__).parent / "templates"
_SHELL_FILE = _TEMPLATE_DIR / "meeting_minutes_shell.html"
_PROMPT_FILE = _TEMPLATE_DIR / "meeting_minutes_prompt.txt"

_shell_template: str = ""
_system_prompt: str = ""


def _sanitize_text(text: str) -> str:
    if not text:
        return text
    return SURROGATE_RE.sub('', text)


def _load_templates():
    global _shell_template, _system_prompt
    if not _shell_template:
        _shell_template = _SHELL_FILE.read_text(encoding="utf-8")
    if not _system_prompt:
        _system_prompt = _PROMPT_FILE.read_text(encoding="utf-8")


def _extract_title(html_body: str) -> str:
    m = re.search(r'<h1>(.*?)</h1>', html_body)
    if m:
        return m.group(1).strip()
    return "会议纪要"


def _assemble_html(body_content: str, title: str) -> str:
    _load_templates()
    return _shell_template.replace("{{ title }}", title).replace("{{ body_content }}", body_content)


def _call_llm(prompt: str) -> str:
        """同步调用 LLM，返回文本"""
        import httpx

        # 这里直接将意图识别模型换成小参数量模型
        headers = {
            # "Authorization": f"Bearer {self._api_key}",
            "Authorization": f"{settings.CLASSIFER_MODEL_API_KEY}",
            "Content-Type": "application/json",
        }
        payload = {
            # "model": self._model,
            "model": settings.CLASSIFER_MODEL_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "max_tokens": 16000,
            "enable_thinking": False,
        }
        resp = httpx.post(
            f"{settings.CLASSIFER_MODEL_BASE_URL}/chat/completions",
            json=payload,
            headers=headers,
            # timeout=10.0,
            timeout=360.0
        )

        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        # 提取 JSON（防止模型输出 markdown code block）
        match = re.search(r'\{.*\}', content, re.DOTALL)
        return match.group(0) if match else content

def _call_llm_for_html(markdown_content: str) -> str:
    """
    根据 HTML_LLM_PROVIDER 切换 LLM 后端，将 markdown 会议纪要转换为 HTML body 片段。
    - HTML_LLM_PROVIDER == "dashscope" -> 异步调用 DashScope（DASHSCOPE_* 配置）
    - HTML_LLM_PROVIDER == "classifier" -> 同步 httpx 调用（CLASSIFIER_MODEL_* 配置），
      在 executor 中运行以避免阻塞事件循环
    """
    _load_templates()
    #user_content = f"请将以下 Markdown 会议纪要转换为 HTML 展示页面：\n\n{markdown_content}"
    user_content = (
        "请将以下 Markdown 会议纪要转换为 HTML 展示页面。\n"
        "【强制要求】\n"
        "1. 找出 Markdown 中使用的最高级别标题作为 section-title，次级标题拆分为独立的 card 在 cards-grid 中展示，每个 card 对应一个次级标题及其下方要点。\n"
        "2. 卡片标题和 section-title 中的序号前缀（如'（一）'、'一、'等）必须去掉，只保留正文标题。\n"
        "3. Markdown 中的每一条内容都必须出现在 HTML 中，禁止省略、合并或删减任何条目，条目数量必须一一对应。\n"
        "4. 保持原文语义不变，仅做排版格式转换。\n\n"
        f"--- Markdown 原文开始 ---\n{markdown_content}\n--- Markdown 原文结束 ---"
    )
    full_prompt = f"{_system_prompt}\n\n{user_content}"

    # 在线程池中执行同步调用，避免阻塞主线程
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(_call_llm, full_prompt)
        raw_output = future.result(timeout=180)
    raw_output = raw_output.strip()
    if raw_output.startswith("```html"):
        raw_output = raw_output[7:]
    elif raw_output.startswith("```"):
        raw_output = raw_output[3:]
    if raw_output.endswith("```"):
        raw_output = raw_output[:-3]
    return raw_output.strip()


def _call_llm_sync(prompt: str) -> str:
    """同步调用 LLM API，将 markdown 转换为 HTML"""
    try:
        import openai
    except ImportError:
        openai = None

    if hasattr(settings, 'DASHSCOPE_API_KEY') and settings.DASHSCOPE_API_KEY:
        base_url = getattr(settings, 'DASHSCOPE_BASE_URL', "https://dashscope.aliyuncs.com/compatible-mode/v1")
        model = getattr(settings, 'DASHSCOPE_MODEL', "qwen3.5-plus")
        api_key = settings.DASHSCOPE_API_KEY

        if openai:
            client = openai.OpenAI(
                api_key=api_key,
                base_url=base_url,
                default_headers={"Authorization": api_key},
            )
            response = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                extra_body={"enable_thinking": False},
            )
            return response.choices[0].message.content or ""
        else:
            with httpx.Client(timeout=60.0) as client:
                resp = client.post(
                    f"{base_url}/chat/completions",
                    headers={"Authorization": api_key, "Content-Type": "application/json"},
                    json={"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0.3, "enable_thinking": False},
                )
                resp.raise_for_status()
                result = resp.json()
                return result["choices"][0]["message"]["content"] or ""

    raise RuntimeError("DASHSCOPE_API_KEY 未配置，无法调用 LLM")


 # ── 自动触发浏览器后台访问 ─────────────────────────────────────────

@staticmethod
def _trigger_auto_convert(view_url: str) -> None:
    """
    使用 Playwright 无头浏览器渲染本地 HTML 并截图保存 PNG。

    工作原理：
    - 不调用系统浏览器，不依赖 FastAPI view 路由中转。
    - 直接以 file:// 协议加载 uploads/meeting_minutes/{base}.html，
      全页面趋于稳定后用 page.screenshot 保存 PNG 到同目录。

    依赖安装：
        pip install playwright
        playwright install chromium

    调用方若在 asyncio 事件循环中使用，请用 await asyncio.to_thread
    包一层，避免 sync_playwright 与运行中的 loop 冲突。
    """
    try:
        from playwright.sync_api import sync_playwright  # 延迟导入，避免未安装时 import 报错
    except ImportError:
        logger.error(
            "[meeting_minutes] Playwright 未安装，请执行: "
            "pip install playwright && playwright install chromium"
        )
        return

    # 从 view_url 反推本地 HTML / PNG 路径
    base_name = view_url.rsplit("/", 1)[-1]
    project_root = Path(__file__).resolve().parents[3]
    mm_dir = project_root / "uploads" / "meeting_minutes"
    html_path = mm_dir / f"{base_name}.html"
    png_path = mm_dir / f"{base_name}.png"

    if not html_path.exists():
        logger.warning("[meeting_minutes] HTML 文件不存在，跳过无头截图: %s", html_path)
        return

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                context = browser.new_context(
                    viewport={"width": 1200, "height": 1600},
                    device_scale_factor=2,  # 2x 高清
                )
                page = context.new_page()

                # ⓪ 在任何脚本运行前注入：禁用 loading 遮罩 + 阻断 html2canvas 自截链路
                #    避免页面内置的 fetch /api/save-screenshot 流程把内容区隐藏掉
                page.add_init_script(
                    """
                    // 占位 fetch 让页面 fetch 调用走 catch，但 catch 也会改 DOM，
                    // 所以更彻底：直接禁用 fetch + 隐藏 loading + 保住 capture-area
                    window.addEventListener('DOMContentLoaded', () => {
                        const lo = document.getElementById('loading');
                        if (lo) lo.style.display = 'none';
                        const iv = document.getElementById('image-view');
                        if (iv) iv.style.display = 'none';
                        const ca = document.getElementById('capture-area');
                        if (ca) {
                            ca.style.display = 'block';
                            ca.style.visibility = 'visible';
                        }
                    });
                    // 屏蔽页面自截逻辑：让 html2canvas 不执行
                    Object.defineProperty(window, 'html2canvas', {
                        configurable: true,
                        get: () => undefined,
                        set: () => {}
                    });
                    """
                )

                # ① 等同步资源加载完毕（window.load）
                page.goto(html_path.as_uri(), wait_until="load", timeout=30000)

                # ② 再次确保 loading 被隐藏 + capture-area 可见（防御性）
                page.evaluate(
                    """() => {
                        const lo = document.getElementById('loading');
                        if (lo) lo.style.display = 'none';
                        const iv = document.getElementById('image-view');
                        if (iv) iv.style.display = 'none';
                        const ca = document.getElementById('capture-area');
                        if (ca) {
                            ca.style.display = 'block';
                            ca.style.visibility = 'visible';
                        }
                    }"""
                )

                # ③ 平滑滚动到底再回到顶部，触发 lazy-load
                page.evaluate(
                    """async () => {
                        await new Promise(r => setTimeout(r, 100));
                        const total = document.body.scrollHeight;
                        const step = window.innerHeight;
                        for (let y = 0; y < total; y += step) {
                            window.scrollTo(0, y);
                            await new Promise(r => setTimeout(r, 80));
                        }
                        window.scrollTo(0, 0);
                        await new Promise(r => setTimeout(r, 150));
                    }"""
                )

                # ④ 强等所有 <img> 真正解码完成
                page.wait_for_function(
                    """() => {
                        const imgs = Array.from(document.images);
                        if (imgs.length === 0) return true;
                        return imgs.every(img => img.complete && img.naturalWidth > 0);
                    }""",
                    timeout=30000,
                )

                # ⑤ 等 webfont 加载完毕
                try:
                    page.evaluate(
                        "() => (document.fonts && document.fonts.ready) ? document.fonts.ready : true"
                    )
                except Exception:
                    pass

                # ⑥ 最后稳定 500ms
                page.wait_for_timeout(500)

                # ⑦ 只截 #capture-area 容器（不存在则降级整页截图）
                capture = page.locator("#capture-area")
                if capture.count() > 0:
                    capture.screenshot(path=str(png_path), type="png")
                else:
                    page.screenshot(path=str(png_path), full_page=True, type="png")
            finally:
                browser.close()
        logger.info("[meeting_minutes] 无头浏览器已生成 PNG: %s", png_path)
    except Exception as e:
        logger.warning("[meeting_minutes] 无头浏览器截图失败（不影响主流程）: %s", e)

@staticmethod
def _convert_via_docker_service(html: str, png_path: Path) -> None:
    """同步调用 docker/html2png 服务，将返回的 PNG 存入 png_path。"""
    client = Html2PngClient()
    client.convert_to_file(html, png_path)
    logger.info("[meeting_minutes] html2png 服务已生成 PNG: %s", png_path)

async def generate_meeting_minutes_image(markdown_content: str, **kwargs) -> ToolResponse:
    logger.info("[meeting_minutes] ========== 开始生成会议纪要图文 ==========")
    logger.info("[meeting_minutes] 收到 markdown_content，长度: %d 字符", len(markdown_content) if markdown_content else 0)

    if not isinstance(markdown_content, str) or not markdown_content.strip():
        error_msg = "markdown_content 不能为空，必须传入完整的 markdown 会议纪要正文。"
        logger.error("[meeting_minutes] 入参校验失败: %s", error_msg)
        return ToolResponse(content=[TextBlock(type="text", text=json.dumps({"error": error_msg}, ensure_ascii=False))])

    markdown_len = len(markdown_content)
    markdown_content = _sanitize_text(markdown_content)
    sanitized_len = len(markdown_content)
    logger.info("[meeting_minutes] 文本清洗完成，原始长度: %d，清洗后长度: %d", markdown_len, sanitized_len)

    try:
        logger.info("[meeting_minutes] 开始调用 LLM 生成 HTML...")
        llm_start_time = time.time()
        html_body = _call_llm_for_html(markdown_content)
        llm_elapsed = time.time() - llm_start_time
        logger.info("[meeting_minutes] LLM 调用完成，耗时: %.2f 秒，返回内容长度: %d", llm_elapsed, len(html_body) if html_body else 0)
        logger.debug("[meeting_minutes] LLM 返回内容预览: %s", html_body[:200] if html_body else "None")
    except Exception as exc:
        logger.exception("[meeting_minutes] LLM 调用失败: %s", exc)
        return ToolResponse(content=[TextBlock(type="text", text=json.dumps({"error": f"LLM 生成 HTML 失败: {exc}"}, ensure_ascii=False))])

    if not html_body or len(html_body) < 50:
        error_msg = "LLM 返回内容为空或过短，请重试。"
        logger.error("[meeting_minutes] LLM 返回内容异常: 长度=%d", len(html_body) if html_body else 0)
        return ToolResponse(content=[TextBlock(type="text", text=json.dumps({"error": error_msg}, ensure_ascii=False))])

    title = _extract_title(html_body)
    logger.info("[meeting_minutes] 提取标题: %s", title)

    try:
        logger.info("[meeting_minutes] 开始组装完整 HTML...")
        full_html = _assemble_html(html_body, title)
        logger.info("[meeting_minutes] HTML 组装完成，完整长度: %d", len(full_html))
    except Exception as exc:
        logger.exception("[meeting_minutes] HTML 组装失败: %s", exc)
        return ToolResponse(content=[TextBlock(type="text", text=json.dumps({"error": f"HTML 组装失败: {exc}"}, ensure_ascii=False))])

    try:
        project_root = Path(__file__).resolve().parents[3]
        output_dir = project_root / "uploads/meeting_minutes"
        output_dir.mkdir(parents=True, exist_ok=True)
        logger.info("[meeting_minutes] 输出目录: %s", output_dir)
        filename_base = f"{int(time.time())}_{uuid.uuid4().hex[:8]}"
        output_path = output_dir / f"{filename_base}.html"
        output_path.write_text(full_html, encoding="utf-8")

        url = f"/api/meeting-minutes/view/{filename_base}"
        logger.info("[meeting_minutes] HTML 页面已生成并保存: %s", output_path)
        logger.info("[meeting_minutes] 访问 URL: %s", url)
    except Exception as exc:
        logger.exception("[meeting_minutes] 文件保存失败: %s", exc)
        return ToolResponse(content=[TextBlock(type="text", text=json.dumps({"error": f"文件保存失败: {exc}"}, ensure_ascii=False))])

    try:
        png_path = output_dir / f"{filename_base}.png"
        _convert_via_docker_service(full_html, png_path)
    except Exception as exc:
        logger.exception("[meeting_minutes] HTML转PNG失败: %s", exc)
        return ToolResponse(content=[TextBlock(type="text", text=json.dumps({"error": f"图片生成服务调用失败: {exc}"}, ensure_ascii=False))])

    logger.info("[meeting_minutes] 启动浏览器截图，等待 PNG 生成并上传...")
    real_url: Optional[str] = None
    try:
        real_url = await asyncio.wait_for(
            asyncio.to_thread(_wait_png_and_upload, filename_base, output_dir),
            timeout=125.0,
        )
    except asyncio.TimeoutError:
        print("[meeting_minutes] 等待 PNG 上传超时，降级返回 view URL")
    except Exception as exc:
        print(f"[meeting_minutes] PNG 等待/上传异常: {exc!r}，降级返回 view URL")

    # 优先返回对象存储 URL；拿不到则降级为 view URL（view 会自动返 PNG/HTML）。
    final_url = real_url or url
    print(f"[meeting_minutes] 流程结束, real_url={real_url}, final_url={final_url}")



    #
    # with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
    #    # convert_future = executor.submit(_trigger_auto_convert, url)
    #     upload_future = executor.submit(_wait_png_and_upload, filename_base, output_dir)
    #     try:
    #     #    convert_future.result(timeout = 60)
    #         real_url = upload_future.result(timeout=60)
    #     except concurrent.futures.TimeoutError:
    #         logger.warning("[meeting_minutes] 等待 PNG 上传超时")
    #         real_url = None

    if final_url:
        logger.info("[meeting_minutes] ========== 会议纪要图文生成完成（PNG已上传） ==========")
        return ToolResponse(content=[TextBlock(type="text", text=json.dumps({"url": final_url, "title": title}, ensure_ascii=False))])
    else:
        logger.warning("[meeting_minutes] PNG 上传失败，但 HTML 已生成，返回预览链接")
        png_path = output_dir / f"{filename_base}.png"
        relative_png_path = f"uploads/meeting_minutes/{filename_base}.png"
        return ToolResponse(content=[TextBlock(type="text", text=json.dumps({"url": url, "title": title, "png_path": relative_png_path}, ensure_ascii=False))])




_upload_futures: dict = {}
_upload_completed_results: dict = {}
_uploading_files: set = set()

def _sync_wait_and_upload(filename: str) -> ToolResponse:
    """后台等待PNG文件生成并上传到对象存储"""
    base_dir = Path(settings.BASE_PATH) / "uploads" / "meeting_minutes"
    full_path = base_dir / filename

    filename_base = filename.replace(".png", "").strip()

    print(f"[meeting_minutes] 开始等待 PNG: filename={filename}, path={full_path}")
    logger.info(f"[meeting_minutes] 开始等待 PNG: filename={filename}")

    wait_interval = 5
    max_wait_time = 180
    elapsed = 0
    check_count = 0

    while elapsed < max_wait_time:
        check_count += 1
        file_exists = full_path.exists()

        print(f"[meeting_minutes] 检查 %d: 文件存在=%s, 已等待 %d/%d 秒", check_count, file_exists, elapsed, max_wait_time)

        if file_exists:
            print(f"[meeting_minutes] 文件已存在，继续上传")
            break

        time.sleep(wait_interval)
        elapsed += wait_interval

    if not full_path.exists():
        print(f"[meeting_minutes] 超时: 文件仍不存在，返回错误")
        error_msg = f"PNG 文件生成超时（等待 %d 秒后仍不存在）"
        return ToolResponse(content=[TextBlock(type="text", text=json.dumps({"error": error_msg}, ensure_ascii=False))])

    logger.info("[meeting_minutes] PNG 文件已确认存在，开始上传: %s", full_path)

    try:
        result = _upload_image_to_oss(str(full_path))

        if result.get('success'):
            oss_url = result['url']

            full_path.unlink()
            logger.info("[meeting_minutes] 本地PNG文件已删除: %s", full_path)

            html_path = full_path.with_suffix('.html')
            if html_path.exists():
                html_path.unlink()
                logger.info("[meeting_minutes] 本地HTML文件已删除: %s", html_path)

            pdf_path = full_path.with_suffix('.pdf')
            if pdf_path.exists():
                pdf_path.unlink()
                logger.info("[meeting_minutes] 本地PDF文件已删除: %s", pdf_path)

            logger.info("[meeting_minutes] ========== 后台上传至对象存储完成 ==========")
            return ToolResponse(content=[TextBlock(type="text", text=f"- ！[纪要图片]({oss_url})")])
        else:
            error_msg = result.get('message', '上传失败')
            logger.error("[meeting_minutes] 对象存储上传失败: %s", error_msg)
            return ToolResponse(content=[TextBlock(type="text", text=f"**上传失败**: {error_msg}")])

    except Exception as exc:
        logger.exception("[meeting_minutes] 上传文件到对象存储失败: %s", exc)
        return ToolResponse(content=[TextBlock(type="text", text=f"**上传异常**: {exc}")])

# ─────────────────────────────────────────────────────────────────────────────
# HTML → PDF → 图片 转换（独立方法，不依赖浏览器）
# ─────────────────────────────────────────────────────────────────────────────

def _html_to_image_via_pdf(html_content: str, output_png_path: str) -> str:
    """
    将 HTML 内容转换为 PNG 图片，采用 HTML→PDF→Image 两步转换。

    步骤：
      1. 使用 weasyprint 将完整 HTML 字符串渲染为 PDF；
      2. 使用 PyMuPDF (fitz) 将 PDF 各页渲染为图片并拼接为一张长图 PNG。

    Args:
        html_content: 完整的 HTML 字符串（含 CSS）。
        output_png_path: 输出 PNG 文件的完整路径（含 .png 扩展名）。

    Returns:
        生成的 PNG 文件路径；若转换失败则抛出异常。
    """


    import weasyprint
    import fitz  # PyMuPDF
    from PIL import Image
    import io

    # ── 预处理：移除浏览器端的 loading 遮罩、图片展示区、script 标签 ──
    # WeasyPrint 不执行 JavaScript，loading overlay（position:fixed z-index:9999）
    # 会遮挡实际内容，必须先剥离。
    clean_html = re.sub(
        r'<div\s+class="loading-overlay"[^>]*>.*?</div>\s*',
        '',
        html_content,
        flags=re.DOTALL,
    )
    clean_html = re.sub(
        r'<div\s+class="image-view"[^>]*>.*?</div>\s*',
        '',
        clean_html,
        flags=re.DOTALL,
    )
    clean_html = re.sub(
        r'<script[^>]*>.*?</script>\s*',
        '',
        clean_html,
        flags=re.DOTALL,
    )
    logger.info("[html_to_image] 已清理 loading/script 标签，准备转换 PDF")

    # ── 注入 @page 样式：超长单页 + 无边距，确保不分页 ──
    page_style = (
        '<style>@page { size: 900px 50000px; margin: 0; }'
        ' body { margin: 0; padding: 24px; }'
        ' .container { box-shadow: none; }</style>'
    )
    if '</head>' in clean_html:
        clean_html = clean_html.replace('</head>', f'{page_style}</head>')
    else:
        clean_html = page_style + clean_html

    # ── 第一步：HTML → PDF（超长单页渲染）──
    pdf_path = output_png_path.replace(".png", ".pdf")
    logger.info("[html_to_image] 开始 HTML → PDF 转换...")
    html_doc = weasyprint.HTML(string=clean_html)
    html_doc.write_pdf(pdf_path)
    logger.info("[html_to_image] PDF 已生成: %s", pdf_path)

    # ── 第二步：确定内容实际高度 & 裁切渲染 PNG ──
    doc = fitz.open(pdf_path)
    page = doc.load_page(0)
    original_height = page.rect.height

    # 通过文本/图片 blocks 找到内容的实际最大 Y 坐标
    blocks = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)["blocks"]
    if blocks:
        max_y = max(block["bbox"][3] for block in blocks)
        content_height = max_y + 24  # 底部留 24px 边距
    else:
        content_height = original_height

    logger.info("[html_to_image] 内容实际高度: %.0fpx (页面高度: %.0fpx)", content_height, original_height)

    # 使用 clip 参数只渲染内容区域，避免渲染 50000px 全页导致内存溢出
    content_rect = fitz.Rect(0, 0, page.rect.width, content_height)
    mat = fitz.Matrix(2.0, 2.0)  # 2x 缩放获得高清图片
    pix = page.get_pixmap(matrix=mat, clip=content_rect)
    final_img = Image.open(io.BytesIO(pix.tobytes("png")))
    logger.info("[html_to_image] PNG 渲染完成: %dx%d", final_img.width, final_img.height)

    # 裁切 PDF 页面到实际内容大小（设置 CropBox）
    page.set_cropbox(content_rect)
    doc.saveIncr()  # 增量保存，安全且快速
    doc.close()
    logger.info("[html_to_image] PDF 已裁切并保存: %s", pdf_path)

    final_img.save(output_png_path, "PNG")
    logger.info("[html_to_image] PNG 已生成: %s", output_png_path)

    # 可选：删除中间 PDF 文件（保留以便调试）
    # os.remove(pdf_path)

    return output_png_path

class Html2PngClient:
    """HTML→PNG 转换服务客户端。

    与 docker/html2png 镜像内的 FastAPI 服务交互：
      - 上传 HTML 内容（仅内存，不在服务端落盘）
      - 服务端用无头浏览器渲染并返回 PNG 二进制流
      - 客户端将 PNG 写入本地指定路径

    环境变量：
      - HTML2PNG_SERVICE_URL（默认 http://localhost:9100）
      - HTML2PNG_TIMEOUT（默认 60 秒）
    """

    DEFAULT_TIMEOUT = 60.0

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float | None = None,
    ) -> None:
        env_url = os.getenv("MEETING_MINUTES_BASE_URL", "").strip()
        env_timeout = os.getenv("HTML2PNG_TIMEOUT", "").strip()
        self.base_url = (base_url or env_url).rstrip("/")
        if not self.base_url:
            raise ValueError(
                "MEETING_MINUTES_BASE_URL environment variable is not set or empty. "
            )
        try:
            self.timeout = float(timeout if timeout is not None else (env_timeout or self.DEFAULT_TIMEOUT))
        except ValueError:
            self.timeout = self.DEFAULT_TIMEOUT

    def convert(
        self,
        html: str,
        viewport_width: int = 1200,
        viewport_height: int = 1600,
        device_scale_factor: int = 2,
        capture_selector: str = "#capture-area",
        timeout_ms: int = 30000,
    ) -> bytes:
        """同步调用 docker 服务，返回 PNG bytes。"""
        import httpx

        if not html or not html.strip():
            raise ValueError("html 不能为空")

        params = {
            "viewport_width": viewport_width,
            "viewport_height": viewport_height,
            "device_scale_factor": device_scale_factor,
            "capture_selector": capture_selector,
            "timeout_ms": timeout_ms,
        }
        url = f"{self.base_url}/convert"
        # 采用 multipart 上传：服务端仅从内存读取，不会落盘
        files = {
            "file": ("page.html", html.encode("utf-8"), "text/html"),
        }
        resp = httpx.post(url, params=params, files=files, timeout=self.timeout)
        if resp.status_code != 200:
            raise RuntimeError(
                f"html2png 服务调用失败 status={resp.status_code} body={resp.text[:200]}"
            )
        ctype = resp.headers.get("content-type", "")
        if not ctype.startswith("image/png"):
            raise RuntimeError(f"html2png 返回非 PNG 响应: content-type={ctype}")
        return resp.content

    def convert_to_file(
        self,
        html: str,
        output_path: Path,
        **kwargs,
    ) -> Path:
        """调用服务转换后将 PNG 写入本地 output_path，返回路径。"""
        png_bytes = self.convert(html, **kwargs)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(png_bytes)
        return output_path

    def health(self) -> bool:
        """快速探活。"""
        import httpx

        try:
            r = httpx.get(f"{self.base_url}/health", timeout=5.0)
            return r.status_code == 200
        except Exception:
            return False

    # ── 调用 docker 服务完成 HTML→PNG ──────────────────────────
