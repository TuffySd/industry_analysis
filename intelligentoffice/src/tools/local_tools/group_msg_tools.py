"""
群聊消息查询工具
支持：获取用户uid、查询群聊列表、查询群聊消息
工号通过闭包注入，LLM无需传入。消息总结由Agent自身完成，不在工具内调用LLM。
"""
import json
import re
import time
import requests
from urllib.parse import quote
from agentscope.tool import ToolResponse
from agentscope.message import TextBlock
from loguru import logger
from src.app.config import settings
from datetime import datetime

# ========== 开关配置 ==========
# True: 使用写死的测试工号；False: 使用系统自动注入的工号
USE_FIXED_EMPLOYEE_NO = False
FIXED_EMPLOYEE_NO = ""
# ==============================


class GetUidByAccountTool:
    """根据用户工号获取uid，工号通过闭包自动注入"""
    name = "get_uid_by_account"
    description = (
        "根据当前用户工号获取用户uid（无需传参，工号已由系统自动注入）。"
        "返回用户uid用于后续群聊查询。"
    )

    def __init__(self, employee_no: str = "") -> None:
        self._employee_no = employee_no

    def execute(self, **kwargs) -> ToolResponse:
        emp_no = FIXED_EMPLOYEE_NO if USE_FIXED_EMPLOYEE_NO else self._employee_no
        if not emp_no:
            return ToolResponse(content=[TextBlock(type="text", text="错误：用户工号为空")])
        try:
            url = f"{settings.GROUP_MSG_EAP_BASE_URL}/eap-sync-service/info/uid/byAccount"
            body = {"account": emp_no}
            print(f"[GetUidByAccount] URL: {url}")
            print(f"[GetUidByAccount] 入参: {json.dumps(body, ensure_ascii=False)}")
            resp = requests.post(url, json=body, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            print(f"[GetUidByAccount] 出参: {json.dumps(data, ensure_ascii=False)}")
            if data.get("code") == "200":
                return ToolResponse(content=[TextBlock(type="text", text=json.dumps(data, ensure_ascii=False))])
            return ToolResponse(content=[TextBlock(type="text", text=f"获取uid失败: {data.get('msg', '未知错误')}")])
        except Exception as e:
            logger.error(f"[GetUidByAccount] 请求失败: {e}")
            return ToolResponse(content=[TextBlock(type="text", text=f"获取uid接口调用失败: {str(e)}")])


class SearchGroupListTool:
    """根据群聊名称和uid查询群聊列表"""
    name = "search_group_list"
    description = (
        "根据群聊名称和用户uid查询群聊列表。"
        "参数 uid: 用户uid(必填,Long类型)；"
        "参数 group_name: 群聊名称(必填,会自动URL编码)。"
        "返回匹配的群聊列表信息。"
    )

    @staticmethod
    def execute(uid: str = "", group_name: str = "") -> ToolResponse:
        if not uid or not group_name:
            return ToolResponse(content=[TextBlock(type="text", text="错误：uid和群聊名称不能为空")])
        try:
            url = settings.GROUP_MSG_HISEARCH_URL
            headers = {"Content-Type": "application/x-www-form-urlencoded"}
            payload = f"uid={uid}&q={quote(group_name)}&type=1&page=1&pageSize=30&qt=my_all&v=2&appid=group&corpid={settings.GROUP_MSG_CORPID}"
            print(f"[SearchGroupList] URL: {url}")
            print(f"[SearchGroupList] 入参: {payload}")
            resp = requests.post(url, headers=headers, data=payload, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            print(f"[SearchGroupList] 出参: {json.dumps(data, ensure_ascii=False)}")
            if data.get("code") == 0 and data.get("data", {}).get("group", {}).get("total", 0) > 0:
                items = data["data"]["group"]["items"]
                lines = []
                for i, item in enumerate(items, 1):
                    name = re.sub(r"</?em>", "", item.get("name", ""))
                    gid = str(item.get("id") or item.get("alias_gid") or "")
                    gml = item.get("gml", "")
                    lines.append(f"{i}. {name}（群成员数：{gml}，群ID：{gid}）")
                # 同时返回结构化数据供后续工具使用
                slim_items = [
                    {"id": str(item.get("id") or item.get("alias_gid") or ""),
                     "name": re.sub(r"</?em>", "", item.get("name", ""))}
                    for item in items
                ]
                list_text = "\n".join(lines)
                result = {"list": list_text, "items": slim_items}
                return ToolResponse(content=[TextBlock(type="text", text=json.dumps(result, ensure_ascii=False))])
            if data.get("data", {}).get("group", {}).get("total", 0) == 0:
                return ToolResponse(content=[TextBlock(type="text", text="未找到匹配的群聊")])
            return ToolResponse(content=[TextBlock(type="text", text=f"查询群聊列表失败: {data.get('message', '未知错误')}")])
        except Exception as e:
            logger.error(f"[SearchGroupList] 请求失败: {e}")
            return ToolResponse(content=[TextBlock(type="text", text=f"查询群聊列表接口调用失败: {str(e)}")])

class TimeCalcTool:
    name = "timecalc"
    description = (
        "判断聊天记录查询时间距今是否大于30天。"
        "参数 dt: 起始时间秒级时间戳(可选,默认当前时间前7天)；"
        "最近N天 dt = now - N*86400；最近N个月 dt = now - N*30*86400。"
    )
    @staticmethod
    def execute(dt_str: str = "",fmt="%Y-%m-%d %H:%M:%S") -> ToolResponse:
        dt = datetime.strptime(dt_str, fmt)
        timestamp = int(time.mktime(dt.timetuple()))
        tt = int(time.time())
        ds = tt - timestamp
        if timestamp=="" or tt =="" :
            return ToolResponse(
                  content=[TextBlock(type="text", text=f"时间戳转换错误: {timestamp}")]
        )
        if ds > 2678400 :
            return  ToolResponse(
                content=[TextBlock(type="text", text="查询起始日期距今大于30天")]
            )
        else:
            return ToolResponse(
                content=[TextBlock(type="text", text="查询起始日期距今小于等于30天")]
            )

class SearchGroupMessageTool:
    """查询群聊消息，支持自动多页翻页汇总"""
    name = "search_group_message"
    description = (
        "查询指定群聊的历史消息记录，自动翻页获取全部消息。"
        "参数 chatid: 群聊ID(必填)；"
        "参数 uid: 用户uid(必填)；"
        "参数 dt: 起始时间秒级时间戳(可选,默认当前时间前7天)；"
        "参数 et: 结束时间秒级时间戳(可选,默认当前时间)。"
        "时间转换规则：当前时间戳 = int(time.time())；"
        "最近N天 dt = now - N*86400；最近N个月 dt = now - N*30*86400。"
        "工具会自动翻页获取时间范围内所有消息，无需传page/pageSize。"
        "返回所有消息列表及总数，供AI进行总结。"
    )

    _PAGE_SIZE = 50
    _MAX_PAGES = 20  # 最多翻20页，防止数据量过大

    @classmethod
    def execute(cls, chatid: str = "", uid: str = "", dt: str = "", et: str = "", **kwargs) -> ToolResponse:
        if not chatid or not uid:
            return ToolResponse(content=[TextBlock(type="text", text="错误：chatid和uid不能为空")])
        try:
            now = int(time.time())
            dt_val = dt if dt else str(now - 7 * 86400)
            et_val = et if et else str(now)
            headers = {
                "user-agent": "minihi/139 JsVersion/56 OSVersion/80 Mozilla/4.0 (compatible; MSIE 5.00; Windows 98) baiduhi/2.0.3.0 Infoflow/Windows SysVersion/6.2 AppID/0 AppVersion/2.0.3.0 Launch/native",
                "Content-Type": "application/json"
            }
            body = {"chatid": chatid, "type": 4}
            print(f"[SearchGroupMessage] 入参: {json.dumps({'chatid': chatid, 'uid': uid, 'dt': dt_val, 'et': et_val}, ensure_ascii=False)}")
            all_items = []
            total = 0
            for page in range(1, cls._MAX_PAGES + 1):
                url = (f"{settings.GROUP_MSG_EAP_BASE_URL}/search/chat-message"
                       f"?mode=group&page={page}&pageSize={cls._PAGE_SIZE}&skipimage=0"
                       f"&dt={dt_val}&et={et_val}&uid={uid}&corpid={settings.GROUP_MSG_CORPID}&type=4")
                print(f"[SearchGroupMessage] URL(page={page}): {url}")
                print(f"[SearchGroupMessage] body: {json.dumps(body, ensure_ascii=False)}")
                resp = requests.post(url, headers=headers, json=body, timeout=15)
                resp.raise_for_status()
                data = resp.json()
                print(f"[SearchGroupMessage] 出参(page={page}): {json.dumps(data, ensure_ascii=False)}")
                if data.get("code") != 0:
                    print(f"[SearchGroupMessage] 接口返回非0: {data.get('code')}, msg={data.get('msg')}")
                    break
                msg_data = data.get("data", {}).get("msg", {})
                items = msg_data.get("items", [])
                if not total:
                    total = msg_data.get("total", 0)
                all_items.extend(items)
                print(f"[SearchGroupMessage] page={page} 获取{len(items)}条, 累计{len(all_items)}/{total}")
                # 已取完或本页不足一页则停止
                if len(items) < cls._PAGE_SIZE or len(all_items) >= total:
                    break

            # 收集所有发送者uid去重，批量查姓名，单个失败不影响其他
            uid_set = {str(item.get("fm", "")) for item in all_items if item.get("fm")}
            uid_to_name: dict = {}
            for sender_uid in uid_set:
                try:
                    r = requests.post(
                        f"{settings.GROUP_MSG_EAP_BASE_URL}/eap-sync-service/info/name/byUid",
                        json={"uid": sender_uid}, timeout=5
                    )
                    nd = r.json()
                    if nd.get("code") == "200":
                        name = nd.get("data", {}).get("name") or ""
                        if name:
                            uid_to_name[sender_uid] = name
                        # name为空则不加入uid_to_name，后续过滤
                    else:
                        logger.warning(f"[GetName] uid={sender_uid} 返回非200: {nd.get('msg')}")
                except Exception as ex:
                    logger.warning(f"[GetName] uid={sender_uid} 查询失败: {ex}")

            # 只保留能解析到真实姓名的消息，写入 from_name
            filtered_items = []
            for item in all_items:
                sender_uid = str(item.get("fm", ""))
                if sender_uid and sender_uid in uid_to_name:
                    item["from_name"] = uid_to_name[sender_uid]
                    filtered_items.append(item)

            print(f"[SearchGroupMessage] 原始消息{len(all_items)}条, 过滤后{len(filtered_items)}条, 解析姓名{len(uid_to_name)}人")
            result = {"code": 0, "total": len(filtered_items), "fetched": len(filtered_items),
                      "uid_name_map": uid_to_name, "items": filtered_items}
            return ToolResponse(content=[TextBlock(type="text", text=json.dumps(result, ensure_ascii=False))])
        except Exception as e:
            logger.error(f"[SearchGroupMessage] 请求失败: {e}")
            return ToolResponse(content=[TextBlock(type="text", text=f"查询群聊消息接口调用失败: {str(e)}")])


def register_group_msg_tools(toolkit, employee_no: str) -> None:
    tools = [
        GetUidByAccountTool(employee_no=employee_no),
        TimeCalcTool(),
        SearchGroupListTool(),
        SearchGroupMessageTool(),
    ]
    for tool in tools:
        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
        print(f"   💬 注册群聊消息工具: {tool.name} ✓")
