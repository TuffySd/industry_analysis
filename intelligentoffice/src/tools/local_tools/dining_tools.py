"""
就餐申请相关本地工具

按子意图拆分注册入口：
- register_dining_application_tools  : 晚餐申请发起所需 7 个工具
- register_dining_progress_query_tools: 进度查询所需 1 个工具
- register_dining_approval_tools     : 就餐审批所需 1 个工具（仅待审批列表卡片；审批/拒绝由前端 HTTP API 驱动）
- register_dining_qrcode_tools       : 就餐二维码所需 1 个工具

通过 src.tools.local_tools.registry 的 dining_application / dining_progress_query /
dining_approval / dining_qrcode 四个 key 触发，按命中的 dining 子意图按需挂载。
工具内部直接调用 ESF 网关（参考 docs/ESF就餐交易接口.md）。

本模块集中维护**就餐场景**的 ESF 业务参数（ServiceAdr、ServiceAction、SourceSysId、
SvcBody 字段结构等）；其他 skill/tool 调用不同 ESF 接口时，请在各自模块里维护自己
的业务配置和 SvcBody 构造方式，共享 esf_client.invoke_esf 通用入口。

employee_no 通过闭包注入，工具签名不暴露 u_id / userId / EmployeeNo，
避免 LLM 误把审批人工号当成申请人工号传入。
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional, Union

import requests
from agentscope.message import TextBlock
from agentscope.tool import ToolResponse

from src.app.config import settings
from src.tools.service.esf_client import (
    build_parm,
    extract_rsp_msg,
    invoke_esf,
    parse_inner_list,
)

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# 就餐场景的 ESF 业务参数（与 docs/ESF就餐交易接口.md 保持一致）
# ─────────────────────────────────────────────────────────────────────────────

_DINING_ROUTE: Dict[str, str] = {
    "service_adr": "http://esb.spdbbiz.com:7701/services/S150030018",
    "service_action": "urn:/NewcallRvrsdQry",
    "source_sys_id": "07440001",
    "consumer_id": "07440001",
}


def _build_dining_svc_body(employee_no: str, parm: str) -> Dict[str, Any]:
    return {
        "SrvicName1": "ecard",
        "Parm": parm,
        "IntType": "CALLPU",
        "RuleName": "",
        "EmployeeNo": employee_no,
        "Token1": settings.ESF_TOKEN1,
    }


def _call_dining_esf(employee_no: str, parm: str) -> Dict[str, Any]:
    """对就餐场景固定参数封装，统一传给 invoke_esf。"""
    return invoke_esf(
        svc_body=_build_dining_svc_body(employee_no, parm),
        **_DINING_ROUTE,
    )


# ─────────────────────────────────────────────────────────────────────────────
# 一卡通工作地直连查询 + 默认就餐地点映射
# （与 ESF 转发不同：本接口走 form-urlencoded 直连，与 EMPLOYEE_INFO_URL 同 host）
# ─────────────────────────────────────────────────────────────────────────────

# DINING_DEFAULT_SPOT 配置值形如 "信息园(id=1004)"，运维注释保留 id 后缀；
# 代码层只用 name 部分匹配 ESF 返回的 address_name，所以这里要剥掉后缀。
_SPOT_ID_SUFFIX_PATTERN = re.compile(r"^(.+?)\s*\(id=\d+\)\s*$")


def _get_dining_default_spot_map() -> Dict[str, str]:
    """解析 settings.DINING_DEFAULT_SPOT 为 {city: spot_str} 形态。

    DINING_DEFAULT_SPOT 在 .env 中存原始 JSON 数组（如
    [{"city": "上海", "default_dinning_spot": "信息园(id=1004)"}, ...]），
    解析失败 / 字段缺失 → 返回 {}，让上层走"无映射"降级。
    """
    try:
        items = json.loads(settings.DINING_DEFAULT_SPOT or "[]")
    except (json.JSONDecodeError, TypeError):
        return {}
    if not isinstance(items, list):
        return {}
    return {
        it["city"]: it["default_dinning_spot"]
        for it in items
        if isinstance(it, dict)
        and it.get("city")
        and it.get("default_dinning_spot")
    }


def _get_user_workplace(employee_no: str) -> str:
    """一卡通工作地查询（service=yikatong_queyWorkplace, 直连不走 ESF）。

    返回工作城市字符串（如 "合肥"/"上海"），任何异常/失败/空值 → 返回 ""。
    注意接口契约字段拼写为 work_palce（非 work_place），保留以与后端一致。
    """
    if not employee_no:
        logger.warning("工作地查询跳过: employee_no 为空")
        return ""
    payload = {"service": "yikatong_queyWorkplace"}
    logger.info(
        f"工作地查询开始: employee_no={employee_no}, url={settings.YIKATONG_WORKPLACE_URL}"
    )
    try:
        response = requests.post(
            settings.YIKATONG_WORKPLACE_URL,
            data={
                "jsonBody": json.dumps(payload, ensure_ascii=False),
                "icpsUerId": employee_no,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=15,
        )
        response.raise_for_status()
        result = response.json()
        if result.get("code") == 0:
            data = result.get("data") or {}
            workplace = (data.get("work_palce") or "").strip()
            logger.info(
                f"工作地查询成功: employee_no={employee_no}, workplace={workplace!r}"
            )
            return workplace
        logger.warning(
            f"工作地查询失败: employee_no={employee_no}, "
            f"code={result.get('code')}, msg={result.get('msg')}"
        )
        return ""
    except requests.exceptions.Timeout:
        logger.error(f"工作地查询超时: employee_no={employee_no}")
        return ""
    except requests.exceptions.RequestException as exc:
        logger.error(f"工作地查询请求失败: employee_no={employee_no}, exc={exc}")
        return ""
    except json.JSONDecodeError:
        logger.error(f"工作地查询响应解析失败: employee_no={employee_no}")
        return ""
    except Exception as exc:
        logger.error(f"工作地查询异常: employee_no={employee_no}, exc={exc}")
        return ""


def _extract_spot_name(spot_str: str) -> str:
    """剥掉 DINING_DEFAULT_SPOT 配置值末尾的 (id=…) 后缀，返回纯地名。

    "浦银中心B栋(id=1015)" → "浦银中心B栋"
    "信息园"               → "信息园"
    None/""                → ""
    """
    if not spot_str:
        return ""
    text = spot_str.strip()
    m = _SPOT_ID_SUFFIX_PATTERN.match(text)
    return m.group(1).strip() if m else text


def _resolve_default_address_by_workplace(employee_no: str) -> str:
    """基于用户工作地解析默认就餐地点（用于 raw_address_text 为空时的 fallback）。

    串行：查工作城市 → 查城市映射 → 剥 (id=…) 后缀 → 返回纯地名。
    任何一步失败/为空 → 返回 ""，由调用方落入 _match_address 的"取 addr_list[0]"分支。
    """
    city = _get_user_workplace(employee_no)
    if not city:
        return ""
    spot_str = _get_dining_default_spot_map().get(city, "")
    return _extract_spot_name(spot_str)


# ESF 真实接口会回传辅助 id、状态码、creatTime 等下游用不到的字段，
# 这些字段一路进入 LLM 上下文会稀释注意力、与 SKILL.md 字段契约不一致。
# 这里集中维护"传给 LLM/flow 的最小字段集合"。
_ADDRESS_KEEP_FIELDS: tuple[str, ...] = ("address_id", "address_name")
_AVAILABLE_DATES_KEEP_FIELDS: tuple[str, ...] = ("typename", "state", "ismeal")


def _pick_fields(items: list, keep: tuple[str, ...]) -> list:
    """对 ESF 返回的 list[dict] 做白名单字段裁剪。

    非 dict 元素原样保留，避免吞掉异常结构；只挑存在的 key，缺失字段不补 None，
    免得给 LLM 造成"字段存在但为空"的误导。
    """
    out: list = []
    for item in items:
        if isinstance(item, dict):
            out.append({k: item[k] for k in keep if k in item})
        else:
            out.append(item)
    return out


# ─────────────────────────────────────────────────────────────────────────────
# 业务接口（对应文档中 6 个 key）
# ─────────────────────────────────────────────────────────────────────────────

def _get_dinner_address(employee_no: str) -> list:
    """晚餐申请地址获取（key=getAddress）。返回 list，元素形如 {address_id, address_name}。"""
    parm = build_parm(key="getAddress", content={"u_id": employee_no})
    resp = _call_dining_esf(employee_no, parm)
    raw = parse_inner_list(extract_rsp_msg(resp))
    return _pick_fields(raw, _ADDRESS_KEEP_FIELDS)


def _get_dinner_available_dates(employee_no: str, address_id: str) -> list:
    """根据地址查询晚餐可申请日期（key=SeeFiveDate）。返回 list，元素形如 {typename, state, ismeal}。"""
    parm = build_parm(
        key="SeeFiveDate",
        content={"u_id": employee_no, "address_id": str(address_id)},
    )
    resp = _call_dining_esf(employee_no, parm)
    raw = parse_inner_list(extract_rsp_msg(resp))
    return _pick_fields(raw, _AVAILABLE_DATES_KEEP_FIELDS)


def _strip_approver_name(item: Any) -> Any:
    """从 '工号(姓名)' 中剥离姓名，只保留工号；非字符串原样返回。

    真实 ESF 返回可能是 '12049588(张三)' 也可能是纯 '12049588'，统一取 '(' 之前的部分。
    剥离时机：FSM / LLM 流程中允许带姓名形式以便用户能看到候选审批人的姓名，
    最终生成 dinner_apply_confirm 卡片字段时由 build_apply_confirm_card /
    DinnerBuildApplyConfirmCardTool 调本函数强制剥离，保证卡片字段是纯工号契约。
    函数对纯工号是幂等的。
    """
    if not isinstance(item, str):
        return item
    return item.split("(", 1)[0].strip()


def _check_approval_whitelist(employee_no: str) -> Any:
    """
    审批权限/白名单查询（key=getApprovalauth）。

    文档未覆盖该 key，按 SKILL.md 规范实现：返回的 list 字段为 1 表示有审批权限
    （可跳过审批人查询），0 表示无审批权限（需查默认审批人 + 就餐审批人）。
    """
    parm = build_parm(key="getApprovalauth", content={"userId": employee_no})
    rsp_msg = extract_rsp_msg(_call_dining_esf(employee_no, parm))
    if isinstance(rsp_msg, dict):
        return rsp_msg.get("list")
    return rsp_msg


def _get_default_approval_people(employee_no: str) -> list:
    """获取默认审批人（key=getLastApprovalpeople）。返回 '工号(姓名)' 字符串列表。

    姓名剥离推迟到 dinner_apply_confirm 卡片生成时（见 _strip_approver_name 注释），
    以便 FSM 让用户选审批人时能看到姓名、LLM 看到工具返回也能识别人名。
    """
    parm = build_parm(
        key="getLastApprovalpeople",
        content={"userId": employee_no},
    )
    rsp_msg = extract_rsp_msg(_call_dining_esf(employee_no, parm))
    if isinstance(rsp_msg, dict):
        return list(rsp_msg.get("list") or [])
    return []


def _get_approval_people(employee_no: str) -> list:
    """获取就餐审批人列表（key=getApprovalpeople）。返回 '工号(姓名)' 字符串列表。

    姓名剥离推迟到 dinner_apply_confirm 卡片生成时（见 _strip_approver_name 注释），
    以便 FSM 让用户选审批人时能看到姓名、LLM 看到工具返回也能识别人名。
    """
    parm = build_parm(
        key="getApprovalpeople",
        content={"userId": employee_no, "modifierId": ""},
    )
    rsp_msg = extract_rsp_msg(_call_dining_esf(employee_no, parm))
    if isinstance(rsp_msg, dict):
        return list(rsp_msg.get("list") or [])
    return []


def _get_food_list(
    employee_no: str,
    page_size: int = 5,
    current_page: int = 1,
) -> Dict[str, Any]:
    """查询当前用户的就餐申请进度列表（key=getFoodList）。

    返回 {"item": <总数字符串>, "list": [<已解析的字典>, ...]}；list 内每项含
    time / u_id / name / degree / address_name / t_id / reviewer / time1 / state 字段。
    """
    parm = build_parm(
        key="getFoodListTPS",
        content={
            "u_id": employee_no,
            # "pageSize": str(page_size),
            "pageSize": 5,
            # "currentPage": str(current_page),
            "currentPage": 1,
        },
    )
    rsp_msg = extract_rsp_msg(_call_dining_esf(employee_no, parm))
    items = parse_inner_list(rsp_msg)
    total = ""
    if isinstance(rsp_msg, dict):
        total = rsp_msg.get("item", "") or ""
    return {"item": total, "list": items}


def _get_dinner_pending_list(
    employee_no: str,
    page_size: int = 5,
    current_page: int = 1,
) -> Dict[str, Any]:
    """获取当前用户作为审批人的待审批申请列表（key=getUnCheckedList）。

    返回 {"item": <总记录数字符串>, "list": [<已解析字典>, ...]}；list 内每项含
    id / createrTime / userName / deptName / recordTime / userId / addressName / remark。
    remark：0=晚餐，1=午餐。

    ESF 分页响应约定 RspMsg.item 为总记录数（与 getFoodList 一致），缺失/非数字时为空串。
    """
    parm = build_parm(
        key="getUnCheckedListTPS",
        content={
            "u_id": employee_no,
            "searchText": "",
            "startTime": "",
            "endTime": "",
            # "pageSize": str(page_size),
            # "currentPage": str(current_page),
            "pageSize": 5,
            "currentPage": 1,
        },
    )
    rsp_msg = extract_rsp_msg(_call_dining_esf(employee_no, parm))
    items = parse_inner_list(rsp_msg)
    total = ""
    if isinstance(rsp_msg, dict):
        total = rsp_msg.get("item", "") or ""
    return {"item": total, "list": items}


_APPROVE_ITEM_MESSAGES: Dict[str, str] = {
    "1": "审批同意成功",
    "2": "审批时间已过",
    "3": "部门剩余额度不足",
    "5": "部门未配置额度",
    "0": "审批失败",
    "4": "请稍后重试",
}


def _approve_dinner(
    employee_no: str, data: List[str]
) -> Dict[str, Any]:
    """审批同意（key=checkAgree）。data 为申请 id 列表。

    返回 {"item": <原始 item>, "message": <可读文案>}。
    `extract_rsp_msg` 会把缺失/空 RspMsg 规范化成 `{}`；只有当 RspMsg 真的包含 `item`
    字段时，才能按文档中的状态码翻译，避免把空响应当成"未知"以外的成功语义。
    """
    parm = build_parm(
        key="checkAgree",
        content={"userId": employee_no, "data": [str(d) for d in data]},
    )
    rsp_msg = extract_rsp_msg(_call_dining_esf(employee_no, parm))
    if not isinstance(rsp_msg, dict) or "item" not in rsp_msg:
        return {"item": None, "message": "审批同意失败：未收到有效响应"}
    item = rsp_msg["item"]
    item_key = "" if item is None else str(item)
    message = _APPROVE_ITEM_MESSAGES.get(item_key, f"未知审批结果(item={item_key})")
    return {"item": item, "message": message}


def _reject_dinner(
    employee_no: str, data: List[str]
) -> Dict[str, Any]:
    """审批拒绝（key=checkRefuse）。data 为申请 id 列表。

    文档约定 RspMsg.item == null 表示成功；但 `extract_rsp_msg` 会把缺失/空 RspMsg
    规范化成 `{}`，`{}.get("item")` 也会得到 None，会把"接口空响应"误报成"拒绝成功"。
    所以**先校验 RspMsg 是否真的包含 `item` 字段**，再判 None。
    """
    parm = build_parm(
        key="checkRefuse",
        content={"userId": employee_no, "data": [str(d) for d in data]},
    )
    rsp_msg = extract_rsp_msg(_call_dining_esf(employee_no, parm))
    if not isinstance(rsp_msg, dict) or "item" not in rsp_msg:
        return {"item": None, "message": "审批拒绝失败：未收到有效响应"}
    item = rsp_msg["item"]
    if item is None:
        return {"item": None, "message": "审批拒绝成功"}
    return {"item": item, "message": f"审批拒绝失败(item={item})"}


def _apply_dinner(
    employee_no: str,
    typedata: List[str],
    address_id: str,
    userid: str,
) -> list:
    """
    提交晚餐申请（key=addfood）。

    typedata 是日期字符串列表（如 ["2026-05-08", "2026-05-09"]），与 address_id /
    userid 一并放入 content，对齐 ESF 实际请求格式：
        {"key":"addfood","content":{"u_id":..,"typedata":[..],"address_id":..,"userid":..}}
    （docs/ESF就餐交易接口.md 里的样例将这三个字段放在 content 平级，与真实接口不符，
    以本函数为准。）

    返回 list，文档约定 ["0"] 表示申请成功。
    """
    parm = build_parm(
        key="addfood",
        content={
            "u_id": employee_no,
            "typedata": [str(d) for d in typedata],
            "address_id": str(address_id),
            "userid": str(userid),
        },
    )
    rsp_msg = extract_rsp_msg(_call_dining_esf(employee_no, parm))
    if isinstance(rsp_msg, dict):
        return rsp_msg.get("list") or []
    return []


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


# ── 审批列表卡片构造 ────────────────────────────────────────────────────────
# 字段集合与 `dinner_apply_progress` 卡片对齐(card_type / current_page /
# page_size / total / items),是与前端约定的契约,禁止重命名。

_REMARK_MEAL_MAP: Dict[str, str] = {"0": "晚餐", "1": "午餐"}

_APPROVAL_ITEM_FIELDS = (
    "id",
    "userName",
    "deptName",
    "createrTime",
    "addressName",
)


def _coerce_int(v: Any) -> int:
    """把 ESF 返回的 total(可能是 "23" / 23 / "" / None / "abc")安全转为非负整数。"""
    if v is None:
        return 0
    if isinstance(v, bool):
        return 0
    if isinstance(v, int):
        return v if v >= 0 else 0
    if isinstance(v, float):
        return int(v) if v >= 0 else 0
    s = str(v).strip()
    if not s:
        return 0
    try:
        n = int(s)
    except ValueError:
        return 0
    return n if n >= 0 else 0


def _normalize_approval_item(item: Dict[str, Any]) -> Dict[str, str]:
    """裁剪到对前端公开的字段集合,并把 remark→mealType。"""
    out: Dict[str, str] = {}
    for key in _APPROVAL_ITEM_FIELDS:
        val = item.get(key)
        out[key] = "" if val is None else str(val)
    remark = item.get("remark")
    remark_key = "" if remark is None else str(remark)
    out["mealType"] = _REMARK_MEAL_MAP.get(remark_key, "")
    return out


def build_approval_list_card(
    items_raw: List[Dict[str, Any]],
    *,
    current_page: int = 1,
    page_size: int = 5,
    total: Union[int, str, None] = 0,
) -> str:
    """生成 `<card>{card_type:approval_list,...}</card>` 字符串。"""
    total_int = _coerce_int(total)
    page_size_int = page_size if isinstance(page_size, int) and page_size > 0 else 0

    items: List[Dict[str, str]] = []
    for raw in items_raw or []:
        if not isinstance(raw, dict):
            continue
        items.append(_normalize_approval_item(raw))

    payload: Dict[str, Any] = {
        "card_type": "approval_list",
        # "current_page": int(current_page) if isinstance(current_page, int) else 1,
        # "page_size": page_size_int or 0,
        "current_page": 1,
        "page_size": 5,
        "total": total_int,
        "items": items,
    }
    return f"<card>{json.dumps(payload, ensure_ascii=False)}</card>"


class DinnerGetFoodListTool:
    """查询就餐申请进度列表工具（ESF key=getFoodList）。"""

    name = "get_food_list"
    description = (
        "就餐申请-查询当前用户的就餐申请进度列表（无副作用，可重复调用）。"
        "可选参数：page_size（单页条数，默认 5）、current_page（当前页码，默认 1）。"
        "用户号已由系统自动注入，不要传 u_id / EmployeeNo。"
        "返回 JSON 格式：{\"item\": \"<总记录数字符串>\", \"list\": ["
        "{\"time\": \"2026-04-29\", \"u_id\": \"12055262\", \"name\": \"周测试\", "
        "\"degree\": \"2\", \"address_name\": \"外滩\", \"t_id\": \"12049588\", "
        "\"reviewer\": \"高测试\", \"time1\": \"2026-04-29\", \"state\": \"0\"}, ...]}。"
        "字段含义：time=就餐时间，name=就餐人，address_name=就餐地点，reviewer=审批人，"
        "time1=审批日期；degree=申请进度（1=通过审核 / 2=审核中 / 3=审核失败 / 4=申请超时 / "
        "5=未消费）；state=就餐类型（0=晚餐 / 1=非工作日午餐）。"
        "调用时机：用户询问\"我的就餐申请进度/审核状态/申请记录/查申请\"等问题时调用。"
        '大模型接收此工具结果后，**必须**以<card>{"card_type": "dinner_apply_progress", "current_page": 1, "page_size": 5, "total": 55, "items": [{"time": "2026-04-29", "name": "周测试", "address_name": "外滩", "mealType": "晚餐", "degreeText": "审核中", "reviewer": "高测试", "time1": "2026-04-29"}]}</card>形式输出,**不能**以markdown格式输出'

    )

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    def execute(self, page_size: int = 5, current_page: int = 1, **kwargs) -> ToolResponse:
        try:
            return _to_text_response(
                _get_food_list(
                    self._employee_no,
                    # page_size=int(page_size),
                    # current_page=int(current_page),
                    page_size=5,
                    current_page=1,
                )
            )
        except Exception as exc:
            return _error_response(f"就餐申请进度查询失败: {exc}")


# ─────────────────────────────────────────────────────────────────────────────
# 单次产卡(prepare_dinner_apply_card)所需的内部组装 helper
# ─────────────────────────────────────────────────────────────────────────────

_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")

def _normalize_address_name(s: str) -> str:
    """地址名称归一化：去空格、统一大小写、统一楼栋表达"""
    s = str(s or "").strip()
    s = s.upper()
    s = re.sub(r"\s+", "", s)

    # 常见楼栋表达统一
    s = s.replace("幢", "栋")
    s = s.replace("楼", "栋")
    s = s.replace("座", "栋")

    # 可按你的数据继续补充
    s = s.replace("－", "-")
    s = s.replace("—", "-")
    s = s.replace("（", "(").replace("）", ")")

    return s


def _is_subsequence(short: str, long: str) -> bool:
    """判断 short 是否按顺序出现在 long 中，允许中间插字"""
    it = iter(long)
    return all(ch in it for ch in short)


def _match_address(addr_list: List[Dict[str, str]], raw_address_text: str) -> str:
    """根据用户原文中的地点表达，在 addr_list 中匹配出默认 address_id。

    匹配规则：完全相等 > 双向 in > 子序列匹配。
    多命中取首个命中项；无命中或 raw_address_text 为空时取 addr_list[0]。
    """
    raw = _normalize_address_name(raw_address_text)

    if not raw:
        return str(addr_list[0]["address_id"])

    # 1. 完全相等
    for a in addr_list:
        name = _normalize_address_name(a.get("address_name"))
        if name == raw:
            return str(a["address_id"])

    # 2. 双向包含
    for a in addr_list:
        name = _normalize_address_name(a.get("address_name"))
        if not name:
            continue

        if raw in name or name in raw:
            return str(a["address_id"])

    # 3. 子序列匹配：例如 浦银A栋 -> 浦银中心A栋
    for a in addr_list:
        name = _normalize_address_name(a.get("address_name"))
        if not name:
            continue

        if len(raw) >= 4 and _is_subsequence(raw, name):
            return str(a["address_id"])

    return str(addr_list[0]["address_id"])

# def _match_address(addr_list: List[Dict[str, str]], raw_address_text: str) -> str:
#     """根据用户原文中的地点表达,在 addr_list 中匹配出默认 address_id。
#
#     匹配规则:完全相等 > 双向 in;不做 address_id 子串匹配。
#     多命中取首个命中项;无命中或 raw_address_text 为空时取 addr_list[0]。
#     """
#     raw = (raw_address_text or "").strip()
#     if not raw:
#         return str(addr_list[0]["address_id"])
#     for a in addr_list:
#         if str(a.get("address_name") or "") == raw:
#             return str(a["address_id"])
#     for a in addr_list:
#         name = str(a.get("address_name") or "")
#         if not name:
#             continue
#         if raw in name or name in raw:
#             return str(a["address_id"])
#     return str(addr_list[0]["address_id"])


