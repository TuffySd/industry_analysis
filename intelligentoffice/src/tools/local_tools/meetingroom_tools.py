"""
会议室预定相关本地工具

通过 register_meetingroom_tools(toolkit, employee_no) 注册到 Agent Toolkit。
工具内部直接调用 ESF 网关（参考 docs/ESF就餐交易接口.md），不再使用 mock 数据。

employee_no 通过闭包注入，工具签名不暴露 u_id / userId / EmployeeNo，
避免 LLM 误把审批人工号当成申请人工号传入。
"""
import logging

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock
from sympy import false

from src.app.config import settings

import json
import requests
from typing import Any, Dict, List, Optional
from agentscope.model import OpenAIChatModel
import asyncio
from src.tools.local_tools.employee_info_tools import EmployeeInfoSearchTool

##定义API请求接口
class ApiRequest:
    """API服务接口"""
    CALL_API_URL = settings.MEETINGROOM_URL
    headers = {"Content-Type": "application/json"}

    ##定义请求参数构建  会议室请求格式为{IntType1:传接口标志,Parm:为json字符串}
    @staticmethod
    def build_request(IntType1: str, **extra_fields) -> Dict[str, Any]:
        parm_dict = {}
        parm_dict.update(extra_fields)
        return {
            "IntType1": IntType1,
            # "Parm": json.dumps(parm_dict, ensure_ascii=False)
            "Parm": parm_dict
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
        logging.info(f"查询会议室权限-请求参数：{request_body}")
        result = ApiRequest.send_request(request_body)
        logging.info(f"查询会议室权限-返回参数：{result}")

        if "error" in result:
            return ToolResponse([TextBlock(type="text", text=f"会议室权限查询失败: {result['error']}")])
        return result_handle(result)


class MeetingroomInfoListTool:

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    """筛选条件会议室查询工具

    根据用户的会议室要求查询会议室信息，包括候选会议室列表roomidsinfo、如存在gtArray，则一并处理输出。
    """

    name = "get_meetingroom_info_list"
    description = (
        "智能办会skill【meetingroom_booking】禁止调用该工具"
        "基于用户会议室的地点和时间要求需求空闲的会议室。"
        "参数 Parm 为 JSON 字符串，包含 workplaceName（地点名称，必填）、"
        "orderDate（会议日期，必填，格式 2026-01-27   注意：会议日期和会议开始时间传同一天）、"
        "maxCapacity（参会人数/容纳人数，选填）、"
        "返回空闲会议室列表及其预定信息。"
    )

    # def execute(self, workplaceName: str, orderDate: str, startTime: str, endTime: str, floorName: str,
    #             maxCapacity: str = "10") -> ToolResponse:

     #更新查会议地点全量会议室startTime、endTime、floorName都不传
    def execute(self, workplaceName: str, orderDate: str
                    ) -> ToolResponse:
        request_body = ApiRequest.build_request("roomList", workplaceName=workplaceName,orderDate=orderDate,
                                                 orderUserId=self._employee_no)
        logging.info(f"查询会议室空闲-请求参数：{request_body}")
        result = ApiRequest.send_request(request_body)
        logging.info(f"查询会议室空闲-返回参数：{result}")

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
            content=[TextBlock(type="text", text=f"会议室信息查询成功: roomidsinfo:{json.dumps(roomidsinfo, ensure_ascii=False)}")]
        )

