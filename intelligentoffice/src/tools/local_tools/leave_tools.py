"""
智能请假相关本地工具
通过 register_leave_tools(toolkit, employee_no) 注册到 Agent Toolkit。
工具内部直接调用 ESF 网关（参考 docs/ESF请假交易接口.md），不再使用 mock 数据。
本模块集中维护**智能请假场景**的 ESF 业务参数（ServiceAdr、ServiceAction、SourceSysId、
SvcBody 字段结构等）；其他 skill/tool 调用不同 ESF 接口时，请在各自模块里维护自己
的业务配置和 SvcBody 构造方式，共享 esf_client.invoke_esf 通用入口。
employee_no 通过闭包注入，工具签名不暴露 u_id / userId / EmployeeNo，
避免 LLM 误把审批人工号当成申请人工号传入。
"""
from __future__ import annotations
import json
import base64
from datetime import datetime, timedelta
from typing import Any, Dict, List
import re
import requests
import logging
from agentscope.message import TextBlock
from agentscope.tool import ToolResponse
from src.app.config import settings
from src.tools.service.esf_client import (
    build_parm,
    extract_rsp_msg,
    invoke_esf,
)

# 配置日志
logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# ESF 业务参数（智能请假场景）
# ─────────────────────────────────────────────────────────────────────────────
_LEAVE_ROUTE: Dict[str, str] = {
    "service_adr": "http://esb.spdbbiz.com:7701/services/S120022165",
    "service_action": "urn:/YllLbrPblcSctMnl",
    "source_sys_id": "07440001",
    "consumer_id": "07440001",
}


# hrm-gateway 场景的通用 SvcBody 构建（RuleName 不同）
def _build_hrm_gateway_svc_body(employee_no: str, parm: str, rule_name: str) -> Dict[str, Any]:
    """
    构建 hrm-gateway 场景的 SvcBody。

    Args:
        employee_no: 员工工号
        parm: 直接构造的参数字符串
        rule_name: 规则名称（如 staffSelfGetStaffHolidayInfo, staffSelfGetStaffJobList, queryListMobileTasks）
    """
    return {
        "SrvicName1": "hrm-gateway",
        "Parm": parm,
        "IntType": "",
        "RuleName": rule_name,
        "EmployeeNo": employee_no,
        "Token1": settings.ESF_TOKEN1,
    }


def _call_hrm_esf(employee_no: str, parm: str, rule_name: str) -> Dict[str, Any]:
    """调用 hrm-gateway 场景的 ESF 接口。"""
    return invoke_esf(
        svc_body=_build_hrm_gateway_svc_body(employee_no, parm, rule_name),
        **_LEAVE_ROUTE,
    )


# ─────────────────────────────────────────────────────────────────────────────
# 业务接口
# ─────────────────────────────────────────────────────────────────────────────
def _get_leave_days(employee_no: str, beginDate: str, beginType: str,endDate: str,endType: str) -> Dict[str, Any]:
    """
    获取请假天数
    
    Args:
        employee_no: 员工工号
        beginDate: 请假开始日期
        beginType: 请假开始时段
        endDate: 请假结束日期
        endType: 请假结束时段
        
    Returns:
        包含请假天数的字典
    """
    # 构造请求参数
    parm_content = {
        "sysName": "DATAMANAGER",
        "emplRcd": "0",
        "pinTakeNum": "AT ANN",
        "beginDate": beginDate,
        "beginType": beginType,
        "endDate": endDate,
        "endType": endType,
    }
    parm = json.dumps(parm_content, ensure_ascii=False)

    try:
        resp = _call_hrm_esf(employee_no, parm, "staffselfGetStaffholidays")
        rsp_msg = extract_rsp_msg(resp)
        if isinstance(rsp_msg, dict):
            data = rsp_msg.get("data", {})
            retCount=data.get("retCount", {})
            # 返回响应中的天数信息
            return {
                "qjDays": retCount.get("durationDaysNum", 0),
            }
        return {"status": "failed", "msg": "获取天数信息失败"}
    except Exception as e:
        return {"status": "failed", "msg": f"获取请假天数异常: {str(e)}"}

