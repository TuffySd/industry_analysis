---
name: panda_agent_interaction
description: |
  PandaAgent服务交互技能，具备向PandaAgent提交任务、获取任务状态、取消任务、文件上传下载、审批处理等能力。根据用户提供的任务类型（创建任务/获取任务状态/取消任务/上传文件/下载文件/审批处理）以及任务需要的参数，调用PandaAgent API执行相应操作，并将结果反馈给用户。
  Use when: 用户需要通过PandaAgent服务进行交互时触发。
license: MIT
metadata:
  source: skill-dir
  tools:
    - panda_agent_submit_task
    - panda_agent_query_task
    - panda_agent_upload_file
    - panda_agent_download_file
    - panda_agent_cancel_task
    - panda_agent_query_approval
    - panda_agent_approve_decision
    - panda_agent_health_check
---

# PandaAgent服务交互 Skill

## 功能描述

本技能用于基于用户对PandaAgent远程服务的交互需求，向远程PandaAgent系统发送服务请求，支持以下功能：
- 提交任务到PandaAgent系统
- 查询任务状态
- 取消进行中的任务
- 上传文件到PandaAgent系统
- 从PandaAgent系统下载文件
- 查询审批详情
- 处理审批决策
- 检查PandaAgent服务健康状态

## 使用方法

当用户有PandaAgent交互需求时自动触发。

### 触发关键词

"PandaAgent"、"提交PandaAgent任务"、"查看PandaAgent任务状态"、"取消PandaAgent任务"、"上传文件到PandaAgent"、"从PandaAgent下载文件"、"审批PandaAgent任务"、"处理PandaAgent审批"、"检查PandaAgent服务"

### 用户输入示例

- "帮我提交xxxx任务到PandaAgent。"
- "帮我查看xxxxPandaAgent任务的当前状态"
- "取消编号为xxxxx的PandaAgent任务"
- "帮我将xxxxx文件上传到PandaAgent"
- "帮我从PandaAgent下载xxxx文件"
- "帮我查询xxxx审批详情"
- "审批通过xxxx审批"
- "检查PandaAgent服务是否正常"

## 输出格式约束 (最高优先级)
- **必须**只输出一个合法的JSON对象，不要包含任何额外的解释、注释、Markdown 标记或多余的空格。
- **必须**使用双引号包裹键名和字符串值。
- 如果原文中缺少某个字段，则填写 `null` (例如 `"task_id": null`),**绝不能**省略该键.
- **必须**根据不同的工具调用返回结果格式来约束输出格式

**正确输出示例**
{"task_id": "task_xyz789", "message": "任务已提交成功，任务ID: task_xyz789"}

**错误输出案例** (禁止出现):
- 添加任何额外文字: `I think the answer is {"task_id": "task_xyz789", "message": "任务已提交成功，任务ID: task_xyz789"}`
- 使用 Markdown 代码块 ```json {"task_id": "task_xyz789", "message": "任务已提交成功，任务ID: task_xyz789"}```

## 支持的操作类型

### 1. 提交任务 (submit_task)
提交用户消息到PandaAgent系统执行。需要提供用户消息内容，可选择性附带文件引用。


**参数说明：**
- message: 用户消息内容
- file_ids: 文件引用列表（可选）
- conversation_id: 会话标识

### 2. 查询任务状态 (query_task)
查询指定任务的当前状态和结果。

**参数说明：**
- task_id: 任务唯一标识

### 3. 取消任务 (cancel_task)
取消执行中的任务。

**参数说明：**
- task_id: 任务唯一标识

### 4. 上传文件 (upload_file)
上传文件到PandaAgent系统workspace。

**参数说明：**
- file_path: 本地文件路径

### 5. 下载文件 (download_file)
从PandaAgent系统workspace下载文件。

**参数说明：**
- file_id: 文件唯一标识
- save_path: 本地保存路径（可选，如不提供则保存到临时目录）

### 6. 查询审批详情 (query_approval)
查询审批请求的详细信息。

**参数说明：**
- approval_id: 审批唯一标识

