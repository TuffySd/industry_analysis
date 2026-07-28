"""
就餐申请相关本地工具

通过 register_dining_tools(toolkit, employee_no) 注册到 Agent Toolkit。
工具内部直接调用 ESF 网关（参考 docs/ESF就餐交易接口.md），不再使用 mock 数据。

本模块集中维护**就餐场景**的 ESF 业务参数（ServiceAdr、ServiceAction、SourceSysId、
SvcBody 字段结构等）；其他 skill/tool 调用不同 ESF 接口时，请在各自模块里维护自己
的业务配置和 SvcBody 构造方式，共享 esf_client.invoke_esf 通用入口。

employee_no 通过闭包注入，工具签名不暴露 u_id / userId / EmployeeNo，
避免 LLM 误把审批人工号当成申请人工号传入。
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Union
import re

from agentscope.message import TextBlock
from agentscope.tool import ToolResponse

from src.app.config import settings
from src.tools.service.esf_client import (
    build_parm,
    extract_rsp_msg,
    invoke_esf,
    parse_inner_list,
)
import logging
# ─────────────────────────────────────────────────────────────────────────────
# 差旅场景的 ESF 业务参数（与工具保持一致）
# ─────────────────────────────────────────────────────────────────────────────

_TRAVEL_ROUTE: Dict[str, str] = {
    "service_adr": "http://esb.spdbbiz.com:7701/services/S120022686",
    "service_action": "urn:/RvrsdIntf",
    "source_sys_id": "07440001",
    "consumer_id": "07440001",
}

def _extract_rsp_msg(resp: Dict[str, Any]) -> Any:
    """
    从 ESF 响应中提取 SvcBody.RspMsg（适用于带 RspMsg 字段的接口）。

    ReturnCode和SvcBode.ReturnCd 校验：前者非成功值（"000000000000" / "000000" / "0"）后者非”200“抛 RuntimeError。
    RspMsg 在不同接口中可能是 JSON 字符串或 dict，统一返回解析后的对象。

    返回rsp_msg，rsp_cd
    """
    body = (resp or {}).get("Body") or {}
    rsp_svc_header = body.get("RspSvcHeader") or {}
    return_code = rsp_svc_header.get("ReturnCode")
    return_msg = rsp_svc_header.get("ReturnMsg")
    if return_code and return_code not in ("000000000000", "000000", "0"):
        raise RuntimeError(f"ESF 业务失败 ReturnCode={return_code} ReturnMsg={return_msg}")

    svc_body = body.get("SvcBody") or {}
    rsp_msg: Any = svc_body.get("RspMsg") or {}
    rsp_cd: Any = svc_body.get("ReturnCd", "")
    if rsp_cd and rsp_cd not in ("200"):
        raise RuntimeError(f"{rsp_msg}")
    if isinstance(rsp_msg, str):
        try:
            return json.loads(rsp_msg),rsp_cd
        except json.JSONDecodeError:
            return rsp_msg,rsp_cd
    return rsp_msg,rsp_cd

def _build_travel_svc_body(employee_no: str, parm: str, ruleName: str, srvicName1: str="eafssc", intType: str="method") -> Dict[str, Any]:
    return {
        "SrvicName1": srvicName1,
        "Parm": parm,
        "IntType": intType,
        "RuleName": ruleName,
        "EmployeeNo": employee_no,
        "Token1": settings.TOKEN1,
    }


def _call_travel_esf(employee_no: str, parm: str, ruleName: str, srvicName1: str="eafssc", intType: str="method") -> Dict[str, Any]:
    """对差旅场景固定参数封装，统一传给 invoke_esf。"""
    svc_body = _build_travel_svc_body(employee_no, parm, ruleName, srvicName1, intType)
    logging.info(f"智能差旅场景工具请求参数：{svc_body}")
    # print(f"智能差旅场景工具请求参数：{svc_body}")
    return invoke_esf(
        svc_body=svc_body,
        **_TRAVEL_ROUTE,
    )


# ─────────────────────────────────────────────────────────────────────────────
# 业务接口（对应文档中 6 个 key）
# ─────────────────────────────────────────────────────────────────────────────

def _query_login_user_info(employee_no: str, parm: dict={}) -> list:
    """查询登录人默认信息"""
    parm = json.dumps(parm, ensure_ascii=False)
    resp = _call_travel_esf(employee_no, parm, ruleName="queryloginuserinfo", srvicName1="eafssc")
    rsp_msg,rsp_cd = _extract_rsp_msg(resp)
    return rsp_msg

def _query_city_info(employee_no: str, parm: dict={}) -> Any:
    """
    查询出差城市信息
    返回的是列表[{\"airport\":\"1\",\"cityCode\":\"1001421395\",\"cityName\":\"成都\"}]
    """
    parm = json.dumps(parm, ensure_ascii=False)
    rsp_msg,rsp_cd = _extract_rsp_msg(_call_travel_esf(employee_no, parm, ruleName="querycity", srvicName1="eafssc"))
    return rsp_msg

def _get_lunch_address(employee_no: str, parm: dict={}) -> list:
    """查询成本分摊中心，返回的是列表
    [
    "{\"address_id\":1006,\"addressname\":\"合肥\"}"
  ]"""
    parm = build_parm(
        key="getLunchaddress",
        content={"u_id":employee_no},
    )
    resp = _call_travel_esf(employee_no, parm, ruleName="", srvicName1="ecard", intType="CALLPU")
    rsp_msg,rsp_cd = _extract_rsp_msg(resp)
    return rsp_msg

def _add_travel_apply(employee_no: str, parm: dict={}) -> list:
    """提交出差申请"""
    parm = json.dumps(parm, ensure_ascii=False)
    resp = _call_travel_esf(employee_no, parm, ruleName="addtravelapplyinfo", srvicName1="eafssc")
    rsp_msg, rsp_cd = _extract_rsp_msg(resp)
    return rsp_cd

def _query_travel_apply_list(employee_no: str, parm: dict={}) -> list:
    """查询出差申请列表"""
    parm = json.dumps(parm, ensure_ascii=False)
    resp = _call_travel_esf(employee_no, parm, ruleName="bttravelapplylist", srvicName1="eafssc")
    rsp_msg,rsp_cd = _extract_rsp_msg(resp)
    if rsp_msg and rsp_msg.get("status", "") != 200:
        raise RuntimeError(f"{rsp_msg}")
    return rsp_msg

def _query_travel_apply_info(employee_no: str, parm: dict={}) -> list:
    """查询出差申请详情"""
    parm = json.dumps(parm, ensure_ascii=False)
    resp = _call_travel_esf(employee_no, parm, ruleName="getcptravelapplyinfo", srvicName1="eafssc")
    rsp_msg,rsp_cd = _extract_rsp_msg(resp)
    return rsp_msg

def _query_pending_approvel_list(employee_no: str, parm: dict={}) -> list:
    """查询出差待审批列表"""
    parm = json.dumps(parm, ensure_ascii=False)
    resp = _call_travel_esf(employee_no, parm, ruleName="approvelist", srvicName1="eafssc")
    rsp_msg,rsp_cd = _extract_rsp_msg(resp)
    if rsp_msg and rsp_msg.get("status", "") != 200:
        raise RuntimeError(f"{rsp_msg}")
    return rsp_msg

# ─────────────────────────────────────────────────────────────────────────────
# Tool 包装
# ─────────────────────────────────────────────────────────────────────────────

def _to_text_response(payload: Any) -> ToolResponse:
    return ToolResponse(
        content=[TextBlock(type="text", text=json.dumps(payload, ensure_ascii=False))]
    )


def _error_response(msg: str) -> ToolResponse:
    return ToolResponse(
        content=[TextBlock(type="text", text=json.dumps({"error": msg}, ensure_ascii=False))]
    )


class TravelQueryLoginuserInfoTool:
    """获取登录人信息"""

    name = "query_login_user_info"
    description = (
        "差旅申请-查询登录人信息"
        "无业务参数"
        # "返回 JSON 格式：{\"airport\":\"1\",\"approveEmployeeName\":\"吕炳刚\",\"approveEmployeeNo\":\"11012341\",\"attachmentNumsRange\":\"3\",\"cityId\":\"1001201107\",\"cityName\":\"合肥\",\"costCenterId\":null,\"costCenterInfos\":[{\"costCenterId\":\"20010246\",\"costCenterName\":\"总行科技发展部合肥研发中心\"}],\"costCenterName\":null,\"employeeId\":\"12064900\",\"employeeName\":\"常博\",\"ntAccount\":null,\"profitCenterId\":\"20035424\",\"profitCenterName\":\"合肥综合中心（段）\",\"status\":null,\"travelerNumsRange\":\"9\"}"
        "调用时机：用户表达出差申请意图后，作为 CoT 第二步调用。"
    )

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    def execute(self, parm:dict={}, **kwargs) -> ToolResponse:
        try:
            rsp_msg = _query_login_user_info(self._employee_no, parm)
            return _to_text_response(rsp_msg)
        except Exception as exc:
            return _error_response(f"登录人信息查询失败: {exc}")


class TravelQueryCityInfoTool:
    """根据输入城市名称查询出差城市信息"""

    name = "query_city_info"
    description = (
        "差旅申请-根据输入城市名称查询出差城市信息"
        "必传参数：cityName（字符串）"
        # "返回 JSON 格式list：{\"list\": [\"12049588\", \"12055262\"]}，元素为审批人工号字符串。"
        "调用时机：在 get_dinner_address 之后，作为 CoT 第三步调用。"
    )

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    def execute(self, parm:dict={}, **kwargs) -> ToolResponse:
        try:
            items = _query_city_info(self._employee_no, parm)
            return _to_text_response(items)
        except Exception as exc:
            return _error_response(f"出差城市查询失败: {exc}")


class TravelGetLunchAddressTool:
    """查询成本分摊中心"""

    name = "get_lunch_address"
    description = (
        "差旅申请-查询申请人成本分摊中心。"
        "无业务参数，用户号已由系统自动注入。"
        # "返回 JSON 格式：{\"list\": [\"12049588\"]}，元素为审批人工号字符串。"
        "调用时机：仅当 query_login_user_info返回costCenterInfos:[{\"costCenterId\":\"\"}]为空时调用。"
    )

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    def execute(self, **kwargs) -> ToolResponse:
        try:
            return _to_text_response(
                _get_lunch_address(self._employee_no)
            )
        except Exception as exc:
            return _error_response(f"成本分摊中心查询失败: {exc}")

class TravelApplyTool:
    """提交晚餐申请工具（ESF key=addfood）。

    本工具是唯一有"副作用"的就餐工具：实际向 ESF 提交申请。
    必须在用户确认 apply_confirm 卡片之后才能调用，不要主动提交。
    """

    name = "add_travel_apply"
    description = (
        "差旅申请-提交出差申请（**有副作用**：会真实写入 ESF 系统，不可撤销）。"
        "🔴 **调用前置条件（缺一不可，违反必须拒绝调用此工具）**："
        "(1) 对话历史中助手上一轮已经输出过 <card>{\"card_type\": \"travelApply\", ...}</card>；"
        "如果用户输入只是表达申请意图（如'修改出差结束日期'/'增加出差人员'/'增加出差城市'），**禁止**调用此工具，应继续走查询流程或重新生成 apply_confirm 卡片。"
        "必传参数："
        "`noticeTime`: 通知时间，格式 `YYYY-MM-DD`。"
        "`reason`: 出差事由，不能为空。"
        "`costCenterId`: 成本中心 ID，不能为空"
        "`empTravelApplyList`: 出差人员数组，至少 1 人，每项需要 `employeeName` 和 `employeeId`。"
        "`staticTypeName`: 差旅事项代码/值，不能为空，必须为1-差旅 2-差旅（长期） 3-培训中一个值，不能为空；如果只有展示名称而无接口值，先追问或让前端补值。"
        "`btTravelApplyCityList`: 出差城市数组，至少 2 个城市，每项需要 `airport`、`cityId`、`cityName`。"
        "`fromDate`: 出差日期，格式 `YYYY-MM-DD`。"
        "`toDate`: 结束日期，格式 `YYYY-MM-DD`，不得早于 `fromDate`。"
        "`btTravelApplyAttachmentList`: 附件数组；没有附件时传空数组，不要省略字段。"
        " `syncStatus`: 如果用户没有传值，默认 `1`， `status`: 如果用户没有传值，默认 `1`，`btTravelApplyAttachmentList`: 附件数组，无附件时传 `[]`"
        "注意`btTravelApplyCityList` 和 `empTravelApplyList` 在 `Parm` 内必须是 JSON 数组字符串，不是数组对象"
        "**注意**：返回状态码为200表示成功，返回其他都是失败"
    )

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    def execute(
        self,
        fromDate : str,
        reason : str,
        btTravelApplyCityList : str,
        empTravelApplyList : str,
        costCenterId : str,
        toDate : str,
        noticeTime: str,
        staticTypeName="1",
        extendFieldList : list = [],
        syncStatus="1",
        status=1,
        btTravelApplyAttachmentList : list=[],
        **kwargs,
    ) -> ToolResponse:
        parm={
            "fromDate": fromDate,
            "reason": reason,
            "btTravelApplyCityList": btTravelApplyCityList,
            "empTravelApplyList": empTravelApplyList,
            "costCenterId": costCenterId,
            "toDate": toDate,
            "extendFieldList": extendFieldList,
            "staticTypeName": staticTypeName,
            "noticeTime": noticeTime,
            "syncStatus": syncStatus,
            "status": status,
            "btTravelApplyAttachmentList": btTravelApplyAttachmentList
        }
        try:
            result = _add_travel_apply(
                self._employee_no,
                parm
            )
            return _to_text_response(result)
        except Exception as exc:
            return _error_response(f"差旅申请提交失败: {exc}")

class TravelQueryApplyListTool:
    """根据分页参数查询出差申请列表"""

    name = "query_travel_apply_list"
    description = (
        "差旅查询-根据输入分页参数查询出差申请列表"
        "必传参数：pageSize（每页条数，默认5）、currentPage（当前页，默认1）"
        # "返回 JSON 格式list：{\"list\": [\"12049588\", \"12055262\"]}，元素为审批人工号字符串。"
        "调用时机：在用户明确查询出差列表而不是详情时调用"
    )

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no


    def execute(self, parm: dict={}, **kwargs) -> ToolResponse:
        currentPage: int = parm.get("currentPage", 1)
        pageSize: int = parm.get("pageSize", 5)
        payload: Dict[str, Any] = {
            "card_type": "travelApplyList",
            "currentPage": currentPage,
            "pageSize": pageSize
        }
        try:
            items = _query_travel_apply_list(self._employee_no, parm)

            if not items.get("data"):
                return _to_text_response({"text": "您好，当前暂无出差申请记录"})
            items.pop("pageCount", None)
            payload.update(items)
            card_text = f"<card>{json.dumps(payload, ensure_ascii=False)}</card>"
            return _to_text_response({"card": card_text})
        except Exception as exc:
            return _error_response(f"出差申请列表查询失败: {exc}")

class TravelQueryApplyInfoTool:
    """根据出差申请单号查询出差申请详情"""

    name = "query_travel_apply_info"
    description = (
        "差旅查询-根据输入申请单号查询出差申请详情"
        "必传参数：id（申请单号）"
        # "返回 JSON 格式list：{\"list\": [\"12049588\", \"12055262\"]}，元素为审批人工号字符串。"
        "调用时机：在用户明确查询具体一条申请信息详情时调用"
    )

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    def execute(self, parm: dict={}, **kwargs) -> ToolResponse:
        payload: Dict[str, Any] = {"card_type": "travelApplyDetail"}
        try:
            items = _query_travel_apply_info(self._employee_no, parm)
            payload.update(items)
            card_text = f"<card>{json.dumps(payload, ensure_ascii=False)}</card>"
            return _to_text_response({"card": card_text})
        except Exception as exc:
            return _error_response(f"出差申请列表查询失败: {exc}")

class TravelQueryPendingApprovelListTool:
    """根据分页参数查询待审批列表"""

    name = "query_pending_approvel_list"
    description = (
        "差旅查询-根据输入分页参数查询待审批出差申请列表"
        "必传参数：pageSize（每页条数，默认5）、currentPage（当前页，默认1）、status（审批状态）"
        # "返回 JSON 格式list：{\"list\": [\"12049588\", \"12055262\"]}，元素为审批人工号字符串。"
        "调用时机：在用户明确查询待审批出差列表而不是详情时调用"
    )

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    def execute(self, parm: dict={}, **kwargs) -> ToolResponse:
        currentPage: int = parm.get("currentPage", 1)
        pageSize: int = parm.get("pageSize", 5)
        payload: Dict[str, Any] = {
            "card_type": "travelPendingApproveList",
            "currentPage": currentPage,
            "pageSize": pageSize
        }
        try:
            parm.update({"status":"0"})
            items = _query_pending_approvel_list(self._employee_no, parm)
            if not items.get("data"):
                return _to_text_response({"text": "您好，当前暂无待审批出差"})
            items.pop("pageCount", None)
            payload.update(items)
            card_text = f"<card>{json.dumps(payload, ensure_ascii=False)}</card>"
            return _to_text_response({"card": card_text})
        except Exception as exc:
            return _error_response(f"待审批列表查询失败: {exc}")

class TravelCardTool:
    """生成 就餐申请、就餐查询列表、就餐审批列表 卡片字符串（LLM 路径专用）。

    本工具不调任何外部接口，纯字段格式校验 + 固定字段名 + JSON 序列化。
    通过工具调用把"字段名 / JSON / <card> 标签封装"全部锁死在代码里，
    """

    name = "build_travel_card"
    description = (
        "差旅申请确认、差旅申请列表和详情查询、差旅待审批列表查询-这3个场景必须生成确认卡片字符串（必须通过本工具产出卡片)，"
        "严禁自己手写 <card>...</card>）。"
        "返回 JSON 格式：{\"card\": \"<card>{...}</card>\"}；"
        "必须把返回中的 card 字段值原样作为本轮回复输出，前后可补少量寒暄文案，"
        "但 <card>...</card> 段必须字面复制粘贴，严禁修改、缩写或用 markdown code block "
        "（三个反引号 ``` 或 inline `）、<pre>/<code> 等任何语法包裹。"
        "作为 CoT 生成卡片步骤调用；必须要调用，调用成功并输出卡片后立即结束本轮回复"
        "禁止在同一轮再调用任何其他工具。"
    )

    _DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    # NOTE: AgentScope 的 register_tool_function 会把 execute 签名转 pydantic schema，
    # 标注 Optional[...] / Union[...] 会触发 PydanticUserError
    # (_StructuredOutputDynamicClass is not fully defined)，所以五个字段全部改成必传。
    # SKILL.md 已经规定两种场景下 LLM 都要显式传值（场景 B 传空字符串和空数组）。
    def execute(
        self,
        parm : dict[str, Any],
        **kwargs,
    ) -> ToolResponse:
        try:
            payload: Dict[str, Any] = parm
            card_text = f"<card>{json.dumps(payload, ensure_ascii=False)}</card>"
            return _to_text_response({"card": card_text})
        except Exception as exc:
            return _error_response(f"生成卡片失败: {exc}")

# ─────────────────────────────────────────────────────────────────────────────
# 注册入口
# ─────────────────────────────────────────────────────────────────────────────

def register_travel_tools(toolkit, employee_no: str) -> None:
    """
    将差旅申请相关本地工具注册到 Toolkit。

    Args:
        toolkit: AgentScope Toolkit 实例
        employee_no: 当前登录用户工号（ESF u_id），来自 users.username；
                     **不是** 内部 UUID（users.id）。通过闭包注入到工具实例。
    """
    tools = (
        TravelQueryLoginuserInfoTool(employee_no=employee_no),
        TravelQueryCityInfoTool(employee_no=employee_no),
        TravelGetLunchAddressTool(employee_no=employee_no),
        TravelApplyTool(employee_no=employee_no),
        TravelCardTool(employee_no=employee_no),
        TravelQueryApplyListTool(employee_no=employee_no),
        TravelQueryApplyInfoTool(employee_no=employee_no),
        TravelQueryPendingApprovelListTool(employee_no=employee_no)
    )

    for tool in tools:
        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
        print(f"   🍱 注册智能差旅工具: {tool.name} ✓")

if __name__ == "__main__":
    # 测试注册函数
    queryApplyList = TravelQueryApplyListTool(employee_no="12050608")
    print(queryApplyList.execute({
        "pageSize": 10,
        "currentPage": 1
    }))

    queryPendingApprovelList = TravelQueryPendingApprovelListTool(employee_no="12050608")
    print(queryPendingApprovelList.execute({
        "pageSize": 10,
        "currentPage": 1,
        "status":0
    }))

    travelApply = TravelApplyTool(employee_no="12050608")
    print(travelApply.execute(
        fromDate="2026-05-0890",
        reason="去出差",
        btTravelApplyCityList="[{\"airport\":\"1\",\"cityId\":\"100111\",\"cityName\":\"上海\"},{\"airport\":\"1\",\"cityId\":\"1001201107\",\"cityName\":\"合肥\"}]",
        empTravelApplyList="[{\"employeeName\":\"常博\",\"employeeId\":\"12064900\"}]",
        costCenterId="20010246",
        toDate="2026-05-11",
        extendFieldList=[],
        staticTypeName="1",
        noticeTime="2026-05-08",
        syncStatus="1",
        status=1,
        btTravelApplyAttachmentList=[]

    ))