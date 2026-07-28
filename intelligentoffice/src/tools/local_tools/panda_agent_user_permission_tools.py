"""
Panda Agent 用户权限检查工具
包含用于检测 Panda Agent 服务中用户权限的函数
"""

import httpx
from src.app.config import settings


# 用户无权限时的提示信息
USER_PERMISSION_DENIED_MESSAGE = "您好！您还未获得自助智能体权限。目前自助智能体是白名单制管理，如需开通权限，请联系人工智能中心智能体应用团队申请，联系人：苏嘉禾"


def check_user_permission(user_id: str) -> bool:
    """
    检查 Panda Agent 服务中指定用户是否存在
    
    Args:
        user_id (str): 用户 ID
        
    Returns:
        bool: 如果用户存在返回 True，否则返回 False
    """
    if not user_id:
        return False
        
    # 构建请求 URL
    url = f"{settings.PANDA_AGENT_API_BASE_URL}/api/v1/users/verify?user_id={user_id}"
    
    try:
        # 发送 GET 请求
        response = httpx.get(url)
        
        # 检查响应状态码是否为 200
        if response.status_code == 200:
            # 返回 JSON 布尔值
            return response.json()
        else:
            # 状态码不是 200，返回 False
            return False
            
    except Exception:
        # 发生异常时返回 False
        return False