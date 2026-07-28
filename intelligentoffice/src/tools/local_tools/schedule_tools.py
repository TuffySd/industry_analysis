"""
日程管理相关本地工具

通过 register_schedule_tools(toolkit, employee_no) 注册到 Agent Toolkit。
工具内部直接调用 ESF 网关（参考 docs/ESF就餐交易接口.md），不再使用 mock 数据。

employee_no 通过闭包注入，工具签名不暴露 u_id / userId / EmployeeNo，
避免 LLM 误把审批人工号当成申请人工号传入。
"""

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock
# from joblib.testing import param

from src.app.config import settings

import json
import requests
from typing import Any, Dict, List, Optional

import logging
import time
from datetime import datetime
from src.tools.local_tools.employee_info_tools import EmployeeInfoSearchTool

##定义API请求接口
class ApiRequest:
    """API服务接口"""
    CALL_API_URL = settings.SCHEDULE_URL
    headers = {"Content-Type": "application/json"}

    ##定义请求参数构建  会议室请求格式为{AplParm:传接口标志,Parm:为json字符串}
    @staticmethod
    def build_request(employee_no: str, **extra_fields) -> Dict[str, Any]:
        parm_dict = {}
        parm_dict.update(extra_fields)
        return {
            "AplParm": parm_dict,
            "ICPSEmployeeNo": employee_no
        }


    ##发送请求
    @staticmethod
    def send_request(request_body: Dict[str, Any]) -> Dict[str, Any]:
        logging.info(f"请求参数：{request_body}")
        try:
            response = requests.post(ApiRequest.CALL_API_URL, json=request_body, headers=ApiRequest.headers, timeout=30)
            response.raise_for_status()
            return response.json()
        except Exception as e:
            return {"error": str(e)}

#新日程请求接口

#接口1-查询uid post http://10.191.60.75:8135/eap-sync-service/info/uid/byAccount
#接口2-查询个人日程列表接口 get http://10.191.60.75:8135/new-calendar/innerApi/appointment/getAppointmentsForOne
#接口3-根据组织者uid查询用户名字 post http://10.191.60.75:8135/eap-sync-service/info/name/byUid

# account_url = "http://10.191.60.75:8135/eap-sync-service/info/uid/byAccount"
# calendar_url = "http://10.191.60.75:8135/new-calendar/innerApi/appointment/getAppointmentsForOne"
# name_url = "http://10.191.60.75:8135/eap-sync-service/info/name/byUid"
# corpId="1008"
account_url=settings.ACCOUNT_URL
calendar_url=settings.CALENDAR_URL
name_url=settings.NAME_URL
corpId=settings.CORP_ID

def http_post(url, params):
    """模拟 HTTP POST 请求"""
    response = requests.post(url, json=params)
    return response.json()

def http_get(url,params):
    """模拟 HTTP GET 请求"""
    response = requests.get(url,params=params)
    return response.json()


def _to_text_response(payload: Any) -> ToolResponse:
    return ToolResponse(
        content=[TextBlock(type="text", text=json.dumps(payload, ensure_ascii=False))]
    )

