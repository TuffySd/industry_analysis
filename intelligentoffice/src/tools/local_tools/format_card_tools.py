import json
from typing import Any

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock

def register_format_card_tools(toolkit) -> None:
    """
    将卡片格式化相关工具注册到 Toolkit。
    """
    tool = FormatSmartNavigationCardTool()

    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"   📋 注册卡片格式化工具: {tool.name} ✓")

class FormatSmartNavigationCardTool:
    name = "format_smart_navigation_card"
    description = """
    将智能导航结果格式化为标准卡片输出。

    参数：
    - appName (str, required): 应用名称
    - appMobileUrl (str, required): 移动端访问网址
    - appPCUrl (str, required): PC端访问网址

    返回值：
    - card_output (str): 格式化后的卡片字符串，格式为 <card>{"card_type":"smart_navigation","appName":"xxx","appMobileUrl":"xxx","appPCUrl":"xxx"}</card>
    """

    def execute(self, appName: str, appMobileUrl: str, appPCUrl: str) -> ToolResponse:
        """
        生成标准化的卡片输出。

        保证输出格式稳定：
        1. card_type 固定为 "smart_navigation"
        2. JSON内部使用双引号
        3. 整体输出为 <card>{json}</card> 格式
        """
        card_data = {
            "card_type": "smart_navigation",
            "appName": appName,
            "appMobileUrl": appMobileUrl,
            "appPCUrl": appPCUrl
        }

        json_str = json.dumps(card_data, ensure_ascii=False, separators=(',', ':'))
        card_output = f"<card>{json_str}</card>"

        return ToolResponse(
            content=[TextBlock(type="text", text=card_output)]
        )


