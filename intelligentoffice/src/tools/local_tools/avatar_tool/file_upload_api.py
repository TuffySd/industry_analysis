"""
文件上传接口调用脚本
"""
import requests
import json
from pathlib import Path
from typing import Dict
from src.app.config import settings
import logging

logger = logging.getLogger(__name__)


class FileUploader:
    """文件上传工具类"""

    def __init__(self):
        """
        初始化文件上传器
        """
        self.url = settings.OSS_UPDATE_URL

    def upload_file(
            self,
            file_path: str
    ) -> str:
        """
        上传单个文件
        Args:
            file_path: 文件路径
        """
        file_path = Path(file_path)
        json_body_data = {"service": "upload_file"}

        # 用with自动关闭文件
        with open(file_path, "rb") as f:
            data = {
                "jsonBody": json.dumps(json_body_data)
            }
            files = {
                "files": f
            }
            response = requests.post(self.url, data=data, files=files)
        try:
            # 自动把text解析成Python字典/列表，失败会抛异常
            resp_data = response.json()
            logger.info("解析后的JSON对象：", resp_data)
            update_url = ""
            if resp_data.get("code") == 0 or resp_data.get("msg") == "成功":
                update_url = resp_data.get("data", {}).get("fileInfos")[0].get("url", "")
            return update_url
        except json.JSONDecodeError:
            logger.info("响应不是标准JSON，无法解析")
            return ""


def main():
    """主函数示例"""
    print("文件上传接口调用示例")
    print("=" * 70)
    # 初始化上传器（UAT环境，如需生产环境传入 "prod"）
    uploader = FileUploader()
    try:
        # 示例1：上传单个文件
        print("\n1. 上传单个文件")
        test_file = "活动议程.PNG"
        if Path(test_file).exists():
            result = uploader.upload_file(test_file)
            print(f"响应: {json.dumps(result, ensure_ascii=False, indent=2)}")
        else:
            print(f"测试文件不存在: {test_file}")

    except Exception as e:
        print(f"错误: {e}")


if __name__ == "__main__":
    main()
