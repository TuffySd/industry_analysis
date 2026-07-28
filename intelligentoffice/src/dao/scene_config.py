"""
场景配置模型

管理多模态功能开关：
- 图片上传开关
- 语音上传开关
- 视频上传开关

表结构对应 PostgreSQL 的 scene_config 表
"""
from sqlalchemy import Column, BigInteger, String, Text, Integer, SmallInteger, DateTime
from sqlalchemy.sql import func
from src.dao.database import Base


class SceneConfig(Base):
    """场景配置模型"""
    __tablename__ = "scene_config"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    app_id = Column(String(64), nullable=False, comment="应用ID")
    scene_code = Column(String(128), nullable=False, comment="场景代码")
    scene_name = Column(String(255), nullable=False, comment="场景名称")
    description = Column(Text, nullable=True, comment="描述")
    enabled = Column(SmallInteger, default=0, comment="是否启用: 1=启用, 0=禁用")
    config = Column(Text, nullable=True, comment="配置JSON")  # PostgreSQL jsonb 映射为 Text
    sort_order = Column(Integer, default=0, comment="排序")
    created_time = Column(DateTime, server_default=func.now(), comment="创建时间")
    created_by = Column(String(64), nullable=True, comment="创建人")
    updated_time = Column(DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间")
    updated_by = Column(String(64), nullable=True, comment="更新人")
    is_deleted = Column(SmallInteger, default=0, comment="是否删除: 1=已删除, 0=未删除")


# 场景代码常量
class SceneCode:
    """场景代码常量定义"""
    IMAGE_UPLOAD = "image"   # 图片上传开关
    AUDIO_UPLOAD = "voice"   # 语音上传开关
    VIDEO_UPLOAD = "video"   # 视频上传开关

