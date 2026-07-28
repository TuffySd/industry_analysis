import requests
import json
from src.app.config import settings

def base64ToUrl(image_infos):
    """
    image_infos:[{"data":图片base64编码,"name":"图片文件名称"}]图片文件名称需要带后缀如.png
    """

    jsonBody = {
        "service": "base64ToUrl",
        "base64Info": image_infos
    }
    jonsBodyStr = json.dumps(jsonBody)

    body = {"jsonBody": jonsBodyStr}

    # 发送请求
    response = requests.post(settings.IMAGE_BASE64TOURL_URL, data=body)

    # 打印响应
    responseData = response.json()["data"]
    res = json.dumps(responseData, ensure_ascii=False, indent=4)
    return res