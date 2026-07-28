"""
时间转换工具，

用于北京时间和时间戳的双向转换
"""
import time
from datetime import datetime
from agentscope.tool import ToolResponse
from agentscope.message import TextBlock

# 北京时间转时间戳
class BeijingTimeToStampTool:
    """
    用于时间格式的转换
    入参:
    time: 北京时间
    出参:
    timestamp: 时间戳
    """

    name = "beijing_to_timestamp_tool"
    description = "将北京时间转换为时间戳格式"

    @staticmethod
    def execute(dt_str: str = "",fmt="%Y-%m-%d %H:%M:%S") -> ToolResponse:
        dt = datetime.strptime(dt_str, fmt)
        timestamp = int(time.mktime(dt.timetuple()))

        if timestamp=="":
            return ToolResponse(
                  content=[TextBlock(type="text", text=f"时间戳转换错误: {timestamp}")]
        )
        return  ToolResponse(
                content=[TextBlock(type="text", text=f"时间戳转换成功: {str(timestamp)}")]
            )



# 时间戳转北京时间
class StampToBeijingTimeTool:

    name = "timestamp_to_beijing_tool"
    description = "将时间戳转换为北京时间"
    @staticmethod
    def execute(stamp: int) ->ToolResponse:
        """秒级时间戳转北京时间"""
        beijingtime=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stamp))
        if beijingtime=="":
            return ToolResponse(
                  content=[TextBlock(type="text", text=f"北京时间转换错误: {beijingtime}")]
        )
        return  ToolResponse(
                content=[TextBlock(type="text", text=f"北京时间戳转换成功: {str(beijingtime)}")]
            )


def register_time_conversion_tools(toolkit) -> None:
    """
    时间转换工具注册到Toolkit
    """
    tools = [
        BeijingTimeToStampTool(),
        StampToBeijingTimeTool()
    ]

    for tool in tools:
        toolkit.register_tool_function(
            tool_func=tool.execute,
            func_name=tool.name,
            func_description=tool.description,
        )
        print(f"时间转换工具: {tool.name} ✓")