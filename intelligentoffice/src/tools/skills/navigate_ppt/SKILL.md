---
name: navigate_ppt
description: |
  导航PPT技能，当识别到用户有制作PPT的意图时，自动导航到罗盘应用，并将用户输入内容或上传文件的内容作为参数传递。通过前端可视化卡片模式提供给用户进行最终信息确认。支持用户输入文本或上传文件（Word、PDF、TXT等格式）。
Use when: 用户需要制作PPT、创建演示文稿时触发。
license: MIT
metadata:
  source: skill-dir
  tools:
    - format_navigate_ppt_card
    - document_content_extra
---

# 导航PPT Skill

## 功能描述

本技能用于识别用户需要制作PPT的意图，当识别成功后自动导航到罗盘应用，并将用户输入内容或上传文件的内容作为查询参数传递。

## 使用方法

当用户有制作PPT相关需求时自动触发。

### 触发关键词

"制作PPT"、"做PPT"、"创建PPT"、"生成PPT"、"打开PPT"

### 用户输入示例

- "我要制作PPT"
- "帮我做一个PPT"
- "打开PPT制作"
- "制作演示文稿"
- "根据这份文档制作PPT"（上传文件）

## 分析流程（CoT）

### 第一步：识别用户需要制作PPT

从用户输入中提取用户想要制作PPT的主题或内容描述。

### 第二步：处理用户输入

**检查用户输入的内容类型：**

#### 2.1 如果用户上传了文件

用户上传文件时，消息中会包含文件的 `file_name` 和 `download_url`。

**调用 `document_content_extra` 工具解析文件内容：**

```
result = document_content_extra(
    file_name="文件名.docx",
    download_url="http://xxx.com/file.docx"
)
```

**返回值示例：**
```
{
    "content": "文档的文本内容..."
}
```

解析完成后，将返回的文本内容作为用户输入内容。

#### 2.2 如果用户直接输入文本

直接使用用户输入的文本内容。

### 第三步：用户输入长度处理

**检查用户输入的字符数：**
- 如果用户输入 <= 500 字，直接使用原始输入
- 如果用户输入 > 500 字，使用大模型润色将内容压缩到 500 字以内（保持核心信息不变）

**总结提示词模板：**
```
请将以下内容总结归纳，控制在500字以内，保留核心信息和要点：

{原始内容}
```

### 第四步：调用 format_navigate_ppt_card 工具生成卡片（唯一允许输出的节点，输出后立即停止）

**由步骤1、2、3结果驱动，自动静默执行**

将用户输入内容传入格式化工具，由工具内部构造URL并生成标准化卡片输出。

**调用示例：**
```python
card_result = format_navigate_ppt_card(
    userQuery="用户输入内容"
)
```

**返回值：**
```json
{
  "card_output": "<card>{\"card_type\":\"navigate_ppt\",\"appName\":\"罗盘\",\"appUrl\":\"${NAVIGATE_PPT_BASE_URL}?userQuery=用户输入内容\"}</card>"
}
```

**工具返回后，直接将 `card_output` 的值作为最终输出，不再调用任何工具，不再生成任何额外文字。**

## 约束规则

- **必须调用 `format_navigate_ppt_card` 工具生成卡片**，不要自行拼接字符串
- 输出必须是严格 `<card>{}</card>` 格式，不要任何解释或思考过程
- 工具内部自动使用 `NAVIGATE_PPT_BASE_URL` 环境变量构造URL
- `card_type` 是固定的 `navigate_ppt`，`appName` 固定为 "罗盘"
- 输出里不能出现${NAVIGATE_PPT_BASE_URL}，得替换成从config.py里取到NAVIGATE_PPT_BASE_URL
- 如果用户上传了文件，必须先调用 `document_content_extra` 解析文件内容
- 文本长度超过500字时，必须先总结再生成卡片

## Few-Shot示例

**示例1：纯文本输入（<=500字）**
输入：我要制作PPT
处理过程：
1. 识别用户意图：用户想要制作PPT
2. 用户直接输入文本，无文件上传
3. 检查输入长度：10字 <= 500字，直接使用原始输入
4. 调用 `format_navigate_ppt_card(userQuery="我要制作PPT")` → 返回 `{"card_output":"<card>{\"card_type\":\"navigate_ppt\",\"appName\":\"罗盘\",\"appUrl\":\"${NAVIGATE_PPT_BASE_URL}?userQuery=我要制作PPT\"}</card>"}`
5. 直接输出 `card_output` 的值

最终输出：
<card>{"card_type":"navigate_ppt","appName":"罗盘","appUrl":"${NAVIGATE_PPT_BASE_URL}?userQuery=我要制作PPT"}</card>

**示例2：纯文本输入（>500字，需总结）**
输入：用户输入了一段很长的文本（假设800字）
处理过程：
1. 识别用户意图：用户想要制作PPT
2. 用户直接输入文本，无文件上传
3. 检查输入长度：800字 > 500字，需要总结
4. 调用大模型总结：将800字内容总结为500字以内
5. 调用 `format_navigate_ppt_card(userQuery="总结后的内容")` → 返回卡片
6. 直接输出 `card_output` 的值

**示例3：文件上传**
输入：帮我根据这份文档制作PPT（同时上传了 word.docx 文件）
处理过程：
1. 识别用户意图：用户想要制作PPT
2. 检测到用户上传了文件 word.docx
3. 调用 `document_content_extra(file_name="word.docx", download_url="文件URL")` 获取文档内容
4. 假设解析出的内容为600字 <= 500字，直接使用
5. 调用 `format_navigate_ppt_card(userQuery="文档内容")` → 返回卡片
6. 直接输出 `card_output` 的值

最终输出：
<card>{"card_type":"navigate_ppt","appName":"罗盘","appUrl":"${NAVIGATE_PPT_BASE_URL}?userQuery=文档内容"}</card>

**示例4：文件上传（内容超过500字）**
输入：帮我根据这份长文档制作PPT（同时上传了 long_doc.pdf 文件）
处理过程：
1. 识别用户意图：用户想要制作PPT
2. 检测到用户上传了文件 long_doc.pdf
3. 调用 `document_content_extra(file_name="long_doc.pdf", download_url="文件URL")` 获取文档内容
4. 假设解析出的内容为1500字 > 500字，需要总结
5. 调用大模型总结：将1500字内容总结为500字以内
6. 调用 `format_navigate_ppt_card(userQuery="总结后的内容")` → 返回卡片
7. 直接输出 `card_output` 的值