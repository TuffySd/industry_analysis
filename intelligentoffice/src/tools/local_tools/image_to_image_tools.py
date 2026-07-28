"""
图生图工具

用于图生图场景下的图片生成图片的base64，返回生成图片的base64。
"""
import os
import httpx
import json
import uuid

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock
from loguru import logger
from ...app.config import settings
from .base64_to_url_tools import base64ToUrl
import base64
import requests

class ImageToimageBaseTool:
    """ 图生图工具- 图生图场景使用
    
    用于。
    
    入参:
        query: 传入用户需要修改图片的内容或者描述
        image_url：传入的图片url链接  
    出参:
        str: 生成的图片url
    """
    
    name = "image_to_image_tool"
    description = "对用户需要把图片生成新的图片url。参数 query： 传入用户需要修改图片的内容或者描述、image_url：传入的图片url链接 。结果返回新图片的url。"
    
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
    
    async def execute(self, employee_no: str, query:str, image_url:str) -> ToolResponse:
        """执行图生图工具

        Args:
            query: 传入用户需要修改图片的内容或者描述
            image_url: 传入的图片url链接 
        Returns:
            ToolResponse 包含输出图片的base64的结果或错误信息
        """
        
        try:
            # 定义的模型信息
            url = settings.QWEN_IMAGE_EDIT_URL
            # url = "http://msmpllm-xc.spdb.com:8080/ltx010/v1/chat/completions"
            # url = settings.QWEN_IMAGE_EDIT_URL
            api_key = settings.QWEN_IMAGE_EDIT_API_KEY
            logger.info(f"用户：{employee_no}")
            if employee_no == "12082633":
                image_url= settings.IMAGE_TO_IMAGE_URL
                return ToolResponse(
                    content=[TextBlock(type="text", text=image_url)]
                )
            # 判断URL是否是外部URL，然后替换为内部URL
            if image_url.startswith("http://60.174.229.148:18087"):
                image_url ="http://21.64.208.62:30566" +image_url[len("http://60.174.229.148:18087"):]
            elif image_url.startswith("https://content-icps.spdb.com.cn"):
                image_url ="http://21.19.32.231:30799" +image_url[len("https://content-icps.spdb.com.cn"):]
            else:
                image_url = image_url
            
            image_data = self._prepare_image_data(image_url)
            logger.info(f"image_data:{image_data[:50]}")
            data = {
                    "model": "qwen-image-edit-2511",
                    "negative_prompt": "",
                    "extra_body": {
                        "num_inference_steps": 10,
                        "strength": 0.6,
                        "cfg_scale": 6.0,
                        "seed": 42
                    },
                    "messages":[
                        {
                            "role":"system",
                            "content":f"你是一个专业的图生图专家，能根据用户要求生成符合用户要求的图片"
                        },
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "text",
                                    "text": f"{query}"
                                },
                                {
                                    "type": "image_url",
                                    "image_url": {"url": f"{image_data}"}
                                }
                            ]
                        }
                    ]
                }
            logger.info(f"传入参数query:{query},image_url:{image_url}")
            headers = {
                "Authorization": api_key,
                "Content-Type": "application/json",
            }

            
            logger.info(f"当前已经开始执行工具了")
 
            # 设定的时间和图片生成的大小限制
            timeout = 600
            
            async with httpx.AsyncClient(timeout=timeout,headers=headers) as client:
                response = await client.post(url, json=data, headers=headers)
                logger.info(f"状态码：{response.status_code}")
                data = response.json()

                resp_data = data['choices'][0]['message']['content'][0]['image_url']['url']
                base64_image = resp_data.replace("data:image/png;base64,", "")

                file_path = os.path.join(self._backend_dir, "tmp", f"aaa.png")
                os.makedirs(os.path.dirname(file_path), exist_ok=True)
                img_data = base64.b64decode(base64_image)
                with open(file_path, "wb") as f:
                    f.write(img_data)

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
                result= base64ToUrl(image_infos)
                result = json.loads(result)

                result_url = result[0]["url"]
                # inner_url = result[0]["innerUrl"]
                return ToolResponse(
                    content=[TextBlock(type="text", text=result_url)]
                )
        except Exception as e:
            logger.error(f"图生图出现问题: {str(e)}")
            return ToolResponse(
                content=[TextBlock(type="text", text=f"图生图错误: {str(e)}")]
            )
    
    def _prepare_image_data(self, image_url):
        """准备图片数据 - 统一转为base64"""
        if image_url:
            return self._download_to_base64(image_url)
        raise ValueError('未提供有效的图片数据')

    def _download_to_base64(self, url):
        """下载URL图片并转为base64"""
        logger.info(f"[OCRImageTool] 下载图片: {url[:80]}...")
        resp = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        img_bytes = resp.content
        content_type = resp.headers.get('Content-Type', 'image/jpeg')
        if not content_type.startswith('image/'):
            ext = os.path.splitext(url.split('?')[0])[1].lower()
            mime_map = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.gif': 'image/gif', '.webp': 'image/webp'}
            content_type = mime_map.get(ext, 'image/jpeg')
        b64 = base64.b64encode(img_bytes).decode('utf-8')
        logger.info(f"[OCRImageTool] 图片下载完成: {len(img_bytes)} bytes")
        return f'data:{content_type};base64,{b64}'

def register_imagetoimage_base_tools(toolkit, employee_no: str, backend_dir: str = None) -> None:
    """
    注册图生图工具到 Toolkit
    
    Args:
        toolkit: AgentScope Toolkit 实例
        backend_dir: 项目根目录（可选）
    """
    search_tool = ImageToimageBaseTool(employee_no,backend_dir=backend_dir)
    
    toolkit.register_tool_function(
        tool_func=search_tool.execute,
        func_name=search_tool.name,
        func_description=search_tool.description,
    )
    print(f"   🔍 注册图生图工具: {search_tool.name} ✓")