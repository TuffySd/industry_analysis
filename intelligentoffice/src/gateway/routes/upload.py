from fastapi import APIRouter, UploadFile, File, HTTPException, Form, Query, Header
from fastapi.responses import Response, FileResponse
from typing import List, Optional
from pydantic import BaseModel
import httpx
import os
import base64
from pathlib import Path
import traceback
import logging
from src.common.utils.oss_client import get_oss_client
from src.common.services.asr_service import get_asr_service
from src.common.services.scene_config_service import SceneConfigService
from src.dao.scene_config import SceneCode
from src.app.config import settings

router = APIRouter()
logger = logging.getLogger(__name__)


# ==================== 多模态开关查询接口 ====================

class MultimodalSwitchResponse(BaseModel):
    """多模态开关响应模型"""
    image: bool = False
    audio: bool = False
    video: bool = False


@router.get("/multimodal/switches", response_model=MultimodalSwitchResponse)
async def get_multimodal_switches(
    x_app_id: Optional[str] = Header(default=None, alias="X-App-Id")
):
    """
    查询多模态功能开关状态

    返回图片、语音、视频上传功能的启用状态

    Args:
        x_app_id: 应用ID（通过 Header 传递），用于多租户场景配置

    Returns:
        {
            "image": true,   // 图片上传是否启用
            "audio": true,   // 语音上传是否启用
            "video": true    // 视频上传是否启用
        }
    """
    image_enabled = await SceneConfigService.is_enabled(SceneCode.IMAGE_UPLOAD, x_app_id)
    audio_enabled = await SceneConfigService.is_enabled(SceneCode.AUDIO_UPLOAD, x_app_id)
    video_enabled = await SceneConfigService.is_enabled(SceneCode.VIDEO_UPLOAD, x_app_id)

    return MultimodalSwitchResponse(
        image=image_enabled,
        audio=audio_enabled,
        video=video_enabled
    )

# 目标转发地址（Java后端，作为 fallback）
# 图片上传转发地址
TARGET_UPLOAD_URL = f"{settings.JAVA_BACKEND_URL}/api/image/upload" if settings.JAVA_BACKEND_URL else "http://localhost:7001/api/image/upload"
TARGET_IMAGE_VIEW_URL = f"{settings.JAVA_BACKEND_URL}/api/image/view" if settings.JAVA_BACKEND_URL else "http://localhost:7001/api/image/view"
TARGET_VIDEO_VIEW_URL = f"{settings.JAVA_BACKEND_URL}/api/video/view" if settings.JAVA_BACKEND_URL else "http://localhost:7001/api/video/view"
TARGET_AUDIO_VIEW_URL = f"{settings.JAVA_BACKEND_URL}/api/audio/view" if settings.JAVA_BACKEND_URL else "http://localhost:7001/api/audio/view"
TARGET_VIDEO_UPLOAD_URL = f"{settings.JAVA_BACKEND_URL}/api/video/upload" if settings.JAVA_BACKEND_URL else "http://localhost:7001/api/video/upload"
TARGET_AUDIO_UPLOAD_URL = f"{settings.JAVA_BACKEND_URL}/api/audio/upload" if settings.JAVA_BACKEND_URL else "http://localhost:7001/api/audio/upload"

# 视频上传转发地址
def _use_oss_upload() -> bool:
    """动态检查是否使用 OSS 上传"""
    return all([
        settings.OSS_ACCESS_KEY_ID,
        settings.OSS_ACCESS_KEY_SECRET,
        settings.OSS_BUCKET_NAME
    ])


