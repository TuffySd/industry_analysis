from sqlalchemy import Column, String, DateTime, Boolean, Integer, Text, JSON
from sqlalchemy.sql import func
from src.dao.database import Base


class Model(Base):
    """AI 模型配置表
    
    用于管理系统支持的所有 AI 模型，支持动态切换
    """
    __tablename__ = "models"

    id = Column(String(50), primary_key=True, index=True)
    
    # 基本信息
    name = Column(String(100), nullable=False, comment="模型显示名称")
    provider = Column(String(50), nullable=False, comment="模型提供商: dashscope/openai/ollama/azure等")
    model_name = Column(String(100), nullable=False, comment="模型标识符，如 qwen-plus, gpt-4o")
    model_type = Column(String(50), default="text", comment="模型类型: text/multimodal/embedding/audio")
    
    # 配置信息
    api_key = Column(String(500), nullable=True, comment="API密钥（加密存储）")
    base_url = Column(String(500), nullable=True, comment="API基础URL")
    endpoint = Column(String(500), nullable=True, comment="API端点")
    
    # 能力配置
    capabilities = Column(JSON, nullable=True, comment="模型能力: {\"vision\": true, \"function_calling\": true}")
    max_tokens = Column(Integer, default=4096, comment="最大token数")
    temperature = Column(Integer, default=70, comment="温度参数(0-100)，实际使用时除以100")
    top_p = Column(Integer, default=80, comment="Top P参数(0-100)，实际使用时除以100")
    
    # 额外配置
    extra_params = Column(JSON, nullable=True, comment="其他模型参数")
    description = Column(Text, nullable=True, comment="模型描述")
    
    # 状态管理
    is_active = Column(Boolean, default=True, comment="是否启用")
    is_default = Column(Boolean, default=False, comment="是否为默认模型")
    is_public = Column(Boolean, default=True, comment="是否对所有用户可见")
    
    # 使用统计
    usage_count = Column(Integer, default=0, comment="使用次数")
    last_used_at = Column(DateTime(timezone=True), nullable=True, comment="最后使用时间")
    
    # 时间戳
    created_at = Column(DateTime(timezone=True), server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), comment="更新时间")
    created_by = Column(String(50), nullable=True, comment="创建者ID")
    
    # 索引说明
    # INDEX idx_provider (provider)
    # INDEX idx_is_active (is_active)
    # INDEX idx_is_default (is_default)