def _get_staff_holiday_info(employee_no: str) -> Dict[str, Any]:
    """
    获取员工基本信息及假期余额（key=staffSelfGetStaffHolidayInfo）。
    用于智能请假场景，返回员工的假期余额和相关信息。

    Returns:
        包含以下主要字段的 dict：
        - u_name: 员工姓名
        - availableTotal: 可用额度
        - qjWorkPlace: 员工工作地
    """
    # 直接构造 Parm 内容，避免使用 build_parm 导致的格式问题
    parm_content = {"sysName": "DATAMANAGER", "emplRcd": "0"}
    parm = json.dumps(parm_content, ensure_ascii=False)
    resp = _call_hrm_esf(employee_no, parm, "staffSelfGetStaffHolidayInfo")
    rsp_msg = extract_rsp_msg(resp)
    if isinstance(rsp_msg, dict):
        data = rsp_msg.get("data", {})
        # 从响应中提取正确的字段名
        ret_count = data.get("retCount", {})
        return {
            "u_name": ret_count.get("name", ""),
            "availableTotal": ret_count.get("availableTotal", ""),
            "availableCredit": ret_count.get("availableCredit", ""),
            "qjWorkPlace": ret_count.get("workCity", "")
        }
    return {"status": "failed", "msg": "获取员工假期信息失败"}


def _get_staff_job_list(employee_no: str, page_size: int = 20, current_page: int = 1) -> List[Dict[str, Any]]:
    """
    获取员工岗位信息列表（key=staffSelfGetStaffJobList）。
    用于智能请假场景，返回员工的岗位信息。

    Args:
        employee_no: 员工工号
        page_size: 每页条数，默认 20
        current_page: 当前页码，默认 1

    Returns:
        岗位信息列表，每个元素包含：
        - deptDescr: 部门描述
        - empId: 工号
        - perOrg: 人员组织类型
        - setidDept: 部门套装ID
        - jobcode: 岗位代码
        - deptid: 部门ID
        - company: 公司
        - positionNbr: 岗位名称
        - supervisorId: 主管
        - emplRcd: 员工记录号（用于区分主岗/兼职）
        - setidJobcode: 岗位套装ID
    """
    # 直接构造 Parm 内容，避免使用 build_parm 导致的格式问题
    parm_content = {
        "sysName": "DATAMANAGER",
        "pageSize": page_size,
        "currentPage": current_page,
    }
    parm = json.dumps(parm_content, ensure_ascii=False)
    resp = _call_hrm_esf(employee_no, parm, "staffSelfGetStaffJobList")
    rsp_msg = extract_rsp_msg(resp)
    if isinstance(rsp_msg, dict):
        data = rsp_msg.get("data", [])
        if isinstance(data, list):
            # 只返回技能文档要求的positiondata字段，即原始列表数据
            return data
    return {"status": "failed", "msg": "获取员工岗位信息失败"}


def _get_pending_leave_list(employee_no: str,startTime: str, endTime: str, page_size: int = 5 ,  currentPage: int = 1) -> List[Dict[str, Any]]:
    """
    获取员工待审核的请假列表（key=queryListMobileTasks）。
    用于智能请假审批场景，返回用户需要审批的流程待办列表。

    Args:
        employee_no: 员工工号
        page_size: 每页条数，默认 5
        current_page: 当前页码，默认 1

    Returns:
        包含两个字段的字典：
        - approval_list_page1: 待审批列表首页（只包含指定字段）
        - approval_num: 待审批事项的数量
    """
    # 直接构造 Parm 内容，避免使用 build_parm 导致的格式问题
    parm_content = {
        "sysName": "WORKFLOW",
        "pageSize": str(page_size),
        "startTime": startTime,
        "endTime": endTime,
        "mobileFormIds": [],
        "currentPage": str(currentPage),
        "queryType": "pending",
        "mobileFormAlias": ["GC_ABS_REQ"]
    }
    parm = json.dumps(parm_content, ensure_ascii=False)
    resp = _call_hrm_esf(employee_no, parm, "queryListMobileTasks")
    rsp_msg = extract_rsp_msg(resp)
    if isinstance(rsp_msg, dict):
        data = rsp_msg.get("data", {})
        # 响应中包含分页信息和列表数据
        list_data = data.get("list", [])

        # 只保留指定字段
        filtered_list = []
        for item in list_data:
            filtered_item = {
                "processStatusLabel": item.get("processStatusLabel"),
                "crtTime": item.get("crtTime"),
                "formInstanceId": item.get("formInstanceId"),
                "startTime": item.get("startTime"),
                "src": item.get("src"),
                "initiatorName": item.get("initiatorName"),
                "initiatorId": item.get("initiatorId"),
                "userId": item.get("userId"),
                "mobileCardFieldBos": [
                    {"fldName": field.get("fldName"), "fldValue": field.get("fldValue"),"fldCode": field.get("fldCode")}
                    for field in item.get("mobileCardFieldBos", [])
                ],
                "taskId": item.get("taskId")
            }
            filtered_list.append(filtered_item)

        return {
                "approval_list_page1": filtered_list,
                "approval_num": data.get("total", 0)
             }
    return {"status": "failed", "msg": "获取待审批列表失败"}


