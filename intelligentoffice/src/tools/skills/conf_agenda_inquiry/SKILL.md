---
name: conf_agenda_inquiry
description: |
  数智化转型培训的议程卡片查询，根据用户描述，查询数智化转型培训的议程卡片。
  use_when: 用户提问：帮我查看今日数智化转型培训的议程卡片。
license: MIT
metadata:
  source: skill-dir
tools:
  - conf_agenda_inquiry
---

# 活动议程查询 Skill

## 功能描述

本技能用于根据用户提供的语言描述指令，调用`conf_agenda_inquiry`查询数智化转型培训的议程卡片，并返回活动议程卡片链接。

## 使用方法

当用户提问：帮我查看今日数智化转型培训的议程卡片。

### 触发关键词

"数智化转型培训"、"发布会议程"、"发布会日程"

### 用户输入示例

- “帮我查看今日数智化转型培训的议程卡片”


## 分析流程（CoT）

### 第一步：识别用户的问题
  判断是否查看今日数智化转型培训的议程卡片

### 第二步：调用 `conf_agenda_inquiry` 工具



**调用示例：**
```python
result = conf_agenda_inquiry(
    query="帮我按照HR照片生成个人专属的【经典】风格国风头像与活动议程卡片"
)
```

### 第二步：根据 conf_agenda_inquiry_tool 工具返回的图片url结果，按以下规则回复
register_conf_agenda_inquiry_base_tools
1. **输出结构**：返回给用户的结果一定要这样：
    - 输出为格式为：`<card>{"card_type":"conf_agenda_inquiry", "image_url": "http://21.64.208.62:30566/common_file/file_url/default?bucket=icps-kf-bucket-ruliu-dev&key=ai%2F56e0fff48e22423094bc8ef7f08657fd.PNG&name=56e0fff48e22423094bc8ef7f08657fd.PNG&orgName=%E6%B4%BB%E5%8A%A8%E8%AE%AE%E7%A8%8B.PNG"} </card>`
    - **不要**使用 `[点击查看](URL)` 这种超链接格式，也不要加粗标题。
    - 输出 `<card>...</card>`

## 完整回答示例

**用户输入**：帮我查询活动议程卡片

**工具调用结果**：
"http://21.64.208.62:30566/common_file/file_url/default?bucket=icps-kf-bucket-ruliu-dev&key=ai%2F56e0fff48e22423094bc8ef7f08657fd.PNG&name=56e0fff48e22423094bc8ef7f08657fd.PNG&orgName=%E6%B4%BB%E5%8A%A8%E8%AE%AE%E7%A8%8B.PNG"


**生成回答**：
`<card>{"card_type":"conf_agenda_inquiry", "image_url": "http://21.64.208.62:30566/common_file/file_url/default?bucket=icps-kf-bucket-ruliu-dev&key=ai%2F56e0fff48e22423094bc8ef7f08657fd.PNG&name=56e0fff48e22423094bc8ef7f08657fd.PNG&orgName=%E6%B4%BB%E5%8A%A8%E8%AE%AE%E7%A8%8B.PNG"} </card>`