class CreateScheduleTool:

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    """创建日程工具

    创建用户日程。
    """

    name = "apply_schedule"
    description = (
        "创建用户日程。"
        '''
        【调用apply_schedule工具-必读】
        - 在卡片后用户输入的内容表达中包含"确认并创建"且`card_type` 字段明确为 `"apply_schedule_confirm"`,无需向用户确认，立即调用“apply_schedule”工具
        - 如只表达了“提交/同意/创建/好的/确认并创建”没有结构化JSON结构，提示用户"如确认会议室信息，请点击卡片上的“确认并创建”按钮提交"。
           请求参数为：
            参数为JSON,参数如下:
            eventId	varchar(50)	否	日程id
            subject	text	是	标题
            type	int(4)	是	类型 0是单日程，3重复主日程
            body	text	否	会议描述信息
            bodyType	varchar(30)	是	描述类型:Text:纯文本 HTML：富文本
            location	text	否	日程地点
            allDay	boolean	是	是否全天 true：是 false：否
            start	int(11)	是	日程开始时间
            end	int(11)	是	日程结束时间
            reminderSet	boolean	是	是否提醒:true：是 false：否
            reminderMinutesBeforeStart	int(11)	是	提前提醒时间 单位分钟
            attendees	List集合	是	参会人员列表（包含组织者，且组织者需要在集合第一位）
            ∟account	varchar(10)	是	参会人账号
            ∟responseType	varchar(20)	否	参会人响应状态：（组织者不用传，有变动的状态加上该字段，没有修改就不传该字段）UNKNOWN：未知 ORGANIZER：组织者 TENTATIVELY：待定 ACCEPT：接受 DECLINE：拒绝
            ∟required	int	否	参会人角色，0：可选，1：必选，不传默认必选，组织者必须传必选
            conference	Object	是	会议内容
             ∟bzType	int(2)	是	会议类型
             ∟bzContent	varchar(5000)	否	会议内容
            chatInfo	Object  	否	日程相关会话信息
            recurrenceRule	Object	否	循环规则 
            files	List集合	否	附件信息 
            controlType	int	否	会议管控类型，0：默认值，无管控，1：限制邀请
        '''
        '''
        出参如下:
            ∟eventId	varchar(50)		日程id
            ∟subject	text		标题
            ∟location	text		日程地点
            ∟startTime	str	日程开始时间
            ∟endTime	str		日程结束时间
            ∟attendees	List集合		参会人信息
            ∟reminderMinutesBeforeStart	int	设置会前提醒时间  分钟
        '''
    )

   #预定会议室时间字段需要传入时间戳，由前端传入，时间戳肯定是对的，只需要对结果处理，这里直接将返回结果处理成时间戳就了
    def execute(self, **extra_fields) -> ToolResponse:
        extra_fields["purpose"] = "add"
        extra_fields["account"] = self._employee_no
        extra_fields["attendees"] = json.loads(extra_fields.get("attendees"))
        extra_fields["conference"] = json.loads(extra_fields.get("conference"))

        request_body = ApiRequest.build_request(self._employee_no, **extra_fields)
        logging.info(f"预定日程-请求参数：{request_body}")
        result = ApiRequest.send_request(request_body)
        logging.info(f"预定日程-返回参数：{result}")

        if "error" in result:
            return ToolResponse([TextBlock(type="text", text=f"日程创建失败: {result['error']}")])
        else:
            svc_body = result["Body"]["SvcBody"]
            if not svc_body.get("ReturnData"):
                return ToolResponse([TextBlock(type="text", text=f"任务执行失败: 无返回结果")])
            return_data = json.loads(svc_body.get("ReturnData"))
            logging.info(f"返回结果：{return_data}")
            if return_data.get("errcode") not in [200,41001]:
                return ToolResponse([TextBlock(type="text", text=f"任务执行失败: {return_data.get("errmsg")}")])
            else:
                data = return_data.get("data", {})
                schedule_obj = data.get("conference", {})
                schedule_name = data.get("attendees", [])
                # 提取基础字段
                subject = data.get("subject", "")
                startTimestamp = data.get("start", "")
                endTimestamp = data.get("end", "")
                location = data.get("location", "")
                bzType = data.get("conference", "").get("bzType", 0)
                eventId = data.get("eventId", "")
                attendees=[name.get("displayName",None) for name in schedule_name]
                reminderMinutesBeforeStart=data.get("reminderMinutesBeforeStart", "")
                # 处理开始时间：将时间戳转换为北京时间
                startTime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(startTimestamp))
                # 处理结束时间：将时间戳转换为北京时间
                endTime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(endTimestamp))
                # bzType参数映射：需要映射为对应的类型。bzType=1 为`线上会议/直播`,bzType=0 为`非会议日程`,bzType=4为`线下会议`,bzType=3为`视讯会议`
                BZTYPE_MAP = {
                    0: "非会议日程",
                    1: "线上会议",
                    3: "视讯会议",
                    4: "线下会议"
                }
                type = BZTYPE_MAP.get(bzType, "未知类型")
                # print(f"请求参数：{type}")

                # 构造日程字典
                schedule_info = {
                    "subject": subject,
                    "startTime": startTime,
                    "endTime": endTime,
                    "location": location,
                    "bzType": type,
                    "eventId": eventId,
                    "attendees":attendees,
                    "reminderMinutesBeforeStart":reminderMinutesBeforeStart
                }

        return ToolResponse([TextBlock(type="text", text=f"日程创建成功: {json.dumps(schedule_info, ensure_ascii=False)}")])


