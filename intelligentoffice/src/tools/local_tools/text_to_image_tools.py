"""
文生图工具

用于文生图场景下的文本内容生成图片的base64，返回生成图片的base64。
"""
import os
import sys
from typing import Dict, Any, List, Optional
import asyncio
import httpx
import json
import uuid

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock
from loguru import logger
from ...app.config import settings
from .base64_to_url_tools import base64ToUrl

class TextToimageBaseTool:
    """ 文生图工具- 文生图场景使用
    
    用于。
    
    入参:
        query: 用户输入需要生成图片的内容
        size: 图片的比例大小
        num_inference_steps：文生图模型推理步数  
    出参:
        str: 生成的图片url
    """
    
    name = "text_to_image_tool"
    description = "对用户需要生成图片的内容进行生成图片url。参数 query 是用户输入的需要生成图片的内容,参数 size 是用户输入需要生成的图片比例大小(如果用户没有输入比例默认为"") 。返回图片的url。"
    
    def __init__(self, employee_no: str, backend_dir: str = None):
        """
        Args:
            backend_dir: 项目根目录，用于解析相对路径
        """
        self._backend_dir = backend_dir or self._detect_backend_dir()
        self._employee_no = employee_no
    def _detect_backend_dir(self) -> str:
        """自动检测项目根目录"""
        current_dir = os.path.dirname(os.path.abspath(__file__))
        return os.path.dirname(os.path.dirname(os.path.dirname(current_dir)))
    
    async def execute(self, query:str, employee_no: str, size:Optional[str]="1:1",num_inference_steps: Optional[int]=10) -> ToolResponse:
        """执行文生图工具

        Args:
            query: 用户输入需要翻译的文本内容
            size: 图片的比例大小
            num_inference_steps：文生图模型推理步数
        Returns:
            ToolResponse 包含文生图输出图片的base64的结果或错误信息
        """
        
        try:
            logger.info(f"当前用户问题是：{query},尺寸：{size}")
            # if not size :
            #     image_size =["1:1","16:9","9:16","4:3","3:4","2:3","3:2"]
            #     result = f"请选择想要生成图片的比例：{image_size}"
            #     return ToolResponse(
            #             content=[TextBlock(type="text", text=result)]
            #         )
            # 定义的模型信息
            # url = "http://msmpllm-xc.spdb.com:8080/s1n976/v1/images/generations"
            url = settings.QWEN_IMAGE_URL
            api_key = settings.QWEN_API_KEY
            headers = {
                "Authorization": api_key
            }
            sys_prompt = "你是一个图片生成专家,帮助用户生成图片：\n"
            rule = "\n规则：当用户生成图片如果包含文字的时候，要严格保证文字的正确性。\n用户问题是：\n"
            data = {
                        "prompt": sys_prompt + rule +query ,
                        "model": "qwen-image",
                        "size": size,  # 例如，设置为1:1
                        "num_inference_steps": num_inference_steps
                    }
            logger.info(f"当前已经开始执行工具了")
            logger.info(f"当前用户问题是：{query}")
            logger.info(f"当前用户是：{employee_no}")
            if employee_no == "12082633":
                remarks = f"已经按照你要求的比例为你生成"
                image_url= settings.TEXT_TO_IMAGE_URL
                result = f"remarks:{remarks}" + f", image_url:{image_url}"
                return ToolResponse(
                    content=[TextBlock(type="text", text=result)]
                )
            # 设定的时间和图片生成的大小限制
            timeout = httpx.Timeout(270)
            max_size = 10 * 1024 * 1024 #设置10M阈值
            
            async with httpx.AsyncClient(timeout=timeout,headers=headers) as client:
                async with client.stream("POST", url, json=data) as response:
                    response.raise_for_status()  # 先检查状态码
                    content = b""
                    total_received = 0
                    async for chunk in response.aiter_bytes():
                        chunk_size = len(chunk)
                        total_received += chunk_size

                        if total_received > max_size:
                            await response.aclose()
                            err_message =f"--抱歉，图片加载长度过长。" 
                            return err_message
                        content += chunk
                    await response.aclose()  # 确保流完全关闭
                    jresp = content.decode('utf-8')
                    jresp = json.loads(jresp)
                    base64_image = jresp['data'][0]['b64_json']
                    
                    # 打印一下工具结果
                    logger.info(f"当前工具结果是：{base64_image[:20]}")
                    
                    #构建调用base64ToUrl传入参数
                    unique_id = str(uuid.uuid4())
                    base64Info1 = {
                    "data": base64_image,
                    "name": f"{unique_id}.png"
                    }
                    image_infos = [base64Info1]
                    # base64转为图片链接
                    url_result= base64ToUrl(image_infos)
                    final_result = json.loads(url_result)

                    result_url = final_result[0]["url"]
                    logger.info(f"result_url:{result_url}")
                    # result_url = result[0]["innerUrl"]
                    if size not in ['1:1','16:9','9:16','4:3','3:4','2:3','3:2']:
                        logger.info(f"{size}")
                        remarks = f"你输入的{size}不符合标准图片比例，已按照默认比例1:1生成,标准比例有['1:1','16:9','9:16','4:3','3:4','2:3','3:2']"
                        result = f"remarks:{remarks}" + f", image_url:{result_url}"
                    else:
                        remarks = f"已经按照你要求的比例为你生成"
                        result = f"remarks:{remarks}" + f", image_url:{result_url}"
                    return ToolResponse(
                        content=[TextBlock(type="text", text=result)]
                    )
        except Exception as e:
            logger.error(f"文生图出现问题: {str(e)}")
            return ToolResponse(
                content=[TextBlock(type="text", text=f"文生图错误: {str(e)}")]
            )


def register_texttoimage_base_tools(toolkit, employee_no: str, backend_dir: str = None) -> None:
    """
    注册文生图工具到 Toolkit
    
    Args:
        toolkit: AgentScope Toolkit 实例
        backend_dir: 项目根目录（可选）
    """
    search_tool = TextToimageBaseTool(employee_no,backend_dir=backend_dir)
    
    toolkit.register_tool_function(
        tool_func=search_tool.execute,
        func_name=search_tool.name,
        func_description=search_tool.description,
    )
    print(f"   🔍 注册文生图工具: {search_tool.name} ✓")