def _build_address_array(
    addr_list: List[Dict[str, str]], default_addr_id: str
) -> List[Dict[str, str]]:
    """遍历 addr_list,把 default_addr_id 项标 selected="1",其它 selected="0"。"""
    out: List[Dict[str, str]] = []
    for a in addr_list:
        aid = str(a.get("address_id") or "")
        if not aid:
            continue
        out.append(
            {
                "address_id": aid,
                "address_name": str(a.get("address_name") or ""),
                "selected": "1" if aid == default_addr_id else "0",
            }
        )
    return out


def _compute_dates(
    dates_list: List[Dict[str, Any]], raw_date_list: List[str]
) -> List[Dict[str, str]]:
    """把 ESF 窗口映射成 [{date,ismeal,selected}] 列表;按 raw_date_list 决定 selected。

    selected 规则:
    - raw_date_list 命中窗口中 ismeal="1" 的项 → 标 selected="1"(支持多日)
    - raw_date_list 全部未命中 / 命中但 ismeal="0" → 取窗口第一个 ismeal="1" 项
    - raw_date_list 为空 → 取窗口第一个 ismeal="1" 项
    """
    normalized: List[Dict[str, str]] = []
    for d in dates_list:
        if not isinstance(d, dict):
            continue
        date_str = str(d.get("typename") or "").strip()
        if not _DATE_PATTERN.match(date_str):
            continue
        raw_ismeal = d.get("ismeal")
        if isinstance(raw_ismeal, bool):
            ismeal = "1" if raw_ismeal else "0"
        else:
            ismeal = "1" if str(raw_ismeal).strip().lower() == "true" else "0"
        normalized.append({"date": date_str, "ismeal": ismeal, "selected": "0"})
    if not normalized:
        return []
    raw_set = {
        s.strip()
        for s in (raw_date_list or [])
        if isinstance(s, str) and _DATE_PATTERN.match(s.strip())
    }
    hit_any = False
    if raw_set:
        for item in normalized:
            if item["date"] in raw_set and item["ismeal"] == "1":
                item["selected"] = "1"
                hit_any = True
    if not hit_any:
        for item in normalized:
            if item["ismeal"] == "1":
                item["selected"] = "1"
                break
    return normalized


