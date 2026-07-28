"""
组织信息查询工具

支持三类查询：
- dept_member_count: 查询部门人数（精确匹配 → 模糊匹配 → CSV+LLM兜底）
- team_count: 统计团队数量（从 CSV 加载数据）
- system_count: 系统数量查询（ESF接口）

外部接口统一返回格式：
    {"code": 200|400|500, "message": "...", "data": ...}
    200=成功（含未查到），400=接口失败，500=参数错误
    未查到时 data 返回 null、0 或 []
"""

from __future__ import annotations

import csv
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

import requests
from agentscope.message import TextBlock
from agentscope.tool import ToolResponse

from src.app.config import settings
from src.tools.service.esf_client import invoke_esf

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# 机构所属系统查询场景的 ESF 业务参数（与 docs/ESF就餐交易接口.md 保持一致）
# ─────────────────────────────────────────────────────────────────────────────

_SYSTEM_QUERY_ROUTE: Dict[str, str] = {
    "service_adr": settings.SYSTEM_QUERY_API,
    "service_action": settings.SYSTEM_QUERY_SERVICE_ACTION,
    "source_sys_id": settings.SYSTEM_QUERY_SOURCE_ID,
    "consumer_id": settings.SYSTEM_QUERY_CONSUMER_ID,
}

_TEAM_CSV_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "skills",
    "org_info_query",
    "data",
    "tech_dept_teams.csv",
)

_DEPT_CSV_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "skills",
    "org_info_query",
    "data",
    "departments.csv",
)

_STLK_TP_MAP: Dict[str, Dict[str, str]] = {
    "head": {"name": "浦发银行总行", "type": "总行"}, 
    "branch": {"name": "浦发银行分行", "type": "分行"}, 
    "credit": {"name": "总行信用卡中心", "type": "子公司"}, 
    "finance": {"name": "浦发理财", "type": "子公司"}, 
    "interFinance": {"name": "浦银国际", "type": "子公司"}, 
    "trust": {"name": "上海信托", "type": "子公司"}, 
    "rent": {"name": "浦银金租", "type": "子公司"}, 
}

_USE_MOCK = os.getenv("ORG_INFO_USE_MOCK", "true").lower() == "false"
_MAX_CONFIRM_CANDIDATES = 5     
_TECH_DEPT_NAME = "总行科技发展部"
_HEAD_BRANCH = "总行"
_UNSUPPORTED_COUNT_MESSAGE = "目前仅支持总、分行的一级部门员工人数查询，请检查您输入的部门名称"
_UNSUPPORTED_TEAM_MESSAGE = "目前仅支持总行科技发展部及其下属二级部/处/中心的团队查询，其他部门暂不支持"
_UNSUPPORTED_SYSTEM_MESSAGE = "目前系统数量查询功能仅支持总行、分行、总行信用卡中心、浦发理财、浦银国际、上海信托及浦银金租等特定机构类型。其它部门或子公司的查询需求请等待数据更新"


def _query_employee_info_by_accounts(accounts: List[str]) -> List[Dict[str, Any]]:
    """根据工号列表批量查询员工信息
    
    Args:
        accounts: 工号列表，如 ["12053251", "12053253"]
        
    Returns:
        员工信息列表
    """
    if not accounts:
        return []
    
    payload = {
        "service": "queryEmployeeInfo",
        "account": accounts,
    }
    
    try:
        response = requests.post(
            settings.EMPLOYEE_INFO_URL,
            data={"jsonBody": json.dumps(payload, ensure_ascii=False)},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=50,
        )
        response.raise_for_status()
        result = response.json()
        
        if result.get("code") == 0:
            data = result.get("data", {})
            items = data.get("items", [])
            return items
        else:
            logger.warning(f"员工信息批量查询失败: accounts={accounts}, msg={result.get('msg')}")
            return []
            
    except requests.exceptions.Timeout:
        logger.error(f"员工信息批量查询超时: accounts={accounts}")
        return []
    except requests.exceptions.RequestException as exc:
        logger.error(f"员工信息批量查询请求失败: accounts={accounts}, exc={exc}")
        return []
    except json.JSONDecodeError:
        logger.error(f"员工信息批量查询响应解析失败: accounts={accounts}")
        return []
    except Exception as exc:
        logger.error(f"员工信息批量查询异常: accounts={accounts}, exc={exc}")
        return []


