
from fastapi import APIRouter, UploadFile, File, HTTPException, Form
from fastapi.responses import Response
from typing import List, Optional
import httpx
import os

router = APIRouter()

# 目标转发地址
TARGET_UPLOAD_URL = "http://127.0.0.1:7001/api/image/upload"
TARGET_VIEW_URL = "http://127.0.0.1:7001/api/image/view"


@router.post("/image/upload")
async def upload_images(files: List[UploadFile] = File(default=[])):
    """
    文件上传转发接口
    接收多个文件并转发到目标服务器

    前端使用 formData.append('files', file) 多次添加文件
    FastAPI 会自动将同名字段收集到 List 中

    Args:
        files: 上传的文件列表，字段名为 'files'（前端多次使用相同字段名）

    Returns:
        转发后的响应结果
    """
    print(f"[Upload] Received {len(files)} file(s)")

    if not files or len(files) == 0:
        raise HTTPException(status_code=400, detail="No files provided")

    try:
        # 准备转发的文件
        files_to_send = []
        for idx, f in enumerate(files):
            print(f"[Upload] Processing file {idx + 1}: {f.filename}, type: {f.content_type}")
            # 读取文件内容
            content = await f.read()
            print(f"[Upload] File {idx + 1} size: {len(content)} bytes")
            # 重置文件指针（如果需要再次读取）
            await f.seek(0)

            # 准备文件元组: (字段名, (文件名, 文件内容, 内容类型))
            # 转发给Java后端时使用 'file' 字段名
            files_to_send.append(
                ("file", (f.filename, content, f.content_type))
            )

        # 使用 httpx 转发请求
        print(f"[Upload] Forwarding to {TARGET_UPLOAD_URL}")
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                TARGET_UPLOAD_URL,
                files=files_to_send
            )

            print(f"[Upload] Response status: {response.status_code}")
            # 返回转发后的响应
            result = response.json()
            print(f"[Upload] Response data: {result}")
            return result

    except httpx.HTTPError as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error forwarding request: {str(e)}"
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Upload error: {str(e)}"
        )
    finally:
        # 清理：关闭所有上传的文件
        for f in files:
            await f.close()


@router.get("/image/view/{file_id}")
async def view_image(file_id: str):
    """
    图片查看转发接口
    将图片查看请求转发到目标服务器

    Args:
        file_id: 图片文件ID

    Returns:
        图片文件的二进制内容
    """
    try:
        # 构造目标URL
        target_url = f"{TARGET_VIEW_URL}/{file_id}"

        # 使用 httpx 转发请求
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(target_url)

            # 检查响应状态
            if response.status_code != 200:
                raise HTTPException(
                    status_code=response.status_code,
                    detail=f"Failed to fetch image from target server"
                )

            # 返回图片内容，保持原始的 Content-Type
            return Response(
                content=response.content,
                media_type=response.headers.get("Content-Type", "image/jpeg"),
                headers={
                    "Cache-Control": "public, max-age=31536000",  # 缓存一年
                }
            )

    except httpx.HTTPError as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error forwarding image request: {str(e)}"
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Image view error: {str(e)}"
        )