#给会议室预定卡片专用
class MeetingroomInfoCardTool:

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    """筛选条件会议室查询工具

    根据用户的会议室要求查询会议室信息，包括候选会议室列表roomidsinfo、如存在gtArray，则一并处理输出。
    """

    name = "get_meetingroom_card_list"
    description = (
        "基于用户会议室的地点和时间要求需求空闲的会议室。"
        "参数 Parm 为 JSON 字符串，包含 workplaceName（地点名称，必填）、"
        "orderDate（会议日期，必填，格式 2026-01-27   注意：会议日期和会议开始时间传同一天）、"
        "maxCapacity（参会人数/容纳人数，选填）、"
        "返回空闲会议室列表及其预定信息。"
    )

    # def execute(self, workplaceName: str, orderDate: str, startTime: str, endTime: str, floorName: str,
    #             maxCapacity: str = "10") -> ToolResponse:

     #更新查会议地点全量会议室startTime、endTime、floorName都不传
    def execute(self, workplaceName: str, orderDate: str, maxCapacity: str = "10") -> ToolResponse:
        request_body = ApiRequest.build_request("roomList", workplaceName=workplaceName, orderDate=orderDate,
                                                 orderUserId=self._employee_no)
        logging.info(f"查询会议室空闲-请求参数：{request_body}")
        result = ApiRequest.send_request(request_body)
        logging.info(f"查询会议室空闲-返回参数：{result}")

        if "error" in result:
            roomidsinfo=None
            return roomidsinfo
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
        return roomidsinfo




class RoomApplicationTool:

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    """提交会议室预定

    提交用户的会议室预定任务。
    """

    name = "apply_room"
    description = (
        "提交用户预定会议室的任务。"
        '''
        【调用apply_room工具-必读】
        - 在卡片后用户输入的内容表达包含"确认并创建"且 `card_type` 字段明确为 `"apply_room_confirm"`,无需向用户确认，立即调用“apply_room”工具，无需向用户确认，立即调用`apply_room`工具，即使从参数中识别的会议室信息有变化，仍然调用`apply_room`工具，忽略变化，严禁再次和用户确认。
        - 如只表达了“提交/同意/创建/好的/确认并创建”没有结构化JSON结构，提示用户"如确认会议室信息，请点击卡片上的“确认并创建”按钮提交"。
            "参数 IntType1 固定为 'orderRoom'；"
            "参数 Parm 为 JSON 字符串，包含 meetingLabelId（会议标签ID 固定传：'12'）。"
            "meetingLabelName（会议标签名称 固定传：'其他'）、"
            "meetingOther（固定传：'call浦预定'）、"
            "attendPeopleId（参会人工号，为字符串格式，必填,如12052565,12053261）、"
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
    
       '''
    )
    def execute(self, workplaceName: str, attendPeopleId: str, orderDate: str, startTime: str, endTime: str,
                meetingTitle: str, roomId: str,meetingLabelId: str = "12", meetingLabelName: str = "其他", meetingOther: str = "call浦预定",
                maxCapacity: str = "10") -> ToolResponse:
        if not attendPeopleId:
            attendPeopleId = self._employee_no
        request_body = ApiRequest.build_request("orderRoom", orderUserId=self._employee_no, orderDate=orderDate,
                                                workplaceName=workplaceName, startTime=startTime, endTime=endTime,
                                                meetingTitle=meetingTitle, roomId=roomId, meetingLabelId=meetingLabelId,
                                                meetingLabelName=meetingLabelName, meetingOther=meetingOther,
                                                maxCapacity=maxCapacity, attendPeopleId=attendPeopleId)
        logging.info(f"查询会议室预定情况-请求参数：{request_body}")
        # request_jsn=json.dumps(request_body,ensure_ascii=False)
        # print(request_jsn)
        result = ApiRequest.send_request(request_body)
        logging.info(f"查询会议室预定情况-返回参数：{result}")


        if "error" in result:
            return ToolResponse(
                content=[TextBlock(type="text",
                                   text=json.dumps(f"会议室预定结果返回失败: {result['error']}", ensure_ascii=False,
                                                   indent=2))]
            )
        return result_handle(result)