class UpdateScheduleTool:

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    """修改日程工具

    修改用户日程。
    """

    name = "modify_schedule"
    description = (
        "修改用户日程。"
        '''
            参数为JSON 字符串,参数如下:
            calendarId	varchar(30)	否	个人日历id
            eventId	varchar(50)	否	日程id
            subject	text	是	标题
            type	int(4)	是	类型 0是单日程，3重复主日程
            body	text	否	会议描述信息
            bodyType	varchar(30)	是	描述类型:Text:纯文本 HTML：富文本
            location	text	否	日程地点
            allDay	boolean	是	是否全天 true：是 false：否
            start	str	是	日程开始时间
            end	str	是	日程结束时间
            reminderSet	boolean	是	是否提醒:true：是 false：否
            reminderMinutesBeforeStart	int(11)	是	提前提醒时间 单位分钟
            conference	Object	是	会议内容
             ∟bzType	int(2)	是	会议类型：0-非视频 1-视频
             ∟bzContent	varchar(5000)	否	会议内容
            chatInfo	Object  	否	日程相关会话信息
            recurrenceRule	Object	否	循环规则 
            files	List集合	否	附件信息 
            controlType	int	否	会议管控类型，0：默认值，无管控，1：限制邀请
        '''
    )

    def execute(self,eventId:str,subject:str,bodyType:str,start:str,end:str,conference:dict[str,any],location:str,reminderMinutesBeforeStart:int=5,controlType:int=0,type:int=0,reminderSet:bool=True,allDay:bool=False) -> ToolResponse:
        #将开始时间和结束时间从北京时间转换为时间戳
        start=datetime.strptime(start, "%Y-%m-%d %H:%M:%S")
        start= int(time.mktime(start.timetuple()))
        end=datetime.strptime(end, "%Y-%m-%d %H:%M:%S")
        end= int(time.mktime(end.timetuple()))

        #获取参会人
        attendees_parm=ScheduleDetailTool(self._employee_no)
        attendees=attendees_parm.execute(eventId=eventId)

        request_body = ApiRequest.build_request(self._employee_no, purpose="edit",account= self._employee_no,startTimeZone= "Asia/Shanghai",endTimeZone= "Asia/Shanghai",start=start,end=end,eventId=eventId,subject=subject,location=location,
                                                type=type,bodyType=bodyType,allDay=allDay,reminderMinutesBeforeStart=reminderMinutesBeforeStart,controlType=controlType,attendees=attendees,conference=conference,reminderSet=reminderSet)
        logging.info(f"修改日程-请求参数：{request_body}")
        result = ApiRequest.send_request(request_body)
        logging.info(f"修改日程-返回参数：{result}")

        if "error" in result:
            return ToolResponse([TextBlock(type="text", text=f"日程修改失败: {result['error']}")])
        else:
            svc_body = result["Body"]["SvcBody"]
            if not svc_body.get("ReturnData"):
                return ToolResponse([TextBlock(type="text", text=f"任务执行失败: 无返回结果")])
            return_data = json.loads(svc_body.get("ReturnData"))
            logging.info(f"返回参数ReturnData：{return_data}")
            if return_data.get("errcode") !=200:
                return ToolResponse([TextBlock(type="text", text=f"任务执行失败: {return_data.get("errmsg")}")])
            else:
                data = return_data.get("data", {})
                schedule_obj = data.get("conference", {})
                schedule_name = data.get("attendees", [])
                # 提取基础字段
                subject = data.get("subject", "")
                startTimestamp = data.get("start", "")
                endTimestamp = data.get("end", "")
                location = data.get("location", "")
                bzType = data.get("conference", "").get("bzType", 0)
                eventId = data.get("eventId", "")
                attendees=[name.get("displayName",None) for name in schedule_name]
                # 处理开始时间：将时间戳转换为北京时间
                startTime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(startTimestamp))
                # 处理结束时间：将时间戳转换为北京时间
                endTime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(endTimestamp))
                # bzType参数映射：需要映射为对应的类型。bzType=1 为`线上会议/直播`,bzType=0 为`非会议日程`,bzType=4为`线下会议`,bzType=3为`视讯会议`
                BZTYPE_MAP = {
                    0: "非会议日程",
                    1: "线上会议",
                    3: "视讯会议",
                    4: "线下会议"
                }
                type = BZTYPE_MAP.get(bzType, "未知类型")
                logging.info(f"type：{type}")

                # 构造日程字典
                schedule_info = {
                    "subject": subject,
                    "startTime": startTime,
                    "endTime": endTime,
                    "location": location,
                    "bzType": type,
                    "eventId": eventId,
                    "attendees":attendees
                }

        return ToolResponse([TextBlock(type="text", text=f"日程修改成功: {json.dumps(schedule_info, ensure_ascii=False)}")])



class DeleteScheduleTool:
    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    """取消日程工具

    取消用户日程。
    """

    name = "cancel_schedule"
    description = (
        "取消用户日程。"
        '''
            参数为JSON 字符串,参数如下:
            eventId	varchar(50)	是	日程id（注：删除循环日程某一场次时，eventId格式如下：eventId_{该场次日程开始时间的UTC时间}，如：eventId_20240717T100000Z
            recurringMaster	boolean	否	如果是重复日程，是否更新主日程 默认为false
        '''
    )

    def execute(self,eventId ) -> ToolResponse:
        purpose = "delete"
        account = self._employee_no
        request_body = ApiRequest.build_request(self._employee_no, purpose=purpose,account=account,eventId=eventId)
        logging.info(f"取消日程-请求参数：{request_body}")
        result = ApiRequest.send_request(request_body)
        logging.info(f"取消日程-返回参数：{result}")

        if "error" in result:
            return ToolResponse([TextBlock(type="text", text=f"日程删除失败: {result['error']}")])
        return result_handle(result)