@router.post("/image/upload")
async def upload_images(
    files: List[UploadFile] = File(default=[]),
    x_app_id: Optional[str] = Header(default=None, alias="X-App-Id")
):
    """
    文件上传接口
    
    优先上传到阿里云 OSS，如果 OSS 未配置则转发到 Java 后端
    
    前端使用 formData.append('files', file) 多次添加文件
    FastAPI 会自动将同名字段收集到 List 中
    
    Args:
        files: 上传的文件列表，字段名为 'files'（前端多次使用相同字段名）
        x_app_id: 应用ID（通过 Header 传递），用于多租户场景配置

    Returns:
        上传结果，包含 fileId, url, filename 等信息
    """
    # 检查图片上传开关
    allowed, error_msg = await SceneConfigService.check_multimodal_upload("image", x_app_id)
    if not allowed:
        logger.warning(f"[Upload] 图片上传已禁用: app_id={x_app_id}")
        raise HTTPException(status_code=403, detail=error_msg)

    use_oss = _use_oss_upload()
    
    logger.info(f"[Upload] ========== 收到上传请求 ==========")
    logger.info(f"[Upload] 文件数量: {len(files)}")
    logger.info(f"[Upload] USE_OSS_UPLOAD: {use_oss}")
    
    for idx, f in enumerate(files):
        logger.info(f"[Upload] 文件 {idx + 1}: filename={f.filename}, content_type={f.content_type}, size={f.size if hasattr(f, 'size') else 'unknown'}")
    
    if not files or len(files) == 0:
        logger.error("[Upload] 错误: 没有提供文件")
        raise HTTPException(status_code=400, detail="No files provided")
    
    # 优先使用 OSS 上传
    if use_oss:
        logger.info("[Upload] 使用 OSS 上传")
        try:
            result = await _upload_to_oss(files)
            logger.info(f"[Upload] OSS 上传成功: {len(result.get('files', []))} 个文件")
            return result
        except Exception as e:
            logger.error(f"[Upload] OSS 上传失败: {str(e)}")
            logger.error(f"[Upload] 错误堆栈: {traceback.format_exc()}")
            raise
    else:
        logger.info("[Upload] OSS 未配置，转发到 Java 后端")
        try:
            result = await _forward_to_java_backend(files)
            logger.info(f"[Upload] Java 后端转发成功")
            return result
        except Exception as e:
            logger.error(f"[Upload] Java 后端转发失败: {str(e)}")
            logger.error(f"[Upload] 错误堆栈: {traceback.format_exc()}")
            raise


async def _upload_to_oss(files: List[UploadFile]):
    """上传文件到阿里云 OSS"""
    logger.info(f"[_upload_to_oss] 开始上传 {len(files)} 个文件到 OSS")
    
    try:
        logger.debug("[_upload_to_oss] 初始化 OSS 客户端...")
        oss_client = get_oss_client()
        logger.debug("[_upload_to_oss] OSS 客户端初始化成功")
        
        uploaded_files = []
        for idx, f in enumerate(files):
            logger.info(f"[OSS Upload] 处理文件 {idx + 1}/{len(files)}: {f.filename}, type: {f.content_type}")
            
            try:
                # 读取文件内容
                content = await f.read()
                logger.debug(f"[OSS Upload] 文件 {idx + 1} 读取成功, size: {len(content)} bytes")
                
                # 上传到 OSS
                logger.debug(f"[OSS Upload] 开始上传到 OSS...")
                result = await oss_client.upload_image(
                    file_content=content,
                    original_filename=f.filename or f"image_{idx}.jpg",
                    content_type=f.content_type or "image/jpeg"
                )
                logger.info(f"[OSS Upload] 文件 {idx + 1} 上传成功: {result['file_id']}")
                
                uploaded_files.append({
                    "fileId": result["file_id"],
                    "filename": result["filename"],
                    "url": result["url"],
                    "imageUrl": result["url"],  # 兼容前端字段
                    "size": result["size"],
                    "success": True
                })
            except Exception as file_error:
                logger.error(f"[OSS Upload] 文件 {idx + 1} 上传失败: {f.filename}")
                logger.error(f"[OSS Upload] 错误详情: {str(file_error)}")
                logger.error(f"[OSS Upload] 错误堆栈: {traceback.format_exc()}")
                raise file_error
            finally:
                # 重置文件指针
                await f.seek(0)
        
        logger.info(f"[_upload_to_oss] 所有文件上传成功: {len(uploaded_files)}/{len(files)}")
        return {
            "success": True,
            "total": len(uploaded_files),
            "successCount": len(uploaded_files),
            "failCount": 0,
            "data": uploaded_files
        }
        
    except Exception as e:
        logger.error(f"[OSS Upload] 上传过程发生错误: {str(e)}")
        logger.error(f"[OSS Upload] 错误类型: {type(e).__name__}")
        logger.error(f"[OSS Upload] 错误堆栈:\n{traceback.format_exc()}")
        raise HTTPException(
            status_code=500,
            detail=f"OSS upload error: {type(e).__name__}: {str(e)}"
        )
    finally:
        # 清理：关闭所有上传的文件
        logger.debug("[_upload_to_oss] 清理文件资源...")
        for f in files:
            await f.close()


