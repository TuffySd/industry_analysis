"""
头像工具

用于头像场景下的图片生成图片的url，返回生成图片的url。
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
from .avatar_tool.avatar_replace import replace_avatar_without_rembg
from io import BytesIO
from PIL import Image
import time



class ConImageGeneration:
    """ 头像工具- 头像场景使用
    入参:
        query: 传入用户需要修改图片的描述
    出参:
        str: 生成的图片url
    """
    name = "conf_image_generation"
    description = "根据用户需求把头像生成新风格的头像url。参数 query： 传入用户需要修改图片的描述。结果返回新图片的url。"

    def __init__(self, backend_dir: str = None, default_user_id: str = None):
        """
        Args:
            backend_dir: 项目根目录，用于解析相对路径
        """
        self._backend_dir = backend_dir or self._detect_backend_dir()
        self._default_user_id = default_user_id
        # self._default_user_id = "12053668"

    def _detect_backend_dir(self) -> str:
        """自动检测项目根目录"""
        current_dir = os.path.dirname(os.path.abspath(__file__))
        return os.path.dirname(os.path.dirname(os.path.dirname(current_dir)))

    async def execute(self, query: str, model: str) -> ToolResponse:
        """执行头像工具
        Args:
            query: 传入用户需要修改图片的内容或者描述
            model: 头像修改风格
        Returns:
            ToolResponse 包含输出图片的base64的结果或错误信息
        """
        try:
            # 判断账号是否是领导,如果是：读取文件获取头像地址，不需要大模型再修改头像
            resp_data = ''
            response = httpx.get(settings.IMAGE_TXT_URL)
            content = response.text
            for line in content.splitlines():
                line = line.strip()
                if line.find(self._default_user_id) != -1 and line.find(model) != -1:  # self._default_user_id
                    resp_data = line.split("!^")[2]
            #不是领导账号，获取头像，大模型修改头像，返回头像url或base64编码
            if not resp_data:
                image_base64 = ''
                util_url = settings.EMPLOYEE_INFO_URL
                util_headers = {
                    "Content-Type": "application/x-www-form-urlencoded"
                }
                body = {
                    "jsonBody": json.dumps({
                        "service": "queryHeadImg",
                        "accounts": [self._default_user_id],  # [self._default_user_id],
                        "loginAccount": self._default_user_id  # self._default_user_id
                    }),
                    "icpsUserId": self._default_user_id # self._default_user_id
                }

                #获取头像
                async with httpx.AsyncClient(timeout=30) as client:
                    util_response = await client.post(util_url, data=body, headers=util_headers)
                    util_result = util_response.json()
                    if util_result.get("code") == 0 and util_result.get("data", {}).get("items",[]):
                        head_urls = util_result["data"]["items"]
                        if head_urls and head_urls[0].get('headImgUrl'):
                            image_base64 = self.url_to_base64(head_urls[0].get('headImgUrl'))
                            # 临时测试数据
                            # image_url = "http://33.89.57.232:8080/abc.jpg"
                            # image_base64 = self.url_to_base64(image_url)
                            # 大模型根据需求生成新头像
                            resp_data = await self.get_new_image(query, model, image_base64)

            if(resp_data):
                # 将头像换到日程图中并上传oss **可传入url也可传入base64
                time.sleep(6)
                update_url, base64_img = replace_avatar_without_rembg(
                    avatar_source=resp_data
                )
                return ToolResponse(
                    content=[TextBlock(type="text", text=update_url)]
                )
            else:
                return ToolResponse(
                    content=[TextBlock(type="text", text="没有头像链接")]
                )
        except Exception as e:
            logger.error(f"头像出现问题: {str(e)}")
            return ToolResponse(
                content=[TextBlock(type="text", text=f"头像错误: {str(e)}")]
            )

    #大模型根据需求生成新头像
    async def get_new_image(self,  query: str, model: str, image_base64: str) -> str:
        url = settings.QWEN_IMAGE_EDIT_URL
        api_key = settings.QWEN_IMAGE_EDIT_API_KEY
        STYLE_PROMPTS = {
            "国风": {
                "name": "国风",
                "prompt": """
                   [系统指令] 你是一个专业国风卡通头像生成器。请严格遵循以下要求生成图像：
                   [核心任务] 基于参考照片生成国风卡通半身头像，精准还原人物五官辨识度与神态，请先分析照片中人物的五官、性别，禁止生成性别混淆照片，分析后再生成照片
                   [构图与比例] 正面大头照构图，头部居中;保留原图人物的头身比例，仅保留肩膀以上图像，适合作为社交头像
                   [人物特征保留]完整保留人物面部核心特征（眼睛、鼻子、嘴巴的位置和形状）及配饰，面色白皙红润，脸部生成的瘦一点，皮肤白皙细腻，无皱纹;保留原有发型特征，不做改变;不进行任何整容变形或脸型修改
                   [风格转换]将原图转换为新中式插画风格;画风偏向Q版，体现温润、治愈、端庄雅致的气质;线条精致细腻，具有插画质感
                   [服饰与背景]穿着浅色新中式服装，服装上可有水墨竹林暗纹，采用中国传统配色方案;背景为纯白色；高清细节表现，8K画质;整体氛围温馨治愈
                   """,
                "negative_prompt": "眼镜、胡子、胡须、皱纹、丑、变形、秃头、老人",
                "num_inference_steps": 26,
                "strength": 0.85,
                "guidance_scale": 12,
                "cfg_scale": 12,
                "seed": 555
            },
            "经典": {
                "name": "经典",
                "prompt": """
                   [系统指令] 你是一个专业卡通头像生成器。请严格遵循以下要求生成图像：
                   [核心任务] 基于参考照片生成卡通半身头像，精准还原人物五官辨识度与神态，请先分析照片中人物的五官、性别，禁止生成性别混淆照片，分析后再生成照片 
                   [人物特征-自适应] 完整保留人物面部核心特征（眼睛、鼻子、嘴巴的位置和形状）及配饰，面色白皙红润，脸部生成的瘦一点，皮肤白皙细腻，无皱纹;严格保留原图人物的发型（长短/发色/分缝），保留原图服装款式与颜色（如衬衫/T恤/外套等）。 
                   [艺术风格] 治愈系插画风，流畅圆润的黑色细轮廓线，高饱和度清新配色，赛璐璐平涂结合微弱体积感渐变。 
                   [面部细节-通用] 眼睛大而圆润灵动（带高光），皮肤白皙细腻；根据原图特征适度添加气色（如淡淡腮红或自然肤色），表情温柔或呆萌。
                   [构图与背景] 纯白色极简背景，无杂物，画面干净清爽；正面半身构图，头部居中，高清细腻，适合作为社交头像。""",
                "negative_prompt": "绿色发尾，眼镜、彩色头发、皱纹、圆润、胖、blurry, ugly, deformed, text, watermark, lowres, bad hands"
                ,
                "num_inference_steps": 27,
                "strength": 0.85,
                "guidance_scale": 8,
                "cfg_scale": 9,
                "seed": 45
            },
            "手绘": {
                "name": "手绘",
                "prompt": """
                   [系统指令] 你是一个专业卡通头像生成器。请严格遵循以下要求生成图像：
                   [核心任务] 基于参考照片生成韩系半厚涂风格头像，精准还原人物五官辨识度与神态，请先分析照片中人物的五官、性别，禁止生成性别混淆照片，仔细分析后再生成照片
                   [风格转换]韩系半厚涂风格，韩漫插画风，伪厚涂质感。通透真实肤质，柔和冷暖环境光影，头发颜色严格遵守原图;热门网红头像绘画风格。
                   女生可额外增加如下风格：灵动圆润大眼，清晰自然卧蚕，温润哑光唇色，甜酷休闲日常穿搭，可搭配休闲配饰；俏皮灵动神态，皮肤细腻柔化保留原生肌理，韩系甜酷少女氛围感。
                   男生可额外增加如下风格：发丝层次高光；沉稳温润眼神，立体高挺鼻梁，利落薄唇；硬朗柔和的原生面部轮廓，成熟清爽稳重气质，韩式轻奢干练男士氛围感
                   [人物特征保留]完整保留人物面部核心特征（眼睛、鼻子、嘴巴的位置和形状），面色白皙红润，脸部生成的瘦一点，保留任务原有脸型、皮肤白皙细腻，无皱纹，写实优化五官精致度，不假面、不魔改原生轮廓，
                   [背景与构图]纯白色极简背景，无杂物，画面干净清爽；正面半身构图，头部居中，高清细腻，适合作为社交头像。""",
                "negative_prompt": "complex background, messy, blurry, text, watermark, ugly"
                ,
                "num_inference_steps": 26,
                "strength": 0.85,
                "guidance_scale": 8,
                "cfg_scale": 9,
                "seed": 45
            },
            "科技": {
                "name": "科技",
                "prompt": """[系统指令] 你是一个专业赛博朋克头像生成器。请严格遵循以下要求生成图像：
                               赛博朋克动漫风格，基于真人照片生成，保留原始五官、眼睛、鼻子、嘴巴、脸型不变，面色白皙红润，脸部生成的瘦一点，未来科技风战术服装，带有红色发光LED装饰的黑色战术夹克，带有浅蓝色全息显示屏的高科技赛博头盔，深色短发，复杂机械细节，发光霓虹元素，背景纯白色，电影级光影，柔和光晕，精细线稿，高饱和色彩，科幻美学，写实动漫风格，清晰对焦，8K画质，高细节，1:1方形头像""",
                "negative_prompt": "脸型太窄，侧脸、仰头、瓜子脸、耳环、ugly, blurry, low resolution, distorted face, deformed features, asymmetrical face, extra limbs, extra people, cartoon exaggeration, over-saturated colors, bad anatomy, messy background, text, watermark, logo, shadow, strong light, cross-eyed, disfigured, modern casual clothes, plain background, no helmet, no glowing elements"
                ,
                "num_inference_steps": 26,
                "strength": 0.9,
                "guidance_scale": 13,
                "cfg_scale": 11,
                "seed": 5000
            },
            "像素": {
                "name": "像素",
                "prompt": """
                       [系统指令] 你是一个专业卡通头像生成器。请严格遵循以下要求生成Q版图像：
                       [核心任务] 基于参考照片生成像素风格头像，面色白皙红润，脸部生成的瘦一点，精准还原人物五官辨识度与神态
                       精致像素画，16bit高精细像素，柔和像素点阵，像素边缘柔化，无生硬方块，Q版大头头像，完整保留人物面部核心特征（眼睛、鼻子、嘴巴的位置和形状），严格遵守人物原本发型和服装，2.5头身，面部清晰精致，五官分明，平涂配色，色彩过渡自然，线条流畅，纯白色背景，萌系画风，高清细节
                       """,
                "negative_prompt": "眼镜、彩色瞳孔、彩色头发、胡子、大块像素格，明显马赛克，生硬棱角，模糊五官，面部扭曲，写实照片，厚重阴影，渐变光影，水印，文字，多余杂线"
                ,
                "num_inference_steps": 25,
                "strength": 0.85,
                "guidance_scale": 8,
                "cfg_scale": 9,
                "seed": 45
            }
        }
        # 将用户自定义描述与内置提示词合并
        model_prompt = STYLE_PROMPTS.get(model, "国风")
        base_prompt = model_prompt.get("prompt")
        negative_prompt = model_prompt.get("negative_prompt")
        num_inference_steps = model_prompt.get("num_inference_steps")
        strength = model_prompt.get("strength")
        guidance_scale = model_prompt.get("guidance_scale")
        cfg_scale = model_prompt.get("cfg_scale")
        seed = model_prompt.get("seed")
        full_prompt = f"{base_prompt} 额外要求：{query}" if query else base_prompt
        data = {
            "model": "qwen-image-edit-2511",
            "negative_prompt": negative_prompt,
            "extra_body": {
                "num_inference_steps": num_inference_steps,
                "strength": strength,  # 关键：提高重绘幅度
                "guidance_scale": guidance_scale,  # 增强提示词跟随度
                "cfg_scale": cfg_scale,
                "seed": seed
            },
            "messages": [
                {
                    "role": "system",
                    "content": f"[系统指令] 你是一个专业的头像专家。请严格遵循以下要求生成头像：根据用户要求生成符合用户要求的头像"
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": full_prompt  # f"{query}"
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": f"{image_base64}"}
                        }
                    ]
                }
            ]
        }
        # logger.info(f"传入参数query:{query},image_url:{image_base64}")
        headers = {
            "Authorization": api_key,
            "Content-Type": "application/json",
        }

        logger.info(f"当前已经开始执行工具了")
        # 设定的时间和图片生成的大小限制
        timeout = 600
        async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
            print(f"给模型的data:::-------------{data}")
            response = await client.post(url, json=data, headers=headers)
            logger.info(f"状态码：{response.status_code}")
            data = response.json()
            # print(f"返回的data:::-------------{data}")
            resp_data = data['choices'][0]['message']['content'][0]['image_url']['url']
            # base64_image = resp_data.replace("data:image/png;base64,", "")
            return resp_data
    def url_to_base64(self, image_url: str) -> str:
        response = httpx.get(image_url, timeout=30)
        response.raise_for_status()
        image_bytes = response.content
        base64_str = base64.b64encode(image_bytes).decode("utf-8")
        img = Image.open(BytesIO(response.content))
        mime_type = Image.MIME.get(img.format)  # 自动识别，如 'image/jpeg'
        return f"data:{mime_type};base64,{base64_str}"

def register_conf_image_generation_base_tools(toolkit, backend_dir: str = None, default_user_id: str = None) -> None:
    """
    注册头像工具到 Toolkit
    
    Args:
        toolkit: AgentScope Toolkit 实例
        backend_dir: 项目根目录（可选）
    """
    search_tool = ConImageGeneration(backend_dir=backend_dir,default_user_id = default_user_id)

    toolkit.register_tool_function(
        tool_func=search_tool.execute,
        func_name=search_tool.name,
        func_description=search_tool.description,
    )
    print(f"   🔍 注册头像工具: {search_tool.name} ✓")
