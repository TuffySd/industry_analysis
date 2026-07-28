import json
from typing import Any, Dict

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock
import requests
import base64
import os
import hashlib
import json
from src.app.config import settings

# ═══════════════════════════════════════════════════════════════════════════════
# 工具实现
# ═══════════════════════════════════════════════════════════════════════════════


class DocumentContentExtraTool:
    name = "document_content_extra"
    description = (
        "对用户上传的文档和语音文件进行内容抽取"
        "参数 file_name：文件名称"
        "参数 download_url：文件下载地址"
        "返回用户上传文档和语音文件抽取的内容"
    )

    def __init__(self, emp_id=""):
        self.emp_id = emp_id

    def exec(self, file_name: str = "", download_url: str = "", ) -> ToolResponse:
        """文件内容抽取
        Args:
            file_name：文件名称
            download_url：文件下载地址
        Returns: "返回用户上传文档和语音文件抽取的内容"
        """

        if not file_name:
            return ToolResponse(
                content=[TextBlock(type="text", text="错误：缺少必要参数 file_name")]
            )

        if not download_url:
            return ToolResponse(
                content=[TextBlock(type="text", text="错误：缺少必要参数 download_url")]
            )

        ext = file_name.split(".")[-1]
        ext = ext.lower()
        if ext not in ["docx","doc","docm","wps","wpt","xls","xlsx","csv","pptx","ppt","pdf","ofd","txt","md","json","mp3","wav"]:
            return ToolResponse(
                content=[TextBlock(type="text", text=f"抱歉，目前不支持{ext}文件格式的内容提取")]
            )

        print(f"file_name:{file_name},download_url:{download_url}")

        par = self._par_construction(file_name, download_url)

        output = self._exec_content_extra(par)

        return ToolResponse(
            content=[TextBlock(type="text", text=output)]
        )

    def _par_construction(self, file_name: str = "", download_url: str = ""):
        if ('mp3' in file_name) or ('wav' in file_name):
            data = {"onlineYunPanFileUrl": download_url, "onlineYunPanFileName": file_name}
            return {"type": "语音", "json": data}

        download_url = base64.b64encode(download_url.encode("utf-8"))
        download_url = download_url.decode("utf-8")

        json_string = {
            "method": "exact",
            "fileName": file_name,
            "fileUrl": download_url,
            "userId": self.emp_id
        }

        json_string = json.dumps(json_string)

        payload = {
            'jsonBody': (None, json_string)
        }

        print(f"格式转化参数:{payload}")
        return {"type": "文本", "json": payload}

    def _exec_content_extra(self, param) -> Dict:

        try:
            # 4. 发送 POST 请求
            if param['type'] == '文本':
                response = requests.post(settings.DOCUMENT_CONTENT_EXTRA_URL, files=param["json"])

                print(f"Status Code: {response.status_code}")
                output = response.json()['content']
                return output
            else:
                response = requests.post(settings.YUYIN_CONTENT_EXTRA_URL, data=param['json'],
                                         headers={"Content-Type": "application/x-www-form-urlencoded"})
                print(f"Status Code: {response.status_code}")
                output = response.json()['data']
                return output

        except requests.exceptions.RequestException as e:
            print(f"请求发生错误: {e}")


def register_content_extra_tools(toolkit, emp_id) -> None:
    """注册文档格式转化工具 Toolkit

    Args:
        toolkit: AgentScope 的 Toolkit 实例
    """
    contentextra_tool = DocumentContentExtraTool(emp_id)

    toolkit.register_tool_function(
        tool_func=contentextra_tool.exec,
        func_name=contentextra_tool.name,
        func_description=contentextra_tool.description,
    )
    print(f"   🏢 注册文件内容提取工具: {contentextra_tool.name} ✓")