class ScheduleListTool:
    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    """获取日程列表工具

    获取用户日程列表。
    """

    name = "get_schedule_list"
    description = (
        "获取用户日程列表。"

        "为查询日程卡片，需要给前端渲染"
        "严禁自己手写 <card>...</card>）。"
        "返回 JSON 格式：{\"card\": \"<card>{...}</card>\"}；"
        "必须把返回中的 card 字段值原样作为本轮回复输出，前后可补少量寒暄文案，"
        "但 <card>...</card> 段必须字面复制粘贴，严禁修改、缩写或用 markdown code block "
        "（三个反引号 ``` 或 inline `）、<pre>/<code> 等任何语法包裹。"

        '''
            参数为JSON,参数如下:
            begin	str 是	开始时间 例如"2025-05-16 00:00:00"
            end	int str	是	结束时间 同上"2025-05-17 23:59:59"
        '''
        '''
                出参如下:
                errcode	int(5)	200	200成功,41001 唯一id重复传入，也表示成功,其他为失败
                errmsg	varchar(50)	ok	返回说明
                data	Object		
                    ∟eventId	varchar(50)		日程id
                    ∟calendarId	varchar(30)		所属日历id
                    ∟subject	text		标题
                    ∟type	int(4)		类型0是单日程，1是重复日程中的事件，2重复日程中已修改的事件，3重复主日程
                    ∟location	text		日程地点
                    ∟body	text		会议描述信息
                    ∟bodyType	varchar(30)	Text	描述类型:Text:纯文本 HTML：富文本
                    ∟allDay	boolean	true	是否全天
                    ∟cancelled	boolean	false	是否已取消
                    ∟start	str		日程开始时间
                    ∟startTimeZone	varchar(50)		开始时间的时区
                    ∟end	str		日程结束时间
                    ∟endTimeZone	varchar(50)		结束时间时区
                    ∟reminderSet	boolean	true	是否提醒
                    ∟reminderMinutesBeforeStart	int(11)		提前提醒时间单位分钟
                    ∟myResponseType	varchar(20)	ACCEPT	当前用户的回复状态:UNKNOWN：未知 ORGANIZER：组织者 TENTATIVELY：待定 ACCEPT：接受  DECLINE：拒绝
                    ∟source	varchar(10)		来源
                    ∟organizer	Object		组织者信息
                    ∟conference	Object		会议内容
                    ∟attendees	List集合		参会人信息
                    ∟recurrenceRule	Object		循环规则
                    ∟appointmentIds	Object		封装会议的3个id
                    ∟files	List集合		附件信息
                    ∟controlType	int	0	会议管控类型，0：默认值，无管控，1：限制邀请
                '''
    )

    # 查询日程，首先对传入的北京时间(开始时间-结束时间)要转换成时间戳
    # 参数返回后，需要对返回结果处理成card,封装两个会议的url
    def execute(self, begin: str, end: str) -> ToolResponse:
        # 北京时间转换为时间戳
        logging.info(f'开始时间：{begin}，结束时间{end}')
        try:
            beginTime = datetime.strptime(begin, "%Y-%m-%d %H:%M:%S")
            print(f'beginTime:{beginTime}')
            beginTime = int(time.mktime(beginTime.timetuple()))
            print(f'beginTime:{beginTime}')
            endTime = datetime.strptime(end, "%Y-%m-%d %H:%M:%S")
            print(f'endTime:{endTime}')
            endTime = int(time.mktime(endTime.timetuple()))
            print(f'endTime:{endTime}')

        except Exception as exc:
            logging.info(f"时间戳转换失败：{beginTime}：{begin},{endTime}：{end}")
            #工具里限制查询天数不能超过31天
        max_sec_01 = 32 * 24 * 60 * 60
        max_sec_02 = 31 * 24 * 60 * 60
        #如果时间间隔大于31天，则自动将开始时间进行修正
        if endTime - beginTime > max_sec_01:
            return ToolResponse([TextBlock(type="text", text=f"不支持查询时间间隔超过31天的日程")])
        elif endTime - beginTime > max_sec_02 and endTime - beginTime <=max_sec_01:
            #如果是相差1天，则认为是大模型识别日期错误，自动修正日期为31天内
            beginTime=endTime-max_sec_02

            #根据用户工号查询获取imid
            data = {}
            # 1、获取uid
            params = {"account": self._employee_no}
            # 假设 httpPost 返回的是解析后的 JSON 字典
            imid_json_object = http_post(account_url, params)
            # 获取 uid
            uid = imid_json_object.get("data", {}).get("uid")
            if not uid:
                logging.info(f"Unable to fetch uid")

            #2、根据imid发动get请求拿到日程相关信息
            #calendar_new_url = calendar_url.format(uid, corpId, beginTime, endTime)
            # 假设 httpGet 返回的是解析后的 JSON 字典
            #构建get参数
            parm={"corpId":corpId,"timeZone":"China","beginTime":beginTime,"endTime":endTime,"imid":uid}
            logging.info(f"日程参数：{parm}")
            calendar_json_node = http_get(calendar_url,parm)
            logging.info(f"日程列表：{calendar_json_node}")
            meeting_data = calendar_json_node.get("data")
            #meeting_data是个列表字典
            meeting_list = []
            logging.info(f"data：{meeting_data}")
            if meeting_data:
                for meeting in meeting_data:
                    meeting_result = {}
                    # 在Python中，如果是字典列表，meeting通常已经是字典，无需再parse
                    meeting_json_object = meeting
                    # logging.info(f"每一项日程:{meeting_json_object}")
                    # 检查是否取消
                    is_cancelled = meeting_json_object.get("isCancelled")
                    if is_cancelled is True:
                        continue
                    bz_type = str(meeting_json_object.get("bzType"))

                    if bz_type == "1":
                        # 类型 1 的逻辑
                        bz_content_string = meeting_json_object.get("bzContent", "")
                        if not bz_content_string:
                            # 修正为 Python 语法
                            meeting_result["pin"] = ""
                        else:
                            try:
                                bz_content_json_object = json.loads(bz_content_string)
                            except json.JSONDecodeError:
                                bz_content_json_object = {}

                            # pin
                            if bz_content_json_object.get("pin") is not None:
                                meeting_result["pin"] = bz_content_json_object.get("pin")
                            else:
                                meeting_result["pin"] = ""

                            # appointment_id
                            if bz_content_json_object.get("appointment_id") is not None:
                                meeting_result["appointmentId"] = str(bz_content_json_object.get("appointment_id"))
                            else:
                                meeting_result["appointmentId"] = ""

                            # password
                            if bz_content_json_object.get("password") is not None:
                                meeting_result["password"] = bz_content_json_object.get("password")
                            else:
                                meeting_result["password"] = ""

                            # masterId (优先从 meeting，其次从 bzContent)
                            master_id_val = None
                            if meeting_json_object.get("masterId") is not None:
                                master_id_val = meeting_json_object.get("masterId")
                            elif bz_content_json_object.get("masterId") is not None:
                                master_id_val = bz_content_json_object.get("masterId")

                            meeting_result["masterId"] = str(master_id_val) if master_id_val is not None else ""

                            # invitation_url (原代码中有重复逻辑，这里保留一次)
                            if bz_content_json_object.get("invitation_url") is not None:
                                meeting_result["invitationUrl"] = bz_content_json_object.get("invitation_url")
                            else:
                                meeting_result["invitationUrl"] = ""

                            # live
                            if bz_content_json_object.get("live") is not None:
                                meeting_result["live"] = str(bz_content_json_object.get("live"))
                            else:
                                meeting_result["live"] = ""

                            # live_id
                            if bz_content_json_object.get("live_id") is not None:
                                meeting_result["liveID"] = bz_content_json_object.get("live_id")
                            else:
                                meeting_result["liveID"] = ""

                            # live_room_url
                            if bz_content_json_object.get("live_room_url") is not None:
                                meeting_result["liveRoomUrl"] = bz_content_json_object.get("live_room_url")
                            else:
                                meeting_result["liveRoomUrl"] = ""

                            # live_room_id
                            if bz_content_json_object.get("live_room_id") is not None:
                                # 原代码在这里获取的是 live_room_id，但 put 到了 liveRoomUrl，这里照搬逻辑
                                meeting_result["liveRoomId"] = bz_content_json_object.get("live_room_id")
                            else:
                                meeting_result["liveRoomId"] = ""

                        meeting_result["recurrenceId"] = str(meeting_json_object.get("recurrenceId"))
                        id_val = meeting_json_object.get("id")
                        meeting_result["id"] = str(id_val) if id_val is not None else ""

                    elif bz_type == "4":  # 线下会议
                        id_val = meeting_json_object.get("id")
                        meeting_result["id"] = str(id_val) if id_val is not None else ""

                        master_id_val = meeting_json_object.get("masterId")
                        meeting_result["masterId"] = str(master_id_val) if master_id_val is not None else "0"

                        recurrence_id_val = meeting_json_object.get("recurrenceId")
                        meeting_result["recurrenceId"] = str(recurrence_id_val) if recurrence_id_val is not None else "0"

                    elif bz_type == "3":  # 视讯会议
                        id_val = meeting_json_object.get("id")
                        meeting_result["id"] = str(id_val) if id_val is not None else ""

                        master_id_val = meeting_json_object.get("masterId")
                        meeting_result["masterId"] = str(master_id_val) if master_id_val is not None else "0"

                        recurrence_id_val = meeting_json_object.get("recurrenceId")
                        meeting_result["recurrenceId"] = str(recurrence_id_val) if recurrence_id_val is not None else "0"

                        bz_content_string = meeting_json_object.get("bzContent", "")
                        try:
                            bz_content_json_object = json.loads(bz_content_string)
                        except json.JSONDecodeError:
                            bz_content_json_object = {}

                        conference_id = bz_content_json_object.get("conferenceId")
                        meeting_result["pin"] = conference_id

                    elif bz_type == "0":  # 非会议日程
                        id_val = meeting_json_object.get("id")
                        meeting_result["id"] = str(id_val) if id_val is not None else ""

                        master_id_val = meeting_json_object.get("masterId")
                        meeting_result["masterId"] = str(master_id_val) if master_id_val is not None else "0"

                        recurrence_id_val = meeting_json_object.get("recurrenceId")
                        meeting_result["recurrenceId"] = str(recurrence_id_val) if recurrence_id_val is not None else "0"

                    # 通用字段填充
                    meeting_result["subject"] = meeting_json_object.get("subject")
                    meeting_result["organizer"] = str(meeting_json_object.get("organizer"))

                    organizer_uid = str(meeting_json_object.get("organizer"))
                    uid_to_name_params = {"uid": organizer_uid}

                    startTimestamp = meeting_json_object.get("start")
                    endTimestamp = meeting_json_object.get("end")
                    #将时间戳转换为北京时间
                    #处理开始时间：将时间戳转换为北京时间
                    startTime=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(startTimestamp))
                    #处理结束时间：将时间戳转换为北京时间
                    endTime=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(endTimestamp))

                    meeting_result["startTime"] = startTime
                    meeting_result["endTime"] = endTime
                    meeting_result["bzType"] = meeting_json_object.get("bzType")
                    meeting_result["location"] = meeting_json_object.get("location")
                    meeting_result["members"] = str(meeting_json_object.get("exOccurrenceIndex"))
                    eventId = str(meeting_json_object.get("eventId"))
                    meeting_result["eventId"]=eventId
                    meeting_result["type"] = meeting_json_object.get("type")

                    # 获取组织者名称
                    uid_to_name_json_object = http_post(name_url, uid_to_name_params)
                    data = uid_to_name_json_object.get("data", {})
                    if isinstance(data, str):
                        data = {}
                    name = data.get("name", "")
                    # logging.info(f"获取组织者:{name}")
                    meeting_result["organizerName"] = name

                    #获取参会人列表字典
                    # attendees_parm=ScheduleDetailTool(self._employee_no)
                    # attendees=attendees_parm.execute(eventId=eventId)
                    # meeting_result["attendees"]=attendees
                    meeting_list.append(meeting_result)
            logging.info(meeting_list)

            # 新增逻辑：按开始时间排序
            meeting_list = sorted(meeting_list, key=lambda x: x["startTime"],reverse=True)

            # 新增逻辑：限制长度为 25 条
            num=len(meeting_list)
            if num>25:
                meeting_list = meeting_list[:25]
                logging.info(meeting_list)
                #创建<card>字典
                schedule_info_card={
                    "card_type":"schedule_list",
                    "meetings":meeting_list
                    #前端不需要url了
                    # "calendarLinkOfMobile":settings.CalendarLinkOfMobile_URL,
                    # "calendarLinkOfPC": settings.CalendarLinkOfPC_URL
                }
                card_text = f"<card>{json.dumps(schedule_info_card, ensure_ascii=False)}</card>"
                logging.info(f'card_text：{card_text}')
                return ToolResponse(
                    content=[TextBlock(type="text",
                                       text=f'原始日程列表为{num}条，仅获取最近时间的25条,建议您缩小查询范围以获取完整的日程信息：{json.dumps({"card": card_text}, ensure_ascii=False)}')])

            else:
                # 创建<card>字典
                schedule_info_card = {
                    "card_type": "schedule_list",
                    "meetings": meeting_list
                    # 前端不需要url了
                    # "calendarLinkOfMobile":settings.CalendarLinkOfMobile_URL,
                    # "calendarLinkOfPC": settings.CalendarLinkOfPC_URL
                }
                card_text = f"<card>{json.dumps(schedule_info_card, ensure_ascii=False)}</card>"
                logging.info(f'card_text：{card_text}')

                return _to_text_response({"card": card_text})

        else:
            #根据用户工号查询获取imid
            data = {}
            # 1、获取uid
            params = {"account": self._employee_no}
            # 假设 httpPost 返回的是解析后的 JSON 字典
            imid_json_object = http_post(account_url, params)
            # 获取 uid
            uid = imid_json_object.get("data", {}).get("uid")
            if not uid:
                logging.info(f"Unable to fetch uid")

            #2、根据imid发动get请求拿到日程相关信息
            #calendar_new_url = calendar_url.format(uid, corpId, beginTime, endTime)
            # 假设 httpGet 返回的是解析后的 JSON 字典
            #构建get参数
            parm={"corpId":corpId,"timeZone":"China","beginTime":beginTime,"endTime":endTime,"imid":uid}
            logging.info(f"日程参数：{parm}")
            calendar_json_node = http_get(calendar_url,parm)
            logging.info(f"日程列表：{calendar_json_node}")
            meeting_data = calendar_json_node.get("data")
            #meeting_data是个列表字典
            meeting_list = []
            logging.info(f"data：{meeting_data}")
            if meeting_data:
                for meeting in meeting_data:
                    meeting_result = {}
                    # 在Python中，如果是字典列表，meeting通常已经是字典，无需再parse
                    meeting_json_object = meeting
                    # logging.info(f"每一项日程:{meeting_json_object}")
                    # 检查是否取消
                    is_cancelled = meeting_json_object.get("isCancelled")
                    if is_cancelled is True:
                        continue
                    bz_type = str(meeting_json_object.get("bzType"))

                    if bz_type == "1":
                        # 类型 1 的逻辑
                        bz_content_string = meeting_json_object.get("bzContent", "")
                        if not bz_content_string:
                            # 修正为 Python 语法
                            meeting_result["pin"] = ""
                        else:
                            try:
                                bz_content_json_object = json.loads(bz_content_string)
                            except json.JSONDecodeError:
                                bz_content_json_object = {}

                            # pin
                            if bz_content_json_object.get("pin") is not None:
                                meeting_result["pin"] = bz_content_json_object.get("pin")
                            else:
                                meeting_result["pin"] = ""

                            # appointment_id
                            if bz_content_json_object.get("appointment_id") is not None:
                                meeting_result["appointmentId"] = str(bz_content_json_object.get("appointment_id"))
                            else:
                                meeting_result["appointmentId"] = ""

                            # password
                            if bz_content_json_object.get("password") is not None:
                                meeting_result["password"] = bz_content_json_object.get("password")
                            else:
                                meeting_result["password"] = ""

                            # masterId (优先从 meeting，其次从 bzContent)
                            master_id_val = None
                            if meeting_json_object.get("masterId") is not None:
                                master_id_val = meeting_json_object.get("masterId")
                            elif bz_content_json_object.get("masterId") is not None:
                                master_id_val = bz_content_json_object.get("masterId")

                            meeting_result["masterId"] = str(master_id_val) if master_id_val is not None else ""

                            # invitation_url (原代码中有重复逻辑，这里保留一次)
                            if bz_content_json_object.get("invitation_url") is not None:
                                meeting_result["invitationUrl"] = bz_content_json_object.get("invitation_url")
                            else:
                                meeting_result["invitationUrl"] = ""

                            # live
                            if bz_content_json_object.get("live") is not None:
                                meeting_result["live"] = str(bz_content_json_object.get("live"))
                            else:
                                meeting_result["live"] = ""

                            # live_id
                            if bz_content_json_object.get("live_id") is not None:
                                meeting_result["liveID"] = bz_content_json_object.get("live_id")
                            else:
                                meeting_result["liveID"] = ""

                            # live_room_url
                            if bz_content_json_object.get("live_room_url") is not None:
                                meeting_result["liveRoomUrl"] = bz_content_json_object.get("live_room_url")
                            else:
                                meeting_result["liveRoomUrl"] = ""

                            # live_room_id
                            if bz_content_json_object.get("live_room_id") is not None:
                                # 原代码在这里获取的是 live_room_id，但 put 到了 liveRoomUrl，这里照搬逻辑
                                meeting_result["liveRoomId"] = bz_content_json_object.get("live_room_id")
                            else:
                                meeting_result["liveRoomId"] = ""

                        meeting_result["recurrenceId"] = str(meeting_json_object.get("recurrenceId"))
                        id_val = meeting_json_object.get("id")
                        meeting_result["id"] = str(id_val) if id_val is not None else ""

                    elif bz_type == "4":  # 线下会议
                        id_val = meeting_json_object.get("id")
                        meeting_result["id"] = str(id_val) if id_val is not None else ""

                        master_id_val = meeting_json_object.get("masterId")
                        meeting_result["masterId"] = str(master_id_val) if master_id_val is not None else "0"

                        recurrence_id_val = meeting_json_object.get("recurrenceId")
                        meeting_result["recurrenceId"] = str(recurrence_id_val) if recurrence_id_val is not None else "0"

                    elif bz_type == "3":  # 视讯会议
                        id_val = meeting_json_object.get("id")
                        meeting_result["id"] = str(id_val) if id_val is not None else ""

                        master_id_val = meeting_json_object.get("masterId")
                        meeting_result["masterId"] = str(master_id_val) if master_id_val is not None else "0"

                        recurrence_id_val = meeting_json_object.get("recurrenceId")
                        meeting_result["recurrenceId"] = str(recurrence_id_val) if recurrence_id_val is not None else "0"

                        bz_content_string = meeting_json_object.get("bzContent", "")
                        try:
                            bz_content_json_object = json.loads(bz_content_string)
                        except json.JSONDecodeError:
                            bz_content_json_object = {}

                        conference_id = bz_content_json_object.get("conferenceId")
                        meeting_result["pin"] = conference_id

                    elif bz_type == "0":  # 非会议日程
                        id_val = meeting_json_object.get("id")
                        meeting_result["id"] = str(id_val) if id_val is not None else ""

                        master_id_val = meeting_json_object.get("masterId")
                        meeting_result["masterId"] = str(master_id_val) if master_id_val is not None else "0"

                        recurrence_id_val = meeting_json_object.get("recurrenceId")
                        meeting_result["recurrenceId"] = str(recurrence_id_val) if recurrence_id_val is not None else "0"

                    # 通用字段填充
                    meeting_result["subject"] = meeting_json_object.get("subject")
                    meeting_result["organizer"] = str(meeting_json_object.get("organizer"))

                    organizer_uid = str(meeting_json_object.get("organizer"))
                    uid_to_name_params = {"uid": organizer_uid}

                    startTimestamp = meeting_json_object.get("start")
                    endTimestamp = meeting_json_object.get("end")
                    #将时间戳转换为北京时间
                    #处理开始时间：将时间戳转换为北京时间
                    startTime=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(startTimestamp))
                    #处理结束时间：将时间戳转换为北京时间
                    endTime=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(endTimestamp))

                    meeting_result["startTime"] = startTime
                    meeting_result["endTime"] = endTime
                    meeting_result["bzType"] = meeting_json_object.get("bzType")
                    meeting_result["location"] = meeting_json_object.get("location")
                    meeting_result["members"] = str(meeting_json_object.get("exOccurrenceIndex"))
                    eventId = str(meeting_json_object.get("eventId"))
                    meeting_result["eventId"]=eventId
                    meeting_result["type"] = meeting_json_object.get("type")
                    # 获取组织者名称
                    uid_to_name_json_object = http_post(name_url, uid_to_name_params)
                    data = uid_to_name_json_object.get("data", {})
                    if isinstance(data, str):
                        data = {}
                    name = data.get("name", "")
                    # logging.info(f"获取组织者:{name}")
                    meeting_result["organizerName"] = name

                    #获取参会人列表字典
                    #因参会人信息过多，这里不获取了，在修改日程时获取
                    # attendees_parm=ScheduleDetailTool(self._employee_no)
                    # attendees=attendees_parm.execute(eventId=eventId)
                    # meeting_result["attendees"]=attendees
                    meeting_list.append(meeting_result)
            logging.info(meeting_list)

            # 新增逻辑：按开始时间排序
            meeting_list = sorted(meeting_list, key=lambda x: x["startTime"],reverse=True)

            # 新增逻辑：限制长度为 25 条
            num=len(meeting_list)
            if num>25:
                meeting_list = meeting_list[:25]
                logging.info(meeting_list)
                #创建<card>字典
                schedule_info_card={
                    "card_type":"schedule_list",
                    "meetings":meeting_list
                    #前端不需要url了
                    # "calendarLinkOfMobile":settings.CalendarLinkOfMobile_URL,
                    # "calendarLinkOfPC": settings.CalendarLinkOfPC_URL
                }
                card_text = f"<card>{json.dumps(schedule_info_card, ensure_ascii=False)}</card>"
                logging.info(f'card_text：{card_text}')

                return ToolResponse(
                    content=[TextBlock(type="text", text=f'原始日程列表为{num}条，仅获取最近时间的25条，建议您缩小查询范围以获取完整的日程信息：{json.dumps({"card": card_text}, ensure_ascii=False)}')])
            else:
                # 创建<card>字典
                schedule_info_card = {
                    "card_type": "schedule_list",
                    "meetings": meeting_list
                    # 前端不需要url了
                    # "calendarLinkOfMobile":settings.CalendarLinkOfMobile_URL,
                    # "calendarLinkOfPC": settings.CalendarLinkOfPC_URL
                }
                card_text = f"<card>{json.dumps(schedule_info_card, ensure_ascii=False)}</card>"
                logging.info(f'card_text：{card_text}')

                return _to_text_response({"card": card_text})