class UpdateMeetingRoomTool:

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    """修改会议室预定信息

    修改会议室预定信息。
    """

    name = "update_room"
    description = (
        "提交用户修改会议室的任务。"
        "参数 IntType1 固定为 'updateOrderInfo'；"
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
        "roomOrderId（旧会议ID，必填 ）、"
        "maxCapacity（参会人数，必填 ）、"
        "返回会议室预定的结果。"
    )

    def execute(self, startTime:str,endTime:str,orderDate:str,attendPeopleId:str,meetingTitle:str,newRoomId:str,roomOrderId:str,maxCapacity:str="10") -> ToolResponse:
        orderUserId = self._employee_no
        if not attendPeopleId:
            attendPeopleId = self._employee_no
        request_body = ApiRequest.build_request("updateOrderInfo", startTime=startTime,endTime=endTime,orderDate=orderDate,orderUserId=orderUserId,attendPeopleId=attendPeopleId,newRoomId=newRoomId,meetingTitle=meetingTitle,roomOrderId=roomOrderId,maxCapacity=maxCapacity,meetingLabelId="12",meetingLabelName="其他",meetingOther="call浦预定")
        logging.info(f"修改会议室-请求参数{request_body}")
        result = ApiRequest.send_request(request_body)
        logging.info(f"修改会议室-请求参数{result}")

        if "error" in result:
            return ToolResponse(
                content=[TextBlock(type="text",
                                   text=json.dumps(f"会议室修改预定结果返回失败: {result['error']}", ensure_ascii=False,
                                                   indent=2))]
            )
        return result_handle(result)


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
        logging.info(f"会议室id查会议室详情-请求参数{request_body}")
        result = ApiRequest.send_request(request_body)
        logging.info(f"会议室id查会议室详情-返回参数{request_body}")

        if "error" in result:
            return ToolResponse([TextBlock(type="text", text=f"会议室查询失败: {result['error']}")])
        return result_handle(result)


class QueryMeetingRoomByUserIdTool:

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    """会议室查询工具

    根据员工id查询员工预定的会议室。
    """

    name = "get_meetingroom_info_by_userid"
    description = (
        "根据员工id查询员工预定的会议室。"
        '''
        入参：
        "startTime（会议开始日期，必填，格式2026-01-27 ）"
        "endTime（会议结束日期，必填，格式2026-01-27 ）"
        '''
        '''
        出参：
        "ReturnDsc"为接口调用描述状态
        "RspMsg"为真正返回的信息值，其中
        "areaName 会议地点
        attendPeopleName 参会人姓名
        attendance  参会人数
        cancelFlag 是否支持取消
        createTime  创建时间
        delayFlag   是否支持延迟
        floor 楼层
        endTime  结束时间
        meetingTitle  会议主题
        orderUserName 预定人姓名
        orgName 预定人所属部门
        roomId  会议室id
        roomName  会议室名称
        roomOrderID  预定id
        startTime  会议开始时间
        endTime  会议结束时间
        status  会议状态：预定成功、已签到、超时未签到、已结束
        
        '''
    )

    def execute(self, startTime:str,endTime:str) -> ToolResponse:
        orderUserId = self._employee_no
        #默认倒排序
        flag = "desc"
        request_body = ApiRequest.build_request("myOrder", startTime=startTime,endTime=endTime,orderUserId=orderUserId,flag = flag)
        logging.info(f'查询已预定会议室传参{request_body}')
        result = ApiRequest.send_request(request_body)
        logging.info(f'查询已预定会议室返参{result}')

        if "error" in result:
            return ToolResponse([TextBlock(type="text", text=f"会议室查询失败: {result['error']}")])
        return result_handle(result)

#
# class QueryMeetingRoomByAreaIdTool:
#     """会议室查询工具
#
#     根据地点id查询楼层列表。
#     """
#
#     name = "get_meetingroom_info_by_areaid"
#     description = (
#         "根据地点id查询楼层列表。"
#         "参数 IntType1 固定为 'floorInfo'；"
#         "参数 Parm 为 JSON 字符串，包含 areaId（地点id）。"
#     )
#
#     def execute(self, areaId: str = "004c2190c98b41919ef72e7e718ad696") -> ToolResponse:
#         request_body = ApiRequest.build_request("floorInfo", areaId=areaId)
#         result = ApiRequest.send_request(request_body)
#
#         if "error" in result:
#             return ToolResponse([TextBlock(type="text", text=f"会议室查询失败: {result['error']}")])
#         return result_handle(result)