def _parse_whitelist_flag(raw: Any) -> Optional[int]:
    """把 _check_approval_whitelist 返回归一化为 0 / 1 / None。

    支持 bool / int / "0" / "1" / "true" / "false" / list[首项] 多种形态。
    空列表视为 0(不在白名单),非法形态返回 None。
    """
    if isinstance(raw, list):
        if not raw:
            return 0
        raw = raw[0]
    if raw is None:
        return None
    if isinstance(raw, bool):
        return 1 if raw else 0
    if isinstance(raw, int):
        if raw == 1:
            return 1
        if raw == 0:
            return 0
        return None
    s = str(raw).strip().lower()
    if s in {"1", "true", "yes"}:
        return 1
    if s in {"0", "false", "no", ""}:
        return 0
    return None


def _compute_reviewer(
    default_raw: List[Any], candidates_raw: List[Any]
) -> Optional[List[Dict[str, str]]]:
    """归一化默认审批人 + 候选,组装 reviewer 数组(包含全部候选,按工号去重)。

    返回 None 表示候选为空(调用方应输出"未查询到可用的就餐审批人")。
    """

    def _normalize_item(item: Any) -> Optional[str]:
        if not isinstance(item, str):
            return None
        s = item.strip()
        return s if s else None

    def _extract_emp_no(s: str) -> str:
        return s.split("(", 1)[0].strip()

    default_emp_no: Optional[str] = None
    if isinstance(default_raw, list):
        for d in default_raw:
            norm = _normalize_item(d)
            if norm:
                default_emp_no = _extract_emp_no(norm)
                break

    candidates_normalized: List[str] = []
    seen_emp_nos: set = set()
    if isinstance(candidates_raw, list):
        for c in candidates_raw:
            norm = _normalize_item(c)
            if not norm:
                continue
            emp_no = _extract_emp_no(norm)
            if not emp_no or emp_no in seen_emp_nos:
                continue
            seen_emp_nos.add(emp_no)
            candidates_normalized.append(norm)

    if not candidates_normalized:
        return None

    if default_emp_no and default_emp_no in seen_emp_nos:
        default_id = default_emp_no
    else:
        default_id = _extract_emp_no(candidates_normalized[0])

    out: List[Dict[str, str]] = []
    for c in candidates_normalized:
        emp_no = _extract_emp_no(c)
        out.append({"default": "1" if emp_no == default_id else "0", "info": c})
    return out


