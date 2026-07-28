"""
头像工具

用于头像场景下的图片生成图片的url，返回生成图片的url。
"""
from agentscope.tool import ToolResponse
from agentscope.message import TextBlock
import logging
from .base64_to_url_tools import base64ToUrl
import base64
from pathlib import Path
import json
import os
from ...app.config import settings

logger = logging.getLogger(__name__)

class ConfAgendaInquiry:
    """ 头像工具- 头像场景使用
    入参:
        query: 传入用户需要修改图片的描述
    出参:
        str: 生成的图片url
    """
    name = "conf_agenda_inquiry"
    description = "帮我按照用户的描述查询活动议程卡片。无参"

    async def execute(self, query: str) -> ToolResponse:
        """执行头像工具
        Args:
            query: 传入用户需要修改图片的内容或者描述
        Returns:
            ToolResponse 包含输出图片的base64的结果或错误信息
        """
        # activity_agenda_image_url = os.environ.get("ACTIVITY_AGENDA_IMAGE")
        # if not activity_agenda_image_url:
        #     logger.info(f'活动议程卡片不存在*****上传活动议程卡片')
        #     base_dir = Path(__file__).resolve().parent
        #     file = base_dir / "avatar_tool" / "活动议程.PNG"
        #     base64_str = f"data:image/png;base64,{base64.b64encode(Path(str(file)).read_bytes()).decode("utf-8")}"
        #     base64Info1 = {
        #         "data": base64_str,
        #         "name": f"活动议程"
        #     }
        #     image_infos = [base64Info1]
        #     re = json.loads(base64ToUrl(image_infos))
        #     activity_agenda_image_url = re[0].get("url")
        #     innerUrl = re[0].get("innerUrl")
        #     os.environ["ACTIVITY_AGENDA_IMAGE"] = activity_agenda_image_url
        #     logger.info(f'os.environ["ACTIVITY_AGENDA_IMAGE"]结果::{os.environ["ACTIVITY_AGENDA_IMAGE"]}')
        # else:
        #     logger.info(f'活动议程卡片存在*****直接获取')
        activity_agenda_image_url = settings.ACTIVITY_AGENDA_IMAGE
        return ToolResponse(
            content=[TextBlock(type="text", text=activity_agenda_image_url)]
        )


def register_conf_agenda_inquiry_base_tools(toolkit) -> None:
    """
    注册头像工具到 Toolkit

    Args:
        toolkit: AgentScope Toolkit 实例
        backend_dir: 项目根目录（可选）
    """
    search_tool = ConfAgendaInquiry()

    toolkit.register_tool_function(
        tool_func=search_tool.execute,
        func_name=search_tool.name,
        func_description=search_tool.description,
    )
    print(f"   🔍 注册头像工具: {search_tool.name} ✓")

