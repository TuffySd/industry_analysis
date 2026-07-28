from sqlalchemy import Column, String, DateTime, ForeignKey, Text, JSON, Boolean, Integer, Enum as SQLEnum
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from src.dao.database import Base
import enum


class CheckResult(str, enum.Enum):
    """安全检查结果"""
    PASS = "pass"           # 通过
    WARN = "warn"           # 警告
    BLOCK = "block"         # 阻止
    FILTERED = "filtered"   # 已过滤
    ERROR = "error"         # 检查失败


class SafetyCheckLog(Base):
    """安全检查日志表
    
    记录每次内容安全检查的详细信息
    """
    __tablename__ = "safety_check_logs"

    id = Column(String(50), primary_key=True, index=True)
    
    # 关联信息
    session_id = Column(String(50), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, comment="会话ID")
    message_id = Column(String(50), nullable=True, comment="消息ID（如果已创建）")
    user_id = Column(String(50), ForeignKey("users.id"), nullable=False, comment="用户ID")
    policy_id = Column(String(50), ForeignKey("safety_policies.id"), nullable=False, comment="使用的策略ID")
    
    # 检查内容
    content_type = Column(String(50), default="text", comment="内容类型: text/image/audio/file")
    original_content = Column(Text, nullable=False, comment="原始内容")
    filtered_content = Column(Text, nullable=True, comment="过滤后的内容")
    
    # 检查结果
    result = Column(SQLEnum(CheckResult), nullable=False, comment="检查结果")
    is_violation = Column(Boolean, default=False, comment="是否违规")
    
    # 违规详情
    violation_details = Column(JSON, nullable=True, comment="""
    违规详细信息:
    {
        "matched_keywords": ["敏感词1", "敏感词2"],
        "categories": [
            {
                "name": "violence",
                "confidence": 0.85,
                "label": "暴力内容"
            }
        ],
        "pii_detected": [
            {
                "type": "phone",
                "value": "138****1234",
                "position": [10, 21]
            }
        ],
        "custom_rules": ["规则1触发"]
    }
    """)
    
    # 风险评分
    risk_score = Column(Integer, default=0, comment="风险评分(0-100)")
    severity = Column(String(20), nullable=True, comment="严重程度: low/medium/high/critical")
    
    # 执行信息
    check_duration_ms = Column(Integer, nullable=True, comment="检查耗时（毫秒）")
    external_service_used = Column(Boolean, default=False, comment="是否使用了外部服务")
    external_service_response = Column(JSON, nullable=True, comment="外部服务响应")
    
    # 处理动作
    action_taken = Column(String(50), nullable=True, comment="实际执行的动作")
    user_notified = Column(Boolean, default=False, comment="是否已通知用户")
    
    # 上下文信息
    client_ip = Column(String(50), nullable=True, comment="客户端IP")
    user_agent = Column(String(500), nullable=True, comment="User Agent")
    request_metadata = Column(JSON, nullable=True, comment="请求元数据")
    
    # 时间戳
    checked_at = Column(DateTime(timezone=True), server_default=func.now(), index=True, comment="检查时间")
    
    # 关系
    session = relationship("Session", backref="safety_logs")
    user = relationship("User", backref="safety_logs")
    policy = relationship("SafetyPolicy", backref="check_logs")
    
    # 索引说明
    # INDEX idx_session_id (session_id)
    # INDEX idx_user_id (user_id)
    # INDEX idx_policy_id (policy_id)
    # INDEX idx_result (result)
    # INDEX idx_is_violation (is_violation)
    # INDEX idx_checked_at (checked_at)
    # INDEX idx_session_checked (session_id, checked_at)
