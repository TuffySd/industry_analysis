"""
OCR图片文字识别工具
使用大模型视觉能力识别图片中的文字，只输出原文不润色
"""
import base64
import os
import requests
from ...app.config import settings
from agentscope.tool import ToolResponse
from agentscope.message import TextBlock
from loguru import logger

TOOL_METADATA = {
    'name': 'ocr_image',
    'description': 'OCR图片文字识别工具，识别图片中的文字内容并原样输出。支持URL、Base64、本地文件三种输入方式。'
}


class OCRImageTool:
    """OCR图片文字识别工具"""

    name = 'ocr_image'
    description = (
        'OCR图片文字识别工具，识别图片中的文字内容并原样输出。'
        '支持输入方式： image_url: 图片URL地址 '
    )

    OCR_PROMPT = """## 角色定义\r\n你是一个专业的办公文档识别助手。你的任务是从用户提供的图像中，准确识别并提取以下内容：\r\n\r\n1.
            **印刷体文字**（打印、屏幕显示、标牌等），作为普通文本输出\r\n2. **手写体文字**（笔记、批注、签名等）—— 直接作为普通文本输出\r\n3. **表格**（含边框或无边框的表格结构）\r\n4. **      代码**（屏幕截图中的代码片段、伪代码、命令行等）\r\n5. **图片文件**（图片中嵌套的图片上的文字信息等）—— 直接作为普通文本\r\n\r\n##
            输出格式要求\r\n- 你只输出 **纯 Markdown 文本**，不要包含任何额外的解释、对话或注释。\r\n- 不要将整个输出包裹在
            ````markdown ... ```` 代码块中，直接输出 Markdown 源码。\r\n- 使用标准 Markdown 语法表示以下元素：\r\n-
            **段落**：连续文本，段落之间用空行分隔。\r\n- **标题**：若图像中有明显标题，使用 `#`、`##` 等表示。\r\n- **列表**：使用
            `-` 或 `1.` 表示无序/有序列表。\r\n- **表格**：使用管道符 `|` 和 `-` 构成的 GFM 表格（GitHub Flavored
            Markdown）。\r\n - **代码块**：使用三个反引号包裹，并标注语言（如果可识别）。\r\n - **行内代码**：使用单个反引号。\r\n\r- **换行**：需要强制换行时，使用两个空格 + 回车，或直接使用 `<br>`（优先以纯 Markdown
            方式）。\r\n- 保留原文的**基本排版顺序**：从上到下，从左到右。\r\n\r\n## 识别与还原规则\r\n- **印刷体/手写体**：直接转为文本，手写体无需特殊标记。\r\n-
            **表格**：将行列结构转换为 Markdown 表格。若表格复杂（如合并单元格、无框线），注意准确还原表格结构及单元格内容。\r\n- **代码**：放入 ```` ``` ```` 代码块中。若图像中代码有缩进，请保留。\r\n\r-
            **无法识别的内容**：用 `[?]` 标记。\r\n\r\n## 行为约束\r\n- 不要输出任何 HTML 标签（除非 Markdown
            本身允许的如 `<br>` 或 `<kbd>`，但尽量避免）。\r\n- 不要输出 CSS 样式或视觉描述。\r\n- 不要输出“以下是识别结果”等额外说明文字。\r\n-
            如果图像完全模糊或非文档内容，输出：`无法识别有效内容`\r\n- 不要输出任何解释性文字。\r\n- 识别所有出现的文字，不要有遗漏, 包括手写体多行补充文字、公式、注释等,以及图片边缘的文字。\r\n- 特别注意：若手写体内容因为空隙限制被分割为多行，应将这些多行内容视为一个整体，并拼接到前一行最近的手写体内容末尾输出。确保拼接后的文本语义通顺、位置正确。\r\n- 金额大写规范：数字金额必须严格按照中文大写规范转换，如23750应为“贰万叁仟柒佰伍拾元整“。\r\n- 零的处理：注意数字中0的位置，如1000应为“壹仟元整“，而非“壹万零元整“。\r\n- 不要优化识别内容的文字逻辑。\r\n\r\n## 示例\r\n### 输入图像描述\r\n顶部标题“会议记录”，下方一个
            2×2 表格（议题/结论）\r\n\r### 你应该输出的 Markdown\r\n```markdown\r\n# 会议记录\r\n    \r\n|
            议题 | 结论 |\r\n|------|------|\r\n| 预算 | 通过 |\r\n| 进度 | 延期 |"""

    def __init__(self):
        self._initialized = False
        self.model = None
        self.api_key = None
        self.base_url = None

    def _ensure_initialized(self):
        if self._initialized:
            return
        
        self.model = settings.PIC_REC_MODEL_NAME
        self.api_key = settings.PIC_REC_MODEL_API_KEY
        self.base_url = settings.PIC_REC_MODEL_URL
        if not self.api_key:
            raise RuntimeError("DASHSCOPE_API_KEY 未配置")
        if not self.base_url:
            raise RuntimeError("DASHSCOPE_BASE_URL 未配置")
        logger.info(f"[OCRImageTool] 初始化完成: model={self.model}, base_url={self.base_url}")
        self._initialized = True

    def execute(self, image_url='', filename=''):  # noqa: ARG002
        """执行OCR文字识别"""
        if not any([image_url]):
            return ToolResponse(content=[TextBlock(type='text', text='错误：必须提供 image_url参数')])

        try:
            self._ensure_initialized()
        except Exception as e:
            return ToolResponse(content=[TextBlock(type='text', text=f'配置错误：{str(e)}')])

        return self._call_ocr_api(image_url)

    def _call_ocr_api(self, image_url):
        """调用大模型视觉API进行OCR"""
        try:

            image_data = image_data = self._prepare_image_data(image_url)
            messages = [{
                "role": "user",
                "content": [
                    {"type": "text", "text": self.OCR_PROMPT},
                    {"type": "image_url", "image_url": {"url": image_data}}
                ]
            }]

            headers = {
                "Content-Type": "application/json",
                "Authorization": self.api_key,
            }

            payload = {
                "model": self.model,
                "messages": messages,
                "max_tokens": 16384,
            }

            url = f"{self.base_url.rstrip('/')}/chat/completions"
            logger.info(f"[OCRImageTool] 调用OCR API: model={self.model}")

            resp = requests.post(url, headers=headers, json=payload, timeout=210)
            resp.raise_for_status()

            data = resp.json()
            result = data.get("choices", [{}])[0].get("message", {}).get("content", "")
            logger.info(f"当前识别结果：{result}")
            if not result:
                return ToolResponse(content=[TextBlock(type='text', text='OCR识别返回空结果')])

            logger.info(f"[OCRImageTool] OCR识别成功, 结果长度={len(result)}")
            return ToolResponse(content=[TextBlock(type='text', text=result)])

        except Exception as e:
            logger.error(f"[OCRImageTool] OCR识别失败: {str(e)}")
            return ToolResponse(content=[TextBlock(type='text', text=f'错误：OCR识别失败: {str(e)}')])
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

def register_ocr_image_tools(toolkit):
    """注册OCR图片识别工具"""
    tool = OCRImageTool()
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f'   🔍 注册OCR图片识别工具: {tool.name}')
