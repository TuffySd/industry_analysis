"""
IPMP需求进度查询工具

用于查询需求进度、需求统计等信息。
支持按人员、日期范围、部门等条件查询。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from dateutil.relativedelta import relativedelta
from typing import Any, Optional

import requests
from agentscope.message import TextBlock
from agentscope.tool import ToolResponse

from src.app.config import settings
from src.tools.local_tools.employee_info_tools import _query_employee_info_by_accounts

logger = logging.getLogger(__name__)

_IPMP_GATEWAY_URL = settings.IPMP_GATEWAY_URL
_EMPLOYEE_INFO_URL = settings.EMPLOYEE_INFO_URL
_TIMEOUT = 30


def _error_response(code: int, msg: str, data: Any = None, query_conditions: dict = None) -> ToolResponse:
    """统一错误响应格式化

    Args:
        code: 状态码
        msg: 错误消息
        data: 数据部分
        query_conditions: 查询条件（用于问题排查）
    """
    response_data = {"code": code, "message": msg, "data": data}
    if query_conditions:
        response_data["queryConditions"] = query_conditions
    return ToolResponse(
        content=[TextBlock(type="text", text=json.dumps(response_data, ensure_ascii=False))]
    )


def _success_response(data: Any, message: str = "查询成功") -> ToolResponse:
    """统一成功响应格式化"""
    return ToolResponse(
        content=[TextBlock(type="text", text=json.dumps({"code": 200, "message": message, "data": data}, ensure_ascii=False))]
    )


def _query_user_by_name(name: str) -> tuple:
    """根据姓名查询用户信息

    Args:
        name: 用户姓名

    Returns:
        (users, error_response) 元组：
        - users: 用户列表，code=300时返回多个用户供选择
        - error_response: ToolResponse错误响应，如果有的话
    """
    payload = {
        "service": "queryEmployeeInfo",
        "name": name.strip(),
        "queryType": "exact",
        "pageNum": 1,
        "pageSize": 30
    }
    try:
        response = requests.post(
            _EMPLOYEE_INFO_URL,
            data={"jsonBody": json.dumps(payload, ensure_ascii=False)},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=_TIMEOUT,
        )
        response.raise_for_status()
        result = response.json()

        if result.get("code") == 0:
            items = result.get("data", {}).get("items", [])
            if not items:
                return [], _error_response(404, f"未找到用户：{name}")

            users = []
            for item in items:
                email = item.get("email", "")
                account_prefix = email.split("@")[0] if email else ""
                users.append({
                    "name": item.get("name", ""),
                    "account": account_prefix,
                    "email": email,
                    "deptName": item.get("deptNameTagList", [])[-1] if item.get("deptNameTagList") else "",
                    "position": item.get("position", ""),
                    "employeeId": item.get("eid", 0)
                })
            return users, None
        else:
            return [], _error_response(400, result.get("msg", "查询域账号失败"))
    except requests.exceptions.Timeout:
        logger.error(f"用户域账号查询超时: name={name}")
        return [], _error_response(500, "查询超时，请稍后重试")
    except requests.exceptions.RequestException as exc:
        logger.error(f"用户域账号查询请求失败: name={name}, exc={exc}")
        return [], _error_response(500, f"查询请求失败：{str(exc)}")
    except Exception as exc:
        logger.error(f"用户域账号查询异常: name={name}, exc={exc}")
        return [], _error_response(500, f"查询异常：{str(exc)}")


def _validate_and_get_date_range(
    submitDateStart: str,
    submitDateEnd: str,
    six_months_ago: datetime,
    today: datetime,
    query_conditions: dict = None
) -> tuple:
    """验证并计算日期范围

    Args:
        submitDateStart: 开始日期
        submitDateEnd: 结束日期
        six_months_ago: 6个月前的日期
        today: 今天日期
        query_conditions: 查询条件（用于错误返回）

    Returns:
        (validated_start, validated_end, error_response) 元组
    """
    end_date = today.strftime("%Y-%m-%d")

    if submitDateStart and submitDateStart.strip():
        try:
            user_start = datetime.strptime(submitDateStart.strip(), "%Y-%m-%d").date()
            if user_start < six_months_ago.date():
                return "", "", _error_response(
                    400,
                    "暂时仅支持查询近6个月提交的需求进度，若需查询更早需求书，可在 PC 端登录 IPMP 查询，网址是：http://ipmp.spdb.com",
                    query_conditions=query_conditions
                )
            start_date = submitDateStart.strip()
        except ValueError:
            start_date = six_months_ago.strftime("%Y-%m-%d")
    else:
        start_date = six_months_ago.strftime("%Y-%m-%d")

    if submitDateEnd and submitDateEnd.strip():
        end_date = submitDateEnd.strip()

    return start_date, end_date, None


def _safe_text(text: str) -> str:
    """将中文引号替换为安全占位符

    Args:
        text: 输入文本

    Returns:
        替换后的文本
    """
    if not text:
        return text
    return text.replace("\u201c", "★").replace("\u201d", "✿")


def _apply_filters(
    filters: dict,
    submitUser: str,
    submitDept: str,
    demandBookName: str,
    threeExcessTag: str
) -> None:
    """应用筛选条件到filters字典

    Args:
        filters: 筛选条件字典
        submitUser: 提出人域账号
        submitDept: 提出人部门
        demandBookName: 需求书名称
        threeExcessTag: 三超标签
    """
    if submitUser and submitUser.strip():
        filters["submitUser"] = submitUser.strip()

    if submitDept == "default":
        filters["submitDeptId"] = "default"
    else:
        filters["submitDeptId"] = ""


def _process_user_lookup(
    name: str,
    submitUser: str,
    userId: str,
    querySelf: bool,
    query_conditions: dict = None
) -> tuple:
    """处理用户查找逻辑

    Args:
        name: 用户姓名
        submitUser: 提出人域账号
        userId: 当前用户域账号
        querySelf: 是否查询本人
        query_conditions: 查询条件（用于错误返回）

    Returns:
        (resolved_submitUser, error_response) 元组
    """
    if submitUser and submitUser.strip():
        return submitUser.strip(), None

    if name and name.strip():
        users, error = _query_user_by_name(name.strip())
        if error:
            return "", error
        if not users:
            return "", _error_response(404, f"未找到用户：{name}", query_conditions=query_conditions)
        if len(users) > 1:
            return "", _error_response(300, "存在重名，请确认要查询哪位：", users, query_conditions=query_conditions)
        return users[0].get("account", ""), None

    if querySelf:
        return userId, None

    return "", None


def _query_ipmp_demand(request_body: dict, query_conditions: dict = None) -> tuple:
    """调用IPMP接口查询需求

    Args:
        request_body: 请求体
        query_conditions: 查询条件（用于错误返回）

    Returns:
        (result, error_response) 元组
    """
    if not _IPMP_GATEWAY_URL:
        return None, _error_response(500, "IPMP网关地址未配置", query_conditions=query_conditions)

    try:
        logger.debug(f"IPMP请求参数: {request_body}")
        response = requests.post(
            _IPMP_GATEWAY_URL,
            json=request_body,
            headers={"Content-Type": "application/json"},
            timeout=_TIMEOUT,
        )
        response.raise_for_status()
        result = response.json()
        logger.debug(f"IPMP响应结果: {result}")

        demand_books = result.get("data", {}).get("demandBooks", [])
        for book in demand_books:
            if book.get("demandBookName"):
                book["demandBookName"] = _safe_text(book["demandBookName"])

        return result, None
    except requests.exceptions.Timeout:
        logger.error("IPMP需求信息查询超时")
        return None, _error_response(500, "查询超时，请稍后重试", query_conditions=query_conditions)
    except requests.exceptions.RequestException as exc:
        logger.error(f"IPMP需求信息查询请求失败: exc={exc}")
        return None, _error_response(500, f"查询请求失败：{str(exc)}", query_conditions=query_conditions)
    except Exception as exc:
        logger.error(f"IPMP需求信息查询异常: exc={exc}")
        return None, _error_response(500, f"查询异常：{str(exc)}", query_conditions=query_conditions)


def _calculate_date_range(time_expr: str) -> tuple:
    """根据时间表达式计算日期范围

    Args:
        time_expr: 时间表达式，如"本周"、"上周"、"近一周"、"本月"、"本季度"等

    Returns:
        (start_date, end_date) 日期元组，格式为YYYY-MM-DD
    """
    today = datetime.now()
    end_date = today.strftime("%Y-%m-%d")

    if time_expr == "本周":
        start_date = (today - timedelta(days=today.weekday())).strftime("%Y-%m-%d")
    elif time_expr == "近一周":
        start_date = (today - timedelta(days=7)).strftime("%Y-%m-%d")
    elif time_expr == "上周":
        start_date = (today - timedelta(days=today.weekday() + 7)).strftime("%Y-%m-%d")
        end_date = (today - timedelta(days=today.weekday() + 1)).strftime("%Y-%m-%d")
    elif time_expr == "近两周":
        start_date = (today - timedelta(days=14)).strftime("%Y-%m-%d")
    elif time_expr == "本月":
        start_date = today.replace(day=1).strftime("%Y-%m-%d")
    elif time_expr == "近一月":
        start_date = (today - timedelta(days=30)).strftime("%Y-%m-%d")
    elif time_expr == "上月":
        first_day_this_month = today.replace(day=1)
        start_date = (first_day_this_month - timedelta(days=1)).replace(day=1).strftime("%Y-%m-%d")
        end_date = (first_day_this_month - timedelta(days=1)).strftime("%Y-%m-%d")
    elif time_expr == "本季度":
        quarter = (today.month - 1) // 3
        start_month = quarter * 3 + 1
        start_date = today.replace(month=start_month, day=1).strftime("%Y-%m-%d")
    elif time_expr == "近一季":
        start_date = (today - timedelta(days=90)).strftime("%Y-%m-%d")
    elif time_expr == "上季度":
        quarter = (today.month - 1) // 3
        if quarter == 0:
            start_month = 10
            start_year = today.year - 1
        else:
            start_month = (quarter - 1) * 3 + 1
            start_year = today.year
        start_date = today.replace(year=start_year, month=start_month, day=1).strftime("%Y-%m-%d")
        end_date = (today.replace(month=start_month, day=1) - timedelta(days=1)).strftime("%Y-%m-%d")
    else:
        start_date = (today - timedelta(days=180)).strftime("%Y-%m-%d")

    return start_date, end_date


def _format_ipmp_result(
    result: dict,
    queryType: str,
    submitDateStart: str,
    submitDateEnd: str,
    submitUser: str = "",
    submitDept: str = "",
    demandBookName: str = "",
    threeExcessTag: str = "",
    total: int = 0,
    text_fallback: str = "需求进度查询结果"
) -> ToolResponse:
    """格式化IPMP需求查询结果，设置type字段并生成card

    Args:
        result: IPMP接口返回的原始结果
        queryType: 查询类型，demand=需求信息列表，statistics=需求统计
        submitDateStart: 查询开始时间
        submitDateEnd: 查询结束时间
        submitUser: 提出人域账号
        submitDept: 提出人部门
        demandBookName: 需求书名称
        threeExcessTag: 三超标签
        total: 符合条件的总数
        text_fallback: 回退文本

    Returns:
        ToolResponse 包含格式化后的结果和card
    """
    result["type"] = 1 if queryType == "statistics" else 0
    result["submitUser"] = submitUser
    result["submitDateStart"] = submitDateStart
    result["submitDateEnd"] = submitDateEnd
    result["submitDeptId"] = submitDept
    result["demandBookName"] = demandBookName
    result["threeExcessTag"] = threeExcessTag
    result["total"] = total
    card_type = "ipmp_demand_statistics" if queryType == "statistics" else "ipmp_demand_query"

    msg_data_str = json.dumps(result, ensure_ascii=False)
    card_payload = {
        "card_type": card_type,
        "text_fallback": text_fallback,
        "msg_data": msg_data_str
    }
    card_text = f"<card>{json.dumps(card_payload, ensure_ascii=False)}</card>"
    logger.info(f"工具生成卡片结果: 》》》》 {card_text}")

    return ToolResponse(content=[TextBlock(type="text", text=card_text)])


class IPMPDemandQueryTool:
    """IPMP需求信息查询工具

    查询需求书列表或需求统计信息。
    支持按人员、日期范围、部门、需求书名称、三超标签等条件查询。
    支持自动查询域账号，当重名时返回用户列表供选择。
    """

    name = "ipmp_demand_query"
    description = (
        "IPMP需求信息查询-查询需求书列表或需求统计信息。"
        "参数包括：name(用户姓名，用于自动查询域账号)，submitUser(提出人域账号), "
        "submitDateStart(开始日期YYYY-MM-DD), submitDateEnd(结束日期YYYY-MM-DD), "
        "submitDept(提出部门), demandBookName(需求书名称), threeExcessTag(三超标签), "
        "queryType(查询类型:demand/statistics,默认demand), querySelf(是否查询本人:true=查本人,false=查部门,默认false), "
        "start(页码起始), length(每页条数)。当查询域账号返回多个用户时，会返回用户列表供选择。"
    )

    def __init__(self, employee_no: str) -> None:
        """初始化工具

        Args:
            employee_no: 员工工号，用于缓存当前用户信息
        """
        self._employee_no = employee_no
        self._cached_account = self._query_and_cache_current_user(employee_no)

    def _query_and_cache_current_user(self, employee_no: str) -> Optional[str]:
        """根据工号查询用户信息并缓存

        Args:
            employee_no: 员工工号

        Returns:
            域账号，如果查询失败返回空字符串
        """
        emp_data_list = _query_employee_info_by_accounts([employee_no], employee_no)
        if emp_data_list:
            emp = emp_data_list[0]
            email = emp.get("email", "")
            account = email.split("@")[0] if email else ""
            dept_name_tag_list = emp.get("deptNameTagList", [])
            dept_name = "-".join(dept_name_tag_list) if dept_name_tag_list else emp.get("deptName", "")
            self._cached_user_info = {
                "name": emp.get("name", ""),
                "account": account,
                "email": email,
                "deptName": dept_name,
                "position": emp.get("position", "") or emp.get("jobDescription", ""),
                "employeeId": emp.get("eid", 0)
            }
            logger.info(f"IPMP工具已缓存当前用户: {self._cached_user_info.get('name')}, account={account}")
            return account
        logger.warning(f"IPMP工具未找到工号对应的用户: {employee_no}")
        return ""

    def execute(
        self,
        name: str = "",
        submitUser: str = "",
        submitDateStart: str = "",
        submitDateEnd: str = "",
        submitDept: str = "",
        demandBookName: str = "",
        threeExcessTag: str = "",
        queryType: str = "demand",
        querySelf: bool = False,
        start: int = 0,
        length: int = 5,
        text_fallback: str = "需求进度查询结果",
        **kwargs: Any
    ) -> ToolResponse:
        """执行IPMP需求信息查询

        Args:
            name: 用户姓名（查询关键字），用于自动查询域账号
            submitUser: 提出人域账号（要查询人的邮箱前缀）
            submitDateStart: 查询开始日期，格式：YYYY-MM-DD
            submitDateEnd: 查询结束日期，格式：YYYY-MM-DD
            submitDept: 提出人部门
            demandBookName: 需求书名称（模糊匹配）
            threeExcessTag: 三超标签（如：司库）
            queryType: 查询类型，demand=需求信息列表，statistics=需求统计
            querySelf: 是否查询本人数据，true=查询本人的需求，false=查询部门或其他人的需求
            start: 页码起始位置，默认0
            length: 每页条目数，默认5
            text_fallback: 回退文本

        Returns:
            ToolResponse 包含需求信息列表或统计信息，或用户选择列表
        """
        logger.info(
            f"IPMPDemandQueryTool name={name}, submitUser={submitUser}, "
            f"querySelf={querySelf}, submitDateStart={submitDateStart}, "
            f"submitDateEnd={submitDateEnd}"
        )

        userId = self._cached_account
        if not userId:
            return _error_response(400, "错误：未找到当前用户域账号", query_conditions={"employee_no": self._employee_no})

        base_query_conditions = {
            "name": name,
            "submitUser": submitUser,
            "submitDept": submitDept,
            "demandBookName": demandBookName,
            "threeExcessTag": threeExcessTag,
            "queryType": queryType,
            "querySelf": querySelf
        }

        resolved_submitUser, error = _process_user_lookup(
            name, submitUser, userId, querySelf, query_conditions=base_query_conditions
        )
        if error:
            return error

        submitUser = resolved_submitUser

        today = datetime.now()
        six_months_ago = today - relativedelta(months=6)

        query_conditions_for_date = {
            **base_query_conditions,
            "submitDateStart": submitDateStart,
            "submitDateEnd": submitDateEnd
        }
        start_date, end_date, error = _validate_and_get_date_range(
            submitDateStart, submitDateEnd, six_months_ago, today, query_conditions=query_conditions_for_date
        )
        if error:
            return error

        request_body = {
            "userId": userId,
            "request": {
                "filters": {
                    "demandBookName": demandBookName.strip() if demandBookName else "",
                    "submitDateStart": start_date,
                    "submitDateEnd": end_date,
                    "submitUser": submitUser.strip() if submitUser else "",
                    "submitDeptId": submitDept if submitDept else "",
                    "threeExcessTag": threeExcessTag.strip() if threeExcessTag else ""
                },
                "start": start,
                "length": length
            }
        }

        query_conditions = {
            "submitUser": submitUser,
            "submitDeptId": submitDept,
            "demandBookName": demandBookName,
            "submitDateStart": start_date,
            "submitDateEnd": end_date,
            "threeExcessTag": threeExcessTag
        }
        result, error = _query_ipmp_demand(request_body, query_conditions=query_conditions)
        if error:
            return error

        status = result.get("status", "")
        error_code = result.get("errorCode", "")
        code = result.get("code", 0)

        if status == "0" and error_code == "0" and code == 200:
            demand_books = result.get("data", {}).get("demandBooks", [])
            demand_stats = result.get("data", {}).get("demandBookStatics", [])
            total = sum(stat.get("count", 0) for stat in demand_stats)

            if not demand_books or not demand_stats:
                filters = request_body["request"]["filters"]
                query_conditions = {
                    "submitUser": filters.get("submitUser", ""),
                    "submitDeptId": filters.get("submitDeptId", ""),
                    "demandBookName": filters.get("demandBookName", ""),
                    "submitDateStart": start_date,
                    "submitDateEnd": end_date,
                    "threeExcessTag": filters.get("threeExcessTag", "")
                }
                return _error_response(
                    404,
                    "暂未查询到权限范围内符合条件的需求书。",
                    query_conditions=query_conditions
                )

            return _format_ipmp_result(
                result,
                queryType,
                start_date,
                end_date,
                submitUser,
                submitDept,
                demandBookName,
                threeExcessTag,
                total,
                text_fallback
            )
        else:
            query_conditions = {
                "submitUser": submitUser,
                "submitDeptId": submitDept,
                "demandBookName": demandBookName,
                "submitDateStart": start_date,
                "submitDateEnd": end_date,
                "threeExcessTag": threeExcessTag
            }
            return _error_response(500, f"查询失败：{result.get('message', '未知错误')}", query_conditions=query_conditions)


def register_ipmp_demand_tools(toolkit: Any, employee_no: str) -> None:
    """注册IPMP需求查询工具到 Toolkit

    Args:
        toolkit: AgentScope Toolkit 实例
        employee_no: 员工工号，用于缓存当前用户信息
    """
    tool = IPMPDemandQueryTool(employee_no=employee_no)
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    logger.info(f"   📋 注册IPMP需求工具: {tool.name} ✓")