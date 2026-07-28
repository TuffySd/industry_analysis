"""
待办任务工具模块

提供待办任务的创建、查询、更新功能。通过调用内部API实现待办任务的管理。

功能说明：
    - todo_create: 创建新的待办任务
    - todo_query: 根据过滤条件查询待办任务列表
    - todo_update: 更新待办任务状态（如标记为完成）
    - todo_query_for_summary: 针对工作报告生成功能，根据过滤条件查询待办任务列表

使用方式：
    from src.tools.local_tools.todo_tools import register_todo_create_tools, register_todo_query_tools, register_todo_update_tools

依赖：
    - settings: 应用配置（包含TODO_CREATE_URL、TODO_QUERY_URL、TODO_UPDATE_URL）
    - requests: HTTP请求库
    - _query_employee_info_by_accounts: 员工信息查询工具
"""

import json
import logging
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Union

import requests

from agentscope.message import TextBlock
from agentscope.tool import ToolResponse

from src.app.config import settings
from src.tools.local_tools.employee_info_tools import _query_employee_info_by_accounts


logger = logging.getLogger(__name__)


class TodoCreateTool:
    """
    待办任务创建工具

    用于创建新的待办任务。创建时自动设置任务的创建时间（beginTime），
    并将任务分配给指定的用户。

    参数说明：
        cardInfo: 待办任务信息JSON，包含以下字段：
            - card_type: 固定值 "todo_create"
            - title: 待办标题（必填）
            - endTime: 截止时间戳（必填）
            - description: 待办描述详情（可选，默认""）
            - priority: 优先级 0-3（可选，默认0）
                - 0: 普通
                - 1: 较低
                - 2: 较高
                - 3: 紧急
            - remind: 提醒设置（可选，默认1）
                - 0: 不提醒
                - 1: 截止前1小时
                - 2: 截止前12小时
                - 3: 截止前1天
                - 4: 截止前3天
                - 5: 截止前7天
            - participants: 参与人列表（可选，默认[]）
            - creator: 创建人账号（必填）
            - files: 附件列表（可选，默认[]）

    返回：
        ToolResponse: 包含创建结果的响应

    示例：
        >>> tool = TodoCreateTool(employee_no="300509")
        >>> card_info = {
        ...     "card_type": "todo_create",
        ...     "title": "完成项目文档",
        ...     "endTime": 1779330600,
        ...     "description": "编写项目技术文档",
        ...     "priority": 2,
        ...     "remind": 1,
        ...     "creator": "300509"
        ... }
        >>> result = tool.execute(card_info)
    """

    name: str = "todo_create"
    description: str = """
待办任务创建工具

用于创建新的待办任务。

参数：
    cardInfo (dict): 待办任务信息，包含：
        - card_type: str, 固定值 "todo_create"
        - title: str, 待办标题（必填）
        - endTime: int, 截止时间戳（必填）
        - description: str, 待办描述详情（可选）
        - priority: int, 优先级 0-3（可选，默认0）
            - 0: 普通
            - 1: 较低
            - 2: 较高
            - 3: 紧急
        - remind: int, 提醒设置 0-5（可选，默认1）
            - 0: 不提醒
            - 1: 截止前1小时
            - 2: 截止前12小时
            - 3: 截止前1天
            - 4: 截止前3天
            - 5: 截止前7天
        - participants: list, 参与人列表（可选）
        - creator: str, 创建人账号（必填）
        - files: list, 附件列表（可选）

返回：
    ToolResponse: 包含创建结果的响应，content为JSON格式的API返回数据
    """

    def __init__(self, employee_no: str) -> None:
        """
        初始化待办创建工具

        Args:
            employee_no: 员工账号
        """
        self.employee_no = employee_no
    def _get_uid_by_employee_no(self) -> Optional[str]:
        """
        根据员工账号获取UID

        Returns:
            UID字符串，失败返回None
        """
        try:
            employee_info = _query_employee_info_by_accounts([self.employee_no], self.employee_no)
            if (
                employee_info
                and isinstance(employee_info, list)
                and len(employee_info) > 0
            ):
                sorted_info = sorted(
                    employee_info,
                    key=lambda e: e.get("modifyTime") or 0,
                    reverse=True,
                )
                picked = sorted_info[0].get("uid")
                logging.info(f"[DEBUG] picked uid={picked}, total candidates={len(employee_info)}")

                return picked
                # return employee_info[0].get("uid")
        except Exception as e:
            logger.error(f"获取员工UID失败: {e}")
        return None

    def _validate_card_info(self, data: Dict[str, Any]) -> Optional[str]:
        """
        验证待办任务信息的必填字段

        Args:
            data: 待办任务信息字典

        Returns:
            验证失败的错误信息，如果验证通过则返回None
        """
        if not isinstance(data, dict):
            return "cardInfo必须是字典类型"

        required_fields = ["title", "endTime", "creator"]
        for field in required_fields:
            if field not in data or data[field] is None:
                return f"缺少必填字段: {field}"

        if not isinstance(data.get("title"), str) or not data["title"].strip():
            return "title必须是非空字符串"

        if not isinstance(data.get("endTime"), (int, float)):
            return "endTime必须是整数类型的时间戳"

        if data.get("priority") is not None:
            try:
                # 尝试将值转换为整数（兼容 int 和 str）
                priority_val = int(data["priority"])

                # 校验范围
                if not (0 <= priority_val <= 3):
                    return "priority必须是0-3之间的整数"

                # 如果通过校验，可以将转换后的整数值重新赋值给 data（可选，取决于业务需求）
                data["priority"] = priority_val

            except (ValueError, TypeError):
                # 如果无法转换为整数（例如传入的是浮点数字符串 "1.5" 或非数字字符 "abc"）
                return "priority必须是0-3之间的整数"

        if data.get("remind") is not None:
            try:
                # 尝试将值转换为整数（自动处理 int 类型和数字字符串如 "3"）
                remind_val = int(data["remind"])

                # 校验范围是否在 0-5 之间
                if not (0 <= remind_val <= 5):
                    return "remind必须是0-5之间的整数"

                # 【可选】如果后续逻辑需要确保 data 中存储的是整数类型，请取消下面这行的注释
                data["remind"] = remind_val

            except (ValueError, TypeError):
                # 捕获转换失败的情况（例如传入 "abc", "1.5", None, [] 等）
                return "remind必须是0-5之间的整数"

        return None

    def _build_request_payload(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """
        构建API请求载荷

        Args:
            data: 原始待办任务信息

        Returns:
            处理后的请求载荷
        """
        payload = data.copy()
        payload.pop("card_type", None)
        payload.pop("creator", None)
        payload["beginTime"] = int(time.time())
        payload["source"] = {"sourceType": 6}
        if "description" not in payload:
            payload["description"] = ""
        if "priority" not in payload:
            payload["priority"] = 0
        if "remind" not in payload:
            payload["remind"] = 1
        if "participants" not in payload:
            payload["participants"] = []
        if "files" not in payload:
            payload["files"] = []

        return payload

    def execute(self, cardInfo: Union[str, Dict[str, Any]]) -> ToolResponse:
        """
        执行待办任务创建

        Args:
            cardInfo: 待办任务信息（JSON字符串或字典）

        Returns:
            ToolResponse: 包含创建结果的响应
        """
        try:
            if isinstance(cardInfo, str):
                data = json.loads(cardInfo)
            elif isinstance(cardInfo, dict):
                data = cardInfo
            else:
                return self._error_response(f"cardInfo类型无效，应为str或dict，实际为{type(cardInfo).__name__}")

            validation_error = self._validate_card_info(data)
            if validation_error:
                return self._error_response(validation_error)

            uid = self._get_uid_by_employee_no()
            if not uid:
                return self._error_response("无法获取用户信息，请检查员工账号是否正确")

            todo_url = f"{settings.TODO_CREATE_URL}imid={uid}"
            logger.info(f"TODO创建请求 URL: {todo_url}")

            payload = self._build_request_payload(data)
            json_str = json.dumps(payload, ensure_ascii=False)
            logger.info(f"TODO创建请求载荷: {json_str}")

            headers = {"Content-Type": "application/json"}
            response = requests.post(
                todo_url,
                data=json_str,
                headers=headers,
                timeout=30
            )
            response.raise_for_status()

            output = response.json()
            logger.info(f"TODO创建响应: {output}")

            return ToolResponse(
                content=[TextBlock(type="text", text=json.dumps(output, ensure_ascii=False))]
            )

        except json.JSONDecodeError as e:
            logger.error(f"JSON解析失败: {e}")
            return self._error_response(f"JSON解析失败: {str(e)}")
        except requests.RequestException as e:
            logger.error(f"网络请求失败: {e}")
            return self._error_response(f"网络请求失败: {str(e)}")
        except Exception as e:
            logger.error(f"待办创建异常: {e}")
            return self._error_response(f"待办创建异常: {str(e)}")

    def _error_response(self, error_msg: str) -> ToolResponse:
        """构建错误响应"""
        error_output = {"code": 500, "msg": error_msg}
        return ToolResponse(
            content=[TextBlock(type="text", text=json.dumps(error_output, ensure_ascii=False))]
        )


class TodoQueryTool:
    """
    待办任务查询工具

    根据过滤条件查询待办任务列表。支持按截止时间、状态、标题等条件筛选，
    并返回符合条件的待办任务列表。

    参数说明：
        filters: 过滤条件JSON数组，每个条件包含：
            - name: 字段名（如endTime、status、subject等）
            - op: 操作符（如>、<、=、>=、<=等）
            - value: 过滤值

    返回：
        ToolResponse: 包含查询结果的响应，包含待办列表和总数

    示例：
        >>> tool = TodoQueryTool(employee_no="300509")
        >>> filters = [
        ...     {"name": "status", "op": "=", "value": 1},
        ...     {"name": "endTime", "op": ">", "value": 1779330600}
        ... ]
        >>> result = tool.execute(filters)
    """

    name: str = "todo_query"
    description: str = """
待办任务查询工具

根据过滤条件查询待办任务列表。

参数：
    filters (list): 过滤条件数组，每个条件为dict，包含：
        - name: str, 字段名
            - endTime: 截止时间
            - finishTime: 完成时间
            - status: 任务状态（1:未完成, 2:已完成）
            - subject: 标题（用于模糊查询）
        - op: str, 操作符（如">", "<", "=", ">=", "<="）
        - value: 过滤值（根据字段类型）

返回：
    ToolResponse: 包含待办列表的响应，格式为：
        {
            "code": 200,
            "msg": "ok",
            "data": {
                "toDoList": [...],  // 待办列表
                "total": 10         // 总数
            }
        }
    """

    def __init__(self, employee_no: str) -> None:
        """
        初始化待办查询工具

        Args:
            employee_no: 员工账号
        """
        self.employee_no = employee_no

    def _validate_filters(self, data: Any) -> Optional[str]:
        """
        验证过滤条件

        Args:
            data: 过滤条件数据

        Returns:
            验证失败的错误信息，如果验证通过则返回None
        """
        if not isinstance(data, list):
            return "filters必须是数组类型"

        for idx, item in enumerate(data):
            if not isinstance(item, dict):
                return f"filters[{idx}]必须是字典类型"
            if "name" not in item or "op" not in item or "value" not in item:
                return f"filters[{idx}]缺少必要字段name、op或value"

        return None

    def _get_uid_by_employee_no(self) -> Optional[str]:
        """
        根据员工账号获取UID

        Returns:
            UID字符串，失败返回None
        """
        try:
            logging.info(f"self.employee_no:{self.employee_no}")
            employee_info = _query_employee_info_by_accounts([self.employee_no], self.employee_no)

            if (
                employee_info
                and isinstance(employee_info, list)
                and len(employee_info) > 0
            ):
                sorted_info = sorted(
                    employee_info,
                    key=lambda e: e.get("modifyTime") or 0,
                    reverse=True,
                )
                picked = sorted_info[0].get("uid")
                logging.info(f"[DEBUG] picked uid={picked}, total candidates={len(employee_info)}")

                return picked
                # return employee_info[0].get("uid")
        except Exception as e:
            logger.error(f"获取员工UID失败: {e}")
        return None

    def _build_request_body(self, filters: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        构建API请求体

        Args:
            filters: 过滤条件列表

        Returns:
            请求体字典
        """
        return {
            "filters": filters,
            "orders": [
                {
                    "name": "createTime",
                    "order": "DESC"
                }
            ],
            "beginPos": 0,
            "endPos": 20,
            "pageSize": 20,
            "pageNumber": 0
        }

    def execute(self, filters: Union[str, List[Dict[str, Any]]]) -> ToolResponse:
        """
        执行待办任务查询

        Args:
            filters: 过滤条件（JSON字符串或列表）

        Returns:
            ToolResponse: 包含查询结果的响应
        """
        try:
            if isinstance(filters, str):
                data = json.loads(filters)
            elif isinstance(filters, list):
                data = filters
            else:
                return self._error_response(f"filters类型无效，应为str或list，实际为{type(filters).__name__}")

            validation_error = self._validate_filters(data)
            if validation_error:
                return self._error_response(validation_error)

            uid = self._get_uid_by_employee_no()
            if not uid:
                return self._error_response("无法获取用户信息，请检查员工账号是否正确")

            todo_url = f"{settings.TODO_QUERY_URL}imid={uid}"
            logger.info(f"TODO查询请求 URL: {todo_url}")

            request_body = self._build_request_body(data)
            logger.info(f"TODO查询请求 request_body: {request_body}")
            json_str = json.dumps(request_body, ensure_ascii=False)
            logger.info(f"TODO查询请求载荷: {json_str}")

            headers = {"Content-Type": "application/json"}
            response = requests.post(
                todo_url,
                data=json_str,
                headers=headers,
                timeout=30
            )
            response.raise_for_status()

            output = response.json()
            logger.info(f"TODO查询响应: {output}")

            return ToolResponse(
                content=[TextBlock(type="text", text=json.dumps(output, ensure_ascii=False))]
            )

        except json.JSONDecodeError as e:
            logger.error(f"JSON解析失败: {e}")
            return self._error_response(f"JSON解析失败: {str(e)}")
        except requests.RequestException as e:
            logger.error(f"网络请求失败: {e}")
            return self._error_response(f"网络请求失败: {str(e)}")
        except Exception as e:
            logger.error(f"待办查询异常: {e}")
            return self._error_response(f"待办查询异常: {str(e)}")

    def _error_response(self, error_msg: str) -> ToolResponse:
        """构建错误响应"""
        error_output = {"code": 500, "msg": error_msg}
        return ToolResponse(
            content=[TextBlock(type="text", text=json.dumps(error_output, ensure_ascii=False))]
        )


class TodoUpdateTool:
    """
    待办任务更新工具

    用于更新待办任务的状态和属性。最常用的场景是将待办标记为完成。

    参数说明：
        update_parameter: 更新参数JSON，包含：
            - toDoId: 待办任务ID（必填）
            - attrs: 要更新的属性（必填），如 {"status": 2} 表示标记为完成

    返回：
        ToolResponse: 包含更新结果的响应

    示例：
        >>> tool = TodoUpdateTool(employee_no="300509")
        >>> update_param = {
        ...     "toDoId": "f0f6c053fcaa4a5287d2cdb14afe5e17",
        ...     "attrs": {"status": 2}
        ... }
        >>> result = tool.execute(update_param)
    """

    name: str = "todo_update"
    description: str = """
待办任务更新工具

用于更新待办任务的属性，如标记为完成、修改优先级等。

参数：
    update_parameter (dict): 更新参数，包含：
        - toDoId: str, 待办任务ID（必填）
        - attrs: dict, 要更新的属性（必填）
            常用更新属性：
            - status: int, 任务状态
                - 1: 未完成
                - 2: 已完成
            - priority: int, 优先级 0-3
            - title: str, 标题
            - description: str, 描述
            - endTime: int, 截止时间戳

返回：
    ToolResponse: 包含更新结果的响应
    """

    def __init__(self, employee_no: str) -> None:
        """
        初始化待办更新工具

        Args:
            employee_no: 员工账号
        """
        self.employee_no = employee_no

    def _validate_update_parameter(self, data: Dict[str, Any]) -> Optional[str]:
        """
        验证更新参数

        Args:
            data: 更新参数字典

        Returns:
            验证失败的错误信息，如果验证通过则返回None
        """
        if not isinstance(data, dict):
            return "update_parameter必须是字典类型"

        if "toDoId" not in data or not data["toDoId"]:
            return "缺少必填字段: toDoId"

        if "attrs" not in data or not isinstance(data["attrs"], dict):
            return "缺少必填字段: attrs，且attrs必须是字典类型"

        if not data["attrs"]:
            return "attrs不能为空"

        return None

    def _get_uid_by_employee_no(self) -> Optional[str]:
        """
        根据员工账号获取UID

        Returns:
            UID字符串，失败返回None
        """
        try:
            employee_info = _query_employee_info_by_accounts([self.employee_no], self.employee_no)
            if (
                employee_info
                and isinstance(employee_info, list)
                and len(employee_info) > 0
            ):
                sorted_info = sorted(
                    employee_info,
                    key=lambda e: e.get("modifyTime") or 0,
                    reverse=True,
                )
                picked = sorted_info[0].get("uid")
                logging.info(f"[DEBUG] picked uid={picked}, total candidates={len(employee_info)}")

                return picked
                # return employee_info[0].get("uid")
        except Exception as e:
            logger.error(f"获取员工UID失败: {e}")
        return None

    def execute(self, update_parameter: Union[str, Dict[str, Any]]) -> ToolResponse:
        """
        执行待办任务更新

        Args:
            update_parameter: 更新参数（JSON字符串或字典）

        Returns:
            ToolResponse: 包含更新结果的响应
        """
        try:
            if isinstance(update_parameter, str):
                data = json.loads(update_parameter)
            elif isinstance(update_parameter, dict):
                data = update_parameter
            else:
                return self._error_response(f"update_parameter类型无效，应为str或dict，实际为{type(update_parameter).__name__}")

            validation_error = self._validate_update_parameter(data)
            if validation_error:
                return self._error_response(validation_error)

            uid = self._get_uid_by_employee_no()
            if not uid:
                return self._error_response("无法获取用户信息，请检查员工账号是否正确")

            todo_url = f"{settings.TODO_UPDATE_URL}imid={uid}"
            logger.info(f"TODO更新请求 URL: {todo_url}")

            json_str = json.dumps(data, ensure_ascii=False)
            logger.info(f"TODO更新请求载荷: {json_str}")

            headers = {"Content-Type": "application/json"}
            response = requests.post(
                todo_url,
                data=json_str,
                headers=headers,
                timeout=30
            )
            response.raise_for_status()

            output = response.json()
            logger.info(f"TODO更新响应: {output}")

            return ToolResponse(
                content=[TextBlock(type="text", text=json.dumps(output, ensure_ascii=False))]
            )

        except json.JSONDecodeError as e:
            logger.error(f"JSON解析失败: {e}")
            return self._error_response(f"JSON解析失败: {str(e)}")
        except requests.RequestException as e:
            logger.error(f"网络请求失败: {e}")
            return self._error_response(f"网络请求失败: {str(e)}")
        except Exception as e:
            logger.error(f"待办更新异常: {e}")
            return self._error_response(f"待办更新异常: {str(e)}")

    def _error_response(self, error_msg: str) -> ToolResponse:
        """构建错误响应"""
        error_output = {"code": 500, "msg": error_msg}
        return ToolResponse(
            content=[TextBlock(type="text", text=json.dumps(error_output, ensure_ascii=False))]
        )


class TodoQueryForSummaryTool:
    """
    待办任务查询工具

    根据过滤条件查询待办任务列表。支持按截止时间、状态、标题等条件筛选，
    并返回符合条件的待办任务列表。

    参数说明：
        filters: 过滤条件JSON数组，每个条件包含：
            - name: 字段名（如endTime、status、subject等）
            - op: 操作符（如>、<、=、>=、<=等）
            - value: 过滤值

    返回：
        ToolResponse: 包含查询结果的响应，包含待办列表和总数

    示例：
        >>> tool = TodoQueryForSummaryTool(employee_no="300509")
        >>> filters = [
        ...     {"name": "status", "op": "=", "value": 1},
        ...     {"name": "endTime", "op": ">", "value": 1779330600}
        ... ]
        >>> result = tool.execute(filters)
    """

    name: str = "todo_query_for_summary"
    description: str = """
待办任务查询工具

根据过滤条件查询待办任务列表。

参数：
    filters (list): 过滤条件数组，每个条件为dict，包含：
        - name: str, 字段名
            - endTime: 截止时间
            - finishTime: 完成时间
            - status: 任务状态（1:未完成, 2:已完成）
            - subject: 标题（用于模糊查询）
        - op: str, 操作符（如">", "<", "=", ">=", "<="）
        - value: 过滤值（根据字段类型）

返回：
    ToolResponse: 包含待办列表的响应，格式为：
        {
            "code": 200,
            "msg": "ok",
            "data": {
                "toDoList": [...],  // 待办列表
                "total": 10         // 总数
            }
        }
    """

    def __init__(self, employee_no: str) -> None:
        """
        初始化待办查询工具

        Args:
            employee_no: 员工账号
        """
        self.employee_no = employee_no

    def _validate_filters(self, data: Any) -> Optional[str]:
        """
        验证过滤条件

        Args:
            data: 过滤条件数据

        Returns:
            验证失败的错误信息，如果验证通过则返回None
        """
        if not isinstance(data, list):
            return "filters必须是数组类型"

        for idx, item in enumerate(data):
            if not isinstance(item, dict):
                return f"filters[{idx}]必须是字典类型"
            if "name" not in item or "op" not in item or "value" not in item:
                return f"filters[{idx}]缺少必要字段name、op或value"

        return None

    def _get_uid_by_employee_no(self) -> Optional[str]:
        """
        根据员工账号获取UID

        Returns:
            UID字符串，失败返回None
        """
        try:
            logging.info(f"self.employee_no:{self.employee_no}")
            employee_info = _query_employee_info_by_accounts([self.employee_no], self.employee_no)
            # logging.info(f"[DEBUG] employee_info raw = {employee_info}")
            if (
                employee_info
                and isinstance(employee_info, list)
                and len(employee_info) > 0
            ):
                sorted_info = sorted(
                    employee_info,
                    key=lambda e: e.get("modifyTime") or 0,
                    reverse=True,
                )
                picked = sorted_info[0].get("uid")
                logging.info(f"[DEBUG] picked uid={picked}, total candidates={len(employee_info)}")

                return picked
                # return employee_info[0].get("uid")
        except Exception as e:
            logger.error(f"获取员工UID失败: {e}")
        return None

    def _build_request_body(self, filters: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        构建API请求体

        Args:
            filters: 过滤条件列表

        Returns:
            请求体字典
        """
        return {
            "filters": filters,
            "orders": [
                {
                    "name": "endTime",
                    "order": "DESC"
                }
            ]
        }

    def execute(self, filters: Union[str, List[Dict[str, Any]]]) -> ToolResponse:
        """
        针对工作报告生成功能执行待办任务查询

        Args:
            filters: 过滤条件（JSON字符串或列表）

        Returns:
            ToolResponse: 包含查询结果的响应
        """
        try:
            if isinstance(filters, str):
                data = json.loads(filters)
            elif isinstance(filters, list):
                data = filters
            else:
                return self._error_response(f"filters类型无效，应为str或list，实际为{type(filters).__name__}")

            validation_error = self._validate_filters(data)
            if validation_error:
                return self._error_response(validation_error)

            uid = self._get_uid_by_employee_no()
            if not uid:
                return self._error_response("无法获取用户信息，请检查员工账号是否正确")

            todo_url = f"{settings.TODO_QUERY_URL}imid={uid}"
            logger.info(f"TODO查询请求 URL: {todo_url}")

            request_body = self._build_request_body(data)
            json_str = json.dumps(request_body, ensure_ascii=False)
            logger.info(f"TODO查询请求载荷: {json_str}")

            headers = {"Content-Type": "application/json"}
            response = requests.post(
                todo_url,
                data=json_str,
                headers=headers,
                timeout=30
            )
            response.raise_for_status()

            output = response.json()
            logger.info(f"TODO查询响应: {output}")

            return ToolResponse(
                content=[TextBlock(type="text", text=json.dumps(output, ensure_ascii=False))]
            )

        except json.JSONDecodeError as e:
            logger.error(f"JSON解析失败: {e}")
            return self._error_response(f"JSON解析失败: {str(e)}")
        except requests.RequestException as e:
            logger.error(f"网络请求失败: {e}")
            return self._error_response(f"网络请求失败: {str(e)}")
        except Exception as e:
            logger.error(f"待办查询异常: {e}")
            return self._error_response(f"待办查询异常: {str(e)}")

    def _error_response(self, error_msg: str) -> ToolResponse:
        """构建错误响应"""
        error_output = {"code": 500, "msg": error_msg}
        return ToolResponse(
            content=[TextBlock(type="text", text=json.dumps(error_output, ensure_ascii=False))]
        )


def register_todo_create_tools(toolkit: Any, employee_no: str) -> None:
    """
    注册待办创建工具到 Toolkit

    Args:
        toolkit: AgentScope Toolkit 实例
        employee_no: 员工账号
    """
    todo_create = TodoCreateTool(employee_no=employee_no)
    toolkit.register_tool_function(
        tool_func=todo_create.execute,
        func_name=todo_create.name,
        func_description=todo_create.description,
    )
    print(f"   [注册] 待办创建工具: {todo_create.name}")


def register_todo_query_tools(toolkit: Any, employee_no: str) -> None:
    """
    注册待办查询工具到 Toolkit

    Args:
        toolkit: AgentScope Toolkit 实例
        employee_no: 员工账号
    """
    todo_query = TodoQueryTool(employee_no=employee_no)
    toolkit.register_tool_function(
        tool_func=todo_query.execute,
        func_name=todo_query.name,
        func_description=todo_query.description,
    )
    print(f"   [注册] 待办查询工具: {todo_query.name}")


def register_todo_update_tools(toolkit: Any, employee_no: str) -> None:
    """
    注册待办更新工具到 Toolkit

    Args:
        toolkit: AgentScope Toolkit 实例
        employee_no: 员工账号
    """
    todo_update = TodoUpdateTool(employee_no=employee_no)
    toolkit.register_tool_function(
        tool_func=todo_update.execute,
        func_name=todo_update.name,
        func_description=todo_update.description,
    )
    print(f"   [注册] 待办更新工具: {todo_update.name}")


def register_todo_query_for_summary_tools(toolkit: Any, employee_no: str) -> None:
    """
    注册工作报告生成功能的待办查询工具到 Toolkit

    Args:
        toolkit: AgentScope Toolkit 实例
        employee_no: 员工账号
    """
    todo_query_for_summary = TodoQueryForSummaryTool(employee_no=employee_no)
    toolkit.register_tool_function(
        tool_func=todo_query_for_summary.execute,
        func_name=todo_query_for_summary.name,
        func_description=todo_query_for_summary.description,
    )
    print(f"   [注册] 待办查询工具: {todo_query_for_summary.name}")