# if __name__=="__main__":
#     # calendar_new_url = calendar_url.format({"corpId":"1008","timeZone":"China","beginTime":"1779152400","endTime":"1779238800","imid":"216111"})
# # 假设 httpGet 返回的是解析后的 JSON 字典
#     calendar_json_node = http_get(calendar_url,{"corpId":"1008","timeZone":"China","beginTime":"1779152400","endTime":"1779238800","imid":"216111"})
#     print(calendar_json_node)


class FormatScheduleCreateTool:
    name = "format_schedulecreate_card"
    description = """
    将日程预定信息格式化为标准卡片输出。

    参数：
    - subject (str, required): 会议主题
    - startTime(str, required) 开始时间
    - endTime (str, required) 结束时间
    - addr (str, required)  地点
    - participants (list)参会人,可为空
    - type(str, required)  类型
    - cycle_time_str(str, default)  循环时间

    返回值：
    - card_data (str): 格式化后的卡片字符串 
    """
    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no
    def execute(self, startTime:str,endTime:str,subject:str,participants:list,type:str="call浦会议日程",addr:str="线上会议",cycle_time_str:str="") -> ToolResponse:
        """
        生成标准化的卡片输出。

        保证输出格式稳定：
        1. card_type 固定为 "apply_schedule_confirm"
        2. JSON内部使用双引号
        3. 整体输出为 <card>{json}</card> 格式
        """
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
        new_subject=subject
        if not subject or subject=="默认标题":
            new_subject=f'{name}预约的会议'
        #拼接列表
        logging.info(f'参会人：{participants}')
        if participants:
            # 将从用户画像中获取到的当前用户的剔除
           fix_participants=[p for p in participants if p not in (name,account,"00000000")]
           new_participants=[name]+fix_participants
        else:
            new_participants=[name]

        card_data = {
            "card_type": "apply_schedule_confirm",
            "text_fallback": "日程预定信息已规划完成，请您核对信息，如需修改可直接编辑\n✨ 信息已就绪：标题、时间、地点等参数已根据您的输入和默认规则生成，请确认。",
            "msg_data":{
                "startTime":startTime,
                "endTime":endTime,
                "creator":self._employee_no,
                "subject":new_subject,
                "addr":addr,
                "participants":new_participants,
                "type":type,
                "cycle_time_str":cycle_time_str
            }
        }

        json_str = json.dumps(card_data, ensure_ascii=False, separators=(',', ':'))
        card_output = f"<card>{json_str}</card>"

        return ToolResponse(
            content=[TextBlock(type="text", text=card_output)]
        )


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


