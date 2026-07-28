"""
文本翻译工具

用于智能翻译场景下的文本内容翻译，返回翻译后的结果内容。
"""
import os
import sys
from typing import Dict, Any, List, Optional
import asyncio

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock
from agentscope.model import OpenAIChatModel
from ...app.config import settings

from loguru import logger


class TranslationTextBaseTool:
    """ 翻译文本内容工具- 智能翻译场景使用
    
    用于。
    
    入参:
        query: 用户输入需要翻译的文本内容
    出参:
        str: 翻译之后的结果内容
    """
    
    name = "translation_text_tool"
    description = "对用户输入的文本内容进行翻译。参数 query 是用户输入的需要翻译的文本内容,参数language_type是翻译语种的要求。返回翻译的结果。"
    
    def __init__(self, backend_dir: str = None):
        """
        Args:
            backend_dir: 项目根目录，用于解析相对路径
        """
        self._backend_dir = backend_dir or self._detect_backend_dir()

    def _detect_backend_dir(self) -> str:
        """自动检测项目根目录"""
        current_dir = os.path.dirname(os.path.abspath(__file__))
        return os.path.dirname(os.path.dirname(os.path.dirname(current_dir)))
    
    async def execute(self, query:str, language_type:Optional[str]="英语") -> ToolResponse:
        """执行翻译工具

        Args:
            query: 用户输入需要翻译的文本内容和要求（需要翻译的语种之类）
            language_type:用户需要翻译成的语种
        Returns:
            ToolResponse 包含翻译的结果或错误信息
        """
        
        try:
            # 定义的模型信息
            logger.info(settings.HUNYUAN_MODEL_NAME)
            model = OpenAIChatModel(
                model_name = settings.HUNYUAN_MODEL_NAME,
                api_key="default",
                stream=True,
                client_kwargs={
                    "base_url":settings.HUNYUAN_MODEL_URL,
                    "default_headers":{
                        "Authorization": settings.HUNYUAN_MODEL_API_KEY
                    },
                    "timeout":1200.0
                }
            )

            logger.info(f"当前已经开始执行工具了")
            messages=[{"role":"system","content":f"你是一个专业的翻译助手，帮助用户翻译为：{language_type},仅仅输出用户要求的翻译结果"},{"role":"user","content":query}]
            
            logger.info(f"当前用户信息是：{messages}")
            
            results = await model(messages=messages)
            result =""
            async for chunk in results:
                result = chunk.content[0]["text"]
            logger.info(f"当前工具结果是：{results}")
            return ToolResponse(
                content=[TextBlock(type="text", text=result)]
            )
        except Exception as e:
            logger.error(f"翻译出现问题: {str(e)}")
            return ToolResponse(
                content=[TextBlock(type="text", text=f"翻译错误: {str(e)}")]
            )


def register_translation_base_tools(toolkit, backend_dir: str = None) -> None:
    """
    注册翻译文本内容工具到 Toolkit
    
    Args:
        toolkit: AgentScope Toolkit 实例
        backend_dir: 项目根目录（可选）
    """
    search_tool = TranslationTextBaseTool(backend_dir=backend_dir)
    
    toolkit.register_tool_function(
        tool_func=search_tool.execute,
        func_name=search_tool.name,
        func_description=search_tool.description,
    )
    print(f"   🔍 注册翻译文本内容工具: {search_tool.name} ✓")