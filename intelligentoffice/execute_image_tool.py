import asyncio
import sys
import os
import base64
import json

sys.path.insert(0, '/media/user/数据盘1/agentScope_qa/intelligentoffice')

from src.tools.local_tools.conf_image_generation_tools import ConImageGeneration
from src.tools.local_tools.base64_to_url_tools import base64ToUrl
from src.tools.local_tools.image_to_image_tools import ImageToimageBaseTool


async def main():
    tool = ConImageGeneration()

    query = "头像修改：风格要求如下：正面大头照构图，照片长宽比必须为1:1，仅更改画风、背景和服饰，保留人物核心五官特征，保留人物发型特征, 保留照片原有头身比, 仅转换画风为新中式插画, 新中式插画风格, 画风可以偏Q版一点，东方人物, 温润气质, 穿着浅蓝色斜襟汉服, 背景是淡雅的水墨竹林, 中国传统配色, 柔和侧光, 精致细腻的线条, 治愈系氛围感, 插画质感, 高清细节,8k"
    image_url = "http://33.89.57.232:8080/abc.jpg"
    result = tool.url_to_base64(image_url=image_url)
    print(f"&&&&&{result}&&&&")


if __name__ == "__main__":
    asyncio.run(main())