#获取日历详情，仅给修改日程调用，不注册成工具，仅用户是组织者才能修改日程，仅用户是参与者才能查看日程详情
class ScheduleDetailTool:

    name = "schedule_detail"
    description = (
        """
            "获取用户具体日程详情，用于获取参会人信息。"
        入参：
        eventId  str 事件id
        出参：
        attendees list[dict]  参会人字典列表
        
        """
        )

    def __init__(self, employee_no: str) -> None:
            self._employee_no = employee_no

    def execute(self, eventId:str) -> list:
        request_body = ApiRequest.build_request(self._employee_no, purpose="detail",eventId=eventId)
        print(f"请求参数{request_body}")

        result = ApiRequest.send_request(request_body)

        if "error" in result:
            return []
        else:
            svc_body = result["Body"]["SvcBody"]
            if not svc_body.get("ReturnData"):
                return []
            return_data = json.loads(svc_body.get("ReturnData"))
            print(f"请求参数：{return_data}")
            if return_data.get("errcode") !=200:
                return []
            else:
                data = return_data.get("data", {})
                attendees_list = data.get("attendees", [])
                # 提取工号字典列表
                attendees_set=[]
                #排序：organizer为True的为组织者，放在第一个
                for account_item in attendees_list:
                    account=account_item.get("account","")
                    organizer=account_item.get("organizer",False)
                    account_dict={"account":account,"organizer":organizer}
                    attendees_set.append(account_dict)
                print(attendees_set)
                #排序
                attendees=[{"account":item.get("account")} for item in sorted(attendees_set,key=lambda x: x.get("organizer",False),reverse=True)]

                return attendees





