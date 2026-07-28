from sqlalchemy import Column, String, DateTime, Boolean, Integer, Text, JSON, Enum as SQLEnum
from sqlalchemy.sql import func
from src.dao.database import Base
import enum


class PolicySeverity(str, enum.Enum):
    """策略严重程度"""
    LOW = "low"           # 低风险
    MEDIUM = "medium"     # 中风险
    HIGH = "high"         # 高风险
    CRITICAL = "critical" # 严重风险


class PolicyAction(str, enum.Enum):
    """检测到违规时的处理动作"""
    ALLOW = "allow"       # 允许通过（仅记录）
    WARN = "warn"         # 警告用户
    BLOCK = "block"       # 阻止请求
    FILTER = "filter"     # 过滤敏感内容后通过


class SafetyPolicy(Base):
    """安全策略表
    
    定义内容安全检查的规则和策略
    """
    __tablename__ = "safety_policies"

    id = Column(String(50), primary_key=True, index=True)
    
    # 基本信息
    name = Column(String(100), nullable=False, comment="策略名称")
    description = Column(Text, nullable=True, comment="策略描述")
    policy_type = Column(String(50), default="content", comment="策略类型: content/privacy/compliance/custom")
    
    # 检查规则配置
    rules = Column(JSON, nullable=False, comment="""
    检查规则配置，示例:
    {
        "keywords": {
            "enabled": true,
            "blacklist": ["敏感词1", "敏感词2"],
            "whitelist": ["允许词1"],
            "case_sensitive": false
        },
        "categories": {
            "enabled": true,
            "blocked": ["violence", "sexual", "political"],
            "threshold": 0.7
        },
        "pii_detection": {
            "enabled": true,
            "types": ["phone", "id_card", "email", "credit_card"],
            "action": "mask"
        },
        "length_limit": {
            "enabled": true,
            "max_length": 2000,
            "min_length": 1
        },
        "custom_regex": {
            "enabled": false,
            "patterns": ["正则表达式1", "正则表达式2"]
        }
    }
    """)
    
    # 违规处理
    severity = Column(SQLEnum(PolicySeverity), default=PolicySeverity.MEDIUM, comment="严重程度")
    action = Column(SQLEnum(PolicyAction), default=PolicyAction.WARN, comment="违规动作")
    
    # 外部服务配置（可选）
    external_service = Column(JSON, nullable=True, comment="""
    外部安全检查服务配置:
    {
        "enabled": true,
        "service_type": "aliyun_green",
        "endpoint": "https://...",
        "api_key": "...",
        "timeout": 5
    }
    """)
    
    # 白名单配置
    whitelist_users = Column(JSON, nullable=True, comment="豁免用户ID列表")
    whitelist_sessions = Column(JSON, nullable=True, comment="豁免会话ID列表")
    
    # 状态管理
    is_active = Column(Boolean, default=True, comment="是否启用")
    is_default = Column(Boolean, default=False, comment="是否为默认策略")
    priority = Column(Integer, default=0, comment="优先级（数字越大优先级越高）")
    
    # 统计信息
    check_count = Column(Integer, default=0, comment="检查次数")
    violation_count = Column(Integer, default=0, comment="违规次数")
    last_triggered_at = Column(DateTime(timezone=True), nullable=True, comment="最后触发时间")
    
    # 时间戳
    created_at = Column(DateTime(timezone=True), server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), comment="更新时间")
    created_by = Column(String(50), nullable=True, comment="创建者ID")
    
    # 索引说明
    # INDEX idx_is_active (is_active)
    # INDEX idx_is_default (is_default)
    # INDEX idx_priority (priority)
    # INDEX idx_policy_type (policy_type)
