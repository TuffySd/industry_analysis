import json
import re
from typing import Any

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock

from src.app.config import settings
from src.tools.local_tools.user_id_encryption_tools import encrypt_user_id


def register_format_navigate_ppt_card_tools(toolkit, employee_no: str = "") -> None:
    """
    将卡片格式化相关工具注册到 Toolkit。
    """
    tool = FormatNavigatePPTCardTool(employee_no=employee_no)

    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    toolkit.register_tool_function(
        tool_func=tool.execute_with_file,
        func_name="format_navigate_ppt_card_with_file",
        func_description=tool.description_with_file,
    )
    print(f"   📋 注册导航PPT卡片格式化工具: {tool.name} ✓")


class FormatNavigatePPTCardTool:
    name = "format_navigate_ppt_card"
    description = """
    将导航PPT结果格式化为标准卡片输出。

    参数：
    - userQuery (str, required): 用户输入内容，用于生成PPT的主题或描述

    返回值：
    - card_output (str): 格式化后的卡片字符串，格式为 <card>{"card_type":"navigate_ppt","appName":"罗盘","appUrl":"xxx?userQuery=xxx"}</card>
    """
    description_with_file = """
    将导航PPT结果格式化为标准卡片输出（支持文件解析）。

    参数：
    - userQuery (str, optional): 用户输入内容，用于生成PPT的主题或描述
    - file_name (str, optional): 上传文件的名称
    - download_url (str, optional): 上传文件的下载地址
    - extracted_content (str, optional): 从文件解析工具返回的内容

    注意：
    - 如果提供了 file_name 和 download_url，会先调用 document_content_extra 工具解析文件内容
    - 如果解析后的内容超过700字，会自动总结归纳至700字以内
    - userQuery 和 extracted_content 会合并使用，extracted_content 优先

    返回值：
    - card_output (str): 格式化后的卡片字符串，格式为 <card>{"card_type":"navigate_ppt","appName":"罗盘","appUrl":"xxx?userQuery=xxx"}</card>
    """

    def __init__(self, employee_no: str = ""):
        self.employee_no = employee_no

    def _get_encrypted_user_id(self) -> str:
        if not self.employee_no:
            return ""
        return encrypt_user_id(self.employee_no)

    def _clean_user_query(self, text: str) -> str:
        text = text.replace('\n', ' ').replace('\r', ' ')
        text = re.sub(r'\s+', ' ', text)
        return text.strip()

    def _summarize_content(self, content: str, max_length: int = 700) -> str:
        """
        使用LLM对内容进行总结归纳，确保不超过指定长度。

        Args:
            content: 原始内容
            max_length: 最大字符数限制

        Returns:
            总结后的内容
        """
        try:
            import httpx
            headers = {
                "Authorization": f"{settings.CLASSIFER_MODEL_API_KEY}",
                "Content-Type": "application/json",
            }
            prompt = f"""请将以下内容总结归纳，确保总结后的内容不超过{max_length}个字符，同时保留核心信息。

原文内容：
{content}

总结要求：
1. 保留原文的核心主题和关键信息
2. 语言简洁，突出重点
3. 总字符数不超过{max_length}个字符
4. 直接输出总结结果，不要包含任何解释或标记

总结结果："""

            payload = {
                "model": settings.CLASSIFER_MODEL_MODEL,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0,
                "max_tokens": 2000,
                "enable_thinking": False,
            }

            resp = httpx.post(
                f"{settings.CLASSIFER_MODEL_BASE_URL}/chat/completions",
                json=payload,
                headers=headers,
                timeout=60.0
            )

            resp.raise_for_status()
            summarized = resp.json()["choices"][0]["message"]["content"]
            return summarized.strip()

        except Exception as e:
            print(f"[format_navigate_ppt_card] 总结内容失败: {e}")
            if len(content) <= max_length:
                return content
            return content[:max_length] + "..."

    def execute(self, userQuery: str) -> ToolResponse:
        """
        生成标准化的卡片输出。

        保证输出格式稳定：
        1. card_type 固定为 "navigate_ppt"
        2. JSON内部使用双引号
        3. 整体输出为 <card>{json}</card> 格式
        """
        base_url = settings.NAVIGATE_PPT_BASE_URL
        encrypted_u = self._get_encrypted_user_id()

        if userQuery and userQuery.strip():
            app_url = f"{base_url}?userQuery={self._clean_user_query(userQuery)}&u={encrypted_u}"
        else:
            app_url = f"{base_url}?u={encrypted_u}"

        card_data = {
            "card_type": "navigate_ppt",
            "appName": "罗盘",
            "appUrl": app_url
        }

        json_str = json.dumps(card_data, ensure_ascii=False, separators=(',', ':'))
        card_output = f"<card>{json_str}</card>"

        return ToolResponse(
            content=[TextBlock(type="text", text=card_output)]
        )

    def execute_with_file(
        self,
        userQuery: str = "",
        file_name: str = "",
        download_url: str = "",
        extracted_content: str = "",
        **kwargs
    ) -> ToolResponse:
        """
        生成标准化的卡片输出（支持文件解析）。

        流程：
        1. 如果提供了 extracted_content（从document_content_extra解析得到），直接使用
        2. 否则，如果提供了 file_name 和 download_url，调用 document_content_extra 解析文件
        3. 如果提供了 userQuery，将其与文件内容合并（extracted_content 优先）
        4. 如果合并后内容超过700字，使用LLM总结归纳至700字以内
        5. 生成卡片输出
        """
        content = extracted_content
        has_user_input = bool(userQuery and userQuery.strip())

        if not content and file_name and download_url:
            from src.tools.local_tools.document_content_extra_tools import DocumentContentExtraTool
            try:
                content_tool = DocumentContentExtraTool()
                result = content_tool.exec(file_name=file_name, download_url=download_url)
                if result and result.content:
                    content = result.content[0].text
                    print(f"[format_navigate_ppt_card] 文件解析完成，内容长度: {len(content) if content else 0}")
            except Exception as e:
                print(f"[format_navigate_ppt_card] 文件解析失败: {e}")
                content = ""

        if not content and userQuery:
            content = userQuery
            has_user_input = True

        if not content:
            return ToolResponse(
                content=[TextBlock(type="text", text="错误：未能获取任何内容，请提供文本或上传有效的文件")]
            )

        if userQuery and extracted_content:
            content = f"{userQuery}\n\n{extracted_content}"
        elif userQuery and not extracted_content:
            content = userQuery

        MAX_LENGTH = 700
        if len(content) > MAX_LENGTH:
            print(f"[format_navigate_ppt_card] 内容长度({len(content)})超过{MAX_LENGTH}字，开始总结归纳...")
            content = self._summarize_content(content, MAX_LENGTH)
            print(f"[format_navigate_ppt_card] 总结完成，总结后内容长度: {len(content)}")

        base_url = settings.NAVIGATE_PPT_BASE_URL
        encrypted_u = self._get_encrypted_user_id()

        if has_user_input:
            app_url = f"{base_url}?userQuery={self._clean_user_query(content)}&u={encrypted_u}"
        else:
            app_url = f"{base_url}?u={encrypted_u}"

        card_data = {
            "card_type": "navigate_ppt",
            "appName": "罗盘",
            "appUrl": app_url
        }

        json_str = json.dumps(card_data, ensure_ascii=False, separators=(',', ':'))
        card_output = f"<card>{json_str}</card>"

        return ToolResponse(
            content=[TextBlock(type="text", text=card_output)]
        )
