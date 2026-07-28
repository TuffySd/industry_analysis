"""
本地工具模块

提供文件读取和 shell 命令执行等基础工具，
让智能体能够访问 SKILL.md 文件中的技能指令。
"""
import os
import asyncio
from typing import Dict, Any

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock


class FileReadTool:
    """文件读取工具 - 读取文本文件内容
    
    用于读取技能指令文件（如 SKILL.md）或其他文本文件。
    """
    
    name = "read_file"
    description = "读取文本文件内容。用于读取技能指令文件（如 SKILL.md）或其他文本文件。参数 file_path 为文件路径，可以是相对路径（相对于项目根目录）或绝对路径。"
    
    def __init__(self, backend_dir: str = None):
        """
        Args:
            backend_dir: 项目根目录，用于解析相对路径
        """
        self._backend_dir = backend_dir or self._detect_backend_dir()
    
    def _detect_backend_dir(self) -> str:
        """自动检测项目根目录"""
        current_dir = os.path.dirname(os.path.abspath(__file__))
        # local_tools -> tools -> src -> backend
        return os.path.dirname(os.path.dirname(os.path.dirname(current_dir)))
    
    def execute(self, file_path: str) -> ToolResponse:
        """读取文本文件内容

        Args:
            file_path: 文件路径，可以是相对路径（相对于项目根目录）或绝对路径

        Returns:
            ToolResponse 包含文件内容或错误信息
        """
        # 安全检查：防止路径遍历攻击
        if ".." in file_path:
            return ToolResponse(
                content=[TextBlock(type="text", text="错误：文件路径不能包含 '..'")]
            )

        # 如果是相对路径，转换为绝对路径
        if not os.path.isabs(file_path):
            file_path = os.path.join(self._backend_dir, file_path)

        # 检查文件是否存在
        if not os.path.exists(file_path):
            return ToolResponse(
                content=[TextBlock(type="text", text=f"错误：文件不存在: {file_path}")]
            )

        # 检查是否为文件
        if not os.path.isfile(file_path):
            return ToolResponse(
                content=[TextBlock(type="text", text=f"错误：路径不是文件: {file_path}")]
            )

        # 限制文件大小（最大 1MB）
        file_size = os.path.getsize(file_path)
        max_size = 1 * 1024 * 1024  # 1MB
        if file_size > max_size:
            return ToolResponse(
                content=[TextBlock(type="text", text=f"错误：文件过大 ({file_size} 字节)，最大支持 {max_size} 字节")]
            )

        try:
            with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()
            return ToolResponse(
                content=[TextBlock(type="text", text=content)]
            )
        except UnicodeDecodeError:
            return ToolResponse(
                content=[TextBlock(type="text", text=f"错误：无法解码文件（可能不是文本文件）: {file_path}")]
            )
        except Exception as e:
            return ToolResponse(
                content=[TextBlock(type="text", text=f"读取文件错误: {str(e)}")]
            )
    
    def get_schema(self) -> Dict[str, Any]:
        """获取工具 schema"""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "文件路径，可以是相对路径（相对于项目根目录）或绝对路径"
                    }
                },
                "required": ["file_path"]
            }
        }


