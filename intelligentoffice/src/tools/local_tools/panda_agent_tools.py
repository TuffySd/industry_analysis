"""
PANDA_AGENT系统本地工具

提供与PANDA_AGENT系统交互的本地工具，通过HTTP请求直接与PANDA_AGENT服务器通信。
"""
import os
import json
import asyncio
import aiohttp
import time
from typing import Dict, Any, Optional
from agentscope.message import TextBlock
from src.app.config import settings
from agentscope.tool import ToolResponse


# 工具元数据
TOOL_METADATA = {
    "name": "panda_agent_interaction",
    "description": "与PANDA_AGENT系统交互工具，支持任务提交、文件上传下载、状态查询等功能。",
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


class PandaAgentHealthCheckTool:
    """检查PANDA_AGENT服务健康状态工具"""
    
    name = "panda_agent_health_check"
    description = (
        "检查PANDA_AGENT服务的健康状态。"
        "返回 JSON 格式：服务健康状态信息。"
    )

    def __init__(self):
        self.api_base_url = settings.PANDA_AGENT_API_BASE_URL

    def execute(self, **kwargs) -> ToolResponse:
        """检查PANDA_AGENT服务健康状态"""
        try:
            import requests
            
            response = requests.get(
                f"{self.api_base_url}/api/v1/health",
                timeout=30
            )
            
            if response.status_code == 200:
                return _to_text_response(response.json())
            elif response.status_code == 503:
                return _to_text_response({"error": f"服务不可用，状态码: {response.status_code}, 错误: {response.text}"})
            else:
                return _to_text_response({"error": f"健康检查失败，状态码: {response.status_code}, 错误: {response.text}"})
                
        except Exception as e:
            return _error_response(f"健康检查异常: {str(e)}")


class PandaAgentSubmitTaskTool:
    """提交任务到PANDA_AGENT系统工具"""
    
    name = "panda_agent_submit_task"
    description = (
        "提交任务到PANDA_AGENT系统。"
        "必传参数：message（任务消息），类型为string；"
        "可选参数：file_ids（文件ID列表）,类型为List。"
        "返回 JSON 格式：{\"task_id\": \"任务ID\", \"message\": \"任务提交成功\"}。"
    )

    def __init__(self, default_user_id: str = None, 
                 default_conversation_id: str = None):
        self.api_base_url = settings.PANDA_AGENT_API_BASE_URL
        self.default_user_id = default_user_id or settings.PANDA_AGENT_DEFAULT_USER_ID
        self.default_conversation_id = default_conversation_id or settings.PANDA_AGENT_DEFAULT_CONVERSATION_ID

    def execute(self, message: str, file_ids: Optional[list] = None, 
               user_id: Optional[str] = None, conversation_id: Optional[str] = None, **kwargs) -> ToolResponse:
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
            
            import requests
            
            response = requests.post(
                f"{self.api_base_url}/api/v1/chat",
                json=payload,
                timeout=30
            )
            
            if response.status_code == 202:
                result = response.json()
                return _to_text_response({"task_id": result.get("task_id"), "message": f"任务已提交成功，任务ID: {result.get('task_id')}"})
            else:
                return _to_text_response({"error": f"任务提交失败，状态码: {response.status_code}, 错误: {response.text}"})
                
        except Exception as e:
            return _error_response(f"任务提交异常: {str(e)}")


class PandaAgentQueryTaskTool:
    """查询PANDA_AGENT任务状态工具"""
    
    name = "panda_agent_query_task"
    description = (
        "查询PANDA_AGENT任务状态。"
        "必传参数：task_id（任务ID）；"
        "可选参数：user_id（用户ID）。"
        "返回 JSON 格式：任务详细信息。"
    )

    def __init__(self, default_user_id: str = None):
        self.api_base_url = settings.PANDA_AGENT_API_BASE_URL
        self.default_user_id = default_user_id or settings.PANDA_AGENT_DEFAULT_USER_ID

    def execute(self, task_id: str, user_id: Optional[str] = None, **kwargs) -> ToolResponse:
        """查询任务状态"""
        try:
            user_id = user_id or self.default_user_id
            
            import requests
            
            response = requests.get(
                f"{self.api_base_url}/api/v1/tasks/{task_id}",
                params={"user_id": user_id},
                timeout=30
            )
            
            if response.status_code == 200:
                return _to_text_response(response.json())
            else:
                return _to_text_response({"error": f"任务查询失败，状态码: {response.status_code}, 错误: {response.text}"})
                
        except Exception as e:
            return _error_response(f"任务查询异常: {str(e)}")

class PandaAgentUploadFileTool:
    """上传文件到PANDA_AGENT系统工具"""
    
    name = "panda_agent_upload_file"
    description = (
        "上传文件到PANDA_AGENT系统。"
        "必传参数：file_path（文件路径）；"
        "可选参数：user_id（用户ID）。"
        "返回 JSON 格式：{\"file_id\": \"文件ID\", \"filename\": \"文件名\", \"message\": \"文件上传成功\"}。"
    )

    def __init__(self, default_user_id: str = None):
        self.api_base_url = settings.PANDA_AGENT_API_BASE_URL
        self.default_user_id = default_user_id or settings.PANDA_AGENT_DEFAULT_USER_ID
    def _validate_file_path(self, file_path: str) -> bool:
        """验证文件路径安全性"""
        if not file_path:
            return False
        # 检查是否包含路径遍历攻击
        if ".." in file_path:
            return False
        # 检查文件是否存在
        return os.path.exists(file_path) and os.path.isfile(file_path)
    
    def execute(self, file_path: str, user_id: Optional[str] = None, **kwargs) -> ToolResponse:
        """上传文件到PANDA_AGENT系统"""
        try:
            if not self._validate_file_path(file_path):
                return _error_response(f"文件路径无效或文件不存在: {file_path}")
            
            user_id = user_id or self.default_user_id
            
            import requests
            
            with open(file_path, 'rb') as f:
                files = {
                    'file': (os.path.basename(file_path), f, 'application/octet-stream')
                }
                data = {'user_id': user_id}
                
                response = requests.post(
                    f"{self.api_base_url}/api/v1/files/upload",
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
                
                return _to_text_response({
                    "file_id": result.get("file_id"), 
                    "filename": result.get("filename"),
                    "message": f"文件上传成功，文件ID: {result.get('file_id')}, 文件名: {result.get('filename')}"
                })
            else:
                return _to_text_response({"error": f"文件上传失败，状态码: {response.status_code}, 错误: {response.text}"})
                
        except Exception as e:
            return _error_response(f"文件上传异常: {str(e)}")

class PandaAgentBatchUploadFileTool:
    """批量上传文件到PANDA_AGENT系统工具"""
    
    name = "panda_agent_batch_upload_file"
    description = (
        "批量上传文件到PANDA_AGENT系统。"
        "必传参数：file_paths（文件路径列表）；"
        "可选参数：user_id（用户ID）。"
        "返回 JSON 格式：[{\"file_id\": \"文件ID\", \"filename\": \"文件名\"}, ...]。"
    )

    def __init__(self, default_user_id: str = None):
        self.api_base_url = settings.PANDA_AGENT_API_BASE_URL
        self.default_user_id = default_user_id or settings.PANDA_AGENT_DEFAULT_USER_ID

    def _validate_file_path(self, file_path: str) -> bool:
        """验证文件路径安全性"""
        if not file_path:
            return False
        # 检查是否包含路径遍历攻击
        if ".." in file_path:
            return False
        # 检查文件是否存在
        return os.path.exists(file_path) and os.path.isfile(file_path)
    
    def execute(self, file_paths: list, user_id: Optional[str] = None, **kwargs) -> ToolResponse:
        """批量上传文件到PANDA_AGENT系统"""
        try:
            # 验证所有文件路径
            invalid_files = []
            valid_files = []
            for file_path in file_paths:
                if not self._validate_file_path(file_path):
                    invalid_files.append(file_path)
                else:
                    valid_files.append(file_path)
            
            if invalid_files:
                return _error_response(f"以下文件路径无效或文件不存在: {invalid_files}")
            
            if not valid_files:
                return _error_response("没有有效的文件可供上传")
            
            user_id = user_id or self.default_user_id
            uploaded_files = []
            
            import requests
            
            # 逐个上传文件
            for file_path in valid_files:
                with open(file_path, 'rb') as f:
                    files = {
                        'file': (os.path.basename(file_path), f, 'application/octet-stream')
                    }
                    data = {'user_id': user_id}
                    
                    response = requests.post(
                        f"{self.api_base_url}/api/v1/files/upload",
                        files=files,
                        data=data,
                        timeout=60
                    )
                
                if response.status_code == 200:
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
                else:
                    return _to_text_response({"error": f"文件上传失败，状态码: {response.status_code}, 错误: {response.text}，文件: {file_path}"})
            
            return _to_text_response(uploaded_files)
                
        except Exception as e:
            return _error_response(f"批量文件上传异常: {str(e)}")

class PandaAgentDownloadFileTool:
    """从PANDA_AGENT系统下载文件工具"""
    
    name = "panda_agent_download_file"
    description = (
        "从PANDA_AGENT系统下载文件。"
        "必传参数：file_id（文件ID）；"
        "可选参数：save_path（保存路径）、user_id（用户ID）。"
        "返回 JSON 格式：{\"file_id\": \"文件ID\", \"save_path\": \"保存路径\", \"message\": \"文件下载成功\"}。"
    )

    def __init__(self, default_user_id: str = None):
        self.api_base_url = settings.PANDA_AGENT_API_BASE_URL
        self.default_user_id = default_user_id or settings.PANDA_AGENT_DEFAULT_USER_ID

    def execute(self, file_id: str, save_path: Optional[str] = None, user_id: Optional[str] = None, **kwargs) -> ToolResponse:
        """从PANDA_AGENT系统下载文件"""
        try:
            user_id = user_id or self.default_user_id
            
            import requests
            import tempfile
            import os
            
            response = requests.get(
                f"{self.api_base_url}/api/v1/files/{file_id}/download",
                params={"user_id": user_id},
                timeout=60
            )
            
            # 检查响应状态码
            if response.status_code == 200:
                # 验证响应头信息
                content_type = response.headers.get('Content-Type', '')
                content_disposition = response.headers.get('Content-Disposition', '')
                content_length = response.headers.get('Content-Length', '')
                
                # 如果没有提供保存路径，则创建临时文件
                if save_path is None:
                    # 从 Content-Disposition 头获取文件名
                    filename = "downloaded_file"
                    if content_disposition and 'filename=' in content_disposition:
                        # 提取文件名
                        filename_part = content_disposition.split('filename=')[1]
                        # 处理带引号的文件名
                        if filename_part.startswith('"') and filename_part.endswith('"'):
                            filename = filename_part[1:-1]
                        else:
                            filename = filename_part
                    
                    # 创建临时文件路径
                    save_path = os.path.join(tempfile.gettempdir(), filename)
                
                # 保存文件
                with open(save_path, 'wb') as f:
                    f.write(response.content)
                
                return _to_text_response({
                    "file_id": file_id,
                    "save_path": save_path,
                    "content_type": content_type,
                    "content_disposition": content_disposition,
                    "content_length": content_length,
                    "message": f"文件下载成功，已保存到: {save_path}"
                })
            elif response.status_code == 401:
                return _to_text_response({"error": "文件下载失败，鉴权失败"})
            elif response.status_code == 403:
                return _to_text_response({"error": "文件下载失败，无权访问该文件"})
            elif response.status_code == 404:
                return _to_text_response({"error": "文件下载失败，文件不存在"})
            else:
                return _to_text_response({"error": f"文件下载失败，状态码: {response.status_code}, 错误: {response.text}"})
                
        except Exception as e:
            return _error_response(f"文件下载异常: {str(e)}")


class PandaAgentCancelTaskTool:
    """取消PANDA_AGENT系统中的任务工具"""
    
    name = "panda_agent_cancel_task"
    description = (
        "取消PANDA_AGENT系统中的任务。"
        "必传参数：task_id（任务ID）；"
        "可选参数：user_id（用户ID）。"
        "返回 JSON 格式：{\"task_id\": \"任务ID\", \"message\": \"任务已取消成功\"}。"
    )

    def __init__(self, default_user_id: str = None):
        self.api_base_url = settings.PANDA_AGENT_API_BASE_URL
        self.default_user_id = default_user_id or settings.PANDA_AGENT_DEFAULT_USER_ID

    def execute(self, task_id: str, user_id: Optional[str] = None, **kwargs) -> ToolResponse:
        """取消任务"""
        try:
            user_id = user_id or self.default_user_id
            
            import requests
            
            response = requests.post(
                f"{self.api_base_url}/api/v1/tasks/{task_id}/cancel",
                params={"user_id": user_id},
                timeout=30
            )
            
            if response.status_code == 200:
                result = response.json()
                return _to_text_response({
                    "task_id": result.get("task_id"),
                    "message": f"任务已取消成功，任务ID: {result.get('task_id')}"
                })
            else:
                return _to_text_response({"error": f"任务取消失败，状态码: {response.status_code}, 错误: {response.text}"})
                
        except Exception as e:
            return _error_response(f"任务取消异常: {str(e)}")


class PandaAgentQueryApprovalTool:
    """查询PANDA_AGENT系统中的审批信息工具"""
    
    name = "panda_agent_query_approval"
    description = (
        "查询PANDA_AGENT系统中的审批信息。"
        "必传参数：approval_id（审批ID）；"
        "可选参数：user_id（用户ID）。"
        "返回 JSON 格式：审批详细信息。"
    )

    def __init__(self, default_user_id: str = None):
        self.api_base_url = settings.PANDA_AGENT_API_BASE_URL
        self.default_user_id = default_user_id or settings.PANDA_AGENT_DEFAULT_USER_ID

    def execute(self, approval_id: str, user_id: Optional[str] = None, **kwargs) -> ToolResponse:
        """查询审批详情"""
        try:
            user_id = user_id or self.default_user_id
            
            import requests
            
            response = requests.get(
                f"{self.api_base_url}/api/v1/approvals/{approval_id}",
                params={"user_id": user_id},
                timeout=30
            )
            
            if response.status_code == 200:
                return _to_text_response(response.json())
            else:
                return _to_text_response({"error": f"审批查询失败，状态码: {response.status_code}, 错误: {response.text}"})
                
        except Exception as e:
            return _error_response(f"审批查询异常: {str(e)}")


class PandaAgentApproveDecisionTool:
    """对PANDA_AGENT系统中的审批进行决策工具"""
    
    name = "panda_agent_approve_decision"
    description = (
        "对PANDA_AGENT系统中的审批进行决策。"
        "必传参数：approval_id（审批ID）、decision（决策，approve或deny）；"
        "可选参数：comment（备注信息）、user_id（用户ID）。"
        "返回 JSON 格式：{\"approval_id\": \"审批ID\", \"decision\": \"决策\", \"message\": \"审批决策已提交\"}。"
    )

    def __init__(self, default_user_id: str = None):
        self.api_base_url = settings.PANDA_AGENT_API_BASE_URL
        self.default_user_id = default_user_id or settings.PANDA_AGENT_DEFAULT_USER_ID

    def execute(self, approval_id: str, decision: str, comment: str = "审批决策", 
               user_id: Optional[str] = None, **kwargs) -> ToolResponse:
        """审批决策"""
        try:
            user_id = user_id or self.default_user_id
            
            import requests
            
            payload = {
                "decision": decision,
                "comment": comment
            }
            
            response = requests.post(
                f"{self.api_base_url}/api/v1/approvals/{approval_id}/decision",
                json=payload,
                params={"user_id": user_id},
                timeout=30
            )
            
            if response.status_code == 200:
                result = response.json()
                return _to_text_response({
                    "approval_id": result.get("approval_id"),
                    "decision": result.get("decision"),
                    "message": f"审批决策已提交，审批ID: {result.get('approval_id')}, 决策: {result.get('decision')}"
                })
            else:
                return _to_text_response({"error": f"审批决策提交失败，状态码: {response.status_code}, 错误: {response.text}"})
                
        except Exception as e:
            return _error_response(f"审批决策异常: {str(e)}")


def register_panda_agent_tools(
    toolkit,
    default_user_id: str = None,
    default_conversation_id: str = None,
) -> None:
    """
    将PANDA_AGENT交互相关本地工具注册到Toolkit。
    
    Args:
        toolkit: AgentScope Toolkit 实例
        default_user_id: 默认用户ID
        default_conversation_id: 默认会话ID
    """
    tools = (
        PandaAgentHealthCheckTool(),
        PandaAgentSubmitTaskTool(default_user_id, default_conversation_id),
        PandaAgentQueryTaskTool(default_user_id),
        PandaAgentUploadFileTool(default_user_id),
        PandaAgentBatchUploadFileTool(default_user_id),
        PandaAgentDownloadFileTool(default_user_id),
        PandaAgentCancelTaskTool(default_user_id),
        PandaAgentQueryApprovalTool(default_user_id),
        PandaAgentApproveDecisionTool(default_user_id),
    )

    for tool in tools:
        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
        print(f"   📤 注册PANDA_AGENT工具: {tool.name} ✓")

def register_panda_agent_health_check_tool(toolkit) -> None:
    """注册PANDA_AGENT健康检查工具"""
    tool = PandaAgentHealthCheckTool()
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"   📤 注册PANDA_AGENT工具: {tool.name} ✓")


def register_panda_agent_submit_task_tool(toolkit, 
                                  default_user_id: str = None, 
                                  default_conversation_id: str = None) -> None:
    """注册PANDA_AGENT提交任务工具"""
    tool = PandaAgentSubmitTaskTool(default_user_id, default_conversation_id)
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"   📤 注册PANDA_AGENT工具: {tool.name} ✓")