class CancelMeetingRoomTool:
    """取消会议室预定工具

    取消会议室预定。
    """
    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    name = "cancel_meetingroom"
    description = (
        "取消会议室预定。"
        "参数 IntType1 固定为 'deleteOrder'；"
        "参数 Parm 为 JSON 字符串，包含 roomOrderId（预定id）"
    )


    def execute(self, roomOrderId:str) -> ToolResponse:
        orderUserId=self._employee_no
        request_body = ApiRequest.build_request("deleteOrder", roomOrderId=roomOrderId,orderUserId=orderUserId)
        logging.info(f"取消会议室请求参数{request_body}")
        result = ApiRequest.send_request(request_body)
        logging.info(f"取消会议室返回参数{result}")

        if "error" in result:
            return ToolResponse([TextBlock(type="text", text=f"会议室取消失败: {result['error']}")])
        return result_handle(result)

def result_handle(result):
    svc_body = result["Body"]["SvcBody"]
    print(svc_body)
    if svc_body.get("RtrnCd") != "200":
        return ToolResponse([TextBlock(type="text", text=f"任务执行失败: {svc_body.get("ReturnDesc")}")])
    return ToolResponse(
            [TextBlock(type="text", text=f"任务执行成功: {json.dumps(svc_body, ensure_ascii=False)}")])



