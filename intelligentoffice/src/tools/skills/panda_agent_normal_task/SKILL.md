---
name: panda_agent_normal_task
description: |
  PandaAgent任务技能，识别到 PANDA_AGENT.NORMAL_TASK 意图后，**必须**调用 `fetch_push_run` 工具
  完成文件下载、上传和任务提交的完整流程，返回 <card> 卡片。无论用户是否上传文件都必须调用工具。
  Use when: 用户的请求中包含 `@Panda Agent` 时触发。
metadata:
  source: skill-dir
  category: PANDA_AGENT智能办公
  intent: PandaAgent任务
  tools:
    - fetch_push_run
---


# PandaAgent任务技能

## 一、铁律（最高优先级，无任何例外）

- 命中本意图后**必须调用一次** `fetch_push_run` 工具（产出 `tool_use` block）。**无论用户是否上传了文件，都必须调用工具**，由工具内部判断并返回结果。
- **零例外**：不存在任何跳过工具调用的场景。即使用户未上传文件，也必须把用户原文传入工具，工具会返回引导上传的提示信息。
- **严禁形态**：
  - 跳过工具直接文本回复「请上传文件」
  - 自然语言复述 SKILL.md
  - 伪装"已为您处理"但不发起 `tool_use`

---

## 二、功能描述

当用户请求中包含 `@Panda Agent` 时，该技能会收集用户的具体任务需求，并调用 `fetch_push_run` 工具，
将任务请求上传到 PANDA_AGENT 系统并提交给远程服务处理。支持多种类型的任务处理：

- **需求转发**：将用户通过 `@Panda Agent`发出的各种指令转发给远程Panda Agent服务

---

## 三、主流程

### 同一轮内顺序执行，完成即结束

| 步骤 | 名称 | 完成条件 |
| :---: | --- | --- |
| 1 | 需求提取 | 从用户输入中提取任务处理需求 |
| 2 | **必须**调一次 `fetch_push_run` | 拿到工具返回的 JSON |
| 3 | 原样输出 `<card>...</card>` | 结束本轮 |

> 输出卡片后立即结束本轮，**严禁同轮再调用任何工具**。

**触发关键词**：「@Panda Agent」

**触发示例**：
- "@Panda Agent 帮我生成一份报告"
- "@Panda Agent 审核这份文档"
- "@Panda Agent 生成销售数据报表"

---

### 步 1：需求提取

- 获取用户输入（报告生成 / 文档审核 / 数据整理 / 任务执行等），不做任何处理
- 无论是否包含 `<doc_url>` 标签，**都继续步 2 调用工具**

---

### 步 2：调 `fetch_push_run`

```
fetch_push_run(text=<string>)
```

**入参**：

- `text` (string, 必填)：用户输入的完整文本内容。**必须原样传入**，严禁删减或改写。无论是否包含 `<doc_url>` 标签，都传入用户原文。

**工具内部串行完成**：文件下载 → PANDA_AGENT 系统上传 → 任务提交 → 返回 taskId。

**返回**：

- 成功：`{"taskId": "task_xyz789", "message": "任务已提交成功，任务ID: task_xyz789","taskContent": "提交的任务内容"}`
- 失败：`{"error": "具体错误信息"}`

---

### 步 3：输出卡片

- **成功**：按输出格式约束包裹 `<card>` 标签输出，标签前后 **禁止** 添加任何文字。`<card>...</card>` 必须字面复制粘贴，**严禁用 markdown code block / `<pre>` / `<code>` 包裹**。
- **失败**：把 `error` 文本原样输出，**禁止编造** taskId 或成功结果。

---

## 四、输出格式约束（最高优先级）

- 当工具返回异常结果或涉及判断直接返回时，**直接返回 error 的内容/大模型的输出内容**，无需加 `<card>` 标签，也无需 JSON 格式返回。
- 否则，**必须**只输出一个合法的 JSON 对象，不要包含任何额外的解释、注释、Markdown 标记或多余的空格。
- **必须**使用双引号包裹键名和字符串值。
- 如果缺少某个字段，则填写 `null`（例如 `"taskId": null`），**绝不能**省略该键。
- **必须**在 JSON 对象外面包裹 `<card>` 标签。

**卡片字段契约（前端约定，禁止改名）**：

```json
{
  "card_type": "pandaAgent",
  "taskId": "<任务ID或null>",
  "message": "<结果消息>",
  "taskContent": "<任务内容或null>"
}
```

**正确输出示例**：

`<card>{"card_type":"pandaAgent","taskId":"task_xyz789","message":"任务已提交成功，任务ID: task_xyz789","taskContent":"任务内容信息"}</card>`

**错误输出案例**（禁止出现）：
- 添加额外文字：`<card>I think the answer is {"card_type":"pandaAgent",...}</card>`
- 在 `<card>` 标签外添加额外文字： `为你提交评级管理任务。<card>{"card_type":"pandaAgent",...}</card>`
- 使用 Markdown 代码块包裹

---

## 五、案例学习 (Few-shot)

**示例 1：用户未上传文件（仍然必须调用工具）**

输入：`@Panda Agent 帮我生成一份报告`
工具调用：`fetch_push_run(text="@Panda Agent 帮我生成一份报告")`
工具返回：`{"error": "请上传需要处理的文件"}`  
输出：`请上传需要处理的文件`

**示例 2：用户上传文件，任务提交成功**

输入：`@Panda Agent 审核这份文档 <doc_url1>http://example.com/document.docx</doc_url1><doc_name1>文档.docx</doc_name1>`
输出：`<card>{"card_type":"pandaAgent","taskId":"task_abc123","message":"任务已提交成功，任务ID: task_abc123","taskContent":"审核这份文档，下载的文件名：文档.docx"}</card>`

**示例 3：工具调用失败**

输入：`Panda Agent 生成销售数据报表 <doc_url1>http://example.com/sales.xlsx</doc_url1><doc_name1>销售数据.xlsx</doc_name1>`
输出：`任务提交失败，文件上传失败`


---

## 六、异常与边界

- 工具返回 `{"error": "..."}` → **直接返回 error 的内容/大模型的输出内容**，禁止编造任何 taskId 或成功结果。
- **禁止** 在 `<card>` 标签前后添加任何引导文字。
- 常见 error：
  - 文件下载失败
  - 文件上传到 PANDA_AGENT 系统失败
  - 任务提交失败
  - 不支持的文件格式
- `user_id` / `conversation_id` 由系统自动注入，**LLM 不传**。
- 同一会话再次发起任务 → **从步 1 重新走**，不复用历史状态。
- 命中意图 **必须调用一次** `fetch_push_run` 工具