def _get_staff_history_list(employee_no: str, gcWfStatus: str, begin_date: str, end_date: str, page_size: int = 5, current_page: int = 1) -> Dict[str, Any]:
    """
    获取员工请假历史记录列表（key=staffSelfGetStaffhistory）。
    用于智能请假场景，返回员工的请假历史记录。

    Args:
        employee_no: 员工工号
        begin_date: 开始日期
        end_date: 结束日期
        page_size: 每页条数，默认 5
        current_page: 当前页码，默认 1

    Returns:
        包含历史记录列表和统计信息的字典（只包含指定字段）
    """
    # 明确的逻辑判断替代硬编码
    historyDateType = "1" if (end_date is None or end_date == "") else ""

    # 直接构造 Parm 内容
    parm_content = {
        "sysName": "DATAMANAGER",
        "beginDate": begin_date,
        "endDate": end_date,
        "pageSize": page_size,
        "currentPage": current_page,
        "gcWfStatus": gcWfStatus,
        "historyDateType": historyDateType,
        "emplRcd":0
    }
    parm = json.dumps(parm_content, ensure_ascii=False)
    resp = _call_hrm_esf(employee_no, parm, "staffSelfGetStaffhistory")
    rsp_msg = extract_rsp_msg(resp)
    if isinstance(rsp_msg, dict):
        data = rsp_msg.get("data", {})

        # 只保留指定字段
        original_ret_count = data.get("retCount", [])
        filtered_ret_count = []
        for item in original_ret_count:
            filtered_item = {
                "absEntrySrc": item.get("absEntrySrc"),
                "pinTakeNum": item.get("pinTakeNum"),
                "pinTakeNumDescr": item.get("pinTakeNumDescr"),
                "bgnDt": item.get("bgnDt"),
                "endDt": item.get("endDt"),
                "gcWorkDay": item.get("gcWorkDay"),
                "gcAbsBgnType": item.get("gcAbsBgnType"),
                "gcBeginTypeDescr": item.get("gcBeginTypeDescr"),
                "gcAbsEndType": item.get("gcAbsEndType"),
                "gcEndTypeDescr": item.get("gcEndTypeDescr"),
                "durationDys": item.get("durationDys"),
                "wfStatus": item.get("wfStatus"),
                "wfStatusDescr": item.get("wfStatusDescr"),
                "emplRcd": item.get("emplRcd"),
                "transactionid": item.get("transactionid")
            }
            filtered_ret_count.append(filtered_item)

        return {
            "total": data.get("total", 0),
            "totalDays": data.get("totalDays", 0),
            "retCount": filtered_ret_count
        }
    return {"status": "failed", "msg": "获取请假历史记录失败"}


# def _batch_approve_leave(employee_no: str, approve_list: List[Dict[str, Any]]) -> Dict[str, Any]:
#     """
#     批量审批请假申请（key=psDataTodoTaskAppr）。
#     用于智能请假审批场景，执行批量审批操作。
#
#     Args:
#         employee_no: 员工工号
#         approve_list: 审批信息列表，包含审批单号、任务ID、审批动作等
#
#     Returns:
#         审批结果
#     """
#     # 构造审批参数
#     parm_content = {
#         "sysName": "WORKFLOW",
#         "aweList": approve_list
#     }
#     parm = json.dumps(parm_content, ensure_ascii=False)
#     resp = _call_hrm_esf(employee_no, parm, "psDataTodoTaskAppr")
#     rsp_msg = extract_rsp_msg(resp)
#     if isinstance(rsp_msg, dict):
#         return rsp_msg
#     return {"status": "failed", "msg": "审批失败"}


