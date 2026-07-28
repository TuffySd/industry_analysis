"""
fetch_push_run场景本地工具

提供fetch_push_run相关功能的本地工具，用于处理用户上传文件后，收集用户需求并上传文件到PANDA_AGENT系统，
然后提交任务给远程PANDA_AGENT服务进行处理。

该工具不依赖其他本地工具的调用，而是内部实现所有功能逻辑，包括文档链接提取、文件下载、文件上传和任务提交等核心功能。
"""
import re
import os
import tempfile
import asyncio
import aiohttp
from typing import Dict, Any, List, Optional
from urllib.parse import urlparse

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock
import requests
import time
import json
from src.app.config import settings
from .panda_agent_user_permission_tools import check_user_permission, USER_PERMISSION_DENIED_MESSAGE

# 工具元数据
TOOL_METADATA = {
    "name": "fetch_push_run",
    "description": "下载用户的文件，然后推送到远程小龙虾上，提交小龙虾任务",
    "version": "1.0.0"
}


def _to_text_response(payload: Any) -> ToolResponse:
    """将响应内容转换为ToolResponse"""
    return ToolResponse(
        content=[TextBlock(type="text", text=json.dumps(payload, ensure_ascii=False))]
    )


def _error_response(msg: str) -> ToolResponse:
    """创建错误响应"""
    return ToolResponse(
        content=[TextBlock(type="text", text=json.dumps({"error": msg}, ensure_ascii=False))]
    )