class DinnerPrepareApplyCardTool:
    """晚餐申请-单次产卡工具(整合地点/日期/审批查询,代替原 6 个独立工具)。

    一次工具调用内完成:
    1) get_dinner_address → 按 raw_address_text 匹配默认地点
    2) get_dinner_available_dates(default_addr) → 与 raw_date_list 交集 → selected
    3) check_approval_whitelist → flag
    4) flag=0 时再调 get_default_approval_people + get_approval_people → 组装 reviewer
    5) 拼装 dinner_apply_confirm 卡片字符串返回
    """

    name = "prepare_dinner_apply_card"
    description = (
        "晚餐申请-按用户原文一次性完成地点查询、可申请日期查询、审批权限校验、审批人查询,"
        "并产出 dinner_apply_confirm 卡片字符串(代替原来的 6 个独立工具,大幅减少 LLM 推理轮数)。"
        "必传参数(两个,无值传空):"
        "raw_address_text(字符串,用户原文里的就餐地点表达,如 '浦银中心C栋'/'上海外滩';"
        "用户未明确地点则传空字符串 ''。工具内部按完全相等/双向 in 在地点列表中匹配,"
        "未命中或多命中取首项作默认);"
        "raw_date_list(数组,用户原文里的日期表达,**必须已归一化为 YYYY-MM-DD 字符串列表**,"
        "如 ['2026-05-21','2026-05-22'];用户未明确日期则传空数组 [];"
        "**禁止**塞 '今天'/'明天'/'本周' 等中文相对表达;'本周/下周/明后天' 等范围表达"
        "必须先按 SKILL.md 的相对日期归一化规则展开后再传入。"
        "工具内部已处理 ESF 的 15:30 截止规则:15:30 之后当日 ismeal=0,默认自动跳到次日,"
        "LLM 不需要也不应该自己做时间判断)。"
        "返回 JSON 格式:{\"card\":\"<card>{...}</card>\"};必须把返回中的 card 字段值"
        "严禁修改/缩写/用 markdown code block(三个反引号)或 <pre>/<code> 包裹。"
        "调用时机:识别到晚餐申请意图、并已通过非工作日午餐二次校验后,作为单轮回复的唯一工具调用;"
        "调用成功并输出卡片后立即结束本轮,严禁同轮再调本工具或任何其它工具。"
        "用户提交申请由前端在卡片'提交'按钮上通过独立 HTTP 接口驱动,LLM 不参与提交动作。"
    )

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    def execute(
        self,
        raw_address_text: str,
        raw_date_list: list,
        **kwargs,
    ) -> ToolResponse:
        try:
            addr_list = _get_dinner_address(self._employee_no)
        except Exception as exc:
            return _error_response(f"晚餐申请地址查询失败: {exc}")
        if not addr_list:
            return _error_response("晚餐申请地址查询返回空列表")

        # 用户未指定地点时，按工作地映射默认就餐点；映射失败则保持空串，
        # _match_address 会回退到 addr_list[0]（与改动前等价）。
        if not (raw_address_text or "").strip():
            raw_address_text = _resolve_default_address_by_workplace(self._employee_no)
        default_addr_id = _match_address(addr_list, raw_address_text or "")

        try:
            dates_list = _get_dinner_available_dates(self._employee_no, default_addr_id)
        except Exception as exc:
            return _error_response(f"晚餐可申请日期查询失败: {exc}")
        date_input = raw_date_list if isinstance(raw_date_list, list) else []
        appli_date_array = _compute_dates(dates_list or [], date_input)
        if not appli_date_array or not any(
            d["selected"] == "1" for d in appli_date_array
        ):
            return _error_response("近 7 天无可申请晚餐窗口,请稍后再试")

        try:
            flag = _parse_whitelist_flag(_check_approval_whitelist(self._employee_no))
        except Exception as exc:
            return _error_response(f"审批权限校验失败: {exc}")
        if flag is None:
            return _error_response("审批权限校验返回异常,请稍后重试")
        if flag == 1:
            reviewer: List[Dict[str, str]] = []
        else:
            try:
                default_raw = _get_default_approval_people(self._employee_no)
                candidates_raw = _get_approval_people(self._employee_no)
            except Exception as exc:
                return _error_response(f"审批人查询失败: {exc}")
            computed = _compute_reviewer(default_raw or [], candidates_raw or [])
            if computed is None:
                return _error_response("未查询到可用的就餐审批人,请联系管理员")
            reviewer = computed

        address_array = _build_address_array(addr_list, default_addr_id)
        payload: Dict[str, Any] = {
            "card_type": "dinner_apply_confirm",
            "user_id": self._employee_no,
            "address": address_array,
            "appli_date": appli_date_array,
            "reviewer": reviewer,
        }
        card_text = f"<card>{json.dumps(payload, ensure_ascii=False)}</card>"
        return _to_text_response({"card": card_text})