class ShellExecuteTool:
    """Shell 命令执行工具
    
    用于执行系统命令，如查看文件、目录列表等。
    注意：此工具仅用于读取操作，禁止执行危险命令。
    """
    
    name = "execute_shell"
    description = "执行 shell 命令并返回结果。用于执行系统命令查看文件内容或目录结构。参数 command 为要执行的命令，timeout 为超时时间（秒）。注意：仅用于读取操作，禁止执行危险命令。"
    
    # 禁止的危险命令列表
    DANGEROUS_COMMANDS = ["rm", "rmdir", "del", "format", "mkfs", "dd"]
    # 禁止的特殊字符
    DANGEROUS_CHARS = [">", ">>", "|", "&", ";", "$", "`", "${"]
    
    def execute(self, command: str, timeout: int = 30) -> ToolResponse:
        """执行 shell 命令并返回结果

        Args:
            command: 要执行的 shell 命令
            timeout: 命令超时时间（秒），默认 30 秒

        Returns:
            ToolResponse 包含命令输出或错误信息
        """
        # 安全检查：禁止危险命令
        command_lower = command.lower()
        for dangerous in self.DANGEROUS_COMMANDS:
            if dangerous in command_lower.split():
                return ToolResponse(
                    content=[TextBlock(type="text", text=f"错误：禁止执行危险命令: {dangerous}")]
                )
        
        # 安全检查：禁止危险字符
        for char in self.DANGEROUS_CHARS:
            if char in command:
                return ToolResponse(
                    content=[TextBlock(type="text", text=f"错误：命令包含禁止的字符: {char}")]
                )

        try:
            process = asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            
            async def _run():
                proc = await process
                try:
                    stdout, stderr = await asyncio.wait_for(
                        proc.communicate(),
                        timeout=timeout
                    )
                except asyncio.TimeoutError:
                    proc.kill()
                    return None, None, True
                
                return stdout, stderr, False
            
            loop = asyncio.get_event_loop()
            stdout, stderr, timed_out = loop.run_until_complete(_run())
            
            if timed_out:
                return ToolResponse(
                    content=[TextBlock(type="text", text=f"错误：命令执行超时（{timeout}秒）")]
                )

            result = ""
            if stdout:
                result += stdout.decode("utf-8", errors="replace")
            if stderr:
                result += f"\n[stderr]: {stderr.decode('utf-8', errors='replace')}"

            return ToolResponse(
                content=[TextBlock(type="text", text=result if result else "命令执行成功，无输出")]
            )
        except Exception as e:
            return ToolResponse(
                content=[TextBlock(type="text", text=f"执行命令错误: {str(e)}")]
            )
    
    async def execute_async(self, command: str, timeout: int = 30) -> ToolResponse:
        """异步执行 shell 命令并返回结果

        Args:
            command: 要执行的 shell 命令
            timeout: 命令超时时间（秒），默认 30 秒

        Returns:
            ToolResponse 包含命令输出或错误信息
        """
        # 安全检查：禁止危险命令
        command_lower = command.lower()
        for dangerous in self.DANGEROUS_COMMANDS:
            if dangerous in command_lower.split():
                return ToolResponse(
                    content=[TextBlock(type="text", text=f"错误：禁止执行危险命令: {dangerous}")]
                )
        
        # 安全检查：禁止危险字符
        for char in self.DANGEROUS_CHARS:
            if char in command:
                return ToolResponse(
                    content=[TextBlock(type="text", text=f"错误：命令包含禁止的字符: {char}")]
                )

        try:
            process = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=timeout
                )
            except asyncio.TimeoutError:
                process.kill()
                return ToolResponse(
                    content=[TextBlock(type="text", text=f"错误：命令执行超时（{timeout}秒）")]
                )

            result = ""
            if stdout:
                result += stdout.decode("utf-8", errors="replace")
            if stderr:
                result += f"\n[stderr]: {stderr.decode('utf-8', errors='replace')}"

            return ToolResponse(
                content=[TextBlock(type="text", text=result if result else "命令执行成功，无输出")]
            )
        except Exception as e:
            return ToolResponse(
                content=[TextBlock(type="text", text=f"执行命令错误: {str(e)}")]
            )
    
    def get_schema(self) -> Dict[str, Any]:
        """获取工具 schema"""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "要执行的 shell 命令"
                    },
                    "timeout": {
                        "type": "integer",
                        "description": "命令超时时间（秒），默认 30 秒",
                        "default": 30
                    }
                },
                "required": ["command"]
            }
        }


def register_local_tools(toolkit, backend_dir: str = None) -> None:
    """
    注册本地工具到 Toolkit
    
    Args:
        toolkit: AgentScope Toolkit 实例
        backend_dir: 项目根目录（可选）
    """
    file_tool = FileReadTool(backend_dir=backend_dir)
    shell_tool = ShellExecuteTool()
    
    # 注册文件读取工具
    toolkit.register_tool_function(
        tool_func=file_tool.execute,
        func_name=file_tool.name,
        func_description=file_tool.description,
    )
    print(f"   📁 注册文件读取工具: {file_tool.name} ✓")
    
    # # 注册 shell 命令工具（异步版本）
    # toolkit.register_tool_function(
    #     tool_func=shell_tool.execute_async,
    #     func_name=shell_tool.name,
    #     func_description=shell_tool.description,
    # )
    # print(f"   🖥️ 注册 shell 命令工具: {shell_tool.name} ✓")
