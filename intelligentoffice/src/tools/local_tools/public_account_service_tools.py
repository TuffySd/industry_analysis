"""
服务号相关本地工具

提供与服务号内容查询相关的本地工具，包括根据服务号名称获取ID和根据ID获取文章内容。
"""

import json
import requests
import tempfile
import time
from typing import Any
from agentscope.message import TextBlock
from agentscope.tool import ToolResponse
from src.app.config import settings
from .panda_agent_user_permission_tools import check_user_permission, USER_PERMISSION_DENIED_MESSAGE


# 工具元数据
TOOL_METADATA = {
    "name": "public_account_tools",
    "description": "服务号相关工具，包括服务号ID查询和文章内容获取。",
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


class GetPubIdTool:
    """根据服务号名称获取服务号ID工具"""

    name = "get_pub_id"
    description = (
        "根据服务号名称模糊匹配获取服务号ID。"
        "必传参数：pub_name（服务号名称）。"
        "返回 JSON 格式：[{\"puid\": \"服务号ID\", \"puName\": \"服务号名称\"}]。"
    )

    def __init__(self, api_base_url: str = None, default_user_id: str = None):
        self.api_base_url = api_base_url or settings.PUB_ACCOUNT_SERVICE_API_BASE_URL
        self.default_user_id = default_user_id

    def execute(self, pub_name: str, **kwargs) -> ToolResponse:
        """根据服务号名称获取服务号ID"""
        try:
             # 预先步骤，检测当前用户是否有权限，如果没有权限，直接退出
            is_authorized = check_user_permission(self.default_user_id)
            if not is_authorized:
                return _error_response(USER_PERMISSION_DENIED_MESSAGE)
            if not pub_name:
                return _error_response("服务号名称不能为空")

            payload = {
                "puName": pub_name
            }

            # 先尝试第一次请求，设置较短的超时时间
            response = requests.post(
                f"{self.api_base_url}/pu/follow/puInfoByPuName/search",
                json=payload,
                timeout=30
            )

            # 如果第一次请求超时，尝试第二次请求，增加超时时间
            if response.status_code == 408 or (response.status_code >= 500 and response.status_code < 600):
                # 重试一次，增加超时时间为60秒
                response = requests.post(
                    f"{self.api_base_url}/pu/follow/puInfoByPuName/search",
                    json=payload,
                    timeout=60
                )

            if response.status_code == 200:
                result = response.json()
                if result.get("code") == 200:
                    if result.get("data", []):
                        return _to_text_response(result.get("data", []))
                    else:
                        return _error_response(f"查询失败: 未找到{pub_name}服务号信息，请确认公众号名称是否正确。")
                else:
                    return _error_response(f"查询失败: {result.get('msg', '未知错误')}")
            else:
                return _error_response(f"请求失败，状态码: {response.status_code}")

        except requests.exceptions.Timeout:
            # 如果是超时异常，尝试重试一次
            try:
                response = requests.post(
                    f"{self.api_base_url}/pu/follow/puInfoByPuName/search",
                    json=payload,
                    timeout=60
                )
                if response.status_code == 200:
                    result = response.json()
                    if result.get("code") == 200:
                        return _to_text_response(result.get("data", []))
                    else:
                        return _error_response(f"查询失败: {result.get('msg', '未知错误')}")
                else:
                    return _error_response(f"请求失败，状态码: {response.status_code}")
            except Exception as retry_e:
                return _error_response(f"重试查询异常: {str(retry_e)}")
        except Exception as e:
            return _error_response(f"查询异常: {str(e)}")


class GetPubContentTool:
    """根据服务号ID获取文章内容工具"""

    name = "get_pub_content"
    description = (
        "根据服务号ID查询推文正文内容。"
        "必传参数：pub_id（服务号ID）。"
        "可选参数：days_back（回溯天数，固定为7），max_articles（最大文章数，默认30）。"
        "返回 JSON 格式：{\"pub_name\": \"服务号名称\", \"articles\": [{\"title\": \"文章标题\", \"publish_date\": \"发布日期\", \"content\": \"文章内容\"}]}"
    )

    def __init__(self, api_base_url: str = None):
        self.api_base_url = api_base_url or settings.PUB_ACCOUNT_SERVICE_API_BASE_URL

    def execute(self, pub_id: str, days_back: int = 7, max_articles: int = 30, pub_name: str = "",
                **kwargs) -> ToolResponse:
        """根据服务号ID获取文章内容"""
        try:
            if not pub_id:
                return _error_response("服务号ID不能为空")

            # 计算时间范围（这里简化处理，实际应用中需要计算工作日）
            import datetime
            end_time = datetime.datetime.now()
            start_time = end_time - datetime.timedelta(days=days_back)  # 简化处理，实际应该考虑工作日

            payload = {
                "currentPage": 1,
                "pageSize": min(max_articles, 30),  # 最大值为30
                "puIdList": [pub_id],
                "startSentTime": start_time.strftime("%Y-%m-%d %H:%M:%S"),
                "endSentTime": end_time.strftime("%Y-%m-%d %H:%M:%S")
            }

            response = requests.post(
                f"{self.api_base_url}/richmedia/message/historyMsgContentByPuIds/search",
                json=payload,
                timeout=30
            )

            if response.status_code == 200:
                result = response.json()
                if result.get("code") == 200:
                    data = result.get("data", {})
                    article_info = data.get("articleInfo", [])

                    # 检查articles是否为空
                    if len(article_info) == 0:
                        return _error_response("未获取到文章内容")

                    articles = []
                    for article in article_info:
                        articles.append({
                            "title": article.get("title", ""),
                            "publish_date": article.get("time", ""),
                            "content": article.get("content", "")
                        })

                    # 按照要求拼接文章内容
                    concatenated_content = ""
                    for i, article in enumerate(articles):
                        if i > 0:
                            concatenated_content += "<endoftext>"
                        concatenated_content += f"服务号名：{pub_name}\n 文章标题：{article['title']}\n文章发布时间：{article['publish_date']}\n文章内容：{article['content']}"

                    # 创建临时文件并写入内容
                    temp_file = tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.txt')
                    temp_file.write(concatenated_content)
                    temp_file.close()

                    # 返回临时文件路径
                    return _to_text_response({
                        "file_path": temp_file.name
                    })
                else:
                    return _error_response(f"查询失败: {result.get('msg', '未知错误')}")
            else:
                return _error_response(f"请求失败，状态码: {response.status_code}")

        except Exception as e:
            return _error_response(f"查询异常: {str(e)}")


def register_pub_tools(toolkit, api_base_url: str = None) -> None:
    """
   将服务号相关工具注册到Toolkit。

   Args:
       toolkit: AgentScope Toolkit 实例
       api_base_url: 服务号API基础URL
   """
    tools = (
        GetPubIdTool(api_base_url),
        GetPubContentTool(api_base_url)
    )

    for tool in tools:
        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
        print(f"   📢 注册服务号工具: {tool.name} ✓")


def register_get_pub_id_tool(toolkit, 
                             api_base_url: str = None,
                             default_user_id: str = None) -> None:
    """注册获取服务号ID工具"""
    tool = GetPubIdTool(api_base_url,default_user_id=default_user_id)
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"   📢 注册服务号工具: {tool.name} ✓")


