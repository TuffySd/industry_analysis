-- ====================================
-- AI Chatbot 数据库设计 - MySQL 8.0
-- 功能1: 会话管理（模型管理 + 会话记录）
-- 功能2: 内容安全检查
-- ====================================

-- 设置字符集
SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

-- ====================================
-- 表1: models - AI模型配置表
-- ====================================
DROP TABLE IF EXISTS `models`;
CREATE TABLE `models` (
  `id` VARCHAR(50) NOT NULL COMMENT '模型ID',
  
  -- 基本信息
  `name` VARCHAR(100) NOT NULL COMMENT '模型显示名称',
  `provider` VARCHAR(50) NOT NULL COMMENT '模型提供商: dashscope/openai/ollama/azure',
  `model_name` VARCHAR(100) NOT NULL COMMENT '模型标识符，如 qwen-plus, gpt-4o',
  `model_type` VARCHAR(50) DEFAULT 'text' COMMENT '模型类型: text/multimodal/embedding/audio',
  
  -- 配置信息
  `api_key` VARCHAR(500) DEFAULT NULL COMMENT 'API密钥（加密存储）',
  `base_url` VARCHAR(500) DEFAULT NULL COMMENT 'API基础URL',
  `endpoint` VARCHAR(500) DEFAULT NULL COMMENT 'API端点',
  
  -- 能力配置
  `capabilities` JSON DEFAULT NULL COMMENT '模型能力: {"vision": true, "function_calling": true}',
  `max_tokens` INT DEFAULT 4096 COMMENT '最大token数',
  `temperature` INT DEFAULT 70 COMMENT '温度参数(0-100)，实际使用时除以100',
  `top_p` INT DEFAULT 80 COMMENT 'Top P参数(0-100)，实际使用时除以100',
  
  -- 额外配置
  `extra_params` JSON DEFAULT NULL COMMENT '其他模型参数',
  `description` TEXT DEFAULT NULL COMMENT '模型描述',
  
  -- 状态管理
  `is_active` BOOLEAN DEFAULT TRUE COMMENT '是否启用',
  `is_default` BOOLEAN DEFAULT FALSE COMMENT '是否为默认模型',
  `is_public` BOOLEAN DEFAULT TRUE COMMENT '是否对所有用户可见',
  
  -- 使用统计
  `usage_count` INT DEFAULT 0 COMMENT '使用次数',
  `last_used_at` DATETIME DEFAULT NULL COMMENT '最后使用时间',
  
  -- 时间戳
  `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  `created_by` VARCHAR(50) DEFAULT NULL COMMENT '创建者ID',
  
  PRIMARY KEY (`id`),
  INDEX `idx_provider` (`provider`),
  INDEX `idx_is_active` (`is_active`),
  INDEX `idx_is_default` (`is_default`),
  INDEX `idx_model_type` (`model_type`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='AI模型配置表';


-- ====================================
-- 表2: safety_policies - 安全策略表
-- ====================================
DROP TABLE IF EXISTS `safety_policies`;
CREATE TABLE `safety_policies` (
  `id` VARCHAR(50) NOT NULL COMMENT '策略ID',
  
  -- 基本信息
  `name` VARCHAR(100) NOT NULL COMMENT '策略名称',
  `description` TEXT DEFAULT NULL COMMENT '策略描述',
  `policy_type` VARCHAR(50) DEFAULT 'content' COMMENT '策略类型: content/privacy/compliance/custom',
  
  -- 检查规则配置
  `rules` JSON NOT NULL COMMENT '检查规则配置，详见文档',
  
  -- 违规处理
  `severity` ENUM('low', 'medium', 'high', 'critical') DEFAULT 'medium' COMMENT '严重程度',
  `action` ENUM('allow', 'warn', 'block', 'filter') DEFAULT 'warn' COMMENT '违规动作',
  
  -- 外部服务配置
  `external_service` JSON DEFAULT NULL COMMENT '外部安全检查服务配置',
  
  -- 白名单配置
  `whitelist_users` JSON DEFAULT NULL COMMENT '豁免用户ID列表',
  `whitelist_sessions` JSON DEFAULT NULL COMMENT '豁免会话ID列表',
  
  -- 状态管理
  `is_active` BOOLEAN DEFAULT TRUE COMMENT '是否启用',
  `is_default` BOOLEAN DEFAULT FALSE COMMENT '是否为默认策略',
  `priority` INT DEFAULT 0 COMMENT '优先级（数字越大优先级越高）',
  
  -- 统计信息
  `check_count` INT DEFAULT 0 COMMENT '检查次数',
  `violation_count` INT DEFAULT 0 COMMENT '违规次数',
  `last_triggered_at` DATETIME DEFAULT NULL COMMENT '最后触发时间',
  
  -- 时间戳
  `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  `created_by` VARCHAR(50) DEFAULT NULL COMMENT '创建者ID',
  
  PRIMARY KEY (`id`),
  INDEX `idx_is_active` (`is_active`),
  INDEX `idx_is_default` (`is_default`),
  INDEX `idx_priority` (`priority`),
  INDEX `idx_policy_type` (`policy_type`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='安全策略表';


-- ====================================
-- 表3: session_records - 会话记录表
-- ====================================
DROP TABLE IF EXISTS `session_records`;
CREATE TABLE `session_records` (
  `id` VARCHAR(50) NOT NULL COMMENT '会话记录ID',
  `session_id` VARCHAR(50) NOT NULL COMMENT '会话ID',
  `user_id` VARCHAR(50) NOT NULL COMMENT '用户ID',
  
  -- 会话摘要信息
  `summary` TEXT DEFAULT NULL COMMENT '会话摘要（自动生成或用户设置）',
  `title` VARCHAR(200) DEFAULT NULL COMMENT '会话标题',
  `category` VARCHAR(50) DEFAULT NULL COMMENT '会话分类: customer_service/technical_support/general',
  
  -- 模型配置（会话级别的默认配置）
  `model_id` VARCHAR(50) NOT NULL COMMENT '使用的模型ID',
  `model_name` VARCHAR(100) DEFAULT NULL COMMENT '模型名称',
  `model_provider` VARCHAR(50) DEFAULT NULL COMMENT '模型提供商',
  
  -- 系统提示词（会话级别）
  `system_prompt` TEXT DEFAULT NULL COMMENT '会话级系统提示词',
  
  -- 统计信息
  `total_interactions` INT DEFAULT 0 COMMENT '交互次数',
  `total_prompt_tokens` INT DEFAULT 0 COMMENT '总输入token数',
  `total_completion_tokens` INT DEFAULT 0 COMMENT '总输出token数',
  `total_tokens` INT DEFAULT 0 COMMENT '总token数',
  
  -- 质量评估
  `avg_user_rating` FLOAT DEFAULT NULL COMMENT '平均用户评分',
  `user_feedback_count` INT DEFAULT 0 COMMENT '用户反馈次数',
  
  -- 会话状态
  `status` VARCHAR(20) DEFAULT 'active' COMMENT '会话状态: active/completed/archived',
  
  -- 元数据
  `metadata` JSON DEFAULT NULL COMMENT '会话元数据',
  
  -- 时间戳
  `started_at` DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '会话开始时间',
  `last_interaction_at` DATETIME DEFAULT NULL COMMENT '最后交互时间',
  `completed_at` DATETIME DEFAULT NULL COMMENT '会话完成时间',
  
  PRIMARY KEY (`id`),
  INDEX `idx_session_id` (`session_id`),
  INDEX `idx_user_id` (`user_id`),
  INDEX `idx_model_id` (`model_id`),
  INDEX `idx_started_at` (`started_at`),
  INDEX `idx_status` (`status`),
  CONSTRAINT `fk_session_record_session` FOREIGN KEY (`session_id`) REFERENCES `sessions` (`id`) ON DELETE CASCADE,
  CONSTRAINT `fk_session_record_user` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`),
  CONSTRAINT `fk_session_record_model` FOREIGN KEY (`model_id`) REFERENCES `models` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='会话记录表';


-- ====================================
-- 表4: session_record_details - 会话记录明细表
-- ====================================
DROP TABLE IF EXISTS `session_record_details`;
CREATE TABLE `session_record_details` (
  `id` VARCHAR(50) NOT NULL COMMENT '明细ID',
  `session_record_id` VARCHAR(50) NOT NULL COMMENT '会话记录ID',
  `sequence` INT NOT NULL COMMENT '交互序号（第几轮对话）',
  
  -- 用户输入
  `user_question` TEXT NOT NULL COMMENT '用户问题/输入内容',
  `user_question_type` VARCHAR(50) DEFAULT 'text' COMMENT '问题类型: text/image/audio/multimodal',
  `attachments` JSON DEFAULT NULL COMMENT '附件信息',
  
  -- 提示词
  `system_prompt` TEXT DEFAULT NULL COMMENT '系统提示词（可能继承自会话记录）',
  `user_prompt` TEXT DEFAULT NULL COMMENT '实际发送给模型的用户提示词（包含上下文）',
  `final_prompt` TEXT DEFAULT NULL COMMENT '完整的最终提示词',
  
  -- 模型参数
  `temperature` FLOAT DEFAULT NULL COMMENT '温度参数',
  `top_p` FLOAT DEFAULT NULL COMMENT 'Top P参数',
  `max_tokens` INT DEFAULT NULL COMMENT '最大token数',
  `other_params` JSON DEFAULT NULL COMMENT '其他模型参数',
  
  -- 模型输出
  `model_output` TEXT DEFAULT NULL COMMENT '模型原始输出',
  `formatted_output` TEXT DEFAULT NULL COMMENT '格式化后的输出',
  `output_type` VARCHAR(50) DEFAULT 'text' COMMENT '输出类型: text/json/markdown/code',
  
  -- 工具调用记录
  `tool_calls` JSON DEFAULT NULL COMMENT '工具调用记录',
  
  -- Token统计
  `prompt_tokens` INT DEFAULT 0 COMMENT '输入token数',
  `completion_tokens` INT DEFAULT 0 COMMENT '输出token数',
  `total_tokens` INT DEFAULT 0 COMMENT '总token数',
  
  -- 性能指标
  `response_time_ms` INT DEFAULT NULL COMMENT '响应时间（毫秒）',
  `first_token_time_ms` INT DEFAULT NULL COMMENT '首字时间（毫秒）',
  
  -- 质量评估
  `user_rating` INT DEFAULT NULL COMMENT '用户评分(1-5)',
  `user_feedback` TEXT DEFAULT NULL COMMENT '用户反馈',
  `is_regenerated` BOOLEAN DEFAULT FALSE COMMENT '是否为重新生成',
  `parent_detail_id` VARCHAR(50) DEFAULT NULL COMMENT '父明细ID（重新生成时关联）',
  
  -- 安全检查
  `safety_check_passed` BOOLEAN DEFAULT TRUE COMMENT '安全检查是否通过',
  `safety_check_result` JSON DEFAULT NULL COMMENT '安全检查结果详情',
  
  -- 状态
  `status` VARCHAR(20) DEFAULT 'success' COMMENT '状态: success/failed/timeout/cancelled',
  `error_message` TEXT DEFAULT NULL COMMENT '错误信息',
  
  -- 上下文信息
  `context_messages` JSON DEFAULT NULL COMMENT '上下文消息列表',
  `context_length` INT DEFAULT 0 COMMENT '上下文长度',
  
  -- 元数据
  `metadata` JSON DEFAULT NULL COMMENT '明细元数据',
  
  -- 时间戳
  `created_at` DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `completed_at` DATETIME DEFAULT NULL COMMENT '完成时间',
  
  PRIMARY KEY (`id`),
  INDEX `idx_session_record_id` (`session_record_id`),
  INDEX `idx_sequence` (`session_record_id`, `sequence`),
  INDEX `idx_created_at` (`created_at`),
  INDEX `idx_status` (`status`),
  CONSTRAINT `fk_detail_session_record` FOREIGN KEY (`session_record_id`) REFERENCES `session_records` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='会话记录明细表';


-- ====================================
-- 表5: safety_check_logs - 安全检查日志表
-- ====================================
DROP TABLE IF EXISTS `safety_check_logs`;
CREATE TABLE `safety_check_logs` (
  `id` VARCHAR(50) NOT NULL COMMENT '日志ID',
  
  -- 关联信息
  `session_id` VARCHAR(50) NOT NULL COMMENT '会话ID',
  `message_id` VARCHAR(50) DEFAULT NULL COMMENT '消息ID（如果已创建）',
  `user_id` VARCHAR(50) NOT NULL COMMENT '用户ID',
  `policy_id` VARCHAR(50) NOT NULL COMMENT '使用的策略ID',
  
  -- 检查内容
  `content_type` VARCHAR(50) DEFAULT 'text' COMMENT '内容类型: text/image/audio/file',
  `original_content` TEXT NOT NULL COMMENT '原始内容',
  `filtered_content` TEXT DEFAULT NULL COMMENT '过滤后的内容',
  
  -- 检查结果
  `result` ENUM('pass', 'warn', 'block', 'filtered', 'error') NOT NULL COMMENT '检查结果',
  `is_violation` BOOLEAN DEFAULT FALSE COMMENT '是否违规',
  
  -- 违规详情
  `violation_details` JSON DEFAULT NULL COMMENT '违规详细信息',
  
  -- 风险评分
  `risk_score` INT DEFAULT 0 COMMENT '风险评分(0-100)',
  `severity` VARCHAR(20) DEFAULT NULL COMMENT '严重程度',
  
  -- 执行信息
  `check_duration_ms` INT DEFAULT NULL COMMENT '检查耗时（毫秒）',
  `external_service_used` BOOLEAN DEFAULT FALSE COMMENT '是否使用了外部服务',
  `external_service_response` JSON DEFAULT NULL COMMENT '外部服务响应',
  
  -- 处理动作
  `action_taken` VARCHAR(50) DEFAULT NULL COMMENT '实际执行的动作',
  `user_notified` BOOLEAN DEFAULT FALSE COMMENT '是否已通知用户',
  
  -- 上下文信息
  `client_ip` VARCHAR(50) DEFAULT NULL COMMENT '客户端IP',
  `user_agent` VARCHAR(500) DEFAULT NULL COMMENT 'User Agent',
  `request_metadata` JSON DEFAULT NULL COMMENT '请求元数据',
  
  -- 时间戳
  `checked_at` DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '检查时间',
  
  PRIMARY KEY (`id`),
  INDEX `idx_session_id` (`session_id`),
  INDEX `idx_user_id` (`user_id`),
  INDEX `idx_policy_id` (`policy_id`),
  INDEX `idx_result` (`result`),
  INDEX `idx_is_violation` (`is_violation`),
  INDEX `idx_checked_at` (`checked_at`),
  INDEX `idx_session_checked` (`session_id`, `checked_at`),
  CONSTRAINT `fk_safety_log_session` FOREIGN KEY (`session_id`) REFERENCES `sessions` (`id`) ON DELETE CASCADE,
  CONSTRAINT `fk_safety_log_user` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`),
  CONSTRAINT `fk_safety_log_policy` FOREIGN KEY (`policy_id`) REFERENCES `safety_policies` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='安全检查日志表';


-- ====================================
-- 初始化数据
-- ====================================

-- 插入默认模型
INSERT INTO `models` (
  `id`, `name`, `provider`, `model_name`, `model_type`, 
  `base_url`, `capabilities`, `is_active`, `is_default`, `is_public`
) VALUES 
(
  'model-qwen-plus', 
  '通义千问Plus', 
  'dashscope', 
  'qwen-plus', 
  'text',
  'https://dashscope.aliyuncs.com/compatible-mode/v1',
  '{"function_calling": true, "streaming": true}',
  TRUE, 
  TRUE, 
  TRUE
),
(
  'model-qwen-vl-max', 
  '通义千问VL-Max（多模态）', 
  'dashscope', 
  'qwen-vl-max', 
  'multimodal',
  'https://dashscope.aliyuncs.com/compatible-mode/v1',
  '{"vision": true, "function_calling": true, "streaming": true}',
  TRUE, 
  FALSE, 
  TRUE
),
(
  'model-gpt4o', 
  'GPT-4o', 
  'openai', 
  'gpt-4o', 
  'multimodal',
  'https://api.openai.com/v1',
  '{"vision": true, "function_calling": true, "streaming": true}',
  FALSE, 
  FALSE, 
  TRUE
);

-- 插入默认安全策略
INSERT INTO `safety_policies` (
  `id`, `name`, `description`, `policy_type`, `rules`, 
  `severity`, `action`, `is_active`, `is_default`
) VALUES 
(
  'policy-default', 
  '默认安全策略', 
  '基础内容安全检查，包括关键词过滤和长度限制',
  'content',
  '{
    "keywords": {
      "enabled": true,
      "blacklist": ["暴力", "色情", "赌博"],
      "case_sensitive": false
    },
    "length_limit": {
      "enabled": true,
      "max_length": 5000,
      "min_length": 1
    },
    "pii_detection": {
      "enabled": true,
      "types": ["phone", "id_card", "email"],
      "action": "warn"
    }
  }',
  'medium',
  'warn',
  TRUE,
  TRUE
),
(
  'policy-strict', 
  '严格安全策略', 
  '更严格的内容检查，适用于敏感场景',
  'content',
  '{
    "keywords": {
      "enabled": true,
      "blacklist": ["暴力", "色情", "赌博", "政治敏感"],
      "case_sensitive": false
    },
    "categories": {
      "enabled": true,
      "blocked": ["violence", "sexual", "political"],
      "threshold": 0.5
    },
    "length_limit": {
      "enabled": true,
      "max_length": 2000,
      "min_length": 1
    },
    "pii_detection": {
      "enabled": true,
      "types": ["phone", "id_card", "email", "credit_card"],
      "action": "block"
    }
  }',
  'high',
  'block',
  TRUE,
  FALSE
);

