"""
会议室预定相关本地工具

通过 register_meetingroom_tools(toolkit, employee_no) 注册到 Agent Toolkit。
工具内部直接调用 ESF 网关（参考 docs/ESF就餐交易接口.md），不再使用 mock 数据。

employee_no 通过闭包注入，工具签名不暴露 u_id / userId / EmployeeNo，
避免 LLM 误把审批人工号当成申请人工号传入。
"""

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock

import json
import requests
from typing import Any, Dict, List, Optional


##定义API请求接口
class ApiRequest:
    """API服务接口"""
    CALL_API_URL = "http://21.64.208.62:30566/icp/if/v1/offlinemeeting/direct/commonGateway"
    headers = {"Content-Type": "application/json"}

    ##定义请求参数构建  会议室请求格式为{IntType1:传接口标志,Parm:为json字符串}
    @staticmethod
    def build_request(IntType1: str, **extra_fields) -> Dict[str, Any]:
        parm_dict = {}
        parm_dict.update(extra_fields)
        return {
            "IntType1": IntType1,
            "Parm": json.dumps(parm_dict, ensure_ascii=False)
        }

    ##发送请求
    @staticmethod
    def send_request(request_body: Dict[str, Any]) -> Dict[str, Any]:
        try:
            response = requests.post(ApiRequest.CALL_API_URL, json=request_body, headers=ApiRequest.headers, timeout=30)
            response.raise_for_status()
            return response.json()
        except Exception as e:
            return {"error": str(e)}


class PermissionMeetingroomListTool:

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    """会议室权限查询工具（Mock）

    查询用户有权限预定的会议室地点列表。
    """

    name = "get_permission_meetingroom_list"
    description = (
        "查询用户有权限预定的会议室地点列表。"
        "用戶id为登陆人id，自动注入，不需要传参"
        "从返回结果的 `RspMsg` 字段中提取 `label` 为用户有权限的会议室地点列表。"
    )

    def execute(self) -> ToolResponse:
        request_body = ApiRequest.build_request("areaInfo", orderUserId=self._employee_no)
        result = ApiRequest.send_request(request_body)

        if "error" in result:
            return ToolResponse([TextBlock(type="text", text=f"会议室权限查询失败: {result['error']}")])
        return ToolResponse(
            [TextBlock(type="text", text=f"会议室权限查询成功: {json.dumps(result, ensure_ascii=False)}")])