async def _forward_to_java_backend(files: List[UploadFile]):
    """转发文件到 Java 后端（Fallback）"""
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
            # 转发给Java后端时使用 'files' 字段名（与前端一致）
            files_to_send.append(
                ("files", (f.filename, content, f.content_type))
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
        target_url = f"{TARGET_IMAGE_VIEW_URL}/{file_id}"
        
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




@router.get("/video/view/{file_id}")
async def view_video(file_id: str):
    """
    视频查看转发接口
    将视频查看请求转发到Java后端
    
    Args:
        file_id: 视频文件ID
        
    Returns:
        视频文件的二进制内容
    """
    try:
        target_url = f"{TARGET_VIDEO_VIEW_URL}/{file_id}"
        
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.get(target_url)
            
            if response.status_code != 200:
                raise HTTPException(
                    status_code=response.status_code,
                    detail=f"Failed to fetch video from target server"
                )
            
            return Response(
                content=response.content,
                media_type=response.headers.get("Content-Type", "video/mp4"),
                headers={
                    "Cache-Control": "public, max-age=31536000",
                }
            )
            
    except httpx.HTTPError as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error forwarding video request: {str(e)}"
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Video view error: {str(e)}"
        )


@router.get("/audio/view/{file_id}")
async def view_audio(file_id: str):
    """
    音频查看转发接口
    将音频查看请求转发到Java后端
    
    Args:
        file_id: 音频文件ID
        
    Returns:
        音频文件的二进制内容
    """
    try:
        target_url = f"{TARGET_AUDIO_VIEW_URL}/{file_id}"
        
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.get(target_url)
            
            if response.status_code != 200:
                raise HTTPException(
                    status_code=response.status_code,
                    detail=f"Failed to fetch audio from target server"
                )
            
            return Response(
                content=response.content,
                media_type=response.headers.get("Content-Type", "audio/mpeg"),
                headers={
                    "Cache-Control": "public, max-age=31536000",
                }
            )
            
    except httpx.HTTPError as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error forwarding audio request: {str(e)}"
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Audio view error: {str(e)}"
        )

# ==================== 音频上传接口 ====================

# 支持的音频格式
ALLOWED_AUDIO_TYPES = [
    "audio/mpeg",       # MP3
    "audio/mp3",        # MP3 (alternative)
    "audio/wav",        # WAV
    "audio/wave",       # WAV (alternative)
    "audio/x-wav",      # WAV (alternative)
    "audio/mp4",        # M4A
    "audio/x-m4a",      # M4A (alternative)
    "audio/webm",       # WebM (browser recording)
    "audio/ogg",        # OGG
]

# 音频文件大小限制 (10MB)
MAX_AUDIO_SIZE = 10 * 1024 * 1024