def _api_success(resp: Dict[str, Any]) -> bool:
    """外部组织接口只把 code=SUCCESS 视为成功。"""
    return str(resp.get("code", "")).upper() == "SUCCESS"


def _api_error_response(resp: Dict[str, Any], default_message: str) -> ToolResponse:
    return _error_response(400, resp.get("message") or default_message)


def _call_llm(prompt: str) -> str:
    """同步调用 LLM，返回文本；无配置时抛出异常，由调用方兜底。"""
    api_key = settings.CLASSIFER_MODEL_API_KEY or settings.DASHSCOPE_API_KEY
    base_url = settings.CLASSIFER_MODEL_BASE_URL or settings.DASHSCOPE_BASE_URL
    model = settings.CLASSIFER_MODEL_MODEL or settings.DASHSCOPE_MODEL
    if not api_key or not base_url or not model:
        raise RuntimeError("LLM 配置不完整")

    resp = requests.post(
        f"{base_url.rstrip('/')}/chat/completions",
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "max_tokens": 512,
            "enable_thinking": False,
        },
        headers={
            "Authorization": f"{api_key}",
            "Content-Type": "application/json"
        },
        timeout=20,
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    match = re.search(r"\{.*\}", content, re.DOTALL)
    return match.group(0) if match else content


def _json_from_llm(prompt: str) -> Dict[str, Any]:
    return json.loads(_call_llm(prompt))


def _to_optional_bool(value: Any) -> Optional[bool]:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "y"}:
            return True
        if normalized in {"false", "0", "no", "n"}:
            return False
    return bool(value)


# ── Mock 实现（本地调试用，ORG_INFO_USE_MOCK=true 时生效）──────────────


def _mock_exact_match_dept(dept_name: str) -> Dict[str, Any]:
    mapping: Dict[str, str] = {
        "总行科技发展部": "DEPT_001",
        "总行办公室": "DEPT_002",
    }
    dept_id = mapping.get(dept_name)
    if dept_id:
        return {
            "code": "SUCCESS",
            "message": "查询成功",
            "data": {"deptId": dept_id, "deptName": dept_name},
        }
    return {"code": "SUCCESS", "message": "未查询到匹配的一级部门", "data": None}


def _mock_fuzzy_match_dept(dept_name: str) -> Dict[str, Any]:
    if "科技" in dept_name:
        return {
            "code": "SUCCESS",
            "message": "查询成功",
            "data": [
                {"deptId": "DEPT_001", "deptName": "总行科技发展部"},
                {"deptId": "DEPT_003", "deptName": "总行信息科技部"},
            ],
        }
    if "办公" in dept_name:
        return {
            "code": "SUCCESS",
            "message": "查询成功",
            "data": [{"deptId": "DEPT_002", "deptName": "总行办公室"}],
        }
    if "总行" in dept_name:
        return {
            "code": "SUCCESS",
            "message": "查询成功",
            "data": [
                {"deptId": "DEPT_001", "deptName": "总行科技发展部"},
                {"deptId": "DEPT_002", "deptName": "总行办公室"},
            ],
        }
    return {"code": "SUCCESS", "message": "未查询到匹配的一级部门", "data": []}


def _mock_query_member_count(dept_id: str) -> Dict[str, Any]:
    counts: Dict[str, int] = {"DEPT_001": 350, "DEPT_002": 120, "DEPT_003": 180}
    count = counts.get(dept_id)
    if count is not None:
        return {
            "code": "SUCCESS",
            "message": "查询成功",
            "data": {"deptId": dept_id, "memberCount": count},
        }
    return {
        "code": "SUCCESS",
        "message": "未查询到该一级部门的人数信息",
        "data": {"deptId": dept_id, "memberCount": 0},
    }