### 7. 审批决策 (approve_decision)
提交审批决策。

**参数说明：**
- approval_id: 审批唯一标识
- decision: 审批决策（approve 或 deny）

### 8. 服务健康检查 (health_check)
检查PandaAgent服务的健康状态。

## 工具调用

### panda_agent_health_check
调用 `panda_agent_health_check` 检查PANDA_AGENT服务健康状态。

**入参**：无

**返回**：
```json
{
  "status": "healthy",
  "components": {
    "gateway": "up",
    "agent_runner": "up",
    "container_scheduler": "up",
    "file_service": "up"
  },
  "timestamp": "2026-04-24T10:00:00Z"
}
```

### panda_agent_submit_task
调用 `panda_agent_submit_task` 提交任务到PANDA_AGENT系统。

**入参**：
```json
{
  "message": "用户消息内容",
  "file_ids": ["文件引用列表"],
  "conversation_id": "会话标识"
}
```

**返回**：
```json
{
  "task_id": "task_xyz789",
  "message": "任务已提交成功，任务ID: task_xyz789"
}
```

### panda_agent_query_task
调用 `panda_agent_query_task` 查询任务状态。

**入参**：
```json
{
  "task_id": "任务唯一标识"
}
```

**返回**：
```json
{
  "task_id": "task_xyz789",
  "status": "completed",
  "stage": "done",
  "reply_text": "销售报表分析完成。Q1 总销售额同比增长 12%。",
  "files": [
    {
      "file_id": "file_002",
      "filename": "销售分析报告.pdf",
      "size": 204800,
      "mime_type": "application/pdf"
    }
  ],
  "created_at": "2026-04-24T10:00:00Z",
  "updated_at": "2026-04-24T10:00:12Z"
}
```

### panda_agent_upload_file
调用 `panda_agent_upload_file` 上传文件到PANDA_AGENT系统。

**入参**：
```json
{
  "file_path": "本地文件路径"
}
```

**返回**：
```json
{
  "file_id": "file_001",
  "filename": "测试文件.xlsx",
  "message": "文件上传成功，文件ID: file_001, 文件名: 测试文件.xlsx"
}
```

### panda_agent_download_file
调用 `panda_agent_download_file` 从PANDA_AGENT系统下载文件。

**入参**：
```json
{
  "file_id": "文件唯一标识",
  "save_path": "本地保存路径（可选，如不提供则保存到临时目录）"
}
```

**返回**：
```json
{
  "file_id": "file_001",
  "save_path": "/local/path/test_file.xlsx",
  "message": "文件下载成功，已保存到: /local/path/test_file.xlsx"
}
```

### panda_agent_cancel_task
调用 `panda_agent_cancel_task` 取消执行中的任务。

**入参**：
```json
{
  "task_id": "任务唯一标识"
}
```

**返回**：
```json
{
  "task_id": "task_xyz789",
  "message": "任务已取消成功，任务ID: task_xyz789"
}
```

### panda_agent_query_approval
调用 `panda_agent_query_approval` 查询审批详情。

**入参**：
```json
{
  "approval_id": "审批唯一标识"
}
```

**返回**：
```json
{
  "approval_id": "approval_001",
  "task_id": "task_xyz789",
  "status": "pending",
  "risk_level": "high",
  "action": "删除 /data/reports/ 目录下的历史文件",
  "resource": "/data/reports/",
  "created_at": "2026-04-24T10:00:06Z"
}
```

### panda_agent_approve_decision
调用 `panda_agent_approve_decision` 提交审批决策。

**入参**：
```json
{
  "approval_id": "审批唯一标识",
  "decision": "审批决策（approve 或 deny）",
  "comment": "审批备注（可选）"
}
```

**返回**：
```json
{
  "approval_id": "approval_001",
  "decision": "approve",
  "message": "审批决策已提交，审批ID: approval_001, 决策: approve"
}
```



## 执行策略

### 第一步：解析用户请求

根据用户输入识别操作类型和所需参数。
- **如果用户请求是想要查看PandaAgent服务健康**：执行第三步；
- **如果用户请求是其他类型**：执行第二步；