@router.post("/audio/upload")
async def upload_audio(
    file: UploadFile = File(...),
    transcribe: bool = Query(True, description="是否立即进行语音识别")
):
    """
    音频上传接口
    
    接入层模态转换：将音频转换为文本
    
    流程：
    1. 上传音频到 OSS
    2. 可选：调用 ASR 服务转文字
    3. 返回音频 URL 和识别文本
    
    Args:
        file: 音频文件（支持 mp3, wav, m4a, webm 等格式）
        transcribe: 是否立即进行语音识别，默认 True
        x_app_id: 应用ID（通过 Header 传递），用于多租户场景配置

    Returns:
        {
            "audio_url": "https://...",
            "text": "识别的文字内容",
            "file_id": "xxx",
            "size": 1024,
        }
    """
    # 检查语音上传开关
    allowed, error_msg = await SceneConfigService.check_multimodal_upload("audio", x_app_id)
    if not allowed:
        logger.warning(f"[Audio Upload] 语音上传已禁用: app_id={x_app_id}")
        raise HTTPException(status_code=403, detail=error_msg)

    logger.info(f"[Audio Upload] ========== 收到音频上传请求 ==========")
    logger.info(f"[Audio Upload] 文件名: {file.filename}, 类型: {file.content_type}, 大小: {file.size if hasattr(file, 'size') else 'unknown'}")
    
    # 验证文件类型
    if file.content_type not in ALLOWED_AUDIO_TYPES:
        logger.warning(f"[Audio Upload] 不支持的音频格式: {file.content_type}")
        raise HTTPException(
            status_code=400,
            detail=f"不支持的音频格式: {file.content_type}。支持的格式: MP3, WAV, M4A, WebM, OGG"
        )
    
    # 读取文件内容
    content = await file.read()
    file_size = len(content)
    logger.info(f"[Audio Upload] 文件大小: {file_size} bytes")
    
    # 验证文件大小
    if file_size > MAX_AUDIO_SIZE:
        raise HTTPException(
            status_code=400,
            detail=f"音频文件过大: {file_size} bytes，最大支持 {MAX_AUDIO_SIZE} bytes (10MB)"
        )
    
    # 检查是否使用 OSS
    use_oss = _use_oss_upload()
    
    if not use_oss:
        # OSS 未配置，转发到 Java 后端
        logger.info("[Audio Upload] OSS 未配置，转发到 Java 后端")
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                # 重置文件指针
                await file.seek(0)
                files_to_send = {"file": (file.filename, content, file.content_type)}
                response = await client.post(
                    TARGET_AUDIO_UPLOAD_URL,
                    files=files_to_send,
                    params={"transcribe": str(transcribe).lower()}
                )
                
                logger.info(f"[Audio Upload] Java 后端响应状态: {response.status_code}")
                
                if response.status_code != 200:
                    raise HTTPException(
                        status_code=response.status_code,
                        detail=f"Java 后端音频上传失败: {response.text}"
                    )
                
                result = response.json()
                logger.info(f"[Audio Upload] Java 后端转发成功: {result}")
                return result
                
        except httpx.HTTPError as e:
            logger.error(f"[Audio Upload] Java 后端转发失败: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail=f"音频上传转发失败: {str(e)}"
            )
    
    try:
        # 上传到 OSS
        logger.info("[Audio Upload] 开始上传到 OSS...")
        oss_client = get_oss_client()
        result = await oss_client.upload_image(
            file_content=content,
            original_filename=file.filename or "audio.webm",
            content_type=file.content_type or "audio/webm"
        )
        audio_url = result["url"]
        logger.info(f"[Audio Upload] OSS 上传成功: {audio_url}")
        
        # 语音识别
        text = None
        if transcribe:
            logger.info("[Audio Upload] 开始语音识别...")
            try:
                asr_service = get_asr_service()
                text = await asr_service.transcribe(audio_url)
                logger.info(f"[Audio Upload] 语音识别完成: {text[:100]}..." if text else "[Audio Upload] 语音识别完成: 无内容")
            except Exception as asr_error:
                logger.error(f"[Audio Upload] 语音识别失败: {str(asr_error)}")
                logger.error(f"[Audio Upload] 错误堆栈: {traceback.format_exc()}")
                # 识别失败不阻塞，返回空文本
                text = None
        
        return {
            "audio_url": audio_url,
            "text": text,
            "file_id": result["file_id"],
            "filename": result["filename"],
            "size": result["size"],
            "success": True
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[Audio Upload] 上传失败: {str(e)}")
        logger.error(f"[Audio Upload] 错误堆栈: {traceback.format_exc()}")
        raise HTTPException(
            status_code=500,
            detail=f"音频上传失败: {str(e)}"
        )
    finally:
        await file.close()


# ==================== 视频上传接口 ====================

# 支持的视频格式
ALLOWED_VIDEO_TYPES = [
    "video/mp4",        # MP4
    "video/quicktime",  # MOV
    "video/x-msvideo",  # AVI
    "video/webm",       # WebM
    "video/x-matroska", # MKV
    "video/mpeg",       # MPEG
    "video/3gpp",       # 3GP
    "video/3gpp2",      # 3G2
]

# 视频文件大小限制 (100MB)
MAX_VIDEO_SIZE = 100 * 1024 * 1024


@router.post("/video/upload")
async def upload_video(
    file: UploadFile = File(...)
):
    """
    视频上传接口
    
    接入层模态转换：上传视频到 OSS，返回视频 URL
    
    流程：
    1. 验证视频格式
    2. 验证文件大小
    3. 上传视频到 OSS
    4. 返回视频 URL
    
    Args:
        file: 视频文件（支持 mp4, mov, avi, webm 等格式）
        x_app_id: 应用ID（通过 Header 传递），用于多租户场景配置

    Returns:
        {
            "video_url": "https://...",
            "file_id": "xxx",
            "filename": "xxx.mp4",
            "size": 1024,
            "success": True
        }
    """
    # 检查视频上传开关
    allowed, error_msg = await SceneConfigService.check_multimodal_upload("video", x_app_id)
    if not allowed:
        logger.warning(f"[Video Upload] 视频上传已禁用: app_id={x_app_id}")
        raise HTTPException(status_code=403, detail=error_msg)

    logger.info(f"[Video Upload] ========== 收到视频上传请求 ==========")
    logger.info(f"[Video Upload] 文件名: {file.filename}, 类型: {file.content_type}, 大小: {file.size if hasattr(file, 'size') else 'unknown'}")
    
    # 验证文件类型
    if file.content_type not in ALLOWED_VIDEO_TYPES:
        logger.warning(f"[Video Upload] 不支持的视频格式: {file.content_type}")
        raise HTTPException(
            status_code=400,
            detail=f"不支持的视频格式: {file.content_type}。支持的格式: MP4, MOV, AVI, WebM, MKV"
        )
    
    # 读取文件内容
    content = await file.read()
    file_size = len(content)
    logger.info(f"[Video Upload] 文件大小: {file_size} bytes ({file_size / 1024 / 1024:.2f} MB)")
    
    # 验证文件大小
    if file_size > MAX_VIDEO_SIZE:
        raise HTTPException(
            status_code=400,
            detail=f"视频文件过大: {file_size / 1024 / 1024:.2f} MB，最大支持 {MAX_VIDEO_SIZE / 1024 / 1024} MB (100MB)"
        )
    
    # 检查是否使用 OSS
    use_oss = _use_oss_upload()
    
    if not use_oss:
        # OSS 未配置，转发到 Java 后端
        logger.info("[Video Upload] OSS 未配置，转发到 Java 后端")
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                # 重置文件指针
                await file.seek(0)
                files_to_send = {"file": (file.filename, content, file.content_type)}
                response = await client.post(
                    TARGET_VIDEO_UPLOAD_URL,
                    files=files_to_send
                )
                
                logger.info(f"[Video Upload] Java 后端响应状态: {response.status_code}")
                
                if response.status_code != 200:
                    raise HTTPException(
                        status_code=response.status_code,
                        detail=f"Java 后端视频上传失败: {response.text}"
                    )
                
                result = response.json()
                logger.info(f"[Video Upload] Java 后端转发成功: {result}")
                return result
                
        except httpx.HTTPError as e:
            logger.error(f"[Video Upload] Java 后端转发失败: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail=f"视频上传转发失败: {str(e)}"
            )
    
    try:
        # 上传到 OSS
        logger.info("[Video Upload] 开始上传到 OSS...")
        oss_client = get_oss_client()
        result = await oss_client.upload_image(
            file_content=content,
            original_filename=file.filename or "video.mp4",
            content_type=file.content_type or "video/mp4"
        )
        video_url = result["url"]
        logger.info(f"[Video Upload] OSS 上传成功: {video_url}")
        
        return {
            "video_url": video_url,
            "file_id": result["file_id"],
            "filename": result["filename"],
            "size": result["size"],
            "success": True
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[Video Upload] 上传失败: {str(e)}")
        logger.error(f"[Video Upload] 错误堆栈: {traceback.format_exc()}")
        raise HTTPException(
            status_code=500,
            detail=f"视频上传失败: {str(e)}"
        )
    finally:
        await file.close()
# ==================== 会议纪要截图保存与查看接口 ====================

class ScreenshotRequest(BaseModel):
    """会议纪要截图保存请求"""
    image_data: str   # base64 编码的 PNG 数据（不含 data:image/png;base64, 前缀）
    filename: str     # baseName（不含扩展名），如 "1748765432_ab12cd34"


@router.post("/meeting-minutes/save-screenshot")
async def save_meeting_minutes_screenshot(request: ScreenshotRequest):
    """
    保存会议纪要 html2canvas 截图为 PNG 文件，存储到项目 uploads/meeting_minutes/ 目录。

    由前端 HTML 页面在 html2canvas 截图完成后调用，将 base64 PNG 数据持久化到磁盘。

    Args:
        request.image_data: base64 编码的 PNG 数据
        request.filename: 文件 baseName（不含扩展名）

    Returns:
        {"status": "ok", "url": "/uploads/meeting_minutes/{base_name}.png"}
    """
    print(f"[MeetingMinutes] save-screenshot 被调用: filename={request.filename}, data长度={len(request.image_data)}")
    logger.info(f"[MeetingMinutes] save-screenshot 被调用: filename={request.filename}")
    try:
        # baseName 去掉可能携带的 .html 后缀（兼容旧调用方式）
        base_name = request.filename.replace(".html", "").strip()
        if not base_name:
            raise HTTPException(status_code=400, detail="filename 不能为空")

        # 项目根目录：upload.py -> routes -> gateway -> src -> project_root
        project_root = Path(__file__).resolve().parents[3]
        png_dir = project_root / "uploads" / "meeting_minutes"
        png_dir.mkdir(parents=True, exist_ok=True)

        png_path = png_dir / f"{base_name}.png"
        png_bytes = base64.b64decode(request.image_data)
        png_path.write_bytes(png_bytes)

        logger.info(f"[MeetingMinutes] PNG 已保存至项目目录: {png_path}")

        try:
            from src.dao.redis_client import redis_client
            redis_key = f"meeting_minutes:png:{base_name}"
            await redis_client.set(redis_key, "completed", expire=300)
            logger.info(f"[MeetingMinutes] Redis 状态已更新为 completed: {redis_key}")
        except Exception as redis_err:
            logger.warning(f"[MeetingMinutes] Redis 状态更新失败（不影响功能）: {redis_err}")

        return {"status": "ok", "url": f"/uploads/meeting_minutes/{base_name}.png"}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[MeetingMinutes] 保存截图失败: {e}")
        raise HTTPException(status_code=500, detail=f"保存截图失败: {str(e)}")


@router.get("/meeting-minutes/view/{base_name}")
async def view_meeting_minutes(base_name: str):
    """
    查看会议纪要：优先返回已生成的 PNG 图片；若 PNG 尚未生成，则返回 HTML 页面
    （HTML 页面会自动通过 html2canvas 生成图片并保存）。

    Args:
        base_name: 文件基础名（不含扩展名），如 "1748765432_ab12cd34"

    Returns:
        PNG 图片 或 HTML 页面
    """
    project_root = Path(__file__).resolve().parents[3]
    mm_dir = project_root / "uploads" / "meeting_minutes"

    png_path = mm_dir / f"{base_name}.png"
    html_path = mm_dir / f"{base_name}.html"

    if png_path.exists():
        return FileResponse(str(png_path), media_type="image/png")
    elif html_path.exists():
        return FileResponse(str(html_path), media_type="text/html")
    else:
        raise HTTPException(status_code=404, detail="会议纪要文件不存在")
