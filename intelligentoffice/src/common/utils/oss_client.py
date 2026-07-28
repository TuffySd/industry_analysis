"""
阿里云 OSS 客户端工具模块

当配置了 OSS_ACCESS_KEY_ID / OSS_ACCESS_KEY_SECRET / OSS_BUCKET_NAME 时，
文件上传将使用 OSS；否则回退到 Java 后端转发。
"""

import os
import uuid
import logging
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)

try:
    import oss2
    HAS_OSS2 = True
except ImportError:
    HAS_OSS2 = False
    logger.info("[OSSClient] oss2 未安装，OSS 上传功能不可用")


class OSSClient:
    """阿里云 OSS 上传客户端"""

    def __init__(
        self,
        access_key_id: str,
        access_key_secret: str,
        bucket_name: str,
        endpoint: str = "https://oss-cn-hangzhou.aliyuncs.com",
        prefix: str = "uploads",
    ):
        if not HAS_OSS2:
            raise RuntimeError("oss2 未安装，请执行 `pip install oss2` 或 `uv add oss2`")

        self.bucket_name = bucket_name
        self.prefix = prefix
        self.endpoint = endpoint

        auth = oss2.Auth(access_key_id, access_key_secret)
        self.bucket = oss2.Bucket(auth, endpoint, bucket_name)

        # 推导公网访问域名
        endpoint_host = endpoint.replace("https://", "").replace("http://", "")
        self.base_url = f"https://{bucket_name}.{endpoint_host}"
        logger.info(f"[OSSClient] 初始化成功, bucket={bucket_name}, endpoint={endpoint}")

    async def upload_image(
        self,
        file_content: bytes,
        original_filename: str,
        content_type: str = "image/jpeg",
    ) -> dict:
        """
        上传文件到 OSS

        Returns:
            dict: { file_id, filename, url, size }
        """
        # 生成唯一文件名
        ext = os.path.splitext(original_filename)[1] or ".jpg"
        file_id = uuid.uuid4().hex
        date_prefix = datetime.now().strftime("%Y/%m/%d")
        object_key = f"{self.prefix}/{date_prefix}/{file_id}{ext}"

        # 上传
        self.bucket.put_object(
            object_key,
            file_content,
            headers={"Content-Type": content_type},
        )

        url = f"{self.base_url}/{object_key}"
        logger.info(f"[OSSClient] 文件上传成功: {url}")

        return {
            "file_id": file_id,
            "filename": original_filename,
            "url": url,
            "size": len(file_content),
        }


_oss_client: Optional[OSSClient] = None


def get_oss_client() -> OSSClient:
    """获取 OSS 客户端单例"""
    global _oss_client
    if _oss_client is None:
        from src.app.config import settings

        _oss_client = OSSClient(
            access_key_id=settings.OSS_ACCESS_KEY_ID,
            access_key_secret=settings.OSS_ACCESS_KEY_SECRET,
            bucket_name=settings.OSS_BUCKET_NAME,
            endpoint=settings.OSS_ENDPOINT,
            prefix=settings.OSS_PREFIX,
        )
    return _oss_client