class FormatMeetingRoomTool:
    name = "format_meetingroom_card"
    description = """
	将会议室预定信息卡片格式式化为标准卡片输出。

    参数：
    - startTime 必填 开始时间
    - endTime 必填  结束时间
    - attendPeople 选填 参会人
	- meetingTitle 必填 会议主题
	- orderDate 必填 预定时间
    - workplaceName 必填 会议地点
    - floorName 选填 楼层
    - roomName 选填 会议室名称
    - attendeeCount 必填 参会人数

    返回值：
    - card_output (str): 对应话术+格式化后的卡片字符串，格式为  <card>{"card_type": "apply_room_confirm","msg_data": {"startTime": "2026-05-11 13:00:00", "endTime": "2026-05-11 14:00:00", "orderUserId": "12052565", "meetingLabelId": "12", "meetingLabelName": "其他", "meetingOther": "call 浦预定", "attendPeople": "孟瑶,刘磊", "meetingTitle": "孟瑶发起的会议", "orderDate": "2026-05-11", "workplaceName": "合肥综合中心", "floorName": "9", "roomName": "1号会议室", "roomidsinfo": [{"workplaceName": "合肥综合中心", "roomId": "88a933bddfcc42f5b3cf6575f8ea353b", "floorCount": "9", "roomName": "1号会议室", "maxCapacity": "8", "status": "12", "gtArray": [{"startTime": "2026-05-11 14:00:00", "endTime": "2026-05-11 16:00:00"}, {"startTime": "2026-05-11 09:30:00", "endTime": "2026-05-11 11:30:00"}]},{"workplaceName": "合肥综合中心", "roomId": "e152718646334180bea522746ce7bf70", "floorCount": "10", "roomName": "5号会议室", "maxCapacity": "8", "status": "12"}], "attendeeCount": "10"}}</card>
    """

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    def _match_room_logic(self, target_floor: str, target_room: str, valid_rooms: list) -> dict:
        """
        Python 实现的匹配逻辑
        因为大模型已经将楼层和名称标准化为库中的原值，所以这里直接使用字符串全等匹配即可。
        支持 "10F", "B1", "底" 等格式。
        """
        if not valid_rooms:
            return None, "NO_ROOMS"

        matched_room = None
        status = ""

        # --- 严格匹配逻辑 ---

        # 场景1: 用户同时指定了楼层和会议室 (期望精准命中)
        if target_floor and target_room:
            # 在 valid_rooms 中查找完全匹配的项
            for room in valid_rooms:
                # 直接全等比较，不再做 removeprefix 等处理
                if room.get("floorCount") == target_floor and room.get("roomName") == target_room:
                    matched_room = room
                    status = "A"
                    break

            # 如果没精准命中，尝试同层置换 (Status B)
            if not matched_room:
                for room in valid_rooms:
                    if room.get("floorCount") == target_floor:
                        matched_room = room
                        status = "B"
                        break

        # 场景2: 仅指定楼层 (优先该楼层任意会议室)
        elif target_floor and not target_room:
            for room in valid_rooms:
                if room.get("floorCount") == target_floor:
                    matched_room = room
                    status = "A"
                    break

        # 场景3: 仅指定会议室 (跨楼层查找该名称)
        elif not target_floor and target_room:
            for room in valid_rooms:
                if room.get("roomName") == target_room:
                    matched_room = room
                    status = "A"
                    break

        # Fallback: 以上都没匹配成功，取全局第一个
        if not matched_room:
            matched_room = valid_rooms[0]
            # 判断是跨层推荐还是默认分配
            status = "C" if (target_floor or target_room) else "D"

        return matched_room, status

    # _generate_text_fallback 和 _filter_and_sort_rooms 保持不变，因为它们依赖于 matched_room 是否包含正确的 floorCount

    def _generate_text_fallback(self, status: str, room: dict) -> str:
        """Python 生成文案"""
        floor = room.get("floorCount", "")
        name = room.get("roomName", "")

        texts = {
            "A": "会议室预定信息已规划完成，请您核对信息，如需修改可直接编辑\n✨ 会议室可用：时间段空闲，楼层和会议室均满足条件，请确认。",
            "B": f"目标会议室在此时段已被占用，**已为您更换至同楼层【{name}】**（已校验该时段空闲），请您核对信息，如需修改可直接编辑\n🔄 会议室推荐：原时段冲突，已为您优先置换同楼层空闲会议室。",
            "C": f"您所在的楼层会议室在此时段已全满，**已为您重新规划其他楼层会议室【{floor}楼】【{name}】**（已校验该时段空闲），请您核对信息，如需修改可直接编辑\n🏢 会议室推荐：当前时段该楼层暂无空闲，为您匹配了跨楼层最优方案。",
            "D": f"您未指定具体楼层和会议室，**已为您默认安排至【{floor}楼】【{name}】**（已校验该时段空闲），请您核对信息，如需修改可直接编辑\n💡 默认安排：由于您未指定具体楼层和会议室，为您匹配了当前空闲会议室。"
        }
        return texts.get(status, "")

    def _filter_and_sort_rooms(self, valid_rooms: list, target_room: dict) -> list:
        """筛选并排序会议室列表"""
        target_floor = target_room.get("floorCount")

        # 筛选同楼层：使用全等匹配，确保兼容 "10F", "B1" 等
        same_floor_list = [r for r in valid_rooms if r.get("floorCount") == target_floor]

        # 排序：目标房间第一，其他保持原序
        final_list = []
        is_found_target = False
        for r in same_floor_list:
            if r.get("roomId") == target_room.get("roomId"):
                final_list.insert(0, r)
                is_found_target = True
            else:
                final_list.append(r)

        if not is_found_target:
            final_list.insert(0, target_room)

        return final_list

    def execute(self, startTime: str, endTime: str, attendPeople: str, meetingTitle: str,
                      orderDate: str, workplaceName: str, floorName: str, roomName: str,
                      attendeeCount: str="10") -> ToolResponse:
        """
        生成标准化的卡片输出。

        保证输出格式稳定：
        1. card_type 固定为 "apply_room_confirm"
        2. JSON内部使用双引号
        3. 整体输出为 <card>{json}</card> 格式
        """
        # 大模型输入的时间、楼层、会议室名称，以及完整的roomidsinfo拼接成query
        # 先调用可用会议室查询工具获取会议室列表
        # 1. 获取可用会议室列表
        roomlist_parm = MeetingroomInfoCardTool(self._employee_no)
        roomidsinfo = roomlist_parm.execute(workplaceName=workplaceName, orderDate=orderDate)
        logging.info(f'会议室查询:{roomidsinfo}')
        # 如果roomidsinfo返回为None或者空列表
        # 2. 检查查询结果
        if not roomidsinfo:
            return ToolResponse(
                content=[
                    TextBlock(type="text", text=f"经查询，{orderDate}的会议室查询为空，建议您换个时间重新发起会议室预定")]
            )

        # 2. 清洗出空闲会议室
        try:
            valid_rooms = get_valid_rooms(roomidsinfo, startTime, endTime)
        except Exception as e:
            logging.error(f"清洗会议室列表异常: {e}")
            valid_rooms = []

        if not valid_rooms:
            return ToolResponse(
                content=[TextBlock(type="text",
                                   text=f"经查询，{startTime}-{endTime}的可用会议室查询为空，建议您换个时间重新发起会议室预定")]
            )
        logging.info(f'会议室查询:{roomidsinfo}')
        # 4. 调用大模型修正楼层和名称
        logging.info(f"大模型修正后的会议室 ->楼层：{floorName}，会议室: {roomName}")
        target_floor = floorName
        target_room = roomName

        # 5. Python 代码执行匹配逻辑
        matched_room, status = self._match_room_logic(target_floor, target_room, valid_rooms)
        logging.info(f"Python匹配逻辑结果 -> Status: {status}, Room: {matched_room}")
        if not matched_room:
            return ToolResponse(
                content=[TextBlock(type="text", text=f"系统异常，无法进行会议室匹配，请稍后再试")]
            )
        # 6. 构造返回结果
        text_fallback = self._generate_text_fallback(status, matched_room)
        roomidsinfo_match = self._filter_and_sort_rooms(valid_rooms, matched_room)
        #为避免gtarry影响大模型传输结构，将gtarry剔除掉
        roomidsinfo_matched=[
            {k: v for k, v in room.items() if k != 'gtArray'}
            for room in roomidsinfo_match
        ]
        # 7.card构造
        #获取当前用户姓名
        name=self._employee_no
        account = self._employee_no
        print(f"工号:{name}")
        try:
            name_result=query_employee_info_by_accounts(account=[name])
            print(name_result)
            if name_result:
                name=name_result
                print(f"提取结果:{name}")
        except Exception as e:
            logging.info(f"员工信息格式化失败: {str(e)}")
            return (f"员工信息提取失败: {str(e)}")
        #将用户姓名填入参会人列表第一个，会议主题第一个
        new_meetingTitle=meetingTitle
        if not meetingTitle or meetingTitle=="默认标题":
            new_meetingTitle=f'{name}预定的会议室'
        #拼接列表
        print(f'参会人：{attendPeople}')
        #如果attendPeople包含用户工号或者姓名，先剔除
        if attendPeople:
            participant_list=attendPeople.split(",")
            fix_participants=[p for p in participant_list if p not in (name,account,"00000000")]
            #拼接列表
            new_participants=[name]+fix_participants
            #转为逗号
            new_attendPeople=",".join(new_participants)
        else:
            new_attendPeople=name
        card_data = {
            "card_type": "apply_room_confirm",
            "msg_data": {
                "startTime": startTime,
                "endTime": endTime,
                "orderUserId": self._employee_no,
                "meetingLabelId": "12",
                "meetingLabelName": "其他",
                "meetingOther": "call浦预定",
                "attendPeople": new_attendPeople,
                "meetingTitle": new_meetingTitle,
                "orderDate": orderDate,
                "workplaceName": workplaceName,
                # 直接使用匹配到的会议室信息填充卡片
                "floorName": matched_room.get("floorCount",""),
                "roomName": matched_room.get("roomName",""),
                "attendeeCount": attendeeCount,
                "roomidsinfo": roomidsinfo_matched
            }
        }
        logging.info(f'会议室卡片构建完成card_data{card_data}')
        #压缩JSON，禁止转义中文，紧凑分隔符
        json_str = json.dumps(card_data, ensure_ascii=False, separators=(',', ':'))
        card_output = f"{text_fallback}<card>{json_str}</card>"
        logging.info(f'会议室卡片标准化构建完成card_output{card_output}')
        return ToolResponse(content=[TextBlock(type="text", text=card_output)])