# ── 真实接口调用（ORG_INFO_USE_MOCK=false 时生效）─────────────────────


def _real_exact_match_dept(dept_name: str) -> Dict[str, Any]:
    """接口 2：一级部门名称精确匹配部门 ID。

    POST {base}/deptId/byDeptName?deptName={deptName}
    返回 {"code": "SUCCESS", "data": {"deptId": "...", "deptName": "..."}} 或
         {"code": "SUCCESS", "data": null}
    """
    url = f"{settings.ORG_INFO_API_BASE_URL}/deptId/byDeptName"
    try:
        resp = requests.post(url, params={"deptName": dept_name}, timeout=30)
        resp.raise_for_status()
        return resp.json()
    except requests.exceptions.Timeout:
        logger.error(f"精确匹配接口超时: dept_name={dept_name}")
        return {"code": 400, "message": "接口超时", "data": None}
    except Exception as exc:
        logger.error(f"精确匹配接口异常: dept_name={dept_name}, exc={exc}")
        return {"code": 400, "message": f"接口调用失败: {exc}", "data": None}


def _real_fuzzy_match_dept(dept_name: str) -> Dict[str, Any]:
    """接口 3：一级部门名称模糊匹配部门 ID。

    GET {base}/deptIdAndDeptName/byDeptName?deptName={deptName}
    返回 {"code": "SUCCESS", "data": [{...}, ...]} 或 {"code": "SUCCESS", "data": []}
    """
    url = f"{settings.ORG_INFO_API_BASE_URL}/deptIdAndDeptName/byDeptNameMH"
    try:
        resp = requests.get(url, params={"deptName": dept_name}, timeout=30)
        resp.raise_for_status()
        return resp.json()
    except requests.exceptions.Timeout:
        logger.error(f"模糊匹配接口超时: dept_name={dept_name}")
        return {"code": 400, "message": "接口超时", "data": []}
    except Exception as exc:
        logger.error(f"模糊匹配接口异常: dept_name={dept_name}, exc={exc}")
        return {"code": 400, "message": f"接口调用失败: {exc}", "data": []}


def _real_query_member_count(dept_id: str) -> Dict[str, Any]:
    """接口 4：一级部门 ID 查询成员数量。

    GET {base}/count/byDeptId?deptId={deptId}
    返回 {"code": "SUCCESS", "data": {"deptId": "...", "memberCount": N}} 或
         {"code": "SUCCESS", "data": {"deptId": "...", "memberCount": 0}}
    """
    url = f"{settings.ORG_INFO_API_BASE_URL}/count/byDeptId"
    try:
        resp = requests.get(url, params={"deptId": dept_id}, timeout=30)
        resp.raise_for_status()
        return resp.json()
    except requests.exceptions.Timeout:
        logger.error(f"成员数量接口超时: dept_id={dept_id}")
        return {"code": 400, "message": "接口超时", "data": None}
    except Exception as exc:
        logger.error(f"成员数量接口异常: dept_id={dept_id}, exc={exc}")
        return {"code": 400, "message": f"接口调用失败: {exc}", "data": None}


# ── 分发层：根据 ORG_INFO_USE_MOCK 选择 mock 或真实接口 ────────────────


def exact_match_dept(dept_name: str) -> Dict[str, Any]:
    if _USE_MOCK:
        return _mock_exact_match_dept(dept_name)
    return _real_exact_match_dept(dept_name)


def fuzzy_match_dept(dept_name: str) -> Dict[str, Any]:
    if _USE_MOCK:
        return _mock_fuzzy_match_dept(dept_name)
    return _real_fuzzy_match_dept(dept_name)


