import json
from typing import Any, Dict

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock
import requests
import base64
import os
import hashlib
from src.app.config import settings
import json
import logging


# ═══════════════════════════════════════════════════════════════════════════════
# 工具实现
# ═══════════════════════════════════════════════════════════════════════════════


class DocumentFormatConversionTool:
    name = "document_format_conversion"
    description = (
        "对用户上传的文档进行格式转换"
        "参数 file_name：文件名称"
        "参数 download_url：文件下载地址"
        "参数 target_format: 文件目标转化格式"
        "返回用户上传文档格式转化后的文档url地址和转化后文件名的json"
    )

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    def exec(self, file_name: str = "", download_url: str = "",
             target_format: str = "") -> ToolResponse:
        """执行文档格式转化
        Args:
            file_name：文件名称
            download_url：文件下载地址
            target_format: 文件目标转化格式
        Returns: 返回用户上传文档格式转化后的文档url地址和转化后文件名的json
        """

        if not file_name:
            return ToolResponse(
                content=[TextBlock(type="text", text="错误：缺少必要参数 file_name")]
            )

        if not download_url:
            return ToolResponse(
                content=[TextBlock(type="text", text="错误：缺少必要参数 download_url")]
            )

        if not target_format:
            return ToolResponse(
                content=[TextBlock(type="text", text="错误：缺少必要参数 target_format")]
            )
        logging.info(f"file_name:{file_name},download_url:{download_url},target_format:{target_format}")

        par = self._par_construction(file_name, download_url, target_format.lower())
        if par is not None:
            return ToolResponse(content=[TextBlock(type="text", text=par)])

        output = self._exec_format_conversion()

        if "抱歉" in output:
            return ToolResponse(
                content=[TextBlock(type="text", text=output)]
            )

        if target_format in ("png", "jpeg", "jpg"):
            target_format = "zip"
        target_file = file_name.split(".")[0] + "." + target_format

        output = {"card_type": "document_format_conversion",
                  "result": [{"target_file": target_file, "download_url": output, "type": target_format}]}
        output = "<card>" + json.dumps(output, ensure_ascii=False, indent=4) + "</card>"

        return ToolResponse(
            content=[TextBlock(type="text", text=output)]
        )

    def _par_construction(self, file_name: str = "", download_url: str = "", target_format: str = ""):

        download_url = base64.b64encode(download_url.encode("utf-8"))
        download_url = download_url.decode("utf-8")
        file, ext = os.path.splitext(file_name)
        file_hash = hashlib.md5(file.encode('utf-8')).hexdigest()
        file_name = file_hash + ext
        dicts = {"pdf": ["ofd", "jpg", "jpeg", "png"],
                 "docx": ["pdf", "doc", "docm", "wps"],
                 "docm": ["pdf", "doc", "docx", "wps"],
                 "wps": ["pdf", "doc", "docm", "docx"],
                 "ppt": ["pptx", "pdf", "ofd", "txt"],
                 "pptx": ["ppt", "pdf"],
                 "xlsx": ["pdf", "xls"],
                 "xls": ["xlsx", "pdf"],
                 "txt": ["pdf"],
                 "png": ["pdf", "jpg", "jpeg"],
                 "jpg": ["pdf", "png", "jpeg"],
                 "jpeg": ["pdf", "png", "jpg"],
                 "ofd": ["pdf"],
                 "doc": ["pdf", "docx", "docm", "wps"]
                 }
        ext = ext.replace(".", "").lower()
        if target_format not in dicts[ext]:
            return f"抱歉，目前系统不支持将{ext}转换为{target_format}。当前{ext}仅支持转换为：{dicts[ext]}。"

        json_string = {
            "method": "transfer",
            "file_hash": file_hash,
            "file_name": file_name,
            "download_url": download_url,
            "target_format": target_format
        }
        json_string = json.dumps(json_string)

        self.payload = {
            'jsonBody': (None, json_string)
        }

        logging.info(f"格式转化参数:{self.payload}")

    def _exec_format_conversion(self) -> Dict:

        try:
            # 4. 发送 POST 请求
            response = requests.post(settings.DOCUMENT_CONTENT_EXTRA_URL, files=self.payload)

            logging.info(f"Status Code: {response.status_code}")
            logging.info(f"Response Body: {response.text}")
            output = response.json()['data']['file_url']
            return output
        except:
            return "抱歉，系统暂时无法完成转换。请检查文件内容是否完整，或稍后重新尝试。"


def register_format_conversion_tools(toolkit) -> None:
    """注册文档格式转化工具 Toolkit

    Args:
        toolkit: AgentScope 的 Toolkit 实例
    """
    formatconversion_tool = DocumentFormatConversionTool()

    toolkit.register_tool_function(
        tool_func=formatconversion_tool.exec,
        func_name=formatconversion_tool.name,
        func_description=formatconversion_tool.description,
    )
    print(f"   🏢 注册文档格式转化工具: {formatconversion_tool.name} ✓")