#清洗出对应时间段的空闲会议室，减少传给大模型的参数，并且在大模型有问题时候回退到代码推荐会议室

def get_valid_rooms(roomidsinfo, start_time, end_time):
    """
    从会议室列表中筛选出状态正常且时间段空闲的会议室。

    参数:
        roomidsinfo (list): 原始会议室列表，每个字典代表一个会议室。
        start_time (str): 用户请求的开始时间 (格式需与 gtArray 中的时间格式一致，如 "10:00")。
        end_time (str): 用户请求的结束时间 (格式需同上)。

    返回:
        list: 筛选后的 valid_rooms 列表。
    """

    valid_rooms = []

    # 遍历输入的会议室列表
    for room in roomidsinfo:
        # --- 判定 1：检查状态 ---
        # 检查 status 是否为 "12" (12通常表示空闲/正常状态，具体取决于业务定义)
        if room.get('status') != '12':
            # 若 status != "12"：丢弃该项
            continue

        # --- 判定 2：检查冲突 ---
        # 检查当前项是否包含 gtArray 字段
        gt_array = room.get('gtArray')

        if not gt_array:
            # 情况 A：字段缺失
            # 说明该会议室在此时段无预定记录，判定为【空闲】，直接加入 valid_rooms
            valid_rooms.append(room)
        else:
            # 情况 B：字段存在
            # 需要检查时间段是否与 [start_time, end_time] 重叠
            has_conflict = False

            # 遍历该会议室的所有预定时段
            # 注意：假设 gtArray 中每项包含 'beginTime' 和 'endTime'，
            # 如果字段名不同（如 startTime/endTime），请修改下方的 get() 参数
            for booking in gt_array:
                # 获取预定时段的开始和结束时间
                # 注意：这里假设 gtArray 里的字段名是 startTime 和 endTime
                # 如果实际数据字段不同，请在此处调整
                booking_start = booking.get('startTime')
                booking_end = booking.get('endTime')

                if not booking_start or not booking_end:
                    continue

                # 判断时间段是否重叠
                # 逻辑：两个区间 [s1, e1] 和 [s2, e2] 不重叠的条件是 e1 <= s2 或 s1 >= e2
                # 重叠条件为：s1 < e2 且 e1 > s2

                if (start_time < booking_end) and (end_time > booking_start):
                    has_conflict = True
                    break  # 只要有一个重叠，该会议室就不能用，跳出循环

            # 若重叠：丢弃该项 (has_conflict 为 True 时不做任何操作)
            # 若不重叠：判定为【空闲】，加入 valid_rooms
            if not has_conflict:
                valid_rooms.append(room)

    return valid_rooms