### 第二步：验证PandaAgent服务连通性

调用`panda_agent_health_check`工具检查PandaAgent服务是否正常运行，确保可以进行后续操作。
- **工具返回PandaAgent服务状态为healthy**: 执行第三步；
- **工具返回PandaAgent服务状态为unhealthy**: 返回工具输出格式化结果。

### 第三步：执行对应操作

调用相应的PandaAgent API接口执行操作。

### 第四步：返回结果

将操作结果格式化后返回给用户。

## 调用案例

### 案例1：提交任务
用户输入："帮我分析销售报表"
输出：{"task_id": "task_xyz789", "message": "任务已提交成功，任务ID: task_xyz789"}


### 案例2：查询任务状态
用户输入："查询任务ID为task_xyz789的状态"
输出：{"task_id": "task_xyz789", "status": "completed", "stage": "done", "reply_text": "销售报表分析完成。Q1 总销售额同比增长 12%。"}


### 案例3：上传文件
用户输入："上传测试文件到PandaAgent"
输出：{"file_id": "file_001", "filename": "测试文件.xlsx", "message": "文件上传成功，文件ID: file_001, 文件名: 测试文件.xlsx"}


### 案例4：检查服务状态
用户输入："检查PandaAgent服务是否正常"
输出：{"status": "healthy", "components": {"gateway": "up", "agent_runner": "up", "container_scheduler": "up", "file_service": "up"}}


### 各工具返回格式约束

#### panda_agent_health_check
- 返回格式：健康状态信息JSON对象
- 正确输出示例：{"status": "healthy", "components": {"gateway": "up", "agent_runner": "up", "container_scheduler": "up", "file_service": "up"}, "timestamp": "2026-04-24T10:00:00Z"}

#### panda_agent_submit_task
- 返回格式：{"task_id": "任务ID", "message": "任务提交成功"}
- 正确输出示例：{"task_id": "task_xyz789", "message": "任务已提交成功，任务ID: task_xyz789"}

#### panda_agent_query_task
- 返回格式：{"task_id": "任务ID", "status": "任务状态", "stage": "任务响应阶段", "reply_text": "返回文本", "files": [{"file_id": "文件ID", "filename": "文件名", "size": 文件大小, "mime_type": "文件类型"}], "created_at": "时间戳", "updated_at": "时间戳"}
- 正确输出示例：{"task_id": "task_xyz789", "status": "completed", "stage": "done", "reply_text": "销售报表分析完成。Q1 总销售额同比增长 12%。", "files": [{"file_id": "file_002", "filename": "销售分析报告.pdf", "size": 204800, "mime_type": "application/pdf"}], "created_at": "2026-04-24T10:00:00Z", "updated_at": "2026-04-24T10:00:12Z"}

#### panda_agent_upload_file
- 返回格式：{"file_id": "文件ID", "filename": "文件名", "message": "文件上传成功"}
- 正确输出示例：{"file_id": "file_001", "filename": "测试文件.xlsx", "message": "文件上传成功，文件ID: file_001, 文件名: 测试文件.xlsx"}

#### panda_agent_download_file
- 返回格式：{"file_id": "文件ID", "save_path": "保存路径", "message": "文件下载成功"}
- 正确输出示例：{"file_id": "file_001", "save_path": "/local/path/test_file.xlsx", "message": "文件下载成功，已保存到: /local/path/test_file.xlsx"}

#### panda_agent_cancel_task
- 返回格式：{"task_id": "任务ID", "message": "任务取消成功"}
- 正确输出示例：{"task_id": "task_xyz789", "message": "任务已取消成功，任务ID: task_xyz789"}

#### panda_agent_query_approval
- 返回格式：审批详细信息JSON对象
- 正确输出示例：{"approval_id": "approval_001", "task_id": "task_xyz789", "status": "pending", "risk_level": "high", "action": "删除 /data/reports/ 目录下的历史文件", "resource": "/data/reports/", "created_at": "2026-04-24T10:00:06Z"}

