import json
from agentscope.tool import ToolResponse
from agentscope.message import TextBlock


def register_format_summary_to_image_card_tools(toolkit) -> None:
    tool = FormatSummaryToImageCardTool()

    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"   📋 注册会议纪要图片卡片格式化工具: {tool.name} ✓")


class FormatSummaryToImageCardTool:
    name = "format_summary_to_image_card"
    description = """
    将会议纪要图片结果格式化为标准卡片输出。

    【强制】调用此工具后，必须将返回的 card_output 值原样输出，禁止添加任何前缀或后缀文字。

    参数：
    - image_url (str, required): 会议纪要图片的完整URL

    返回值：
    - card_output (str): 格式化后的卡片字符串，格式为 <card>{"card_type":"summary_to_image","image_url":"xxx"}</card>

    【强制】最终输出只能有 card_output 的值，例如：
    <card>{"card_type":"summary_to_image","image_url":"http://xxx/xxx.png"}</card>
    禁止输出"好的，已为您生成..."等任何前缀或后缀文字。
    """

    def execute(self, image_url: str) -> ToolResponse:
        card_data = {
            "card_type": "summary_to_image",
            "image_url": image_url
        }

        json_str = json.dumps(card_data, ensure_ascii=False, separators=(',', ':'))
        card_output = f"<card>{json_str}</card>"

        return ToolResponse(
            content=[TextBlock(type="text", text=card_output)]
        )