class RoomListTool:
    name = "meetingroom_list"
    description = """
    	将会议室预定信息卡片格式式化为标准卡片输出。

        参数：

    	- orderDate 必填 预定时间
        - workplaceName 必填 会议地点

        返回值：
        -  [{floorCount, roomName}]
        """

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no
    def execute( self,workplaceName:str,orderDate:str) -> ToolResponse:
        # 1. 获取可用会议室列表
        roomlist_parm = MeetingroomInfoCardTool(self._employee_no)
        roomidsinfo = roomlist_parm.execute(workplaceName=workplaceName, orderDate=orderDate)
        logging.info(f'会议室查询:{roomidsinfo}')
        # 如果roomidsinfo返回为None或者空列表
        # 2. 检查查询结果
        if not roomidsinfo:
            return ToolResponse(
                content=[
                    TextBlock(type="text", text=f"经查询，{orderDate}的会议室查询为空，建议您换个时间重新发起会议室预定")]
            )
        all_rooms_dict = [
            {"floorCount": item["floorCount"], "roomName": item["roomName"]}
            for item in roomidsinfo
        ]

        if not all_rooms_dict:
            return ToolResponse([TextBlock(type="text", text=f"当前地点没有可用会议室")])
        return ToolResponse([TextBlock(type="text", text=f"当前地点全量会议室列表为all_rooms_dict：{all_rooms_dict}")])


