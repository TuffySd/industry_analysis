"""
场景配置服务

提供多模态功能开关查询服务
配置更新立即生效，无本地缓存
"""
import logging
from typing import Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.dao.database import AsyncSessionLocal
from src.dao.scene_config import SceneConfig, SceneCode

logger = logging.getLogger(__name__)


class SceneConfigService:
    """
    场景配置服务
    
    功能：
    1. 查询场景开关状态（实时查询数据库）
    2. 配置更新立即生效
    3. 默认行为：配置不存在时默认禁用
    """
    
    # 默认 app_id
    DEFAULT_APP_ID = "default"
    
    @classmethod
    async def is_enabled(
        cls, 
        scene_code: str, 
        app_id: Optional[str] = None,
        db: Optional[AsyncSession] = None
    ) -> bool:
        """
        检查指定场景是否启用（实时查询数据库）
        
        Args:
            scene_code: 场景代码（如 multimodal_image_upload）
            app_id: 应用ID，默认为 'default'
            db: 数据库会话，不传则自动创建
            
        Returns:
            bool: True=启用, False=禁用
        """
        app_id = app_id or cls.DEFAULT_APP_ID
        return await cls._query_from_db(scene_code, app_id, db)
    
    @classmethod
    async def _query_from_db(
        cls, 
        scene_code: str, 
        app_id: str,
        db: Optional[AsyncSession] = None
    ) -> bool:
        """
        从数据库查询开关状态
        
        Args:
            scene_code: 场景代码
            app_id: 应用ID
            db: 数据库会话
            
        Returns:
            bool: True=启用, False=禁用（默认禁用）
        """
        async def _query(session: AsyncSession) -> bool:
            try:
                result = await session.execute(
                    select(SceneConfig.enabled)
                    .where(SceneConfig.app_id == app_id)
                    .where(SceneConfig.scene_code == scene_code)
                    .where(SceneConfig.is_deleted == 0)
                    .limit(1)
                )
                row = result.scalar_one_or_none()
                
                if row is None:
                    logger.warning(
                        f"[SceneConfig] 场景配置不存在: app_id={app_id}, scene_code={scene_code}，默认禁用"
                    )
                    return False
                
                enabled = row == 1
                logger.debug(f"[SceneConfig] 查询结果: {scene_code}={enabled}")
                return enabled
                
            except Exception as e:
                logger.error(f"[SceneConfig] 查询数据库失败: {e}")
                # 出错时默认禁用
                return False
        
        # 使用传入的 db 或创建新会话
        if db:
            return await _query(db)
        else:
            async with AsyncSessionLocal() as session:
                return await _query(session)
    
    @classmethod
    async def check_multimodal_upload(
        cls, 
        upload_type: str, 
        app_id: Optional[str] = None,
        db: Optional[AsyncSession] = None
    ) -> tuple[bool, str]:
        """
        检查多模态上传是否允许
        
        Args:
            upload_type: 上传类型 'image'/'audio'/'video'
            app_id: 应用ID
            db: 数据库会话
            
        Returns:
            tuple[bool, str]: (是否允许, 错误消息)
        """
        # 映射上传类型到场景代码
        scene_code_map = {
            "image": SceneCode.IMAGE_UPLOAD,
            "audio": SceneCode.AUDIO_UPLOAD,
            "video": SceneCode.VIDEO_UPLOAD,
        }
        
        if upload_type not in scene_code_map:
            return False, f"未知的上传类型: {upload_type}"
        
        scene_code = scene_code_map[upload_type]
        is_enabled = await cls.is_enabled(scene_code, app_id, db)
        
        if not is_enabled:
            type_names = {
                "image": "图片",
                "audio": "语音",
                "video": "视频"
            }
            return False, f"{type_names.get(upload_type, upload_type)}上传功能已禁用"
        
        return True, ""


# 便捷函数
async def is_multimodal_enabled(upload_type: str, app_id: Optional[str] = None) -> bool:
    """
    检查多模态上传是否启用
    
    Args:
        upload_type: 'image'/'audio'/'video'
        app_id: 应用ID
        
    Returns:
        bool: 是否启用
    """
    enabled, _ = await SceneConfigService.check_multimodal_upload(upload_type, app_id)
    return enabled
