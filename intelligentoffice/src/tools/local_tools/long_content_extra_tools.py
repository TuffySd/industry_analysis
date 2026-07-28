from typing import Any, Dict

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock
import requests
import base64
import json
from src.app.config import settings
import logging


# ═══════════════════════════════════════════════════════════════════════════════
# 工具实现
# ═══════════════════════════════════════════════════════════════════════════════


class LongContentExtraTool:
    name = "long_content_extra"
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

        logging.info(f"file_name:{file_name},download_url:{download_url}")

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

                logging.info(f"Status Code: {response.status_code}")
                output = response.json()['content']
                # 长文本用
                output = self._process_long_content_with_llm(output)
                return output
            else:
                response = requests.post(settings.YUYIN_CONTENT_EXTRA_URL, data=param['json'],
                                         headers={"Content-Type": "application/x-www-form-urlencoded"})
                logging.info(f"Status Code: {response.status_code}")
                output = response.json()['data']

                output = self._process_long_content_with_llm(output)

                return output

        except requests.exceptions.RequestException as e:
            logging.error(f"请求发生错误: {e}")
    # ------------------------------------------------------------------
    # 长文本后处理：滑动窗口切分 + LLM 去噪 + 整合
    # ------------------------------------------------------------------
    def _split_content_smartly(
        self,
        content: str,
        max_length: int = 100000,
        overlap: int = 200,
    ) -> list:
        """
        将长文本按滑动窗口策略切分成多个语义连贯的块。

        - 优先在中英文标点 / 空白 / 换行处自然断句，避免硬切单词或语义
        - 末尾边界处一次性收尾，杜绝重复块
        - 通过 next_start 强制前进，防止 overlap 过大导致死循环

        Args:
            content: 待切分的完整文本
            max_length: 单块最大字符数
            overlap: 相邻块之间的重叠字符数，用于上下文衔接

        Returns:
            list[str]: 切分后的文本块列表
        """
        if not content:
            return []

        if len(content) <= max_length:
            return [content]

        import re
        # 同时匹配中英文标点、空白与换行，确保中文文档也能自然断句
        split_pattern = re.compile(r"\s|[,;!?。，；！？\n]")

        chunks = []
        start = 0
        total = len(content)

        while start < total:
            end = start + max_length

            # 已到达或超过末尾：作为最后一块直接收尾，杜绝再产生重复块
            if end >= total:
                chunks.append(content[start:total])
                break

            # 在 [end-500, end] 范围内向前搜索最近的自然断句点
            search_lower = max(start + 1, end - 500)
            split_pos = None
            for i in range(end, search_lower, -1):
                if split_pattern.match(content[i - 1]):
                    split_pos = i
                    break

            if split_pos and split_pos > start:
                end = split_pos

            chunks.append(content[start:end])

            # 保证 strictly 前进，避免 overlap >= 实际推进量造成死循环
            next_start = end - overlap
            start = next_start if next_start > start else end
        return chunks

    def _call_llm(self, query: str) -> str:
        """同步调用 LLM，返回文本"""
        import httpx
        import re
        prompt = (
            "你是一位拥有20年经验的文档处理专家，擅长将冗长的转录文本精简为核心内容。\n"
            "你的任务是：\n"
            "1. 去除口语化填充词（如\"嗯\"、\"啊\"、\"这个\"、\"那个\"、\"就是\"等）\n"
            "2. 保留核心业务信息、关键决策、数据与结论\n"
            "3. 过滤冗余、重复、寒暄、闲聊等噪音内容\n"
            "4. 对非中文内容保持原文，不做翻译\n"
            "输出要求：\n"
            "- 直接输出压缩后的精简文本，不要解释\n"
            "- 保留段落结构与时间/人名/数字等关键信息\n"
        )

        # 使用 397b 模型进行内容处理
        headers = {
            "Authorization": f"{settings.DASHSCOPE_API_KEY_397}",
            "Content-Type": "application/json",
            "host": "msmpllm.spdb.com",
        }
        payload = {
            "model": settings.DASHSCOPE_MODEL_397,
            "messages": [{"role": "system", "content": prompt},{"role": "user", "content": query}],
            "temperature": 0.01,
            "max_tokens": 20000,
            "enable_thinking": False,
        }
        resp = httpx.post(
            f"{settings.DASHSCOPE_BASE_URL_397}/chat/completions",
            json=payload,
            headers=headers,
            timeout=600.0
        )

        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        return content


    def _extract_meeting_minutes(self, chunk: str) -> str:
        """
        对单个文本块调用大模型进行去噪压缩。

        Args:
            chunk: 单个文本块

        Returns:
            str: 去噪后的文本；调用失败时回退原文，避免整段丢失
        """
        query = "请处理以下文本：\n\n" + chunk

        # 关键：在 try 之前显式初始化，避免异常路径下 UnboundLocalError
        final_result = chunk
        resp = self._call_llm(query)
        logging.info(f"提取后内容+++++++++++++++++{resp}")
        return resp

    def _process_long_content_with_llm(self, content: str) -> str:
        """
        长文本去噪整合主流程：
        1. 滑动窗口切分
        2. 逐块调用大模型去噪
        3. 拼接还原为完整精简文本

        Args:
            content: 原始长文本（如语音转录全文）

        Returns:
            str: 去噪整合后的精简文本
        """
        if not content:
            return ""

        try:
            max_chunk_length = 100000
            overlap_length = 1000

            if len(content) < max_chunk_length:
                return content

            chunks = self._split_content_smartly(
                content,
                max_length=max_chunk_length,
                overlap=overlap_length,
            )

            compressed_parts = []
            for i, chunk in enumerate(chunks):
                logging.info(f"处理第 {i + 1}/{len(chunks)} 块，长度 {len(chunk)} 字符")
                compressed = self._extract_meeting_minutes(chunk)
                if compressed:
                    compressed_parts.append(compressed)

            final_result = "\n---\n".join(compressed_parts)

            summary_info = (
                "\n=== 处理总结 ===\n"
                f"原文总长度: {len(content)} 字符\n"
                f"切分块数: {len(chunks)}\n"
                f"处理后总长度: {len(final_result)} 字符\n"
            )
            logging.info(summary_info)

            return final_result

        except Exception as e:
            # 任何异常都回退原始内容，避免外部调用方拿到空数据
            logging.error(f"长文本处理异常，回退原文：{e}")
            return content


def register_long_content_extra_tools(toolkit, emp_id) -> None:
    """注册文档格式转化工具 Toolkit

    Args:
        toolkit: AgentScope 的 Toolkit 实例
    """
    contentextra_tool = LongContentExtraTool(emp_id)

    toolkit.register_tool_function(
        tool_func=contentextra_tool.exec,
        func_name=contentextra_tool.name,
        func_description=contentextra_tool.description,
    )
    print(f"   🏢 注册文件内容提取工具: {contentextra_tool.name} ✓")