class MeetingroomInfoListTool:

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    """筛选条件会议室查询工具

    根据用户的会议室要求查询会议室信息，包括候选会议室列表roomidsinfo、如存在gtArray，则一并处理输出。
    """

    name = "get_meetingroom_info_list"
    description = (
        "基于用户会议室的地点和时间要求需求空闲的会议室。"
        "参数 Parm 为 JSON 字符串，包含 workplaceName（地点名称，必填）、"
        "workplaceId（地点id,选填）、"
        "orderDate（会议日期，必填，格式 2026-01-27 11:00:00  注意：会议日期和会议开始时间传同一天）、"
        "startTime（开始时间，格式 2026-01-27 12:30:00）、"
        "endTime（结束时间，间隔最少15分钟）、"
        "orgID（orgID，选填）、"
        "maxCapacity（参会人数/容纳人数，必填）、"
        "floorId（楼层id,选填）、"
        "floorName（楼层名称，可选）。"
        "返回空闲会议室列表及其预定信息。"
    )

    def execute(self, workplaceName: str, orderDate: str, startTime: str, endTime: str, floorName: str,
                maxCapacity: str = "10") -> ToolResponse:
        request_body = ApiRequest.build_request("roomList", workplaceName=workplaceName, orderDate=orderDate,
                                                startTime=startTime, endTime=endTime, floorName=floorName,
                                                maxCapacity=maxCapacity, orderUserId=self._employee_no)
        result = ApiRequest.send_request(request_body)

        if "error" in result:
            return ToolResponse([TextBlock(text=f"会议室查询失败: {result['error']}")], False, result['error'])
        else:
            # 构造候选会议室字典，以及候选会议室的预定信息，在候选列表中如果有用户预期的会议室，则弹出卡片让用户确认，如果预期的会议室被占用，则基于候选列表和会议室预定信息综合向用户推荐其他会议室。
            # 解析返回参数
            svc_body = result.get("Body", {}).get("SvcBody")
            # 提取 RspMsg（JSON 字符串）并尝试解析
            rsp_msg_str = svc_body.get("RspMsg", "")
            # 特殊处理：如果 RspMsg 是字符串 "null" 或空字符串，返回空列表 []
            if rsp_msg_str == "null" or rsp_msg_str == "":
                meeting_list = []
            else:
                try:
                    meeting_list = json.loads(rsp_msg_str)
                    # 确保返回的是列表，如果不是，也当作空列表处理
                    if not isinstance(meeting_list, list):
                        meeting_list = []
                except json.JSONDecodeError as e:
                    error_result = {
                        "status": "error",
                        "error_type": "json_decode_error",
                        "error_msg": f"解析 RspMsg 失败: {str(e)}",
                    }
                    return ToolResponse(
                        content=[TextBlock(type="text", text=f"{json.dumps(error_result, ensure_ascii=False)}")]
                    )
                # 用于存储处理后的会议室信息
            roomidsinfo = []
            rooms_data = meeting_list
            for room in rooms_data:
                # 提取基础字段
                workplace_name = room.get("workplaceName", "")
                room_id = room.get("roomId", "")
                floor_count = room.get("floorCount", "")
                room_name = room.get("roomName", "")
                max_capacity = room.get("maxCapacity", "")
                status = room.get("status", "")

                # 初始化 gtArray
                gt_array = []

                # 检查是否有 gtArray 字段（即该会议室有预定会议）
                if "gtArray" in room and isinstance(room["gtArray"], list):
                    for meeting in room["gtArray"]:
                        start_time = meeting.get("startTime", "")
                        end_time = meeting.get("endTime", "")
                        if start_time and end_time:
                            gt_array.append({
                                "startTime": start_time,
                                "endTime": end_time
                            })

                # 构造单个会议室对象
                room_info = {
                    "workplaceName": workplace_name,
                    "roomId": room_id,
                    "floorCount": floor_count,
                    "roomName": room_name,
                    "maxCapacity": max_capacity,
                    "status": status
                }

                # 如果有预定会议，添加 gtArray 字段
                if gt_array:
                    room_info["gtArray"] = gt_array

                roomidsinfo.append(room_info)
        # print (result_rooms)
        return ToolResponse(
            content=[TextBlock(type="text", text=f"会议室信息查询成功: {json.dumps(roomidsinfo, ensure_ascii=False)}")]
        )


