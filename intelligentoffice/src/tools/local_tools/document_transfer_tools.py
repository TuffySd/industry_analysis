"""
文档内容提取本地工具

通过 register_document_tools(toolkit, employee_no) 注册到 Agent Toolkit。
工具内部调用文档转换服务（http://10.134.112.135:7896/documentCenter/transfer）
获取文档内容，作为用户问题的参考上下文。

employee_no 通过闭包注入，工具签名不暴露 userId，
避免 LLM 误用其他用户信息。
"""
from __future__ import annotations

import json
import logging
import posixpath
from typing import Any, Dict

import requests
from agentscope.message import TextBlock
from agentscope.tool import ToolResponse

from src.app.config import settings

logger = logging.getLogger(__name__)


class DocumentExtractTool:
    """文档内容提取工具（调用文档转换服务）。"""

    name = "document_extract"
    description = "文档内容提取-根据文件URL和文件名调用文档转换服务，提取文档内容作为问答参考上下文。参数 file_url 是文档URL，question 是用户问题，file_name 是可选的文件名。"

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    def execute(self, file_url: str, question: str, file_name: str = "", **kwargs) -> ToolResponse:
        if not file_url or not file_url.strip():
            return ToolResponse(
                content=[TextBlock(type="text", text="错误：file_url不能为空")]
            )

        if not question or not question.strip():
            return ToolResponse(
                content=[TextBlock(type="text", text="错误：question不能为空")]
            )

        file_url = file_url.strip()
        question = question.strip()

        if not file_name:
            file_name = posixpath.basename(file_url.split("?")[0]) or "unknown.txt"

        try:
            result = self._extract_content_from_document(
                employee_no=self._employee_no,
                file_url=file_url,
                file_name=file_name,
                method="exact",
            )

            content = self._parse_document_content(result)

            if not content:
                return ToolResponse(
                    content=[TextBlock(type="text", text=f"无法从文档中找到相关内容。来源：{file_url}")]
                )

            return ToolResponse(
                content=[TextBlock(type="text", text=content)]
            )

        except TimeoutError as exc:
            return ToolResponse(
                content=[TextBlock(type="text", text=f"文档内容提取超时: {exc}")]
            )
        except RuntimeError as exc:
            return ToolResponse(
                content=[TextBlock(type="text", text=f"文档内容提取失败: {exc}")]
            )
        except Exception as exc:
            logger.exception("文档内容提取异常: %s", exc)
            return ToolResponse(
                content=[TextBlock(type="text", text=f"文档内容提取异常: {exc}")]
            )

    def _extract_content_from_document(
        self,
        employee_no: str,
        file_url: str,
        file_name: str,
        method: str = "exact",
    ) -> Dict[str, Any]:
        payload = {
            "userId": employee_no,
            "fileName": file_name,
            "fileUrl": file_url,
            "method": method,
        }

        response = requests.post(
            settings.DOCUMENT_CONTENT_EXTRA_URL,
            files={
                "jsonBody": (
                    None,
                    json.dumps(payload, ensure_ascii=False),
                    "application/json",
                )
            },
            timeout=60,
        )
        response.raise_for_status()
        return response.json()

    def _parse_document_content(self, result: Dict[str, Any]) -> str:
        if not result:
            return ""
        if isinstance(result, str):
            return result
        if isinstance(result, dict):
            if "content" in result:
                return str(result["content"])
            if "data" in result:
                data = result["data"]
                if isinstance(data, str):
                    return data
                if isinstance(data, dict) and "content" in data:
                    return str(data["content"])
            for value in result.values():
                if isinstance(value, str) and len(value) > 10:
                    return value
        return ""


class DocumentExtractSimpleTool:
    """文档内容提取工具（简化版，仅传入file_url即可）。"""

    name = "document_extract_simple"
    description = "文档内容提取-仅根据文件URL提取文档内容。参数 file_url 是文档URL。当用户提到文件URL并询问相关问题时使用。"

    def __init__(self, employee_no: str) -> None:
        self._employee_no = employee_no

    def execute(self, file_url: str, **kwargs) -> ToolResponse:
        if not file_url or not file_url.strip():
            return ToolResponse(
                content=[TextBlock(type="text", text="错误：file_url不能为空")]
            )

        file_url = file_url.strip()
        file_name = posixpath.basename(file_url.split("?")[0]) or "unknown.txt"

        try:
            payload = {
                "userId": self._employee_no,
                "fileName": file_name,
                "fileUrl": file_url,
                "method": "exact",
            }

            response = requests.post(
                settings.DOCUMENT_CONTENT_EXTRA_URL,
                files={
                    "jsonBody": (
                        None,
                        json.dumps(payload, ensure_ascii=False),
                        "application/json",
                    )
                },
                timeout=60,
            )
            response.raise_for_status()
            result = response.json()

            content = ""
            if result:
                if isinstance(result, str):
                    content = result
                elif isinstance(result, dict):
                    if "content" in result:
                        content = str(result["content"])
                    elif "data" in result:
                        data = result["data"]
                        if isinstance(data, str):
                            content = data
                        elif isinstance(data, dict) and "content" in data:
                            content = str(data["content"])
                    else:
                        for value in result.values():
                            if isinstance(value, str) and len(value) > 10:
                                content = value
                                break

            if not content:
                return ToolResponse(
                    content=[TextBlock(type="text", text=f"无法从文档中找到相关内容。来源：{file_url}")]
                )

            return ToolResponse(
                content=[TextBlock(type="text", text=content)]
            )

        except TimeoutError:
            return ToolResponse(
                content=[TextBlock(type="text", text="文档内容提取超时，请稍后重试")]
            )
        except RuntimeError as exc:
            return ToolResponse(
                content=[TextBlock(type="text", text=f"文档内容提取失败: {exc}")]
            )
        except Exception as exc:
            logger.exception("文档内容提取异常: %s", exc)
            return ToolResponse(
                content=[TextBlock(type="text", text=f"文档内容提取异常: {exc}")]
            )


def register_document_tools(toolkit, employee_no: str) -> None:
    """
    将文档内容提取相关本地工具注册到 Toolkit。

    Args:
        toolkit: AgentScope Toolkit 实例
        employee_no: 当前登录用户工号，通过闭包注入到工具实例。
    """
    tools = (
        DocumentExtractTool(employee_no=employee_no),
        DocumentExtractSimpleTool(employee_no=employee_no),
    )

    for tool in tools:
        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
        print(f"   📄 注册文档提取工具: {tool.name} ✓")