def register_get_pub_content_tool(toolkit, api_base_url: str = None) -> None:
    """注册获取服务号内容工具"""
    tool = GetPubContentTool(api_base_url)
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"   📢 注册服务号工具: {tool.name} ✓")


class SubmitPubAccountSummaryTool:
    """提交服务号总结任务工具（整合第三步、第四步、第五步）"""

    name = "submit_pub_account_summary"
    description = (
        "获取服务号文章内容、上传文件到PANDA_AGENT系统并提交总结任务。"
        "必传参数：pub_id（服务号ID）、pub_name（服务号名称）、user_message（用户消息内容）。"
        "可选参数：max_articles（最大文章数，默认100）。"
        "返回 JSON 格式：{\"task_id\": \"任务ID\", \"message\": \"任务提交结果\"}。"
    )

    def __init__(self, api_base_url: str = None, panda_agent_api_base_url: str = None,
                 default_user_id: str = None, default_conversation_id: str = None):
        self.api_base_url = api_base_url or settings.PUB_ACCOUNT_SERVICE_API_BASE_URL
        self.panda_agent_api_base_url = panda_agent_api_base_url or settings.PANDA_AGENT_API_BASE_URL
        self.default_user_id = default_user_id or settings.PANDA_AGENT_DEFAULT_USER_ID
        self.default_conversation_id = default_conversation_id or settings.PANDA_AGENT_DEFAULT_CONVERSATION_ID

    def _get_pub_content_internal(self, pub_id: str, pub_name: str, days_back: int = 7,
                                  max_articles: int = 100) -> dict:
        """内部函数：根据服务号ID获取文章内容"""
        try:
            if not pub_id:
                return {"error": "服务号ID不能为空"}
            # 计算时间范围（这里简化处理，实际应用中需要计算工作日）
            import datetime
            end_time = datetime.datetime.now()
            start_time = end_time - datetime.timedelta(days=days_back)  # 简化处理，实际应该考虑工作日

            payload = {
                "currentPage": 1,
                "pageSize": min(max_articles, 100),  # 最大值为100
                "puIdList": [pub_id],
                "startSentTime": start_time.strftime("%Y-%m-%d %H:%M:%S"),
                "endSentTime": end_time.strftime("%Y-%m-%d %H:%M:%S")
            }

            response = requests.post(
                f"{self.api_base_url}/richmedia/message/historyMsgContentByPuIds/search",
                json=payload,
                timeout=30
            )

            if response.status_code == 200:
                result = response.json()
                if result.get("code") == 200:
                    data = result.get("data", {})
                    article_info = data.get("articleInfo", [])

                    # 检查articles是否为空
                    if len(article_info) == 0:
                        return {"error": "未获取到文章内容（服务号可能没有发布内容或内容已被过滤）"}

                    articles = []
                    for article in article_info:
                        articles.append({
                            "title": article.get("title", ""),
                            "publish_date": article.get("time", ""),
                            "content": article.get("content", "")
                        })

                    # 按照要求拼接文章内容
                    concatenated_content = ""
                    for i, article in enumerate(articles):
                        if i > 0:
                            concatenated_content += "<endoftext>"
                        concatenated_content += f"服务号名：{pub_name}\n 文章标题：{article['title']}\n文章发布时间：{article['publish_date']}\n文章内容：{article['content']}"

                    # 创建临时文件并写入内容
                    temp_file = tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.txt')
                    temp_file.write(concatenated_content)
                    temp_file.close()

                    # 返回临时文件路径
                    return {"file_path": temp_file.name}
                else:
                    return {"error": f"查询失败: {result.get('msg', '未知错误')}"}
            else:
                return {"error": f"请求失败，状态码: {response.status_code}（可能是接口超时或网络问题）"}

        except requests.exceptions.Timeout:
            return {"error": "请求超时（服务号接口访问超时）"}
        except requests.exceptions.ConnectionError:
            return {"error": "连接错误（无法连接到服务号接口）"}
        except Exception as e:
            return {"error": f"查询异常: {str(e)}"}

    def _upload_file_to_panda_agent_internal(self, file_path: str) -> dict:
        """内部函数：上传文件到PANDA_AGENT系统"""
        try:
            import os

            # 验证文件路径安全性
            if not file_path or ".." in file_path or not os.path.exists(file_path) or not os.path.isfile(file_path):
                return {"error": f"文件路径无效或文件不存在: {file_path}"}

            # 上传文件
            with open(file_path, 'rb') as f:
                files = {
                    'file': (os.path.basename(file_path), f, 'application/octet-stream')
                }
                data = {'user_id': self.default_user_id}

                response = requests.post(
                    f"{self.panda_agent_api_base_url}/api/v1/files/upload",
                    files=files,
                    data=data,
                    timeout=60
                )

            if response.status_code == 200:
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
            else:
                return {"error": f"文件上传失败，状态码: {response.status_code}, 错误: {response.text}"}

        except Exception as e:
            return {"error": f"文件上传异常: {str(e)}"}

    def _submit_task_to_panda_agent_internal(self, message: str, file_ids: list) -> dict:
        """内部函数：提交任务到PANDA_AGENT系统"""
        try:
            payload = {
                "request_id": f"req_{int(time.time())}_{hash(message) & 0xffff}",
                "user_id": self.default_user_id,
                "conversation_id": self.default_conversation_id,
                "message": message,
                "files": file_ids or []
            }

            response = requests.post(
                f"{self.panda_agent_api_base_url}/api/v1/chat",
                json=payload,
                timeout=30
            )

            if response.status_code == 202:
                result = response.json()
                return {"task_id": result.get("task_id"), "message": f"任务已提交成功，任务ID: {result.get('task_id')}",
                        "task_content": message}
            else:
                return {"error": f"任务提交失败，状态码: {response.status_code}, 错误: {response.text}"}

        except Exception as e:
            return {"error": f"任务提交异常: {str(e)}"}

    def execute(self, pub_id: str, pub_name: str, user_message: str,
                max_articles: int = 100, **kwargs) -> ToolResponse:
        """
        执行服务号总结任务的完整流程（第三步到第五步）

        Args:
            pub_id: 服务号ID
            pub_name: 服务号名称
            user_message: 用户消息内容
            max_articles: 最大文章数，默认100

        Returns:
            ToolResponse: 包含任务提交结果的响应
        """
        try:
            #预先步骤
            #验证当前用户是否有权限
            is_authorized = check_user_permission(self.default_user_id)
            if not is_authorized:
                return _error_response(USER_PERMISSION_DENIED_MESSAGE)
            # 第三步：获取服务号文章内容
            content_data = self._get_pub_content_internal(
                pub_id=pub_id,
                pub_name=pub_name,
                max_articles=max_articles
            )

            # 如果返回错误信息
            if "error" in content_data:
                error_msg = content_data["error"]
                if "未获取到文章内容" in error_msg:
                    return _error_response("任务提交失败,服务号内容为空")
                else:
                    return _error_response(f"任务提交失败,服务号文章内容获取失败: {error_msg}")

            # 提取临时文件路径
            file_path = content_data.get("file_path")
            if not file_path:
                return _error_response("任务提交失败,服务号内容为空")

            # 第四步：上传文件到PANDA_AGENT系统
            upload_result = self._upload_file_to_panda_agent_internal(file_path=file_path)

            # 如果上传失败
            if "error" in upload_result:
                return _error_response(f"任务提交失败,文件上传失败: {upload_result['error']}")

            # 提取file_id和filename
            file_id = upload_result.get("file_id")
            filename = upload_result.get("filename")

            if not file_id:
                return _error_response("任务提交失败,文件上传失败")

            # 第五步：提交总结任务
            # 构造提交消息
            submit_message = f"{user_message}，需要总结的内容在 {filename} 文件中"

            submit_result = self._submit_task_to_panda_agent_internal(
                message=submit_message,
                file_ids=[file_id]
            )

            # 如果提交失败
            if "error" in submit_result:
                return _error_response(f"任务提交失败, {submit_result['error']}")

            # 返回成功结果
            return _to_text_response({
                "task_id": submit_result.get("task_id"),
                "message": submit_result.get("message", "任务已提交成功")
            })

        except Exception as e:
            return _error_response(f"任务执行异常: {str(e)}")


def register_submit_pub_account_summary_tool(toolkit,
                                             default_user_id: str = None,
                                             default_conversation_id: str = None) -> None:
    """注册提交服务号总结任务工具"""
    tool = SubmitPubAccountSummaryTool(
        default_user_id=default_user_id,
        default_conversation_id=default_conversation_id
    )
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"   📢 注册服务号工具: {tool.name} ✓")