def query_member_count(dept_id: str) -> Dict[str, Any]:
    if _USE_MOCK:
        return _mock_query_member_count(dept_id)
    return _real_query_member_count(dept_id)


# ── Helpers ────────────────────────────────────────────────────────────


def _text_response(payload: Dict[str, Any]) -> ToolResponse:
    return ToolResponse(
        content=[TextBlock(type="text", text=json.dumps(payload, ensure_ascii=False))]
    )


def _error_response(code: int, msg: str) -> ToolResponse:
    return _text_response({"code": code, "message": msg, "data": None})


# ── Main tool ──────────────────────────────────────────────────────────


class OrgInfoQueryTool:
    """组织信息查询工具。

    employee_no 通过闭包注入，不出现在工具签名中。
    """

    name = "org_info_query"
    description = (
        "组织信息查询工具。"
        "支持查询部门人数(dept_member_count)、"
        "团队数量(team_count)、"
        "系统数量(system_count)。"
        "参数 query_type 指定查询类型，"
        "query_text 传用户原问题，dept_name 指定已确认部门名称（可选），"
        "branch 指定分行（可选），"
        "dept_id 指定已确认部门 ID（可选），"
        "include_teams 指定团队查询是否返回团队列表（可选）。"
    )

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no
        self._team_csv_cache: Optional[List[Dict[str, str]]] = None
        self._dept_csv_cache: Optional[List[Dict[str, str]]] = None

    def _load_team_csv(self) -> List[Dict[str, str]]:
        if self._team_csv_cache is not None:
            return self._team_csv_cache
        rows: List[Dict[str, str]] = []
        try:
            with open(_TEAM_CSV_PATH, encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    rows.append(dict(row))
        except FileNotFoundError:
            logger.warning(f"团队 CSV 文件不存在: {_TEAM_CSV_PATH}")
        except Exception as exc:
            logger.error(f"团队 CSV 加载失败: {exc}")
        self._team_csv_cache = rows
        return rows

    def _load_dept_csv(self) -> List[Dict[str, str]]:
        if self._dept_csv_cache is not None:
            return self._dept_csv_cache
        rows: List[Dict[str, str]] = []
        try:
            with open(_DEPT_CSV_PATH, encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    dept_id = str(row.get("dept_id", "")).strip()
                    name = str(row.get("name", "")).strip()
                    if not dept_id or not name:
                        continue
                    branch = str(row.get("branch", "")).strip() or "总行"
                    level = str(row.get("level", "")).strip() or "1"
                    rows.append({"dept_id": dept_id, "name": name, "branch": branch, "level": level})
        except FileNotFoundError:
            logger.warning(f"部门 CSV 文件不存在: {_DEPT_CSV_PATH}")
        except Exception as exc:
            logger.error(f"部门 CSV 加载失败: {exc}")
        self._dept_csv_cache = rows
        return rows

    def _current_user_dept_name(self) -> str:
        emp_info = _query_employee_info_by_accounts([self._employee_no])

        if not emp_info:
            return ""

        depts = emp_info[0].get("depts", [])
        if not depts:
            return ""

        dept_name = str(depts[0].get("deptName", "")).strip()    
        if "-" in dept_name:
            return dept_name.split("-", 1)[0].strip()
        else:
            return dept_name

    def _llm_pick_candidates(
        self, query_text: str, input_dept_name: str, rows: List[Dict[str, str]]
    ) -> List[Dict[str, Any]]:
        """让 LLM 从已按分行筛选的部门列表中选出最接近的 1-5 个。"""
        if not rows:
            return []
        candidates = [
            {"deptId": r["dept_id"], "deptName": r["name"], "branch": r.get("branch", "")}
            for r in rows
        ]
        prompt = (
            "你是部门名称匹配助手，从候选部门列表中选出与用户输入最相关的部门。"
            "1. 只能使用候选列表中的 deptId 和 deptName，不能编造。"
            "2. 检查用户输入与候选项之间的相似度，如相似度较低，无需强行匹配；最多返回5个相关部门。"
            '3. 输入格式：严格限制仅输出 JSON：{"candidates":[{"deptId":"","deptName":""}]}\n\n'
            f"用户输入：{input_dept_name}\n"
            f"候选部门：{json.dumps(candidates, ensure_ascii=False)}"
        )
        try:
            data = _json_from_llm(prompt)
            candidates = data.get("candidates") if isinstance(data, dict) else None
            if not isinstance(candidates, list):
                return []
            valid_ids = {c["deptId"] for c in candidates}
            result: List[Dict[str, Any]] = []
            for item in candidates:
                dept_id = item.get("deptId")
                dept_name = item.get("deptName")
                if dept_id in valid_ids:
                    result.append({"deptId": dept_id, "deptName": dept_name})
            return result[:_MAX_CONFIRM_CANDIDATES]
        except Exception as exc:
            logger.warning(f"LLM 候选筛选失败: {exc}")
            return []

    def _query_count_by_candidate(
        self,
        candidate: Dict[str, Any],
        *,
        closest_match: bool = False,
    ) -> ToolResponse:
        dept_id = candidate["deptId"]
        count_resp = query_member_count(dept_id)
        ret_code = str(count_resp.get("code", "")).upper()
        data = count_resp.get("data") or {}
        dept_name = candidate.get("deptName", "")
        member_count = data.get("memberCount", 0)

        msg_prefix = f"您查询的部门为“{dept_name}”，" if closest_match else ""
        if ret_code != "SUCCESS":
            if ret_code == "NOT FOUND":
                message = f"{msg_prefix}接口暂不提供该数据，请检查您输入的部门名称"
                return _text_response(
                    {
                        "code": 200,
                        "message": message,
                        "data": {
                            "dept_name": dept_name,
                            "dept_id": "",
                            "member_count": 0,
                        },
                    })
            else:
                message = f"{msg_prefix}因接口错误，未能返回该部门数据，请稍后再试"
                return _api_error_response(count_resp, message)

        message = f"{msg_prefix}查询成功，该部门人数为：{member_count}"
        return _text_response(
            {
                "code": 200,
                "message": message,
                "data": {
                    "dept_name": dept_name,
                    "dept_id": dept_id,
                    "member_count": member_count,
                },
            }
        )

    def _confirm_response(
        self,
        candidates: List[Dict[str, Any]],
        message: str = "请确认要查询的部门",
    ) -> ToolResponse:
        return _text_response(
            {
                "code": 200,
                "message": message,
                "data": {
                    "candidates": candidates[:_MAX_CONFIRM_CANDIDATES],
                    "need_confirm": True,
                },
            }
        )

    def _resolve_candidate_count(
        self,
        candidates: List[Dict[str, Any]],
    ) -> Optional[ToolResponse]:
        if not candidates:
            return None
        if len(candidates) == 1:
            return self._query_count_by_candidate(candidates[0], closest_match=True)
        return self._confirm_response(candidates)

    # ── dept_member_count ────────────────────────────────────────────

    def _handle_dept_member_count(
        self,
        dept_name: str = "",
        branch: str = "",
        dept_id: str = "",
        query_text: str = "",
    ) -> ToolResponse:
        try:
            # 1. 已确认 dept_id
            if dept_id and dept_id.strip():
                logger.info(f"部门人数查询（追问确认）- dept_name: {dept_name}, branch: {branch}, dept_id: {dept_id}")
                if not dept_name.strip():
                    return _error_response(500, "确认部门时必须传入候选部门的标准名称")
                return self._query_count_by_candidate(
                    {"deptId": dept_id.strip(), "deptName": dept_name.strip()}
                )

            branch = branch.strip() or _HEAD_BRANCH
            dept_name = dept_name.strip()

            # 2. 获取部门名称
            if not dept_name:
                return _text_response(
                    {
                        "code": 400,
                        "message": _UNSUPPORTED_COUNT_MESSAGE,
                        "data": None,
                    }
                )

            if dept_name == "me":
                # 查当前用户部门;
                current_dept = self._current_user_dept_name()
                if not current_dept:
                    return _text_response(
                        {
                            "code": 200,
                            "message": "未找到当前用户部门，请指定部门名称",
                            "data": None,
                        }
                    )
                source_text = current_dept
                if "-" in source_text:
                    branch = source_text.split("-", 1)[0] or _HEAD_BRANCH
            else:
                # # dept_name 不为空 → 拼接传入部门，模板：“总行xx部”或“分行-xx部”
                if "-" not in dept_name and _HEAD_BRANCH not in dept_name:
                    source_text = f"{branch}{dept_name}" if branch == _HEAD_BRANCH else f"{branch}-{dept_name}"
                else:
                    source_text = dept_name

            # 3. 精确匹配
            exact = exact_match_dept(source_text)
            if not _api_success(exact):
                logger.warning(f"部门人数查询（精确匹配接口） - dept_name：{source_text}, branch：{branch}，接口查询失败, response: {exact}")
            else: 
                exact_data = exact.get("data")
                if exact_data:
                    return self._query_count_by_candidate(
                        {
                            "deptId": exact_data["deptId"],
                            "deptName": exact_data.get("deptName", source_text),
                        }
                    )

            # 4. 模糊匹配
            fuzzy = fuzzy_match_dept(source_text)
            if not _api_success(fuzzy):
                logger.warning(f"部门人数查询（模糊匹配接口）- dept_name：{source_text}, bracnh：{branch}，接口查询失败, response: {fuzzy}")
            else:
                logger.info(f"部门人数查询（模糊匹配接口）- dept_name：{source_text}, branch：{branch}，接口查询成功, response: {fuzzy}")
                candidates = fuzzy.get("data") or []
                candidate_response = self._resolve_candidate_count(candidates)
                if candidate_response is not None:
                    return candidate_response

            # 5. CSV 筛选 + LLM 兜底
            rows = self._load_dept_csv()
            branch_rows = [r for r in rows if r.get("branch") == branch and r.get("level") == "1"] if branch else rows
            if not branch_rows:
                branch_rows = rows
            logger.info(f"部门人数查询（LLM兜底）- dept_name：{source_text}, branch：{branch}，候选部门数：{len(branch_rows)}")
            if query_text:
                llm_candidates = self._llm_pick_candidates(query_text, source_text, branch_rows)
                candidate_response = self._resolve_candidate_count(llm_candidates)
                if candidate_response is not None:
                    return candidate_response

            # 未找到
            return _text_response(
                {
                    "code": 400,
                    "message": _UNSUPPORTED_COUNT_MESSAGE,
                    "data": None,
                }
            )

        except Exception as exc:
            logger.error(f"dept_member_count 查询异常: {exc}")
            return _error_response(400, f"查询失败: {exc}")

    # ── team_count ────────────────────────────────────────────────────

    def _handle_team_count(
        self,
        *,
        dept_name: str = "",
        include_teams: Optional[bool] = None,
    ) -> ToolResponse:
        try:
            rows = self._load_team_csv()
            if not rows:
                return _error_response(400, "团队数据未加载")

            dept_name = dept_name.strip() or _TECH_DEPT_NAME

            col_group = "sub_dept"
            col_team = "team"
            if dept_name == _TECH_DEPT_NAME:
                filtered_rows = rows
            else:
                filtered_rows = [
                    r for r in rows if r.get(col_group, "").strip() == dept_name
                ]

                if not filtered_rows:
                    return _error_response(400, _UNSUPPORTED_TEAM_MESSAGE)

            pairs = {
                (r.get(col_group, "").strip(), r.get(col_team, "").strip())
                for r in filtered_rows
                if r.get(col_group) and r.get(col_team)
            }
            teams = sorted({team for _, team in pairs if team})

            if _TECH_DEPT_NAME not in dept_name:
                dept_name = f"{_TECH_DEPT_NAME}-{dept_name}"

            data: Dict[str, Any] = {
                "dept_name": dept_name,
                "branch": _HEAD_BRANCH,
                "team_count": len(teams),
            }
            if include_teams:
                data["teams"] = teams

            return _text_response(
                {
                    "code": 200,
                    "message": "查询成功",
                    "data": data,
                }
            )

        except Exception as exc:
            logger.error(f"team_count 查询异常: {exc}")
            return _error_response(400, f"查询失败: {exc}")

    # ── system_count ─────────────────────────────────────────────────

    def _query_system_count_batch(
            self,
            stlk_tp_list: List[str],
            summary_org_type: str,
            summary_org_name: str,
        ) -> ToolResponse:
            """批量查询多个机构类型并汇总。"""
            breakdown: List[Dict[str, Any]] = []
            total = 0
            for tp in stlk_tp_list:
                result = self._call_sys_info_intf_qry(tp)
                if result.get("code") != 200:
                    return _text_response(result)
                info = _STLK_TP_MAP[tp]
                count = result["data"]["system_count"]
                breakdown.append(
                    {
                        "org_name": info["name"],
                        "org_type": info["type"],
                        "system_count": count,
                    }
                )
                total += count
            return _text_response(
                {
                    "code": 200,
                    "message": "查询成功",
                    "data": {
                        "org_type": summary_org_type,
                        "org_name": summary_org_name,
                        "system_count": total,
                        "breakdown": breakdown,
                    },
                }
            )

    def _handle_system_count(
        self,
        stlk_tp: str = "",
        query_text: str = ""
    ) -> ToolResponse:
        try:
            # 规范化并校验 stlk_tp
            stlk_tp_raw = (stlk_tp or "").strip().lower()
            if not stlk_tp_raw:
                # 尝试从 query_text 推断（兜底）
                if any(kw in (query_text or "") for kw in ("我行", "浦发", "浦发银行", "全行")):
                    tlk_tp_raw = "total"
                elif "子公司" in (query_text or "") or "下属公司" in (query_text or ""):
                    stlk_tp_raw = "subcompany"
                elif "总行" in (query_text or ""):
                    stlk_tp_raw = "head"
                elif "分行" in (query_text or ""):
                    stlk_tp_raw = "branch"
                elif "信用卡" in (query_text or ""):
                    stlk_tp_raw = "credit"
                elif "理财" in (query_text or ""):
                    stlk_tp_raw = "finance"
                elif "浦银国际" in (query_text or ""):
                    stlk_tp_raw = "interFinance"
                elif "信托" in (query_text or ""):
                    stlk_tp_raw = "trust"
                elif "金租" in (query_text or ""):
                    stlk_tp_raw = "rent"
                else:
                    stlk_tp_raw = "not_support"

            # 全行
            if stlk_tp_raw == "total":
                return self._query_system_count_batch(
                    ["head", "branch", "credit", "finance", "interFinance", "trust", "rent"],
                    summary_org_type="全行",
                    summary_org_name="浦发银行"
                )

            # 全部子公司
            if stlk_tp_raw == "subcompany":
                return self._query_system_count_batch(
                    ["credit", "finance", "interFinance", "trust", "rent"],
                    summary_org_type="子公司",
                    summary_org_name="浦发银行子公司"
                )

            # 单项查询
            if stlk_tp_raw not in _STLK_TP_MAP:
                return _text_response(
                    {
                        "code": 400,
                        "message": _UNSUPPORTED_SYSTEM_MESSAGE,
                        "data": None,
                    }
                )

            result = self._call_sys_info_intf_qry(stlk_tp_raw)
            if result.get("code") != 200:
                return _text_response(result)

            info = _STLK_TP_MAP[stlk_tp_raw]
            return _text_response(
                {
                    "code": 200,
                    "message": "查询成功",
                    "data": {
                        "org_type": info["type"],
                        "org_name": info["name"],
                        "system_count": result["data"]["system_count"],
                    },
                }
            )
        except Exception as exc:
            logger.error(f"system_count 查询异常: {exc}")
            return _error_response(400, f"查询失败: {exc}")

    def _call_sys_info_intf_qry(self, stlk_tp: str) -> Dict[str, Any]:
        """调用 SysInfoIntfQry 接口，只取第 1 页 1 条，从 TtlNmbr 获取总数。"""
        svc_body = {
            "StlkTp": stlk_tp,
            "QrySysId": "",
            "QryName1": "",
            "VersionNo": "1.0",
            "SourceSysId2": "07550002",
            "CrnPgs1": "1",
            "ChpgRcrdCnt": "1",
        }
        try:
            resp = invoke_esf(
                svc_body=svc_body,
                **_SYSTEM_QUERY_ROUTE,
            )
        except Exception as exc:
            logger.error(f"SysInfoIntfQry 调用异常: stlk_tp={stlk_tp}, exc={exc}")
            return {"code": 400, "message": f"系统查询接口调用失败: {exc}", "data": None}

        body = resp.get("Body") or {}
        rsp_svc_header = body.get("RspSvcHeader") or {}
        return_code = rsp_svc_header.get("ReturnCode", "")
        return_msg = rsp_svc_header.get("ReturnMsg", "")
        if return_code and return_code not in ("000000000000", "000000", "0"):
            return {
                "code": 400,
                "message": f"ESF 业务失败 ReturnCode={return_code} ReturnMsg={return_msg}",
                "data": None,
            }

        svc_body_resp = body.get("SvcBody") or {}
        rspns_status = str(svc_body_resp.get("RspnsStatusYrd", ""))
        if rspns_status != "0":
            rspns_info = svc_body_resp.get("RspnsInfo", "查询失败")
            return {
                "code": 400,
                "message": f"系统查询接口返回错误: {rspns_info}",
                "data": None,
            }
        ttl_nmbr = str(svc_body_resp.get("TtlNmbr", "0"))
        return {
            "code": 200,
            "message": "查询成功",
            "data": {"system_count": int(ttl_nmbr) if ttl_nmbr.isdigit() else 0},
        }

    # ── Main entry ──────────────────────────────────────────────────

    def execute(
        self,
        query_type: str = "",
        dept_name: str = "",
        query_text: str = "",
        dept_id: str = "",
        branch: str = "",
        include_teams: bool = False,
        stlk_tp: str = "",
        **kwargs: Any,
    ) -> ToolResponse:
        logger.info(f"组织信息查询tool - query_type: {query_type}, dept_name: {dept_name}, dept_id: {dept_id}, branch: {branch}, stlk_tp: {stlk_tp}, query_text: {query_text}")
        if query_type == "dept_member_count":
            return self._handle_dept_member_count(
                dept_name=dept_name,
                branch=branch,
                dept_id=dept_id,
                query_text=query_text,
            )
        if query_type == "team_count":
            return self._handle_team_count(
                dept_name=dept_name,
                include_teams=include_teams,
            )
        if query_type == "system_count":
            return self._handle_system_count(
                stlk_tp=stlk_tp,
                query_text=query_text,
            )
        return _error_response(500, f"不支持的查询类型: {query_type}")


def register_org_info_tools(toolkit: Any, employee_no: str) -> None:
    tool = OrgInfoQueryTool(employee_no=employee_no)
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"   🏢 注册组织信息查询工具: {tool.name} ✓")

if __name__ == "__main__":
    employee_no = "12092412"
    tool = OrgInfoQueryTool(employee_no=employee_no)
    print(tool._handle_dept_member_count(dept_name="北京分行-信息科技部", branch="北京分行", query_text="北京分行-信息科技部有多少员工"))
    # print(tool._current_user_dept_name())