class RoomApplicationTool:

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    """提交会议室预定

    提交用户的会议室预定任务。
    """

    name = "apply_room"
    description = (
        "提交用户预定会议室的任务。"
        "参数 IntType1 固定为 'orderRoom'；"
        "参数 Parm 为 JSON 字符串，包含 meetingLabelId（会议标签ID 固定传：'12'）。"
        "meetingLabelName（会议标签名称 固定传：'其他'）、"
        "meetingOther（固定传：'call浦预定'）、"
        "attendPeopleId（参会人工号，必填）、"
        "orderUserMobile（预定人手机号，选填）、"
        "orderUserTel（预定人电话，选填）、"
        "meetingTitle（会议主题，必填）、"
        "meetingDes（会议描述，选填）、"
        "orderDate（会议日期，必填，格式 2026-01-27 00:00:00  注意：会议日期和会议开始时间传同一天）、"
        "startTime（会议开始时间，必填，格式2026-01-27 11:15:00  ）、"
        "endTime（会议结束时间，必填，格式2026-01-27 13:15:00  ）、"
        "roomId（会议室ID，必填 ）、"
        "maxCapacity（参会人数，必填 ）、"
        "返回会议室预定的结果。"
    )

    def execute(self, workplaceName: str, attendPeopleId: str, orderDate: str, startTime: str, endTime: str,
                meetingTitle: str, roomId: str,
                meetingLabelId: str = "12", meetingLabelName: str = "其他", meetingOther: str = "call浦预定",
                maxCapacity: str = "10") -> ToolResponse:
        if not attendPeopleId:
            attendPeopleId = self._employee_no
        request_body = ApiRequest.build_request("orderRoom", orderUserId=self._employee_no, orderDate=orderDate,
                                                workplaceName=workplaceName, startTime=startTime, endTime=endTime,
                                                meetingTitle=meetingTitle, roomId=roomId, meetingLabelId=meetingLabelId,
                                                meetingLabelName=meetingLabelName, meetingOther=meetingOther,
                                                maxCapacity=maxCapacity, attendPeopleId=attendPeopleId)
        result = ApiRequest.send_request(request_body)

        if "error" in result:
            return ToolResponse(
                content=[TextBlock(type="text",
                                   text=json.dumps(f"会议室预定结果返回失败: {result['error']}", ensure_ascii=False,
                                                   indent=2))]
            )
        return ToolResponse(
            content=[
                TextBlock(type="text", text=json.dumps(f"会议室预定结果成功: {json.dumps(result, ensure_ascii=False)}",
                                                       ensure_ascii=False,
                                                       indent=2))]
        )

    @staticmethod
    def get_schema() -> Dict[str, Any]:
        return {
            "name": "apply_room",
            "description": "提交会议室预定任务",
            "parameters": {
                "type": "object",
                "properties": {
                    "orderUserId": {"type": "string", "description": "用户ID"},
                    "meetingLabelId": {"type": "string", "description": "会议标签ID 固定传：'12'"},
                    "meetingLabelName": {"type": "string", "description": "会议标签名称 固定传：'其他'"},
                    "meetingOther": {"type": "string", "description": "固定传：'call浦预定'"},
                    "attendPeopleId": {"type": "string", "description": "参会人工号，必填"},
                    "orderUserMobile": {"type": "string", "description": "预定人手机号，选填"},
                    "orderUserTel": {"type": "string", "description": "预定人电话，选填"},
                    "meetingTitle": {"type": "string", "description": "会议主题，必填"},
                    "meetingDes": {"type": "string", "description": "会议描述，选填"},
                    "orderDate": {"type": "string",
                                  "description": "会议日期，必填，格式 2026-01-27  注意：会议日期和会议开始时间传同一天"},
                    "startTime": {"type": "string", "description": "会议开始时间，必填，格式2026-01-27 11:15:00 "},
                    "endTime": {"type": "string", "description": "会议结束时间，必填，格式2026-01-27 13:15:00 "},
                    "roomId": {"type": "string", "description": "会议室ID，必填"},
                    "maxCapacity": {"type": "string", "description": "参会人数，必填"},
                },
                "required": ["orderUserId", "meetingLabelId", "meetingLabelName", "meetingOther", "attendPeopleId",
                             "meetingTitle", "orderDate", "startTime", "endTime", "roomId", "maxCapacity"]
            }
        }


class UpdateMeetingRoomTool:

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    """修改会议室预定信息

    修改会议室预定信息。
    """

    name = "update_room"
    description = (
        "提交用户修改会议室的任务。"
        "参数 IntType1 固定为 'orderRoom'；"
        "参数 Parm 为 JSON 字符串，包含 meetingLabelId（会议标签ID 固定传：'12'）。"
        "meetingLabelName（会议标签名称 固定传：'其他'）、"
        "meetingOther（固定传：'call浦预定'）、"
        "attendPeopleId（参会人工号，必填）、"
        "orderUserMobile（预定人手机号，选填）、"
        "orderUserTel（预定人电话，选填）、"
        "meetingTitle（会议主题，必填）、"
        "meetingDes（会议描述，选填）、"
        "orderDate（会议日期，必填，格式 2026-01-27 00:00:00  注意：会议日期和会议开始时间传同一天）、"
        "startTime（会议开始时间，必填，格式2026-01-27 11:15:00  ）、"
        "endTime（会议结束时间，必填，格式2026-01-27 13:15:00  ）、"
        "newRoomId（新会议室ID，必填 ）、"
        "roomOrderId（旧会议室ID，必填 ）、"
        "maxCapacity（参会人数，必填 ）、"
        "返回会议室预定的结果。"
    )

    def execute(self, **extra_fields) -> ToolResponse:
        extra_fields["orderUserId"] = self._employee_no
        if not extra_fields["attendPeopleId"]:
            extra_fields["attendPeopleId"] = self._employee_no
        request_body = ApiRequest.build_request("orderRoom", **extra_fields)
        result = ApiRequest.send_request(request_body)

        if "error" in result:
            return ToolResponse(
                content=[TextBlock(type="text",
                                   text=json.dumps(f"会议室修改预定结果返回失败: {result['error']}", ensure_ascii=False,
                                                   indent=2))]
            )
        return ToolResponse(
            content=[
                TextBlock(type="text", text=json.dumps(f"会议室修改预定结果成功: {json.dumps(result, ensure_ascii=False)}",
                                                       ensure_ascii=False,
                                                       indent=2))]
        )


