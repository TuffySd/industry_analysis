"""
文档提取工具

通过file_extraction_tools工具获取内容并标记段落标识符p【i+1】。
"""
import json

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock

import requests
import re
from src.tools.local_tools.document_content_extra_tools import DocumentContentExtraTool
class FileExtractionTool:
    def __init__(self,employee_no):
        self.employee_no=employee_no

    """
    提取用户上传的文档
    """

    def get_file_extraction(self, fileName: str, fileUrl: str):
        print(f"fileName:{fileName} fileUrl:{fileUrl}")
        result = {"status": "success"}

        try:
            if fileName == 'nofile':
                if not fileUrl:
                    result["original_text"] = ""
                    return ToolResponse(
                        content=[TextBlock(type="text", text=json.dumps(result, ensure_ascii=False))]
                    )
                paragraphs = fileUrl.split('\n')
            else:
                document_extra = DocumentContentExtraTool(self.employee_no)
                content_response = document_extra.exec(fileName, fileUrl)

                if content_response is None:
                    raise ValueError("Empty response from DocumentContentExtraTool")

                if not hasattr(content_response, 'content') or not content_response.content:
                    raise ValueError("Response content is empty or invalid")

                if not isinstance(content_response.content[0], dict) or 'text' not in content_response.content[0]:
                    raise ValueError("Content item format is invalid")

                content = content_response.content[0].get('text', '') or ''
                paragraphs = re.split(r'\r\n|\n|\r|\n\r', content)

            result_text = []
            for i, para in enumerate(paragraphs, 1):
                if para.strip():
                    result_text.append(f"【p{i}】{para}")

            result["original_text"] = "\n".join(result_text)

        except ValueError as e:
            result["status"] = "error"
            result["error_message"] = f"Data validation error: {str(e)}"
            print(f"Validation error in get_file_extraction: {e}")

        except AttributeError as e:
            result["status"] = "error"
            result["error_message"] = f"Attribute error: {str(e)}"
            print(f"Attribute error in get_file_extraction: {e}")

        except Exception as e:
            result["status"] = "error"
            result["error_message"] = f"Unexpected error: {str(e)}"
            print(f"Unexpected error in get_file_extraction: {e}")

        return ToolResponse(
            content=[TextBlock(type="text", text=json.dumps(result, ensure_ascii=False))]
        )

def register_extraction_tools(toolkit,employee_no) -> None:
    """
    注册本地工具到 Toolkit

    Args:
        toolkit: AgentScope Toolkit 实例
    """
    file_extraction = FileExtractionTool(employee_no)

    query_file_extraction_name = "file_extraction"
    query_file_extraction_description = '''
        提取用户内容并补充段落标识符p【i+1】,返回的参数`data`为提取后的补充段落标识符内容
        '''
    # 注册文件读取工具
    toolkit.register_tool_function(
        tool_func=file_extraction.get_file_extraction,
        func_name=query_file_extraction_name,
        func_description=query_file_extraction_description
    )
    print(f"   📁 获取查询用户内容并补充段落标识符: {query_file_extraction_name} ✓")