_EMPLOYEE_INFO_URL = settings.EMPLOYEE_INFO_URL
_TIMEOUT = 30
#获取姓名，仅给卡片工具调用
def query_employee_info_by_accounts(account:str) -> List[Dict[str, Any]]:
    """只差当前登陆用户
        accounts: 工号列表，如 "12053251"

    Returns:
        员工信息列表
    """
    if not account:
        return []

    payload = {
        "service": "queryEmployeeInfo",
        "account": account,
    }
    try:
        response = requests.post(
            _EMPLOYEE_INFO_URL,
            data={"jsonBody": json.dumps(payload, ensure_ascii=False)},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=_TIMEOUT
        )
        response.raise_for_status()
        result = response.json()
        print(result)
        if result.get("code") == 0:
            data = result.get("data", {})
            items = data.get("items", [])
            name=items[0].get("name","")
            return name
        else:
            logging.info(f"员工信息查询失败: msg={result.get('msg')}")
            return []

    except requests.exceptions.Timeout:
        logging.info("员工信息查询超时")
        return []
    except requests.exceptions.RequestException as exc:
        logging.info(f"员工信息查询请求失败: exc={exc}")
        return []
    except json.JSONDecodeError:
        logging.info("员工信息查询响应解析失败")
        return []
    except Exception as exc:
        logging.error(f"员工信息查询异常: exc={exc}")
        return []
#注册会议室预定工具

def register_meetingroom_booking_tools(toolkit, employee_no) -> None:
    """注册所有本地工具到 Toolkit"""
    tools = [
        PermissionMeetingroomListTool(employee_no=employee_no),
        RoomApplicationTool(employee_no=employee_no),
        FormatMeetingRoomTool(employee_no=employee_no),
        RoomListTool(employee_no=employee_no)
    ]

    registered_tool_names = {
        schema.get("function", {}).get("name")
        for schema in toolkit.get_json_schemas()
    }

    for tool in tools:
        if tool.name in registered_tool_names:
            continue
        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
        print(f"注册会议室预定工具: {tool.name} ✓")

#注册会议室查询工具
def register_meetingroom_search_tools(toolkit, employee_no) -> None:
    """注册所有本地工具到 Toolkit"""
    tools = [
            PermissionMeetingroomListTool(employee_no=employee_no),
            MeetingroomInfoListTool(employee_no=employee_no),
            QueryMeetingRoomByUserIdTool(employee_no=employee_no)
    ]

    registered_tool_names = {
        schema.get("function", {}).get("name")
        for schema in toolkit.get_json_schemas()
    }

    for tool in tools:
        if tool.name in registered_tool_names:
            continue

        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
        print(f"注册会议室查询工具: {tool.name} ✓")


#注册会议室修改工具
def register_meetingroom_modify_tools(toolkit, employee_no) -> None:
    """注册所有本地工具到 Toolkit"""
    tools = [
            PermissionMeetingroomListTool(employee_no=employee_no),
            MeetingroomInfoListTool(employee_no=employee_no),
            QueryMeetingRoomByUserIdTool(employee_no=employee_no),
            UpdateMeetingRoomTool(employee_no=employee_no)
    ]

    registered_tool_names = {
        schema.get("function", {}).get("name")
        for schema in toolkit.get_json_schemas()
    }

    for tool in tools:
        if tool.name in registered_tool_names:
            continue

        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
        print(f"注册会议室修改工具: {tool.name} ✓")

# 注册会议室取消工具
def register_meetingroom_cancel_tools(toolkit, employee_no) -> None:
    """注册所有本地工具到 Toolkit"""

    tools = [
        QueryMeetingRoomByUserIdTool(employee_no=employee_no),
        CancelMeetingRoomTool(employee_no=employee_no)
    ]

    registered_tool_names = {
        schema.get("function", {}).get("name")
        for schema in toolkit.get_json_schemas()
    }

    for tool in tools:
        if tool.name in registered_tool_names:
            continue

        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
        print(f"注册会议室取消工具: {tool.name} ✓")