class QueryMeetingRoomByRoomIDTool:
    """会议室查询工具

    根据会议室id查询会议室详情。
    """

    name = "get_meetingroom_info_by_roomid"
    description = (
        "根据会议室id查询会议室详情。"
        "参数 IntType1 固定为 'areaInfo'；"
        "参数 Parm 为 JSON 字符串，包含 roomId（会议室id）。"
    )

    def execute(self, roomId: str = "7f854ba47a94407c98c94d128b05e244") -> ToolResponse:
        request_body = ApiRequest.build_request("roomInfo", roomId=roomId)
        result = ApiRequest.send_request(request_body)

        if "error" in result:
            return ToolResponse([TextBlock(type="text", text=f"会议室查询失败: {result['error']}")])
        return ToolResponse(
            [TextBlock(type="text", text=f"会议室查询成功: {json.dumps(result, ensure_ascii=False)}")])


class QueryMeetingRoomByUserIdTool:

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    """会议室查询工具

    根据员工id查询员工预定的会议室。
    """

    name = "get_meetingroom_info_by_userid"
    description = (
        "根据员工id查询员工预定的会议室。"
        "参数 IntType1 固定为 'myOrder'；"
        "参数 Parm 为 JSON 字符串，包含:"
        "startTime（会议开始时间，必填，格式2026-01-27 11:15:00  ）、"
        "endTime（会议结束时间，必填，格式2026-01-27 13:15:00  ）、"
        "flag(排序规则：asc正序 desc倒序)"
    )

    def execute(self, **extra_fields) -> ToolResponse:
        extra_fields["orderUserId"] = self._employee_no
        request_body = ApiRequest.build_request("myOrder", **extra_fields)
        result = ApiRequest.send_request(request_body)

        if "error" in result:
            return ToolResponse([TextBlock(type="text", text=f"会议室查询失败: {result['error']}")])
        return ToolResponse(
            [TextBlock(type="text", text=f"会议室查询成功: {json.dumps(result, ensure_ascii=False)}")])


class QueryMeetingRoomByAreaIdTool:
    """会议室查询工具

    根据地点id查询楼层列表。
    """

    name = "get_meetingroom_info_by_areaid"
    description = (
        "根据地点id查询楼层列表。"
        "参数 IntType1 固定为 'floorInfo'；"
        "参数 Parm 为 JSON 字符串，包含 areaId（地点id）。"
    )

    def execute(self, areaId: str = "004c2190c98b41919ef72e7e718ad696") -> ToolResponse:
        request_body = ApiRequest.build_request("floorInfo", areaId=areaId)
        result = ApiRequest.send_request(request_body)

        if "error" in result:
            return ToolResponse([TextBlock(type="text", text=f"会议室查询失败: {result['error']}")])
        return ToolResponse(
            [TextBlock(type="text", text=f"会议室查询成功: {json.dumps(result, ensure_ascii=False)}")])


class CancelMeetingRoomTool:
    """取消会议室预定工具

    取消会议室预定。
    """

    name = "cancel_meetingroom"
    description = (
        "取消会议室预定。"
        "参数 IntType1 固定为 'deleteOrder'；"
        "参数 Parm 为 JSON 字符串，包含 areaId（地点id）、"
        "roomId（会议室id）。"
    )

    def execute(self, **extra_fields) -> ToolResponse:
        request_body = ApiRequest.build_request("deleteOrder", **extra_fields)
        result = ApiRequest.send_request(request_body)

        if "error" in result:
            return ToolResponse([TextBlock(type="text", text=f"会议室取消失败: {result['error']}")])
        return ToolResponse(
            [TextBlock(type="text", text=f"会议室取消成功: {json.dumps(result, ensure_ascii=False)}")])

def register_meetingroom_tools(toolkit, employee_no) -> None:
    """注册所有本地工具到 Toolkit"""
    tools = [
        PermissionMeetingroomListTool(employee_no=employee_no),
        MeetingroomInfoListTool(employee_no=employee_no),
        RoomApplicationTool(employee_no=employee_no),
        QueryMeetingRoomByRoomIDTool(),
        QueryMeetingRoomByUserIdTool(employee_no=employee_no),
        QueryMeetingRoomByAreaIdTool(),
        UpdateMeetingRoomTool(employee_no=employee_no),
        CancelMeetingRoomTool()
    ]

    for tool in tools:
        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
        print(f"注册会议室工具: {tool.name} ✓")