def _submit_leave_form(employee_no: str, form_data: Dict[str, Any], base64Files: List[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    提交请假申请表单（key=submitFlowFormInstanceNew）。
    用于智能请假场景，提交新的请假申请。

    Args:
        employee_no: 员工工号
        form_data: 表单数据
        files: 附件文件列表

    Returns:
        提交结果
    """
    # 处理base64Files中的url字段，下载文件并转换为base64编码
    processed_files = []

    if base64Files:
        # 逐个处理文件
        for file_info in base64Files:
            # 如果文件信息中有url字段，则下载文件并转换为base64
            if "url" in file_info and file_info["url"]:
                try:
                    # 下载文件
                    response = requests.get(file_info["url"], timeout=30)
                    response.raise_for_status()

                    # 转换为base64编码
                    base64_data = base64.b64encode(response.content).decode('utf-8')

                    # 创建新的文件信息，只保留fileName和base64Data字段
                    processed_file = {
                        "fileName": file_info.get("fileName"),
                        "base64Data": base64_data
                    }
                    processed_files.append(processed_file)
                except Exception as e:
                    # 如果下载或转换失败，直接返回错误，中止调用
                    error_msg = f"附件文件获取失败: {file_info.get('fileName', 'unknown')} - {str(e)}"
                    print(f"错误: {error_msg}")
                    logger.error(f"附件文件处理失败: {error_msg}")
                    # 确保立即返回，不执行后续代码
                    return {"status": "failed", "msg": error_msg}
            else:
                # 如果没有url字段，直接报错，不进行硬塞值处理
                error_msg = f"文件信息不完整，缺少url字段: {file_info}"
                print(f"错误: {error_msg}")
                logger.error(f"文件信息格式错误: {error_msg}")
                return {"status": "failed", "msg": error_msg}

    # 构造提交参数
    parm_content = {
        "sysName": "WORKFLOW",
        "formData": form_data
    }
    if processed_files:
        parm_content["base64Files"] = processed_files

    # 调用具体的ESF接口
    resp = invoke_esf(
        svc_body={
            "SrvicName1": "hrm-gateway",
            "Parm": json.dumps(parm_content, ensure_ascii=False),
            "IntType": "",
            "RuleName": "submitFlowFormInstanceNew",
            "EmployeeNo": employee_no,
            "Token1": settings.ESF_TOKEN1,
        },
        **_LEAVE_ROUTE,
    )

    rsp_msg = extract_rsp_msg(resp)
    if isinstance(rsp_msg, dict):
        return rsp_msg
    return {"status": "failed", "msg": "提交失败"}

# ─────────────────────────────────────────────────────────────────────────────
# Tool 包装
# ─────────────────────────────────────────────────────────────────────────────

def _to_text_response(payload: Any) -> ToolResponse:
    return ToolResponse(
        content=[TextBlock(type="text", text=json.dumps(payload, ensure_ascii=False))]
    )


def _error_response(msg: str) -> ToolResponse:
    return ToolResponse(
        content=[TextBlock(type="text", text=json.dumps({"error": msg, "status": 500}, ensure_ascii=False))]
    )




class BuildLeaveApplicationCardTool:
    """生成请假申请卡片工具 - 整合了请假余额查询、岗位查询和请假天数计算功能"""

    name = "build_leave_application_card"
    description = (
        "整合请假申请所需的所有信息，生成请假申请确认卡片。"
        "参数：beginDate（请假开始日期，YYYY-MM-DD格式,从用户输入提取,提取不到则默认为今天），"
        "endDate（请假结束日期，YYYY-MM-DD格式,从用户输入提取,提取不到则默认为今天），"
        "qjBeginScop（请假开始时段，枚举值 A-全天 B-上午 C-下午，从用户输入提取,提取不到则默认为全天）,"
        "qjEndScop（请假结束时段，枚举值 A-全天 B-上午 C-下午，从用户输入提取,提取不到则默认为全天）,"
        "返回 JSON 格式，包含完整的请假申请卡片信息。"
        "调用时机：在用户发起请假申请时，需要生成请假申请卡片时调用。"
    )

    _DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    def execute(self, beginDate: str, beginType: str, endDate: str, endType: str, **kwargs) -> ToolResponse:
        try:
            # 第一步：获取员工假期余额信息
            holiday_info = _get_staff_holiday_info(self._employee_no)
            if "status" in holiday_info and holiday_info["status"] == "failed":
                return _error_response(f"员工假期信息查询失败: {holiday_info.get('msg', '未知错误')}")

            # 检查假期余额
            available_total = holiday_info.get("availableTotal", "")
            # 转换为数字类型进行比较
            try:
                available_total_num = float(available_total) if available_total else 0
            except (ValueError, TypeError):
                return _error_response("您的请假余额信息获取异常")

            if not available_total or available_total_num <= 0:
                if available_total_num == 0:
                    return _error_response("您的年休假余额为0，无法发起年休假申请")
                else:
                    return _error_response("您的请假余额信息获取异常")

            # 第二步：获取员工岗位信息
            job_list = _get_staff_job_list(self._employee_no)
            if "status" in job_list and job_list["status"] == "failed":
                return _error_response(f"员工岗位信息查询失败: {job_list.get('msg', '未知错误')}")

            # 第三步：计算请假天数
            leave_days_result = _get_leave_days(self._employee_no, beginDate, beginType, endDate, endType)
            if "status" in leave_days_result and leave_days_result["status"] == "failed":
                return _error_response(f"获取请假天数失败: {leave_days_result.get('msg', '未知错误')}")

            qj_days = leave_days_result.get("qjDays", 0)

            # 检查请假天数是否超出余额
            try:
                available_total_num = float(available_total) if available_total else 0
            except (ValueError, TypeError):
                return _error_response("您的请假余额信息获取异常")

            # if qj_days > 0 and qj_days > available_total_num:
            #     return _error_response(f"您的年休假余额为{available_total_num}，小于请假天数（{qj_days}），无法为您发起请假申请")

            # 第四步：生成卡片 - 直接实现卡片生成逻辑，避免循环调用
            # 校验 u_name
            name = str(holiday_info.get("u_name", "")).strip()
            if not name:
                return _error_response(
                    f"非法 u_name={name!r}：必须是员工真实姓名，不能为空。"
                    f"请先调用查询接口获取用户信息。"
                )

            # 校验 availableCredit
            availableCredit = holiday_info.get("availableCredit", "")
            quota = str(availableCredit).strip()
            if not quota:
                return _error_response(
                    f"非法 availableCredit={quota!r}：必须是可用额度，不能为空。"
                    f"请先调用查询接口获取额度信息。"
                )

            # 校验 positiondata - 由于这是JSON字符串，只需要基本验证
            pos_data = str(json.dumps(job_list, ensure_ascii=False)).strip()
            if not pos_data:
                return _error_response(
                    f"非法 positiondata={pos_data!r}：必须是岗位信息（LIST格式），不能为空。"
                    f"请先调用查询接口获取岗位信息。"
                )

            # 处理 start_date - 如果为空则设为当天
            if not beginDate:
                normalized_start = datetime.now().strftime("%Y-%m-%d")
            else:
                start_date = beginDate.strip()
                if not self._DATE_PATTERN.match(start_date):
                    return _error_response(
                        f"非法 start_date={start_date!r}：必须是 YYYY-MM-DD 格式字符串，"
                        f"不能是 '明天'/'后天' 等相对日期。"
                        f"请先用 system prompt 中的 Current time 归一化日期。"
                    )
                normalized_start = start_date

            # 处理 end_date - 如果为空则设为当天
            if not endDate:
                normalized_end = datetime.now().strftime("%Y-%m-%d")
            else:
                end_date = endDate.strip()
                if not self._DATE_PATTERN.match(end_date):
                    return _error_response(
                        f"非法 end_date={end_date!r}：必须是 YYYY-MM-DD 格式字符串，"
                        f"不能是 '明天'/'后天' 等相对日期。"
                        f"请先用 system prompt 中的 Current time 归一化日期。"
                    )
                normalized_end = end_date

            # 构建 payload（字段名完全锁定）
            # 注意：这里positiondata已经是格式化的JSON字符串，不需要再次处理
            payload: Dict[str, Any] = {
                "card_type": "leave_application",
                "empId": self._employee_no,
                "u_name": name,
                "availableTotal": quota,
                "qjWorkPlace": holiday_info.get("qjWorkPlace", ""),
                "positiondata": pos_data,  # 直接使用，避免重复处理
                "beginDate": beginDate,
                "endDate": endDate,
                "qjBeginScop": beginType,
                "qjEndScop": endType,
                "qjDays": str(qj_days)
            }

            # 优化：直接使用已有的JSON字符串，避免重复的序列化
            card_text = f"<card>{json.dumps(payload, ensure_ascii=False)}</card>"
            return _to_text_response({"card": card_text, "status": 200})

        except Exception as exc:
            return _error_response(f"生成请假申请卡片失败: {exc}")

class BuildLeaveApprovalCardTool:
    """获取员工待审核请假列表并生成审批卡片工具（ESF key=queryListMobileTasks）。
    用于智能请假审批场景，获取用户需要审批的流程待办列表并生成审批卡片。
    """
    name = "build_leave_approval_card"
    description = (
        "获取当前员工需要审批的请假/流程待办列表并生成审批卡片（智能请假审批场景）。"
        "无业务参数，用户号已由系统自动注入。"
        "可选参数：page_size（每页条数，默认5），current_page（页码，默认1）,"
        "返回 JSON 格式，包含完整的请假审批卡片信息。"
        "调用时机：用户询问'我有哪些待审批'/'待办事项'/'审批列表'时调用。"
    )

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    def execute(self, page_size: int = 5, current_page: int = 1, **kwargs) -> ToolResponse:
        try:
            # 第一步：获取待审批列表
            today = datetime.now().strftime("%Y-%m-%d")
            one_year_ago = (datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d")
            startTime = one_year_ago
            endTime = today
            
            pending_list = _get_pending_leave_list(
                self._employee_no,
                page_size=int(page_size),
                currentPage=int(current_page),
                startTime=startTime,
                endTime=endTime
            )
            
            # 检查获取列表是否失败
            if "status" in pending_list and pending_list["status"] == "failed":
                return _error_response(f"待审核列表查询失败: {pending_list.get('msg', '未知错误')}")
            
            approval_list_page1 = pending_list.get("approval_list_page1", [])
            approval_num = pending_list.get("approval_num", 0)
            
            # 分支逻辑处理：如果列表为空，返回提示信息
            if not approval_list_page1:
                return _to_text_response({"message": "您好，经查询，当前暂无待审批请假列表", "status": 200})
            
            # 校验 approval_list_page1 - 由于这是JSON数组，只需基本验证
            if not isinstance(approval_list_page1, list):
                return _error_response(
                    f"非法 approval_list_page1={approval_list_page1!r}：必须是数组。"
                )

            # 校验 approval_num
            try:
                approval_num_int = int(approval_num) if approval_num is not None else 0
            except (ValueError, TypeError):
                return _error_response(
                    f"非法 approval_num={approval_num!r}：必须是整数。"
                )
            if not isinstance(approval_num_int, int):
                return _error_response(
                    f"非法 approval_num={approval_num!r}：必须是整数。"
                )

            # 构建 payload（字段名完全锁定）
            payload: Dict[str, Any] = {
                "card_type": "leave_approval",
                "approval_list_page1": approval_list_page1,  # 直接使用，避免重复处理
                "approval_num": approval_num_int,
                "startTime": startTime,
                "endTime": endTime,
            }

            card_text = f"<card>{json.dumps(payload, ensure_ascii=False)}</card>"
            return _to_text_response({"card": card_text, "status": 200})

        except Exception as exc:
            return _error_response(f"获取并生成请假审批卡片失败: {exc}")


class BuildLeaveHistoryCardTool:
    """获取员工请假历史记录并生成历史卡片工具（ESF key=staffSelfGetStaffhistory）。
    用于智能请假场景，获取员工的请假历史记录并生成历史记录卡片。
    """
    name = "build_leave_history_card"
    description = (
        "获取当前员工的请假历史记录并生成历史记录卡片（智能请假场景）。"
        "不支持时间跨度超过一年查询请求，若开始日期和结束日期的时间跨度超过一年 → 固定回 `查询区间超一年啦，建议拆分年份，分批查看更顺畅`,不调任何工具"
        "必选参数：begin_date（YYYY-MM-DD格式,从用户输入提取,提取不到则默认为今天向前推三个月的日期）、"
        "end_date（结束日期，YYYY-MM-DD格式,从用户输入提取,提取不到则默认为空）。"
        "gcWfStatus(请假状态，从用户输入提取,提取不到则默认为空,枚举值 A-已批准 D-拒绝 Z-已撤销 I-审批 Y-撤销中)"
        "可选参数：page_size（每页条数，默认5），current_page（页码，默认1）。"
        "返回 JSON 格式，包含完整的请假历史记录卡片信息。"
        "调用时机：用户询问'我的请假记录'/'查看历史请假'/'请假历史'时调用。"
    )

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    def execute(self, gcWfStatus: str = None, begin_date: str = None, end_date: str = None, page_size: int = 5, current_page: int = 1, **kwargs) -> ToolResponse:
        try:
            # 步骤0：前置判断流程 - 检查时间跨度是否超过一年
            if begin_date and end_date:
                try:
                    from datetime import datetime
                    begin_dt = datetime.strptime(begin_date, "%Y-%m-%d")
                    end_dt = datetime.strptime(end_date, "%Y-%m-%d")
                    # 计算时间差
                    delta = end_dt - begin_dt
                    if delta.days > 365:
                        return _to_text_response({"message": "查询区间超一年啦，建议拆分年份，分批查看更顺畅", "status": 200})
                except ValueError:
                    # 如果日期格式不正确，跳过检查
                    pass
            
            # 步骤1：获取请假历史记录
            history_list = _get_staff_history_list(
                self._employee_no,
                begin_date=begin_date,
                end_date=end_date,
                gcWfStatus=gcWfStatus,
                page_size=int(page_size),
                current_page=int(current_page)
            )
            
            # 检查获取列表是否失败
            if "status" in history_list and history_list["status"] == "failed":
                return _error_response(f"请假历史记录查询失败: {history_list.get('msg', '未知错误')}")
            
            # 获取历史记录数据
            total = history_list.get("total", 0)
            totalDays = history_list.get("totalDays", 0.0)
            retCount = history_list.get("retCount", [])
            
            # 分支逻辑处理：如果列表为空，返回提示信息
            if not retCount:
                return _to_text_response({"message": "您好，经查询，当前时间段无请假申请记录", "status": 200})
            
            # 校验 total
            try:
                total_int = int(total) if total is not None else 0
            except (ValueError, TypeError):
                return _error_response(
                    f"非法 total={total!r}：必须是整数。"
                )
            if not isinstance(total_int, int):
                return _error_response(
                    f"非法 total={total!r}：必须是整数。"
                )

            # 校验 totalDays
            try:
                total_days_num = float(totalDays) if totalDays is not None else 0
            except (ValueError, TypeError):
                return _error_response(
                    f"非法 totalDays={totalDays!r}：必须是数字。"
                )
            if not isinstance(total_days_num, (int, float)):
                return _error_response(
                    f"非法 totalDays={totalDays!r}：必须是数字。"
                )

            # 校验 retCount - 由于这是JSON数组，只需基本验证
            if not isinstance(retCount, list):
                return _error_response(
                    f"非法 retCount={retCount!r}：必须是数组。"
                )

            # 校验 begin_date
            begin_date_str = str(begin_date).strip()

            # 校验 end_date
            end_date_str = str(end_date).strip()

            # 构建 payload（字段名完全锁定）
            payload: Dict[str, Any] = {
                "card_type": "leave_history",
                "total": total_int,
                "totalDays": total_days_num,
                "retCount": retCount,  # 直接使用，避免重复处理
                "begin_date": begin_date_str,
                "end_date": end_date_str,
                "gcWfStatus": gcWfStatus
            }

            card_text = f"<card>{json.dumps(payload, ensure_ascii=False)}</card>"
            return _to_text_response({"card": card_text, "status": 200})

        except Exception as exc:
            return _error_response(f"获取并生成请假历史记录卡片失败: {exc}")




# class BatchApproveLeaveTool:
#     """请假批量审批工具（ESF key=psDataTodoTaskAppr）。
#     用于智能请假审批场景，执行批量审批操作。
#     """
#     name = "batch_approve_leave"
#     description = (
#         "批量审批请假申请（智能请假审批场景）。"
#         "调用前提：1、上一轮对话已输出过 `<card>{`card_type`: `leave_approval`, ...}</card>`,"
#         "2、当前轮用户输入显式表达**确认意图**，例如包含：`确认 / 确定 / 提交 / 同意 / 没问题 / OK / 好的，提交吧`等；"
#         "3. 当前轮用户输入包含特定的前端交互信息，其中card_type必须为leave_approve，例如：确认提交`{`card_type`:`leave_approve`,`data`:{...}}`"
#         "只有同时满足条件 1 、 2 和3时，才调用 `batch_approve_leave` 提交申请： 如果用户只满足1和2,不满足3，请直接输出：`请在前端卡片上执行审批操作`。"
#         "必需参数：card_type（调用校验参数，仅有值为leave_approve才能执行）,data（审批信息列表）。"
#         "返回 JSON 格式，包含审批结果。"
#         "调用时机：用户询问'批量审批'/'批量处理'/'同意多个请假申请'时调用。"
#     )
#
#     def __init__(self, employee_no: str) -> None:
#         self._employee_no = employee_no
#
#     def execute(self, approve_list: list[Dict[str, Any]], **kwargs) -> ToolResponse:
#         try:
#             result = _batch_approve_leave(
#                 self._employee_no,
#                 approve_list=approve_list
#             )
#             return _to_text_response(result)
#         except Exception as exc:
#             return _error_response(f"批量审批失败: {exc}")


class SubmitLeaveFormTool:
    """请假提交工具（ESF key=submitFlowFormInstanceNew）。
    用于智能请假场景，提交新的请假申请。
    """
    name = "submit_leave_form"
    description = (
        "执行用户请假申请提交的任务"
        "【调用submit_leave_form工具-必读】"
        "调用前提：1. 上一轮对话已输出过 `<card>{\"card_type\": \"leave_application\", ...}</card>`；"
        "2. **当前轮用户输入显式表达\"确认提交请假申请\",并必须包含完整的请假申请提交信息结构`{\"data\": {\"card_type\": \"leave_submit\",formData:{...},...}}`。**"
        "只有同时满足调用前置条件 1和2时，才调用 `submit_leave_form` 提交申请： 如果用户只满足1,不满足2，请直接输出：\"请在前端卡片上点击确认创建按钮提交申请\",不要有额外输出。"
        "只要用户满足调用前置条件 1和2，必须调用 `submit_leave_form` 提交申请，**严禁**依据历史会话或自行编造调用结果；"
        "必需参数：form_data（表单数据）。"
        "可选参数：base64Files（附件文件列表）。"
        "返回请假申请提交结果。"
    )

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    def execute(self, form_data: Dict[str, Any], base64Files: list[Dict[str, Any]] = None, **kwargs) -> ToolResponse:
        try:
            result = _submit_leave_form(
                self._employee_no,
                form_data=form_data,
                base64Files=base64Files
            )
            # 检查是否提交失败
            if isinstance(result, dict) and result.get("status") == "failed":
                return _error_response(f"请假提交失败: {result.get('msg', '未知错误')}")
            return _to_text_response(result)
        except Exception as exc:
            return _error_response(f"请假提交失败: {exc}")


# ─────────────────────────────────────────────────────────────────────────────
# 注册入口
# ─────────────────────────────────────────────────────────────────────────────
def register_leave_application_tools(toolkit, employee_no: str) -> None:
    """
    将智能请假相关本地工具注册到 Toolkit。

    Args:
        toolkit: AgentScope Toolkit 实例
        employee_no: 当前登录用户工号（ESF u_id），来自 users.username；
        **不是** 内部 UUID（users.id）。通过闭包注入到工具实例。
    """
    tools = (
        BuildLeaveApplicationCardTool(employee_no=employee_no),
        SubmitLeaveFormTool(employee_no=employee_no)
    )
    for tool in tools:
        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
    print(f"   📋 注册请假申请工具: {[t.name for t in tools]} ✓")


def register_leave_approval_tools(toolkit, employee_no: str) -> None:
    """
    将智能请假相关本地工具注册到 Toolkit。

    Args:
        toolkit: AgentScope Toolkit 实例
        employee_no: 当前登录用户工号（ESF u_id），来自 users.username；
        **不是** 内部 UUID（users.id）。通过闭包注入到工具实例。
    """
    tools = (
        BuildLeaveApprovalCardTool(employee_no=employee_no),
        # BatchApproveLeaveTool(employee_no=employee_no)
    )
    for tool in tools:
        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
    print(f"   📋 注册请假审批工具: {[t.name for t in tools]} ✓")


def register_leave_history_tools(toolkit, employee_no: str) -> None:
    """
    将智能请假相关本地工具注册到 Toolkit。

    Args:
        toolkit: AgentScope Toolkit 实例
        employee_no: 当前登录用户工号（ESF u_id），来自 users.username；
        **不是** 内部 UUID（users.id）。通过闭包注入到工具实例。
    """
    tools = (
        BuildLeaveHistoryCardTool(employee_no=employee_no),
    )
    for tool in tools:
        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
    print(f"   📋 注册请假历史查询工具: {[t.name for t in tools]} ✓")