class DinnerApplyTool:
    """提交晚餐申请工具（ESF key=addfood）。

    本工具是唯一有"副作用"的就餐工具：实际向 ESF 提交申请。
    必须在用户确认 dinner_apply_confirm 卡片之后才能调用，不要主动提交。
    """

    name = "apply_dinner"
    description = (
        "晚餐申请-提交晚餐申请（**有副作用**：会真实写入 ESF 系统，不可撤销）。"
        "🔴 **调用前置条件（缺一不可，违反必须拒绝调用此工具）**："
        "(1) 对话历史中助手上一轮已经输出过 <card>{\"card_type\": \"dinner_apply_confirm\", ...}</card>；"
        "(2) 当前轮用户输入显式表达确认意图，例如包含：'确认' / '确定' / '提交' / '同意' / "
        "'没问题' / 'OK' / '好的，提交吧' 等明确同意词。"
        "如果用户输入只是表达申请意图（如'我要申请晚餐'/'申请明天的晚餐'），或表达修改意图"
        "（如'换审批人'/'改到后天'），**禁止**调用此工具，应继续走查询流程或重新生成 dinner_apply_confirm 卡片。"
        "必传参数："
        "typedata（数组，申请日期列表，如 [\"2026-05-08\", \"2026-05-09\"]）；"
        "address_id（字符串，已选地点 id）；"
        "userid（字符串，已选审批人工号）。"
        "用户号已由系统自动注入，不要传 u_id / EmployeeNo。"
        "返回 JSON 格式：{\"list\": [\"0\"]}，list 中为 \"0\" 表示申请成功。"
    )

    def __init__(
        self,
        employee_no: str,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> None:
        self._employee_no = employee_no
        self._user_id = user_id
        self._session_id = session_id

    async def execute(
        self,
        typedata: list,
        address_id: str,
        userid: str,
        **kwargs,
    ) -> ToolResponse:
        try:
            result = _apply_dinner(
                self._employee_no,
                typedata=typedata,
                address_id=str(address_id),
                userid=str(userid),
            )
            return _to_text_response({"list": result})
        except Exception as exc:
            return _error_response(f"晚餐申请提交失败: {exc}")


class DinnerGetPendingListTool:
    """获取待审批就餐申请列表工具（ESF key=getUnCheckedList）。

    工具内部固定查询前 5条记录，直接生成 `<card>{card_type:approval_list,...}</card>` 卡片
    字符串返回。翻页 / 同意 / 拒绝由前端在卡片上通过独立 HTTP 接口完成，**不再走 Agent**。
    """

    name = "get_dinner_pending_list"
    description = (
        "就餐申请审批-查询当前用户作为审批人的待审批申请前 5 条记录（无入参、无副作用）。"
        "用户号已由系统自动注入，不要传 u_id / EmployeeNo / page_size / current_page 等任何参数。"
        "返回 JSON 格式：{\"card\": \"<card>{card_type:approval_list,...}</card>\"}；"
        "拿到返回后，把 card 字段**原样输出**到回答中，然后**立即结束本轮**，"
        "不要再调用任何工具、不要追加自然语言解释。"
        "卡片中的翻页 / 同意 / 拒绝按钮由前端通过独立 HTTP 接口直接完成，**不会再回到 Agent**。"
        "调用时机：用户表达\"审批就餐 / 看待审批申请 / 待审批列表\"等审批意图时调用一次。"
    )

    _PAGE_SIZE = 5
    _CURRENT_PAGE = 1

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    def execute(self, **kwargs) -> ToolResponse:
        try:
            result = _get_dinner_pending_list(
                self._employee_no,
                page_size=self._PAGE_SIZE,
                current_page=self._CURRENT_PAGE,
            )
            card_str = build_approval_list_card(
                result.get("list") or [],
                current_page=self._CURRENT_PAGE,
                page_size=self._PAGE_SIZE,
                total=result.get("item"),
            )
            return _to_text_response({"card": card_str})
        except Exception as exc:
            return _error_response(f"待审批就餐申请查询失败: {exc}")


class DinnerGetQrcodeTool:
    """获取就餐二维码 H5 地址工具（本地常量，不调 ESF）。"""

    name = "get_dining_qrcode_url"
    description = (
        "就餐二维码-返回当前部署环境对应的就餐二维码 H5 地址（用户点开后在 H5 页面展示二维码扫码就餐）。"
        "无业务参数。"
        "返回 JSON 格式：{\"url\": \"https://...\"}。"
        "调用时机：用户表达\"打开就餐二维码 / 刷码就餐 / 给我就餐码\"等意图时调用。"
        '大模型接收此工具结果后，**必须**以<card>{"card_type": "dinner_qrcode", "url": "..."}</card>形式输出,**不能**以markdown格式输出'
    )

    def execute(self, **kwargs) -> ToolResponse:
        try:
            url = settings.DINING_QRCODE_URL
            if not url:
                return _error_response(
                    "就餐二维码地址未配置（DINING_QRCODE_URL 为空），请联系管理员"
                )
            return _to_text_response({"url": url})
        except Exception as exc:
            return _error_response(f"就餐二维码地址查询失败: {exc}")


# ─────────────────────────────────────────────────────────────────────────────
# 注册入口
# ─────────────────────────────────────────────────────────────────────────────

def _register(toolkit, tools) -> None:
    """统一注册入口：把多个工具实例挂到 Toolkit。"""
    for tool in tools:
        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
        print(f"   🍱 注册就餐申请工具: {tool.name} ✓")


def register_dining_application_tools(
    toolkit,
    employee_no: str,
    user_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> None:
    """晚餐申请发起:1 个 LLM 工具(prepare_dinner_apply_card 预填)。

    提交动作不再注册为 LLM 工具,改由前端在用户点击卡片"提交"按钮时通过独立 HTTP
    接口直接驱动(与 dining_approval 的 approve/reject 路径一致),避免 LLM 凭自然
    语言关键词("确认/提交/同意"等)误触发真实 ESF 写入。`DinnerApplyTool` 和
    `_apply_dinner` 私有函数保留供 HTTP route 调用。

    Args:
        toolkit: AgentScope Toolkit 实例
        employee_no: 当前登录用户工号(ESF u_id),来自 users.username;
                     **不是** 内部 UUID(users.id)。通过闭包注入到工具实例。
        user_id: 当前请求的 users.id(DB 主键 / UUID),暂未使用,保留入参以兼容签名。
        session_id: 当前会话 id,暂未使用,保留入参以兼容签名。
    """
    _register(toolkit, (
        DinnerPrepareApplyCardTool(employee_no=employee_no),
    ))
    _ = (user_id, session_id)


def register_dining_progress_query_tools(toolkit, employee_no: str) -> None:
    """就餐申请进度查询：1 个工具。"""
    _register(toolkit, (DinnerGetFoodListTool(employee_no=employee_no),))


def register_dining_approval_tools(toolkit, employee_no: str) -> None:
    """就餐审批：1 个工具（待审批列表卡片）。

    审批同意 / 拒绝 / 翻页由前端在卡片上通过独立 HTTP 接口直接驱动，不再注册到 Agent。
    `_approve_dinner` / `_reject_dinner` / `_get_dinner_pending_list` 私有方法保留供 HTTP 路由调用。
    """
    _register(toolkit, (DinnerGetPendingListTool(employee_no=employee_no),))


def register_dining_qrcode_tools(toolkit) -> None:
    """就餐二维码：1 个工具（无 employee_no 依赖）。"""
    _register(toolkit, (DinnerGetQrcodeTool(),))
