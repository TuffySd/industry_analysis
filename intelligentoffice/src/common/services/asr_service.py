"""
ASR（语音识别）服务模块

当配置了 DASHSCOPE_API_KEY 时，使用阿里云 DashScope Paraformer 进行语音识别。
"""

import logging
from typing import Optional

logger = logging.getLogger(__name__)


class ASRService:
    """语音识别服务"""

    def __init__(self, api_key: str, model: str = "paraformer-v2"):
        self.api_key = api_key
        self.model = model
        logger.info(f"[ASRService] 初始化成功, model={model}")

    async def transcribe(self, audio_url: str) -> Optional[str]:
        """
        语音识别：将音频 URL 转为文字

        Args:
            audio_url: 音频文件的公网 URL

        Returns:
            识别出的文本，识别失败时返回 None
        """
        try:
            import httpx

            logger.info(f"[ASRService] 开始识别: {audio_url}")

            # 使用 DashScope 兼容 OpenAI 格式的 API
            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.post(
                    "https://dashscope.aliyuncs.com/compatible-mode/v1/audio/transcriptions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                    },
                    data={
                        "model": self.model,
                    },
                    files={
                        "file": ("audio.webm", await self._download(audio_url), "audio/webm"),
                    },
                )

                if response.status_code == 200:
                    result = response.json()
                    text = result.get("text", "")
                    logger.info(f"[ASRService] 识别成功: {text[:100]}...")
                    return text
                else:
                    logger.error(f"[ASRService] 识别失败: HTTP {response.status_code}, {response.text}")
                    return None

        except Exception as e:
            logger.error(f"[ASRService] 识别异常: {str(e)}")
            return None

    async def _download(self, url: str) -> bytes:
        """下载音频文件"""
        import httpx

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return resp.content


_asr_service: Optional[ASRService] = None


def get_asr_service() -> ASRService:
    """获取 ASR 服务单例"""
    global _asr_service
    if _asr_service is None:
        from src.app.config import settings

        _asr_service = ASRService(
            api_key=settings.DASHSCOPE_API_KEY,
        )
    return _asr_service
