"""
员工信息查询工具

支持根据工号、姓名、关键词查询员工详细信息。
提供以事找人、以名找人等多种查询方式。
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import requests
from agentscope.message import TextBlock
from agentscope.tool import ToolResponse

from src.app.config import settings
from src.common.utils import timing
from src.rag_module.four_way_retrieve import (
    rerank_persons,
    rag_employee_search_trs,
    rag_employee_keyword_search_trs,
    bge_rerank_esf,
)
from src.rag_module.trs_select import execute_select_vector, execute_select_text
from src.tools.local_tools.knowledge_base_tools import merge_doc_reference

logger = logging.getLogger(__name__)

# ── 配置常量 ────────────────────────────────────────────────────────────────

_EMPLOYEE_INFO_URL = settings.EMPLOYEE_INFO_URL
_TIMEOUT = 30

# ── 辅助函数（私有）─────────────────────────────────────────────────────────


def _error_response(code: int, msg: str, data: Any = None) -> ToolResponse:
    """统一错误响应格式化"""
    response_data = {"code": code, "message": msg, "data": data}
    return ToolResponse(
        content=[TextBlock(type="text", text=json.dumps(response_data, ensure_ascii=False))]
    )


def _success_response(data: Any, msg: str = "success", **kwargs) -> ToolResponse:
    """统一成功响应格式化"""
    response_data = {"code": 200, "message": msg, "data": data}
    response_data.update(kwargs)
    return ToolResponse(
        content=[TextBlock(type="text", text=json.dumps(response_data, ensure_ascii=False))]
    )


def _extract_employee_ids(content: str) -> List[str]:
    """从文本内容中提取8位工号列表

    Args:
        content: 文档内容或corpus字段

    Returns:
        工号列表，如 ["12053251", "12053252"]
    """
    if not content:
        return []

    pattern = r'\b(\d{8})\b'
    matches = re.findall(pattern, content)
    return list(set(matches))


def _extract_employee_ids_with_imid(content: str) -> Dict[str, str]:
    """从文本内容中提取工号和imid的映射关系

    Args:
        content: 文档内容或corpus字段，格式如 "A：17770003,250844。"
        生产环境格式如 "A：17770003,250844000。"

    Returns:
        工号到imid的映射，如 {"17770003": "250844", "17770006": "250847"}
    """
    if not content:
        return {}

    account_imid_map = {}
    pattern = r'(\d{8}),(\d{6,9})'
    matches = re.findall(pattern, content)
    for emp_id, imid in matches:
        account_imid_map[emp_id] = imid

    return account_imid_map


@timing()
def _query_employee_info(payload: dict, timeout: int = _TIMEOUT, icps_user_id: str = "") -> List[Dict[str, Any]]:
    """通用员工信息查询

    Args:
        payload: 请求payload
        timeout: 超时时间
        icps_user_id: 登录用户工号

    Returns:
        员工信息列表
    """
    if not icps_user_id:
        raise ValueError("icps_user_id 不能为空")
    try:
        response = requests.post(
            _EMPLOYEE_INFO_URL,
            data={"jsonBody": json.dumps(payload, ensure_ascii=False), "icpsUserId": icps_user_id},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=timeout,
        )
        response.raise_for_status()
        result = response.json()

        if result.get("code") == 0:
            data = result.get("data", {})
            items = data.get("items", [])
            return items
        else:
            logger.warning(f"员工信息查询失败: msg={result.get('msg')}")
            return []

    except requests.exceptions.Timeout:
        logger.error("员工信息查询超时")
        return []
    except requests.exceptions.RequestException as exc:
        logger.error(f"员工信息查询请求失败: exc={exc}")
        return []
    except json.JSONDecodeError:
        logger.error("员工信息查询响应解析失败")
        return []
    except Exception as exc:
        logger.error(f"员工信息查询异常: exc={exc}")
        return []


def _query_employee_info_by_accounts(accounts: List[str], icps_user_id: str = "") -> List[Dict[str, Any]]:
    """根据工号列表批量查询员工信息

    Args:
        accounts: 工号列表，如 ["12053251", "12053253"]
        icps_user_id: 登录用户工号

    Returns:
        员工信息列表
    """
    if not accounts:
        return []

    payload = {
        "service": "queryEmployeeInfo",
        "account": accounts,
    }
    return _query_employee_info(payload, timeout=50, icps_user_id=icps_user_id)


def _query_employee_info_by_name(
    name: str,
    query_type: str = "exact",
    page_num: int = 1,
    page_size: int = 30,
    icps_user_id: str = ""
) -> List[Dict[str, Any]]:
    """根据姓名查询员工信息

    Args:
        name: 用户姓名
        query_type: 查询类型，exact-精准查询，fuzzy-模糊查询
        page_num: 页码
        page_size: 每页条数
        icps_user_id: 登录用户工号

    Returns:
        员工信息列表
    """
    if not name or not name.strip():
        return []

    payload = {
        "service": "queryEmployeeInfo",
        "name": name.strip(),
        "queryType": query_type,
        "pageNum": page_num,
        "pageSize": page_size,
    }
    return _query_employee_info(payload, icps_user_id=icps_user_id)


def _query_employee_info_by_keyword(
    query: str,
    page_num: int = 1,
    page_size: int = 30,
    icps_user_id: str = ""
) -> List[Dict[str, Any]]:
    """根据查询词查询员工信息（支持姓名、邮箱、工号）

    Args:
        query: 查询词
        page_num: 页码
        page_size: 每页条数
        icps_user_id: 登录用户工号

    Returns:
        员工信息列表
    """
    if not query or not query.strip():
        return []

    payload = {
        "service": "queryEmployeeInfo",
        "query": query.strip(),
        "pageNum": page_num,
        "pageSize": page_size,
    }
    return _query_employee_info(payload, icps_user_id=icps_user_id)


def _format_employee_info(emp_data: Dict[str, Any]) -> Dict[str, Any]:
    """格式化员工信息，提取关键字段

    Args:
        emp_data: 原始员工信息

    Returns:
        格式化后的员工信息
    """
    depts = emp_data.get("depts", [])
    if depts:
        dept_name = depts[0].get("deptName", "")
    else:
        dept_name_tag_list = emp_data.get("deptNameTagList", [])
        dept_name = "-".join(dept_name_tag_list) if dept_name_tag_list else ""

    job_description = emp_data.get("jobDescription", "")
    if not job_description:
        job_description = emp_data.get("position", "")

    return {
        "jobLabels": emp_data.get("jobLabels", ""),
        "uid": emp_data.get("uid", ""),
        "email": emp_data.get("email", ""),
        "name": emp_data.get("name", ""),
        "jobDescription": job_description,
        "account": emp_data.get("account", ""),
        "imid": emp_data.get("uid", ""),
        "deptName": dept_name,
        "mobile": emp_data.get("mobile", ""),
        "tels": emp_data.get("tels", []),
        "outerHeadImgUrl": emp_data.get("outerHeadImgUrl", ""),
    }


def _build_person(emp_data: Dict[str, Any], imid_mapping: Dict[str, str]) -> Dict[str, Any]:
    """构建person对象

    Args:
        emp_data: 格式化后的员工信息
        imid_mapping: 工号到imid的映射

    Returns:
        person对象
    """
    emp_account = emp_data.get("account", "")
    emp_imid = emp_data.get("imid", "") or imid_mapping.get(emp_account, "")
    if emp_imid:
        emp_data["imid"] = emp_imid

    person = {
        "name": emp_data.get("name", ""),
        "department": emp_data.get("deptName", ""),
        "jobLabels": emp_data.get("jobLabels", ""),
        "jobDescription": emp_data.get("jobDescription", ""),
        "email": emp_data.get("email", ""),
        "employeeId": emp_account,
        "imid": emp_imid,
        "mobile": emp_data.get("mobile", ""),
        "tels": emp_data.get("tels", []),
        "outerHeadImgUrl": emp_data.get("outerHeadImgUrl", ""),
    }
    if "rerank_score" in emp_data:
        person["rerank_score"] = emp_data["rerank_score"]
    return person


def _build_staff_card(persons: List[Dict[str, Any]], text_fallback: str = "") -> str:
    """构建staff-card

    Args:
        persons: 人员列表
        text_fallback: 回退文本

    Returns:
        card字符串
    """
    card_payload = {
        "card_type": "staff-card",
        "persons": persons,
        "text_fallback": text_fallback
    }
    return f"<card>{json.dumps(card_payload, ensure_ascii=False)}</card>"


# ── Tool 类定义 ─────────────────────────────────────────────────────────────


class EmployeeInfoSearchTool:
    """员工信息搜索工具 - 以事找人场景使用

    从文档内容中提取工号并查询员工详细信息（工号提取内置）。支持批量工号查询。
    """

    name = "employee_info_search"
    description = "员工信息查询-以事找人核心工具。直接传入 knowledge_base_search 返回的 corpus，自动提取工号并查询员工信息。参数 content 为文档内容（工号提取内置），employee_ids 为工号字符串（多个用逗号分隔，优先使用）。返回员工信息列表。"

    name_with_knowledge = "employee_find_with_knowledge"
    description_with_knowledge = "员工+知识库联合检索（以事找人优化版）。内部完成知识库检索+员工信息查询，减少工具调用次数。参数 query 为用户原始问题，keyword 为关键字（必填），intent 固定传 BASE.EMPLOYEE_FIND，top_k 默认15，rerank_k 默认10。返回员工信息列表+card。"

    def __init__(self, employee_no: str = "") -> None:
        self._employee_no = employee_no

    def _extract_ids_and_imid(
        self,
        employee_ids: str,
        content: str,
        account_imid_map: str
    ) -> tuple:
        """提取工号和imid映射

        Args:
            employee_ids: 工号字符串
            content: 文档内容
            account_imid_map: 工号到imid的映射JSON字符串

        Returns:
            (ids_to_query, imid_mapping)
        """
        imid_mapping = {}
        if account_imid_map and account_imid_map.strip():
            try:
                imid_mapping = json.loads(account_imid_map)
            except json.JSONDecodeError:
                logger.warning(f"account_imid_map 解析失败: {account_imid_map}")

        ids_to_query = []
        if employee_ids and employee_ids.strip():
            id_list = employee_ids.strip().split(",")
            ids_to_query = [i.strip() for i in id_list if i.strip()]

        if not ids_to_query and content and content.strip():
            ids_to_query = _extract_employee_ids(content)

        if content and content.strip():
            imid_mapping_from_content = _extract_employee_ids_with_imid(content)
            if imid_mapping_from_content:
                imid_mapping.update(imid_mapping_from_content)

        return ids_to_query, imid_mapping

    @timing()
    def _query_and_format_employees(
        self,
        ids_to_query: List[str],
        imid_mapping: Dict[str, str],
        icps_user_id: str = ""
    ) -> tuple:
        """查询并格式化员工信息

        Args:
            ids_to_query: 工号列表
            imid_mapping: imid映射
            icps_user_id: 登录用户工号

        Returns:
            (results, persons)
        """
        ids_to_query = list(set(ids_to_query))[:50]
        emp_data_list = _query_employee_info_by_accounts(ids_to_query, icps_user_id)

        results = []
        persons = []
        for emp_data in emp_data_list:
            if emp_data:
                formatted = _format_employee_info(emp_data)
                results.append(formatted)
                persons.append(_build_person(formatted, imid_mapping))

        return results, persons

    @timing()
    def execute(self, employee_ids: str = "", content: str = "", account_imid_map: str = "", query: str = "", employee_no: str = "", **kwargs) -> ToolResponse:
        """执行员工信息查询

        Args:
            employee_ids: 工号字符串，多个用逗号分隔
            content: 文档内容，用于自动提取工号
            account_imid_map: 工号到imid的映射JSON字符串
            query: 用户原始问题
            employee_no: 当前用户工号

        Returns:
            ToolResponse 包含 card 字段（可直接输出）
        """
        ids_to_query, imid_mapping = self._extract_ids_and_imid(employee_ids, content, account_imid_map)

        if not ids_to_query:
            return _error_response(400, "错误：employee_ids 和 content 不能同时为空", [])

        icps_user_id = employee_no or self._employee_no
        try:
            results, persons = self._query_and_format_employees(ids_to_query, imid_mapping, icps_user_id)

            if not persons:
                return _error_response(404, "当前未找到与您描述相匹配的岗位人员。")
            card_text = _build_staff_card(persons, query)
            return _success_response(persons, card=card_text)

        except Exception as e:
            logger.error(f"员工信息格式化失败: {e}")
            return _error_response(500, f"员工信息格式化失败: {str(e)}", [])

    @timing()
    def execute_with_knowledge_search(
        self,
        query: str = "",
        intent: str = "BASE.EMPLOYEE_FIND",
        keyword: str = "",
        top_k: int = 15,
        rerank_k: int = 10,
        employee_no: str = "",
        **kwargs
    ) -> ToolResponse:
        """执行知识库检索+员工信息查询（合并版，减少工具调用次数）

        Args:
            query: 用户原始问题
            intent: 意图类型，默认 BASE.EMPLOYEE_FIND
            keyword: 关键字，用于知识库检索
            top_k: 知识库检索数量
            rerank_k: 精排数量
            employee_no: 当前用户工号

        Returns:
            ToolResponse 包含:
            - knowledge_info: 知识库检索信息（包含 doc_reference_json）
            - persons: 用于card的人员列表
            - card: staff-card 字符串
        """
        if not query or not query.strip():
            return _error_response(400, "错误：query 不能为空", [])

        if not keyword or not keyword.strip():
            return _error_response(400, "错误：keyword 不能为空", [])

        user_id = "tool_call"
        log_prefix = "员工+知识库联合检索: "

        try:
            all_ret = {}
            doc_reference_list = []

            if "BASE.EMPLOYEE_FIND" in intent:
                vector_results = rag_employee_search_trs(user_id, keyword, '', top_k, log_prefix)
                keyword_results = rag_employee_keyword_search_trs(keyword, '', top_k, log_prefix)

                all_ret.update(vector_results or {})
                all_ret.update(keyword_results or {})

            if not all_ret:
                logger.warning(log_prefix + "多路召回结果为空")
                return _success_response({
                    "knowledge_info": {},
                    "persons": []
                }, card=_build_staff_card([], query))

            all_items = []
            for content_no, score_content in all_ret.items():
                if isinstance(score_content, list) and len(score_content) == 2:
                    score, content_dict = score_content
                    all_items.append({
                        "text": content_dict.get("content", ""),
                        "source": content_dict.get("metadata", {}).get("name", "未知来源"),
                        "category": content_dict.get("metadata", {}).get("knowledge_type", "未分类"),
                        "score": float(score),
                        "content_dict": content_dict,
                    })

            all_items.sort(key=lambda x: x["score"], reverse=True)

            for item in all_items:
                if float(item["score"]) >= 0.55:
                    doc_reference_list.append({
                        "content": item["content_dict"].get("content", ""),
                        "metadata": item["content_dict"].get("metadata", {}),
                        "relevance": item["score"]
                    })

            doc_reference_json = merge_doc_reference(doc_reference_list)

            knowledge_info = {
                "doc_reference_json": doc_reference_json,
                "query_conditions": {
                    "query": query,
                    "intent": intent,
                    "keyword": keyword,
                    "top_k": top_k,
                    "rerank_k": rerank_k
                }
            }

            all_corpus = "\n\n".join([ref.get("corpus", "") for ref in doc_reference_json if ref.get("corpus")])

            ids_to_query, imid_mapping = self._extract_ids_and_imid("", all_corpus, "")

            if not ids_to_query:
                return _error_response(404, "当前未找到与您描述相匹配的岗位人员。", {
                    "knowledge_info": knowledge_info,
                    "persons": []
                })

            icps_user_id = employee_no or self._employee_no
            _, persons = self._query_and_format_employees(ids_to_query, imid_mapping, icps_user_id)

            if not persons:
                return _error_response(404, "当前未找到与您描述相匹配的岗位人员。", {
                    "knowledge_info": knowledge_info,
                    "persons": []
                })

            if len(persons) > 1 and keyword:
                persons = rerank_persons(persons, "与"+keyword.split(" ")[-1]+"职位相关的人员", top_k=len(persons), rerank_k=min(rerank_k, len(persons)))

            card_text = _build_staff_card(persons, query)
            return _success_response({
                "knowledge_info": knowledge_info,
                "persons": persons
            }, card=card_text)

        except Exception as e:
            logger.error(f"员工+知识库联合检索失败: {e}")
            return _error_response(500, f"员工+知识库联合检索失败: {str(e)}", [])

    @timing()
    def execute_with_knowledge_info(
        self,
        employee_ids: str = "",
        content: str = "",
        knowledge_info: Optional[Dict[str, Any]] = None,
        query: str = "",
        employee_no: str = "",
        **kwargs
    ) -> ToolResponse:
        """执行员工信息查询并聚合知识库基础信息

        Args:
            employee_ids: 工号字符串，多个用逗号分隔
            content: 文档内容，用于自动提取工号
            knowledge_info: 知识库基础信息
            query: 用户原始问题
            employee_no: 当前用户工号

        Returns:
            ToolResponse 包含 card 字段（可直接输出）
        """
        ids_to_query, imid_mapping = self._extract_ids_and_imid(employee_ids, content, "")

        if not ids_to_query:
            return _error_response(400, "错误：employee_ids 和 content 不能同时为空", [])

        icps_user_id = employee_no or self._employee_no
        try:
            employees, persons = self._query_and_format_employees(ids_to_query, imid_mapping, icps_user_id)

            if not persons:
                return _error_response(404, "当前未找到与您描述相匹配的岗位人员。")

            if len(persons) > 1 and query:
                persons = rerank_persons(persons, query, top_k=len(persons), rerank_k=min(10, len(persons)))

            card_text = _build_staff_card(persons, query)
            return _success_response({
                "knowledge_info": knowledge_info or {},
                "employees": employees
            }, card=card_text)

        except Exception as e:
            logger.error(f"员工信息聚合格式化失败: {e}")
            return _error_response(500, f"员工信息聚合格式化失败: {str(e)}", [])


class EmployeeNameQueryTool:
    """员工姓名查询工具

    根据姓名查询员工信息，支持精准查询和模糊查询。
    """

    name = "employee_name_query"
    description = "员工姓名查询-根据姓名查询员工信息。参数 name 为用户姓名，query_type 为查询类型（exact-精准查询，fuzzy-模糊查询），page_num 为页码，page_size 为每页条数。返回员工信息列表。"

    def __init__(self, employee_no: str = "") -> None:
        self._employee_no = employee_no

    def execute(
        self,
        name: str = "",
        query_type: str = "exact",
        page_num: int = 1,
        page_size: int = 30,
        query: str = "",
        employee_no: str = "",
        **kwargs
    ) -> ToolResponse:
        """执行员工姓名查询

        Args:
            name: 用户姓名
            query_type: 查询类型，exact-精准查询，fuzzy-模糊查询
            page_num: 页码
            page_size: 每页条数
            query: 用户原始问题
            employee_no: 当前用户工号

        Returns:
            ToolResponse 包含 card 字段（可直接输出）
        """
        if not name or not name.strip():
            return _error_response(400, "错误：姓名不能为空", [])

        if query_type not in ("exact", "fuzzy"):
            query_type = "exact"

        logger.info(f"EmployeeNameQueryTool 查询姓名: {name}, query_type={query_type}")

        icps_user_id = employee_no or self._employee_no
        try:
            emp_data_list = _query_employee_info_by_name(
                name=name,
                query_type=query_type,
                page_num=page_num,
                page_size=page_size,
                icps_user_id=icps_user_id
            )

            persons = []
            for emp_data in emp_data_list:
                if emp_data:
                    formatted = _format_employee_info(emp_data)
                    persons.append(_build_person(formatted, {}))

            if not persons:
                return _error_response(404, "当前未找到与您描述相匹配的岗位人员。")

            if len(persons) > 1 and query:
                persons = rerank_persons(persons, query, top_k=len(persons), rerank_k=min(10, len(persons)))

            card_text = _build_staff_card(persons, query)
            return _success_response(persons, card=card_text)

        except Exception as e:
            logger.error(f"员工姓名查询格式化失败: {e}")
            return _error_response(500, f"员工姓名查询格式化失败: {str(e)}", [])


class EmployeeKeywordQueryTool:
    """员工关键词查询工具

    根据查询词查询员工信息，支持姓名、邮箱、工号等查询。
    """

    name = "employee_keyword_query"
    description = "员工关键词查询-根据查询词查询员工信息，支持姓名、邮箱、工号。参数 query 为查询词，page_num 为页码，page_size 为每页条数。返回员工信息列表。"

    def __init__(self, employee_no: str = "") -> None:
        self._employee_no = employee_no

    def execute(
        self,
        query: str = "",
        page_num: int = 1,
        page_size: int = 30,
        user_query: str = "",
        employee_no: str = "",
        **kwargs
    ) -> ToolResponse:
        """执行员工关键词查询

        Args:
            query: 查询词
            page_num: 页码
            page_size: 每页条数
            user_query: 用户原始问题
            employee_no: 当前用户工号

        Returns:
            ToolResponse 包含 card 字段（可直接输出）
        """
        if not query or not query.strip():
            return _error_response(400, "错误：查询词不能为空", [])

        logger.info(f"EmployeeKeywordQueryTool 查询: {query}")

        icps_user_id = employee_no or self._employee_no
        try:
            emp_data_list = _query_employee_info_by_keyword(
                query=query,
                page_num=page_num,
                page_size=page_size,
                icps_user_id=icps_user_id
            )

            persons = []
            for emp_data in emp_data_list:
                if emp_data:
                    formatted = _format_employee_info(emp_data)
                    persons.append(_build_person(formatted, {}))

            if not persons:
                return _error_response(404, "当前未找到与您描述相匹配的岗位人员。")

            if len(persons) > 1 and user_query:
                persons = rerank_persons(persons, user_query, top_k=len(persons), rerank_k=min(10, len(persons)))

            card_text = _build_staff_card(persons, user_query)
            return _success_response(persons, card=card_text)

        except Exception as e:
            logger.error(f"员工关键词查询格式化失败: {e}")
            return _error_response(500, f"员工关键词查询格式化失败: {str(e)}", [])


def register_employee_info_tools(toolkit, employee_no: str = "") -> None:
    """
    注册员工信息查询工具到 Toolkit

    Args:
        toolkit: AgentScope Toolkit 实例
        employee_no: 当前用户工号
    """
    employee_tool = EmployeeInfoSearchTool(employee_no)
    name_tool = EmployeeNameQueryTool(employee_no)
    keyword_tool = EmployeeKeywordQueryTool(employee_no)
    try:
        toolkit.register_tool_function(
            tool_func=employee_tool.execute,
            func_name=employee_tool.name,
            func_description=employee_tool.description,
        )
        print(f"   👤 注册员工信息工具: {employee_tool.name} ✓")
    except Exception as e:
        print(f"   👤 注册员工信息工具失败: {e} ×")

    toolkit.register_tool_function(
        tool_func=employee_tool.execute_with_knowledge_search,
        func_name=employee_tool.name_with_knowledge,
        func_description=employee_tool.description_with_knowledge,
    )
    print(f"   👤 注册员工+知识库联合检索工具: {employee_tool.name_with_knowledge} ✓")

    toolkit.register_tool_function(
        tool_func=name_tool.execute,
        func_name=name_tool.name,
        func_description=name_tool.description,
    )
    print(f"   👤 注册员工信息工具: {name_tool.name} ✓")

    toolkit.register_tool_function(
        tool_func=keyword_tool.execute,
        func_name=keyword_tool.name,
        func_description=keyword_tool.description,
    )
    print(f"   👤 注册员工关键词查询工具: {keyword_tool.name} ✓")