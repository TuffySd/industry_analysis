from pydantic import BaseModel
from datetime import datetime
from typing import Union


class MessageCreate(BaseModel):
    """创建消息的请求模型
    
    content 支持两种格式：
    1. 纯文本（向后兼容）: "这是一条文本消息"
    2. 多模态列表（OpenAI 格式）:
       [
         {"type": "text", "text": "请描述这张图片"},
         {"type": "image_url", "image_url": {"url": "https://..."}}
       ]
    """
    content: Union[str, list]  # 支持纯文本或多模态列表
    backend: str = "agentscope-py"
    fileids: str | None = None


class MessageResponse(BaseModel):
    id: str
    session_id: str
    role: str
    content: Union[str, list]  # 返回时也可能是多模态列表
    created_at: datetime

    class Config:
        from_attributes = True