---
name: conf_image_generation
description: |
  头像生成技能，根据用户描述，生成带头像的活动议程卡片。
  use_when: 用户修改头像风格，生成带头像的活动议程卡片时触发。
license: MIT
metadata:
  source: skill-dir
tools:
  - conf_image_generation_tool
---

# 头像生成 Skill

## 功能描述

本技能用于根据用户提供的语言描述指令，调用`conf_image_generation`生成符合用户要求的图头像和活动议程卡片，并返回给用户新带头像的活动议程卡片链接。

## 使用方法

当用户明确头像修改，活动议程卡片生成等需求时，该技能将被触发。

### 触发关键词

“头像修改”、“头像生成”、“活动议程卡片”、“个人头像”、“把这个头像改成”

### 用户输入示例

- “帮我按照HR照片生成个人专属的【经典】风格Q版头像与活动议程卡片”


## 分析流程（CoT）

### 第一步：识别用户的输入信息

从用户输入中提取以下必要信息：

| 参数 | 提取规则 | 示例
|------|----------|
| 编辑描述 | 用户对头像修改的自然语言描述 |
| 风格描述 | 头像风格：国风、经典、手绘、像素、科技，根据用户需求，确认属于上述哪种风格 | "国风"
| 员工号 | 员工号 | "12053251"


### 第二步：调用 `conf_image_generation` 工具

将用户问题，提取到的头像风格关键词，用户id作为参数，调用头像生成接口。

**调用示例：**
```python
result = conf_image_generation(
    query="帮我按照HR照片生成个人专属的【经典】风格国风头像与活动议程卡片",
    model="国风",
    default_user_id="12053251"
)
```

**工具入参：**

| 参数名       | 类型 | 必填 | 说明            | 示例           |
|-----------|------|------|---------------|--------------|
| query     | string | 是 | 用户需要生成头像风格的描述 | "个人头像改成国风风格" |
| model     | string | 是 | 用户问题中头像风格关键词  | "国风"         |
| default_user_id     | string | 是 | 员工号           | "12053251"   |

### 第三步：根据 conf_image_generation_tool 工具返回的图片base64结果，按以下规则回复
register_conf_image_generation_base_tools
1. **输出结构**：返回给用户的结果一定要这样：
    - 输出为格式为：`<card>{"card_type":"conf_image_generation", "image_url": "http://21.64.208.62:30566/common_file/file_url/default?bucket=icps-kf-bucket-ruliu-dev&key=ai%2Fcaacfeebadc948ef94c3b67d5664e6ea.png&name=caacfeebadc948ef94c3b67d5664e6ea.png&orgName=%E6%96%B0%E6%97%A5%E7%A8%8B20260611155437.png%22%7D"}</card>`
    - **不要**使用 `[点击查看](URL)` 这种超链接格式，也不要加粗标题。
    - 输出 `<card>...</card>`

## 完整回答示例

**用户输入**：帮我按照HR照片生成个人专属的【经典】风格Q版头像与活动议程卡片

**工具调用结果**：
"http://21.64.208.62:30566/common_file/file_url/default?bucket=icps-kf-bucket-ruliu-dev&key=ai%2Fcaacfeebadc948ef94c3b67d5664e6ea.png&name=caacfeebadc948ef94c3b67d5664e6ea.png&orgName=%E6%96%B0%E6%97%A5%E7%A8%8B20260611155437.png%22%7D"

**生成回答**：
`<card>{"card_type":"conf_image_generation", "image_url": "http://21.64.208.62:30566/common_file/file_url/default?bucket=icps-kf-bucket-ruliu-dev&key=ai%2Fcaacfeebadc948ef94c3b67d5664e6ea.png&name=caacfeebadc948ef94c3b67d5664e6ea.png&orgName=%E6%96%B0%E6%97%A5%E7%A8%8B20260611155437.png%22%7D"} </card>`