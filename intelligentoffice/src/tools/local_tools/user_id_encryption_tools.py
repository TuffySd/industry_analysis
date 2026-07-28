from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
import base64
from typing import Any, Dict

from agentscope.message import TextBlock
from agentscope.tool import ToolResponse


ENCRYPTION_KEY = "1234567890123456"
ENCRYPTION_IV = "1234567890123456"


def encrypt_user_id(user_id: str) -> str:
    key_bytes = ENCRYPTION_KEY.encode('utf-8')
    iv_bytes = ENCRYPTION_IV.encode('utf-8')
    plain_bytes = user_id.encode('utf-8')

    cipher = AES.new(key_bytes, AES.MODE_CBC, iv_bytes)
    padded = pad(plain_bytes, AES.block_size, style='pkcs7')
    encrypted = cipher.encrypt(padded)
    return base64.b64encode(encrypted).decode('utf-8')


class UserIdEncryptionTool:
    name = "user_id_encryption"
    description = "用户工号加密工具，获取当前登录用户的工号并使用AES加密。返回加密后的用户工号字符串。"

    def execute(self, employee_no: str = "", **kwargs) -> ToolResponse:
        if not employee_no:
            return ToolResponse(
                content=[TextBlock(type="text", text="错误：工号不能为空")]
            )

        try:
            encrypted_id = encrypt_user_id(employee_no)
            return ToolResponse(
                content=[TextBlock(type="text", text=encrypted_id)]
            )
        except Exception as e:
            return ToolResponse(
                content=[TextBlock(type="text", text=f"加密失败: {str(e)}")]
            )


def register_user_id_encryption_tools(toolkit) -> None:
    tool = UserIdEncryptionTool()
    toolkit.register_tool_function(
        tool_func=tool.execute,
        func_name=tool.name,
        func_description=tool.description,
    )
    print(f"   🔐 注册用户工号加密工具: {tool.name} ✓")