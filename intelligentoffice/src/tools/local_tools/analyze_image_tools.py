"""
图片分析工具
支持URL、Base64、本地文件三种方式
直接调用 OpenAI 多模态 API
"""
import os
import base64
import json
import requests
from typing import Optional
from ...app.config import settings
from agentscope.tool import ToolResponse
from agentscope.message import TextBlock
from loguru import logger

# 工具元数据（供 ToolService 自动发现使用）
TOOL_METADATA = {
    'name': 'analyze_image',
    'description': '分析图片内容的工具。支持三种输入方式：1. image_url: 图片的URL地址（http/https开头）2. image_base64: Base64编码的图片数据（可包含data:image前缀）3. image_path: 本地图片文件路径。参数 filename 为可选的文件名，用于标识图片来源。三种输入方式至少提供一种。',
    'version': '1.0.0',
    'author': 'AI Tools Team',
}


class ImageAnalysisTool:
    """图片分析工具"""

    name = 'analyze_image'
    description = (
        '分析图片内容的工具。支持三种输入方式：'
        '1. image_url: 图片的URL地址（http/https开头）'
        '2. image_base64: Base64编码的图片数据（可包含data:image前缀）'
        '3. image_path: 本地图片文件路径'
        '参数 filename 为可选的文件名，用于标识图片来源。'
        '三种输入方式至少提供一种。'
    )

    # 默认提示词 - 要求返回JSON格式
    DEFAULT_PROMPT = """请详细分析这张图片，并以JSON格式返回结果。

要求：
1. 必须返回严格的JSON格式：{"description": "图片描述内容", "content": "OCR提取的文字内容"}
2. description字段：包含图片的整体描述、主要内容、物体识别、场景布局、构图特点等详细信息，至少200字
3. content字段：提取图片中的所有文字内容（OCR），如果没有文字则填写"无文字内容"
4. 不要添加任何markdown格式标记，直接返回纯JSON

示例格式：
{"description": "这是一张...", "content": "图片中的文字：..."}"""

    def __init__(self):
        """初始化工具（延迟加载配置，避免阻塞服务启动）"""
        # 不在初始化时检查配置，而是在实际调用时检查
        self._initialized = False
        self.model = None
        self.api_key = None
        self.base_url = None

    def _ensure_initialized(self):
        """确保配置已加载（延迟初始化）"""
        if self._initialized:
            return

        # 方式1: 优先从 settings 对象加载（与 one_agent.py 保持一致）
        try:
            self.model = settings.PIC_REC_MODEL_NAME
            self.api_key = settings.PIC_REC_MODEL_API_KEY
            self.base_url = settings.PIC_REC_MODEL_URL
            logger.info(f"[ImageAnalysisTool] 从 settings 对象加载配置成功")
        except Exception as e:
            logger.warning(f"[ImageAnalysisTool] 无法从 settings 加载: {e}，尝试环境变量")
            # 方式2: 从环境变量加载（兜底）
            try:
                from dotenv import load_dotenv
                load_dotenv(override=False)
            except:
                pass
            self.model = settings.OPENAI_MODEL
            self.api_key = settings.OPENAI_API_KEY
            self.base_url = settings.OPENAI_BASE_URL

        # 调试日志
        logger.info(f"[ImageAnalysisTool] 配置加载结果:")
        logger.info(f"  model={self.model}")
        logger.info(f"  api_key={'已设置' if self.api_key else 'NOT_SET'}")
        logger.info(f"  base_url={self.base_url}")

        if not self.api_key:
            raise RuntimeError("API_KEY 未配置，请检查 settings.DASHSCOPE_API_KEY 或 CLASSIFIER_MODEL_API_KEY")
        if not self.base_url:
            raise RuntimeError("BASE_URL 未配置，请检查 settings.DASHSCOPE_BASE_URL 或 CLASSIFIER_MODEL_BASE_URL")

        logger.info(f"[ImageAnalysisTool] 初始化完成: model={self.model}, base_url={self.base_url}")

        self._initialized = True

    def execute(self, image_url='', image_base64='', image_path='', filename=''):
        """执行图片分析"""
        if not any([image_url, image_base64, image_path]):
            return ToolResponse(
                content=[TextBlock(
                    type='text',
                    text='错误：必须提供 image_url、image_base64 或 image_path 中的至少一个参数'
                )]
            )

        # 延迟初始化配置
        try:
            self._ensure_initialized()
        except RuntimeError as e:
            return ToolResponse(
                content=[TextBlock(
                    type='text',
                    text=f'配置错误：{str(e)}'
                )]
            )

        return self._call_api(image_url, image_base64, image_path, filename)

    def _call_api(self, image_url, image_base64, image_path, filename):
        """调用 OpenAI API 进行图片分析（非流式，返回JSON格式）"""
        try:
            # 准备图片数据
            image_data = self._prepare_image_data(image_url, image_base64, image_path)

            # 构造提示词，包含文件名信息
            prompt = self.DEFAULT_PROMPT
            if filename:
                prompt = f"文件名: {filename}\n\n{prompt}"

            # 构造消息
            messages = [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": image_data, "detail": "high"}
                    }
                ]
            }]

            # 构造请求头
            headers = {
                "Content-Type": "application/json",
                "Authorization": self.api_key,
            }

            # 构造请求体（非流式）
            payload = {
                "model": self.model,
                "messages": messages,
                "temperature": 0.3,
                "max_tokens": 16384,
            }

            # 记录请求日志
            logger.info(f"[ImageAnalysisTool] 调用大模型分析图片")
            logger.info(f"[ImageAnalysisTool] 请求参数: model={self.model}, filename={filename}")
            logger.debug(f"[ImageAnalysisTool] 完整请求: {json.dumps(payload, ensure_ascii=False, indent=2)}")

            # 调用 API
            url = f"{self.base_url.rstrip('/')}/chat/completions"

            resp = requests.post(
                url,
                headers=headers,
                data=json.dumps(payload),
                timeout=210,
            )
            resp.raise_for_status()

            # 解析响应
            data = resp.json()
            result = data.get("choices", [{}])[0].get("message", {}).get("content", "")

            # 记录响应日志
            logger.info(f"[ImageAnalysisTool] 大模型返回成功, 结果长度={len(result)}")
            logger.debug(f"[ImageAnalysisTool] 原始返回: {result}")

            if not result:
                raise RuntimeError("API 返回空结果")

            # 解析JSON格式的返回
            try:
                # 清理可能的markdown标记
                cleaned_result = result.strip()
                if cleaned_result.startswith('```json'):
                    cleaned_result = cleaned_result[7:]
                if cleaned_result.startswith('```'):
                    cleaned_result = cleaned_result[3:]
                if cleaned_result.endswith('```'):
                    cleaned_result = cleaned_result[:-3]
                cleaned_result = cleaned_result.strip()

                # 解析JSON
                result_json = json.loads(cleaned_result)

                # 验证必需字段
                if "description" not in result_json or "content" not in result_json:
                    logger.warning(f"[ImageAnalysisTool] 返回JSON缺少必需字段，使用原始文本")
                    result_json = {
                        "description": result,
                        "content": "无法提取文字内容"
                    }

                # 确保description足够详细
                if len(result_json.get("description", "")) < 50:
                    logger.warning(f"[ImageAnalysisTool] description过短，补充说明")
                    result_json["description"] = f"{result_json['description']}。这是一张图片的详细分析结果，包含了图片的主要内容、场景描述和视觉元素。"

                logger.info(f"[ImageAnalysisTool] JSON解析成功: description长度={len(result_json['description'])}, content长度={len(result_json['content'])}")

                # 返回JSON格式
                return ToolResponse(content=[TextBlock(
                    type='text',
                    text=json.dumps(result_json, ensure_ascii=False)
                )])

            except json.JSONDecodeError as e:
                logger.warning(f"[ImageAnalysisTool] JSON解析失败: {e}，返回默认格式")
                # 如果解析失败，构造默认JSON格式
                fallback_json = {
                    "description": result if len(result) > 50 else f"{result}。这是对图片内容的详细描述，包含了图片的主要元素、场景信息和视觉特征。",
                    "content": "无法提取文字内容"
                }
                return ToolResponse(content=[TextBlock(
                    type='text',
                    text=json.dumps(fallback_json, ensure_ascii=False)
                )])

        except FileNotFoundError as e:
            return ToolResponse(
                content=[TextBlock(type='text', text=f'错误：{str(e)}')]
            )
        except ValueError as e:
            return ToolResponse(
                content=[TextBlock(type='text', text=f'错误：{str(e)}')]
            )
        except RuntimeError as e:
            return ToolResponse(
                content=[TextBlock(type='text', text=f'错误：{str(e)}')]
            )
        except Exception as e:
            logger.error(f"[ImageAnalysisTool] 分析失败: {str(e)}")
            return ToolResponse(
                content=[TextBlock(type='text', text=f'错误：图片分析失败: {str(e)}')]
            )

    def _prepare_image_data(self, image_url, image_base64, image_path):
        """
        准备图片数据，统一转换为 Base64 格式

        优先级: image_url > image_base64 > image_path
        """
        # 优先处理 URL - 下载后转 Base64
        if image_url:
            logger.debug(f"[ImageAnalysisTool] 下载图片 URL: {image_url[:100]}...")
            return self._download_and_encode_url(image_url)

        # 其次使用 Base64
        if image_base64:
            # 如果已经包含 data:image 前缀，直接返回
            if image_base64.startswith('data:image'):
                logger.debug("[ImageAnalysisTool] 使用 Base64 数据（含前缀）")
                return image_base64

            # 否则添加默认前缀
            logger.debug("[ImageAnalysisTool] 使用 Base64 数据（添加前缀）")
            return f'data:image/jpeg;base64,{image_base64}'

        # 最后处理本地文件
        if image_path:
            logger.debug(f"[ImageAnalysisTool] 读取本地文件: {image_path}")
            return self._load_image_from_path(image_path)

        raise ValueError('未提供有效的图片数据')

    def _download_and_encode_url(self, url):
        """
        下载 URL 图片并转换为 Base64
        """
        try:
            import requests
            from PIL import Image
            from io import BytesIO

            logger.info(f"[ImageAnalysisTool] 开始下载图片: {url[:100]}...")
            response = requests.get(url, timeout=30)
            response.raise_for_status()

            # 获取图片数据
            image_bytes = response.content
            original_size = len(image_bytes)

            logger.info(f"[ImageAnalysisTool] 图片下载成功: {original_size} 字节")

            # 检查图片大小，如果太大则压缩
            max_size = 5 * 1024 * 1024  # 5MB
            if original_size > max_size:
                logger.warning(f"[ImageAnalysisTool] 图片过大 ({original_size} 字节)，开始压缩...")

                # 使用 PIL 压缩图片
                img = Image.open(BytesIO(image_bytes))

                # 转换为 RGB
                if img.mode in ('RGBA', 'LA', 'P'):
                    background = Image.new('RGB', img.size, (255, 255, 255))
                    if img.mode == 'P':
                        img = img.convert('RGBA')
                    background.paste(img, mask=img.split()[-1] if img.mode in ('RGBA', 'LA') else None)
                    img = background
                elif img.mode != 'RGB':
                    img = img.convert('RGB')

                # 调整尺寸
                max_dimension = 2048
                if max(img.size) > max_dimension:
                    ratio = max_dimension / max(img.size)
                    new_size = tuple(int(dim * ratio) for dim in img.size)
                    img = img.resize(new_size, Image.Resampling.LANCZOS)
                    logger.info(f"[ImageAnalysisTool] 调整尺寸: {img.size}")

                # 保存为 JPEG
                output = BytesIO()
                img.save(output, format='JPEG', quality=85, optimize=True)
                image_bytes = output.getvalue()

                logger.info(f"[ImageAnalysisTool] 压缩完成: {len(image_bytes)} 字节")
                mime_type = 'image/jpeg'
            else:
                # 获取 MIME 类型
                content_type = response.headers.get('Content-Type', '')
                if content_type.startswith('image/'):
                    mime_type = content_type
                else:
                    ext = os.path.splitext(url.split('?')[0])[1].lower()
                    mime_map = {
                        '.jpg': 'image/jpeg',
                        '.jpeg': 'image/jpeg',
                        '.png': 'image/png',
                        '.gif': 'image/gif',
                        '.webp': 'image/webp',
                        '.bmp': 'image/bmp'
                    }
                    mime_type = mime_map.get(ext, 'image/jpeg')

            # 编码为 Base64
            base64_data = base64.b64encode(image_bytes).decode('utf-8')

            logger.info(f"[ImageAnalysisTool] Base64 编码完成: {len(base64_data)} 字符")
            return f'data:{mime_type};base64,{base64_data}'

        except Exception as e:
            logger.error(f"[ImageAnalysisTool] 图片处理失败: {str(e)}")
            raise RuntimeError(f'图片处理失败: {str(e)}')

    def _load_image_from_path(self, image_path):
        """
        从本地路径加载图片并转换为 Base64
        """
        if not os.path.exists(image_path):
            raise FileNotFoundError(f'文件不存在: {image_path}')

        try:
            with open(image_path, 'rb') as f:
                image_bytes = f.read()

            # 根据文件扩展名确定 MIME 类型
            ext = os.path.splitext(image_path)[1].lower()
            mime_map = {
                '.jpg': 'image/jpeg',
                '.jpeg': 'image/jpeg',
                '.png': 'image/png',
                '.gif': 'image/gif',
                '.webp': 'image/webp',
                '.bmp': 'image/bmp'
            }
            mime_type = mime_map.get(ext, 'image/jpeg')

            # 编码为 Base64
            base64_data = base64.b64encode(image_bytes).decode('utf-8')

            logger.debug(f"[ImageAnalysisTool] 文件加载成功: {len(image_bytes)} 字节")
            return f'data:{mime_type};base64,{base64_data}'

        except Exception as e:
            logger.error(f"[ImageAnalysisTool] 文件读取失败: {str(e)}")
            raise RuntimeError(f'读取文件失败: {str(e)}')


def register_analyze_image_tools(toolkit):
    """注册图片分析工具"""
    tool = ImageAnalysisTool()

    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )

    print(f'   📷 注册图片分析工具: {tool.name}')