def register_panda_agent_query_task_tool(toolkit, 
                                 default_user_id: str = None) -> None:
    """注册PANDA_AGENT查询任务工具"""
    tool = PandaAgentQueryTaskTool(default_user_id)
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"   📤 注册PANDA_AGENT工具: {tool.name} ✓")


def register_panda_agent_upload_file_tool(toolkit, 
                                  default_user_id: str = None) -> None:
    """注册PANDA_AGENT上传文件工具"""
    tool = PandaAgentUploadFileTool(default_user_id)
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"   📤 注册PANDA_AGENT工具: {tool.name} ✓")

def register_panda_agent_batch_upload_file_tool(toolkit, 
                                         default_user_id: str = None) -> None:
    """注册PANDA_AGENT批量上传文件工具"""
    tool = PandaAgentBatchUploadFileTool(default_user_id)
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"   📤 注册PANDA_AGENT工具: {tool.name} ✓")


def register_panda_agent_download_file_tool(toolkit, 
                                    default_user_id: str = None) -> None:
    """注册PANDA_AGENT下载文件工具"""
    tool = PandaAgentDownloadFileTool(default_user_id)
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"   📤 注册PANDA_AGENT工具: {tool.name} ✓")


def register_panda_agent_cancel_task_tool(toolkit, 
                                  default_user_id: str = None) -> None:
    """注册PANDA_AGENT取消任务工具"""
    tool = PandaAgentCancelTaskTool(default_user_id)
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"   📤 注册PANDA_AGENT工具: {tool.name} ✓")


def register_panda_agent_query_approval_tool(toolkit, 
                                     default_user_id: str = None) -> None:
    """注册PANDA_AGENT查询审批工具"""
    tool = PandaAgentQueryApprovalTool(default_user_id)
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"   📤 注册PANDA_AGENT工具: {tool.name} ✓")


def register_panda_agent_approve_decision_tool(toolkit, 
                                       default_user_id: str = None) -> None:
    """注册PANDA_AGENT审批决策工具"""
    tool = PandaAgentApproveDecisionTool(default_user_id)
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"   📤 注册PANDA_AGENT工具: {tool.name} ✓")