#### panda_agent_approve_decision
- 返回格式：{"approval_id": "审批ID", "decision": "决策", "message": "审批决策已提交"}
- 正确输出示例：{"approval_id": "approval_001", "decision": "approve", "message": "审批决策已提交，审批ID: approval_001, 决策: approve"}

## 案例学习 (Few-shot)

### 正常案例

#### 案例1：提交任务
输入: "帮我分析销售报表"
输出: {"task_id": "task_xyz789", "message": "任务已提交成功，任务ID: task_xyz789"}

#### 案例2：查询任务状态
输入: "查询任务ID为task_xyz789的状态"
输出: {"task_id": "task_xyz789", "status": "completed", "stage": "done", "reply_text": "销售报表分析完成。Q1 总销售额同比增长 12%。"}

#### 案例3：上传文件
输入: "上传测试文件到PandaAgent"
输出: {"file_id": "file_001", "filename": "测试文件.xlsx", "message": "文件上传成功，文件ID: file_001, 文件名: 测试文件.xlsx"}

#### 案例4：检查服务状态
输入: "检查PandaAgent服务是否正常"
输出: {"status": "healthy", "components": {"gateway": "up", "agent_runner": "up", "container_scheduler": "up", "file_service": "up"}}

#### 案例5：下载文件
输入: "从PandaAgent下载文件ID为file_001的文件到本地"
输出: {"file_id": "file_001", "save_path": "/local/path/test_file.xlsx", "message": "文件下载成功，已保存到: /local/path/test_file.xlsx"}

#### 案例6：下载文件到临时目录
输入: "从PandaAgent下载文件ID为file_001的文件"
输出: {"file_id": "file_001", "save_path": "/tmp/test_file.xlsx", "message": "文件下载成功，已保存到: /tmp/test_file.xlsx"}

#### 案例7：取消任务
输入: "取消编号为task_xyz789的任务"
输出: {"task_id": "task_xyz789", "message": "任务已取消成功，任务ID: task_xyz789"}

#### 案例8：查询审批详情
输入: "查询审批ID为approval_001的详情"
输出: {"approval_id": "approval_001", "task_id": "task_xyz789", "status": "pending", "risk_level": "high", "action": "删除 /data/reports/ 目录下的历史文件", "resource": "/data/reports/", "created_at": "2026-04-24T10:00:06Z"}

#### 案例9：审批决策
输入: "审批通过审批ID为approval_001的申请"
输出: {"approval_id": "approval_001", "decision": "approve", "message": "审批决策已提交，审批ID: approval_001, 决策: approve"}

### 错误案例

#### 案例1：任务提交失败
输入: "提交一个无效任务"
输出: {"task_id": null, "message": "任务提交失败，状态码: 400, 错误: 参数错误"}

#### 案例2：文件上传失败
输入: "上传一个不存在的文件"
输出: {"file_id": null, "filename": null, "message": "文件上传失败，状态码: 404, 错误: 文件不存在"}

#### 案例3：任务查询失败
输入: "查询一个不存在的任务"
输出: {"error": "任务查询失败，状态码: 404, 错误: 任务不存在"}

#### 案例4：审批查询失败
输入: "查询一个不存在的审批"
输出: {"error": "审批查询失败，状态码: 404, 错误: 审批不存在"}

## 注意事项

- 所有操作都需要有效的用户标识(user_id)
- 任务ID、文件ID等标识符需要准确提供
- 文件上传有大小限制，请注意文件大小
- 任务状态包括：processing(执行中)、completed(已完成)、failed(已失败)、cancelled(已取消)、pending_approval(等待审批)、rejected(已拒绝)、timeout(已超时)
- 审批操作需要提供正确的审批ID和决策选项
- 对于需要文件的操作，确保文件路径正确且有读取权限
- PandaAgent系统支持9种状态推送事件，包括任务接收、执行阶段变更、审批请求、审批处理、任务完成、任务失败、任务拒绝、任务超时、任务取消等
- 推送事件具有幂等性和顺序保证机制，确保任务状态的一致性
- 必须严格遵守输出格式约束

## 开始执行
现在请严格遵循以上规则，处理用户输入：