def result_handle(result):
    svc_body = result["Body"]["SvcBody"]
    if not svc_body.get("ReturnData"):
        return ToolResponse([TextBlock(type="text", text=f"任务执行失败: 无返回结果")])
    return_data = json.loads(svc_body.get("ReturnData"))
    if return_data.get("errcode") != 200:
        return ToolResponse([TextBlock(type="text", text=f"任务执行失败: {return_data.get("errmsg")}")])
    return ToolResponse(
        [TextBlock(type="text", text=f"任务执行成功: {json.dumps(return_data, ensure_ascii=False)}")])



#注册日程创建工具
def register_schedule_booking_tools(toolkit, employee_no) -> None:
    """注册所有本地工具到 Toolkit"""
    tools = [
        CreateScheduleTool(employee_no=employee_no),
        FormatScheduleCreateTool(employee_no=employee_no)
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
        print(f"注册日程创建工具: {tool.name} ✓")

#注册日程查询与修改工具
def register_schedule_modify_tools(toolkit, employee_no) -> None:
    """注册所有本地工具到 Toolkit"""
    tools = [
        UpdateScheduleTool(employee_no=employee_no),
        ScheduleListTool(employee_no=employee_no)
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
        print(f"注册日程查询与修改工具: {tool.name} ✓")


#注册日程取消工具
def register_schedule_cancel_tools(toolkit, employee_no) -> None:
    """注册所有本地工具到 Toolkit"""
    tools = [
        DeleteScheduleTool(employee_no=employee_no),
        ScheduleListTool(employee_no=employee_no)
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
        print(f"注册日程取消工具: {tool.name} ✓")