SET FOREIGN_KEY_CHECKS = 1;

-- ====================================
-- 查询示例
-- ====================================

-- 1. 查询所有可用模型
-- SELECT * FROM models WHERE is_active = TRUE ORDER BY is_default DESC, name;

-- 2. 查询会话的完整配置
-- SELECT 
--   s.id, s.title, 
--   sc.*, 
--   m.name as model_name, m.model_name as model_identifier,
--   sp.name as policy_name
-- FROM sessions s
-- LEFT JOIN session_configs sc ON s.id = sc.session_id
-- LEFT JOIN models m ON sc.model_id = m.id
-- LEFT JOIN safety_policies sp ON sc.safety_policy_id = sp.id
-- WHERE s.user_id = 'user_id';

-- 3. 查询用户的安全检查记录
-- SELECT 
--   scl.*,
--   sp.name as policy_name,
--   s.title as session_title
-- FROM safety_check_logs scl
-- JOIN safety_policies sp ON scl.policy_id = sp.id
-- JOIN sessions s ON scl.session_id = s.id
-- WHERE scl.user_id = 'user_id' 
-- ORDER BY scl.checked_at DESC
-- LIMIT 50;

-- 4. 统计违规情况
-- SELECT 
--   DATE(checked_at) as date,
--   COUNT(*) as total_checks,
--   SUM(is_violation) as violation_count,
--   AVG(risk_score) as avg_risk_score
-- FROM safety_check_logs
-- WHERE checked_at >= DATE_SUB(NOW(), INTERVAL 7 DAY)
-- GROUP BY DATE(checked_at)
-- ORDER BY date DESC;
