from sqlalchemy import Column, String, DateTime, ForeignKey, Integer, Text, JSON, Boolean, Float
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from src.core.database import Base


class SessionRecord(Base):
    """会话记录表
    
    记录一次完整会话的概要信息，包括会话ID、会话摘要、总体统计等
    """
    __tablename__ = "session_records"

    id = Column(String(50), primary_key=True, index=True)
    session_id = Column(String(50), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, comment="会话ID")
    user_id = Column(String(50), ForeignKey("users.id"), nullable=False, comment="用户ID")
    
    # 会话摘要信息
    summary = Column(Text, nullable=True, comment="会话摘要（自动生成或用户设置）")
    title = Column(String(200), nullable=True, comment="会话标题")
    category = Column(String(50), nullable=True, comment="会话分类: customer_service/technical_support/general")
    
    # 模型配置（会话级别的默认配置）
    model_id = Column(String(50), ForeignKey("models.id"), nullable=False, comment="使用的模型ID")
    model_name = Column(String(100), nullable=True, comment="模型名称")
    model_provider = Column(String(50), nullable=True, comment="模型提供商")
    
    # 系统提示词（会话级别）
    system_prompt = Column(Text, nullable=True, comment="会话级系统提示词")
    
    # 统计信息
    total_interactions = Column(Integer, default=0, comment="交互次数")
    total_prompt_tokens = Column(Integer, default=0, comment="总输入token数")
    total_completion_tokens = Column(Integer, default=0, comment="总输出token数")
    total_tokens = Column(Integer, default=0, comment="总token数")
    
    # 质量评估
    avg_user_rating = Column(Float, nullable=True, comment="平均用户评分")
    user_feedback_count = Column(Integer, default=0, comment="用户反馈次数")
    
    # 会话状态
    status = Column(String(20), default="active", comment="会话状态: active/completed/archived")
    
    # 元数据
    metadata = Column(JSON, nullable=True, comment="会话元数据")
    
    # 时间戳
    started_at = Column(DateTime(timezone=True), server_default=func.now(), index=True, comment="会话开始时间")
    last_interaction_at = Column(DateTime(timezone=True), nullable=True, comment="最后交互时间")
    completed_at = Column(DateTime(timezone=True), nullable=True, comment="会话完成时间")
    
    # 关系
    session = relationship("Session", backref="session_records")
    user = relationship("User", backref="session_records")
    model = relationship("Model", backref="session_records")
    details = relationship("SessionRecordDetail", back_populates="session_record", cascade="all, delete-orphan")
    
    # 索引说明
    # INDEX idx_session_id (session_id)
    # INDEX idx_user_id (user_id)
    # INDEX idx_model_id (model_id)
    # INDEX idx_started_at (started_at)
    # INDEX idx_status (status)


class SessionRecordDetail(Base):
    """会话记录明细表
    
    记录每次用户与模型的交互详情，包括问题、提示词、输出等
    """
    __tablename__ = "session_record_details"

    id = Column(String(50), primary_key=True, index=True)
    session_record_id = Column(String(50), ForeignKey("session_records.id", ondelete="CASCADE"), nullable=False, comment="会话记录ID")
    sequence = Column(Integer, nullable=False, comment="交互序号（第几轮对话）")
    
    # 用户输入
    user_question = Column(Text, nullable=False, comment="用户问题/输入内容")
    user_question_type = Column(String(50), default="text", comment="问题类型: text/image/audio/multimodal")
    attachments = Column(JSON, nullable=True, comment="附件信息: [{\"type\": \"image\", \"url\": \"...\", \"file_id\": \"...\"}]")
    
    # 提示词
    system_prompt = Column(Text, nullable=True, comment="系统提示词（可能继承自会话记录）")
    user_prompt = Column(Text, nullable=True, comment="实际发送给模型的用户提示词（包含上下文）")
    final_prompt = Column(Text, nullable=True, comment="完整的最终提示词")
    
    # 模型参数
    temperature = Column(Float, nullable=True, comment="温度参数")
    top_p = Column(Float, nullable=True, comment="Top P参数")
    max_tokens = Column(Integer, nullable=True, comment="最大token数")
    other_params = Column(JSON, nullable=True, comment="其他模型参数")
    
    # 模型输出
    model_output = Column(Text, nullable=True, comment="模型原始输出")
    formatted_output = Column(Text, nullable=True, comment="格式化后的输出")
    output_type = Column(String(50), default="text", comment="输出类型: text/json/markdown/code")
    
    # 工具调用记录
    tool_calls = Column(JSON, nullable=True, comment="工具调用记录")
    
    # Token统计
    prompt_tokens = Column(Integer, default=0, comment="输入token数")
    completion_tokens = Column(Integer, default=0, comment="输出token数")
    total_tokens = Column(Integer, default=0, comment="总token数")
    
    # 性能指标
    response_time_ms = Column(Integer, nullable=True, comment="响应时间（毫秒）")
    first_token_time_ms = Column(Integer, nullable=True, comment="首字时间（毫秒）")
    
    # 质量评估
    user_rating = Column(Integer, nullable=True, comment="用户评分(1-5)")
    user_feedback = Column(Text, nullable=True, comment="用户反馈")
    is_regenerated = Column(Boolean, default=False, comment="是否为重新生成")
    parent_detail_id = Column(String(50), nullable=True, comment="父明细ID（重新生成时关联）")
    
    # 安全检查
    safety_check_passed = Column(Boolean, default=True, comment="安全检查是否通过")
    safety_check_result = Column(JSON, nullable=True, comment="安全检查结果详情")
    
    # 状态
    status = Column(String(20), default="success", comment="状态: success/failed/timeout/cancelled")
    error_message = Column(Text, nullable=True, comment="错误信息")
    
    # 上下文信息
    context_messages = Column(JSON, nullable=True, comment="上下文消息列表")
    context_length = Column(Integer, default=0, comment="上下文长度")
    
    # 元数据
    metadata = Column(JSON, nullable=True, comment="明细元数据")
    
    # 时间戳
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True, comment="创建时间")
    completed_at = Column(DateTime(timezone=True), nullable=True, comment="完成时间")
    
    # 关系
    session_record = relationship("SessionRecord", back_populates="details")
    
    # 索引说明
    # INDEX idx_session_record_id (session_record_id)
    # INDEX idx_sequence (session_record_id, sequence)
    # INDEX idx_created_at (created_at)
    # INDEX idx_status (status)
