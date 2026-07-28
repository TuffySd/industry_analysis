"""
本地工具模块

提供文档下载工具，用于从文本中提取文档链接并下载文件。
"""
import re
import os
import tempfile
import asyncio
import aiohttp
from typing import Dict, Any, List
from urllib.parse import urlparse

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock


class DocumentDownloadTool:
    """文档下载工具
    
    用于从文本中提取文档链接并下载文件，支持多个文档链接的批量下载。
    """
    
    name = "download_documents"
    description = "从文本中提取文档链接并下载文件。参数 text 为包含文档链接的文本内容，返回下载文件的路径列表。"
    
    def __init__(self, download_dir: str = None):
        """
        Args:
            download_dir: 下载文件存储目录，默认为临时目录
        """
        if download_dir is None:
            # 使用系统临时目录
            self.download_dir = tempfile.mkdtemp(prefix="document_download_")
        else:
            self.download_dir = download_dir
        # 确保下载目录存在
        os.makedirs(self.download_dir, exist_ok=True)
    
    def extract_doc_urls(self, text: str) -> List[str]:
        """从文本中提取所有doc_urlx标签内的链接
        
        Args:
            text: 包含文档链接的文本
            
        Returns:
            文档链接列表
        """
        # 使用正则表达式匹配 <doc_urlx> 标签中的内容
        pattern = r"<doc_url\d+>(.*?)</doc_url\d+>"
        urls = re.findall(pattern, text, re.DOTALL)
        return urls
    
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
    
    async def download_files(self, urls: List[str]) -> List[str]:
        """异步下载多个文件
        
        Args:
            urls: 文件URL列表
           
        Returns:
            成功下载的文件路径列表
        """
        downloaded_paths = []
        async with aiohttp.ClientSession() as session:
            tasks = []
            for url in urls:
                filename = self.get_filename_from_url(url)
                save_path = os.path.join(self.download_dir, filename)
                # 处理文件名冲突
                counter = 1
                original_save_path = save_path
                while os.path.exists(save_path):
                    name, ext = os.path.splitext(original_save_path)
                    save_path = f"{name}_{counter}{ext}"
                    counter += 1
                
                task = self.download_file(session, url, save_path)
                tasks.append(task)
                downloaded_paths.append(save_path)
            
            # 并发执行下载任务
            results = await asyncio.gather(*tasks, return_exceptions=True)
            
            # 过滤掉失败的下载
            success_paths = []
            for i, result in enumerate(results):
                if isinstance(result, Exception):
                    print(f"下载任务出错: {result} for URL: {urls[i]}")
                    continue
                elif result is True:
                    success_paths.append(downloaded_paths[i])
                else:
                    print(f"下载失败: {urls[i]}")
                    continue
                    
        return success_paths

    def execute(self, text: str) -> ToolResponse:
        """执行文档下载任务

        Args:
            text: 包含文档链接的文本内容

        Returns:
            ToolResponse 包含下载文件路径列表或错误信息
        """
        try:
            # 提取文档链接
            urls = self.extract_doc_urls(text)
            if not urls:
                return ToolResponse(
                    content=[TextBlock(type="text", text="未找到任何文档链接")]
                )
            
            # 下载文件
            # 检查是否已在事件循环中，如果在则使用现有的事件循环而不是创建新的
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    # 在现有事件循环中运行异步函数
                    downloaded_paths = loop.run_until_complete(self.download_files(urls))
                else:
                    downloaded_paths = asyncio.run(self.download_files(urls))
            except RuntimeError:
                # 如果无法获取事件循环，则使用默认方式
                downloaded_paths = asyncio.run(self.download_files(urls))
            
            if not downloaded_paths:
                return ToolResponse(
                    content=[TextBlock(type="text", text="所有文件下载均失败")]
                )
            
            # 返回下载文件路径
            return ToolResponse(
                content=[TextBlock(type="text", text=";\n".join(downloaded_paths))]
            )
        except Exception as e:
            return ToolResponse(
                content=[TextBlock(type="text", text=f"下载过程出现错误: {str(e)}")]
            )
    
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
                    }
                },
                "required": ["text"]
            }
        }


def register_document_download_tools(toolkit, download_dir: str = None) -> None:
    """
    注册文档下载工具到 Toolkit
    
    Args:
        toolkit: AgentScope Toolkit 实例
        download_dir: 下载文件存储目录，默认为临时目录
    """
    download_tool = DocumentDownloadTool(download_dir=download_dir)
    
    # 注册文档下载工具
    toolkit.register_tool_function(
        tool_func=download_tool.execute,
        func_name=download_tool.name,
        func_description=download_tool.description,
    )
    print(f"   📁 注册文档下载工具: {download_tool.name} ✓")