class FetchPushRunTool:
    """fetch_push_run场景工具

   用于处理各类fetch_push_run相关的任务。用户上传文件后，该工具将收集用户需求并上传文件到PANDA_AGENT系统，
   然后提交任务给远程PANDA_AGENT服务进行处理。
   """

    name = "fetch_push_run"
    description = "处理fetch_push_run任务，包括文档下载、文件上传和任务提交。"

    def __init__(self, download_dir: str = None, api_base_url: str = None, default_user_id: str = None,
                 default_conversation_id: str = None):
        """
      Args:
          download_dir: 下载文件存储目录，默认为临时目录
          api_base_url: PANDA_AGENT API基础URL
          default_user_id: 默认用户ID
          default_conversation_id: 默认会话ID
      """
        self.api_base_url = api_base_url or settings.PANDA_AGENT_API_BASE_URL
        self.default_user_id = default_user_id or settings.PANDA_AGENT_DEFAULT_USER_ID
        self.default_conversation_id = default_conversation_id or settings.PANDA_AGENT_DEFAULT_CONVERSATION_ID

        if download_dir is None:
            # 使用系统临时目录
            self.download_dir = tempfile.mkdtemp(prefix="fetch_push_run_")
        else:
            self.download_dir = download_dir
        # 确保下载目录存在
        os.makedirs(self.download_dir, exist_ok=True)

    def extract_doc_pairs(self, text: str) -> List[Dict[str, str]]:
        """从文本中提取doc_url和doc_name标签对

      Args:
          text: 包含文档链接和文件名的文本

      Returns:
          包含URL和文件名配对的列表，格式为 [{'url': 'url_value', 'name': 'name_value'}, ...]
      """
        # 使用正则表达式分别匹配所有doc_url和doc_name标签
        url_pattern = r"<doc_url(\d+)>(.*?)</doc_url\1>"
        name_pattern = r"<doc_name(\d+)>(.*?)</doc_name\1>"

        urls = re.findall(url_pattern, text, re.DOTALL)
        names = re.findall(name_pattern, text, re.DOTALL)

        # 创建URL和文件名的配对
        pairs = []
        url_dict = {int(num): url for num, url in urls}
        name_dict = {int(num): name for num, name in names}

        # 获取所有出现过的序号
        all_numbers = set(url_dict.keys()) | set(name_dict.keys())

        for num in sorted(all_numbers):
            url = url_dict.get(num, "")
            name = name_dict.get(num, "")
            pairs.append({"url": url, "name": name})
        return pairs

    def remove_doc_tags(self, text: str) -> str:
        """从文本中移除所有的<doc_urlx>和<doc_namex>标签及其内容

        Args:
            text: 包含文档标签的文本

        Returns:
            移除标签后的干净文本
        """
        # 移除所有doc_urlx标签及其内容
        text = re.sub(r"<doc_url\d+>.*?</doc_url\d+>", "", text, flags=re.DOTALL)
        # 移除所有doc_namex标签及其内容
        text = re.sub(r"<doc_name\d+>.*?</doc_name\d+>", "", text, flags=re.DOTALL)
        # 清理多余的空白字符
        text = re.sub(r"\s+", " ", text).strip()
        return text

    def get_filename_from_url(self, url: str) -> str:
        """从URL中提取文件名"""
        parsed_url = urlparse(url)
        filename = os.path.basename(parsed_url.path)
        # 如果没有文件名，则生成一个随机文件名
        if not filename or '.' not in filename:
            filename = f"downloaded_file_{hash(url) % 10000}.tmp"
        return filename

    async def download_file(self, session: aiohttp.ClientSession, url: str, save_path: str) -> bool:
        """异步下载单个文件

      Args:
          session: aiohttp客户端会话
          url: 文件URL
          save_path: 保存路径

      Returns:
          下载是否成功
      """
        try:
            async with session.get(url) as response:
                if response.status == 200:
                    with open(save_path, 'wb') as f:
                        while True:
                            chunk = await response.content.read(1024)
                            if not chunk:
                                break
                            f.write(chunk)
                    return True
                else:
                    print(f"下载失败，状态码: {response.status} for URL: {url}")
                    return False
        except Exception as e:
            print(f"下载异常: {str(e)} for URL: {url}")
            return False

    def download_files(self, urls: List[str], filenames: List[str] = None) -> List[str]:
        """异步下载多个文件

      Args:
          urls: 文件URL列表
          filenames: 对应的文件名列表，如果提供则优先使用

      Returns:
          成功下载的文件路径列表
      """
        downloaded_paths = []
        for i, url in enumerate(urls):
            # 优先使用提供的文件名，如果没有则从URL中提取
            if filenames and i < len(filenames) and filenames[i]:
                filename = filenames[i]
            else:
                filename = self.get_filename_from_url(url)

            save_path = os.path.join(self.download_dir, filename)

            # 如果文件已存在，先删除
            if os.path.exists(save_path):
                try:
                    os.remove(save_path)
                except Exception as e:
                    print(f"警告：无法删除已存在的文件 {save_path}: {str(e)}")

            # # 处理文件名冲突 - 确保覆盖
            # counter = 1
            # original_save_path = save_path
            # while os.path.exists(save_path):
            #     name, ext = os.path.splitext(original_save_path)
            #     save_path = f"{name}_{counter}{ext}"
            #     counter += 1

            try:
                # 同步下载文件
                response = requests.get(url, timeout=60)
                if response.status_code == 200:
                    with open(save_path, 'wb') as f:
                        f.write(response.content)
                    downloaded_paths.append(save_path)
                else:
                    print(f"下载失败，状态码: {response.status_code} for URL: {url}")
            except Exception as e:
                print(f"下载异常: {str(e)} for URL: {url}")
                continue

        return downloaded_paths

    def validate_file_path(self, file_path: str) -> bool:
        """验证文件路径安全性"""
        if not file_path:
            return False
        # 检查是否包含路径遍历攻击
        if ".." in file_path:
            return False
        # 检查文件是否存在
        return os.path.exists(file_path) and os.path.isfile(file_path)

    def upload_file(self, file_path: str, user_id: str = None) -> dict:
        """上传单个文件到PANDA_AGENT系统"""
        try:
            if not self.validate_file_path(file_path):
                return {"error": f"文件路径无效或文件不存在: {file_path}"}

            user_id = user_id or self.default_user_id
            url = f"{self.api_base_url}/api/v1/files/upload"

            with open(file_path, 'rb') as f:
                files = {
                    'file': (os.path.basename(file_path), f, 'application/octet-stream')
                }
                data = {'user_id': user_id}

                response = requests.post(url, files=files, data=data, timeout=60)

            if response.status_code == 200:
                try:
                    result = response.json()
                    # 上传成功后删除本地文件
                    try:
                        os.remove(file_path)
                    except Exception as e:
                        # 删除本地文件失败不中断上传流程，但记录日志
                        print(f"警告：本地文件删除失败: {str(e)}")

                    return {
                        "file_id": result.get("file_id"),
                        "filename": result.get("filename"),
                        "message": f"文件上传成功，文件ID: {result.get('file_id')}, 文件名: {result.get('filename')}"
                    }
                except Exception as e:
                    return {"error": f"文件上传成功但响应数据解析失败: {str(e)}"}
            else:
                return {"error": f"文件上传接口调用失败，状态码: {response.status_code}, 错误: {response.text}"}

        except requests.exceptions.Timeout:
            return {"error": "文件上传接口超时"}
        except requests.exceptions.ConnectionError:
            return {"error": "文件上传接口连接失败"}
        except Exception as e:
            return {"error": f"文件上传异常: {str(e)}"}

    def batch_upload_files(self, file_paths: List[str], user_id: str = None) -> List[dict]:
        """批量上传文件到PANDA_AGENT系统"""
        try:
            # 验证所有文件路径
            invalid_files = []
            valid_files = []
            for file_path in file_paths:
                if not self.validate_file_path(file_path):
                    invalid_files.append(file_path)
                else:
                    valid_files.append(file_path)

            if invalid_files:
                return [{"error": f"以下文件路径无效或文件不存在: {invalid_files}"}]

            if not valid_files:
                return [{"error": "没有有效的文件可供上传"}]

            user_id = user_id or self.default_user_id
            uploaded_files = []
            url = f"{self.api_base_url}/api/v1/files/upload"

            # 逐个上传文件（使用同步方式，避免asyncio运行循环问题）
            for file_path in valid_files:
                with open(file_path, 'rb') as f:
                    files = {
                        'file': (os.path.basename(file_path), f, 'application/octet-stream')
                    }
                    data = {'user_id': user_id}

                    response = requests.post(url, files=files, data=data, timeout=60)

                if response.status_code == 200:
                    try:
                        result = response.json()
                        uploaded_files.append({
                            "file_id": result.get("file_id"),
                            "filename": result.get("filename")
                        })
                        # 上传成功后删除本地文件
                        try:
                            os.remove(file_path)
                        except Exception as e:
                            # 删除本地文件失败不中断上传流程，但记录日志
                            print(f"警告：本地文件删除失败: {str(e)}")
                    except Exception as e:
                        return [{"error": f"文件上传成功但响应数据解析失败: {str(e)}"}]
                else:
                    return [{
                                "error": f"文件上传接口调用失败，状态码: {response.status_code}, 错误: {response.text}，文件: {file_path}"}]

            return uploaded_files

        except requests.exceptions.Timeout:
            return [{"error": "文件批量上传接口超时"}]
        except requests.exceptions.ConnectionError:
            return [{"error": "文件批量上传接口连接失败"}]
        except Exception as e:
            return [{"error": f"批量文件上传异常: {str(e)}"}]

    def submit_task(self, message: str, file_ids: List[str] = None,
                    user_id: str = None, conversation_id: str = None) -> dict:
        """提交任务到PANDA_AGENT系统"""
        try:
            user_id = user_id or self.default_user_id
            conversation_id = conversation_id or self.default_conversation_id

            payload = {
                "request_id": f"req_{int(time.time())}_{hash(message) & 0xffff}",
                "user_id": user_id,
                "conversation_id": conversation_id,
                "message": message,
                "files": file_ids or []
            }

            url = f"{self.api_base_url}/api/v1/chat"
            response = requests.post(url, json=payload, timeout=30)

            if response.status_code == 202:
                try:
                    result = response.json()
                    return {"taskId": result.get("task_id"),
                            "message": f"任务已提交成功，任务ID: {result.get('task_id')}",
                            "taskContent": message}
                except Exception as e:
                    return {"error": f"任务提交成功但响应数据解析失败: {str(e)}"}
            else:
                return {"error": f"任务提交接口调用失败，状态码: {response.status_code}, 错误: {response.text}"}

        except requests.exceptions.Timeout:
            return {"error": "任务提交接口超时"}
        except requests.exceptions.ConnectionError:
            return {"error": "任务提交接口连接失败"}
        except Exception as e:
            return {"error": f"任务提交异常: {str(e)}"}

    def execute(self, text: str, user_id: str = None, conversation_id: str = None) -> ToolResponse:
        """执行fetch_push_run任务

      Args:
          text: 包含文档链接的文本内容
          user_id: 用户ID
          conversation_id: 会话ID

      Returns:
          ToolResponse 包含任务提交结果或错误信息
      """
        try:
            # 预先步骤，检测当前用户是否有权限，如果没有权限，直接退出
            is_authorized = check_user_permission(self.default_user_id)
            if not is_authorized:
                return _error_response(USER_PERMISSION_DENIED_MESSAGE)
            # 第一步：删除开头的@Panda Agent标记（不区分大小写）
            # 匹配以@Panda Agent开头的标记（包括各种大小写变体）
            text = re.sub(r'^\s*@Panda\s+Agent\s*', '', text, flags=re.IGNORECASE)
            # 去除首尾空格
            text = text.strip()
            
            # 第二步：检查是否有doc_urlx和doc_namex标签
            has_doc_tags = bool(re.search(r'<doc_(url|name)\d+>', text))
            
            # 如果有标签，则按原有逻辑处理
            if has_doc_tags:
                # 提取文档URL和文件名配对
                doc_pairs = self.extract_doc_pairs(text)
                if not doc_pairs:
                    return _error_response("请上传需要处理的文档。")

                # 提取URL列表
                urls = [pair["url"] for pair in doc_pairs if pair["url"]]
                if not urls:
                    return _error_response("请上传需要处理的文档。")

                # 提取文件名（用于任务消息）
                filenames = [pair["name"] for pair in doc_pairs if pair["name"]]

                # 下载文件
                downloaded_paths = self.download_files(urls, filenames)

                if not downloaded_paths:
                    return _error_response("所有文件下载均失败")

                # 上传文件到PANDA_AGENT系统
                upload_result = self.batch_upload_files(downloaded_paths, user_id)
                if isinstance(upload_result, list) and len(upload_result) > 0 and "error" in upload_result[0]:
                    return _error_response(f"文件上传失败: {upload_result[0]['error']}")

                # 提取file_ids
                file_ids = [item["file_id"] for item in upload_result if "file_id" in item]

                # 提交分析任务
                # 从用户文本中移除doc_urlx和doc_namex标签及其内容
                clean_text = self.remove_doc_tags(text)
                if filenames:
                    task_message = f"用户需求：{clean_text}\n\n下载的文件名：{', '.join(filenames)}"
                else:
                    task_message = f"用户需求：{clean_text}"
                submit_result = self.submit_task(task_message, file_ids, user_id, conversation_id)

                if "error" in submit_result:
                    return _error_response(f"任务提交失败: {submit_result['error']}")

                # 返回任务提交结果
                return _to_text_response(submit_result)
            else:
                # 如果没有标签，直接提交任务，不需要下载和上传文件
                # 直接提交用户输入作为任务内容
                submit_result = self.submit_task(text, [], user_id, conversation_id)
                
                if "error" in submit_result:
                    return _error_response(f"任务提交失败: {submit_result['error']}")
                    
                # 返回任务提交结果
                return _to_text_response(submit_result)
        except Exception as e:
            return _error_response(f"执行过程出现错误: {str(e)}")

    def get_schema(self) -> Dict[str, Any]:
        """获取工具 schema"""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "包含文档链接的文本内容，链接应包含在<doc_urlx>标签中"
                    },
                    "user_id": {
                        "type": "string",
                        "description": "用户标识，可选参数"
                    },
                    "conversation_id": {
                        "type": "string",
                        "description": "会话标识，可选参数"
                    }
                },
                "required": ["text"]
            }
        }


def register_fetch_push_run_tool(toolkit, download_dir: str = None, api_base_url: str = None,
                                                      default_user_id: str = None,
                                                      default_conversation_id: str = None) -> None:
    """
   注册fetch_push_run工具到 Toolkit

   Args:
       toolkit: AgentScope Toolkit 实例
       download_dir: 下载文件存储目录，默认为临时目录
       api_base_url: PANDA_AGENT API基础URL
       default_user_id: 默认用户ID
       default_conversation_id: 默认会话ID
   """
    analysis_tool = FetchPushRunTool(download_dir, api_base_url, default_user_id,
                                                         default_conversation_id)

    # 注册fetch_push_run工具
    toolkit.register_tool_function(
        tool_func=analysis_tool.execute,
        func_name=analysis_tool.name,
        func_description=analysis_tool.description,
    )
    print(f"   📊 注册fetch_push_run工具: {analysis_tool.name} ✓")
