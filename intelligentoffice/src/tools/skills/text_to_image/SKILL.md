---
name: text_to_image
description: 文生图，帮助用户生成图片的url，Use When:当用户想要生成图片的时候
license: MIT
metadata:
  source: skill-dir
  tools:
    - text_to_image_tool
---

# 文生图 Skill

## 功能描述

本技能用于对用户输入的内容进行生成图片base64。

## 使用方法

当用户输入帮我生成什么图片的时候触发。

### 触发关键词
- "生成图片"
- "生成一张图片"

### 用户输入示例
- "帮我生成一张一个小男孩打篮球的图片"
- "生成一张小狗的图片，图片比例 2:3"

## 分析流程（CoT）

### 第一步：意图解析与视觉扩写

- 分析query，看query对生成的图片是否有包含文字的要求：
    1.没有要求则按照以下框架重新构造用户query: [主题] + [场景/环境] + [风格] + [光照] + [构图] + [质量要求] 
    2.有文字生成的要求则用以下框架来重新构造query:[主题] + [场景/环境] + [风格] + [光照] + [构图] + [质量要求] + [图片上显示的文字]
     **重点注意**：对于用户生成图片上的所有文字都用`""`包裹

从用户输入中提取以下信息,如果用户输入中没有图片比例则默认"1:1",严禁自己随意生成：

| 参数 | 提取规则                                |
|------|-----------------------------------------|
| 生成图片的文本内容 | 经过改造之后的query        |
| 提取到的图片比例 | 用户提交的问题中，提取生成图片的比例，未提取到则为"1:1"，严禁自己随意生成 |


### 第二步：调用 text_to_image_tool 工具

使用提取到需要生成图片的文本内容和图片比例,如果用户没有明确表示图片比例则传入参数"",禁止自己随便定义图片比例大小）：
- 用户号已由系统自动通过工具闭包注入，**不要**自行传 `u_id` / `EmployeeNo`  等任何参数。
**调用示例：**
```python
result = text_to_image_tool(
    query="给我生成一张小猫吃鱼的图片",
    size="1:1",
    num_inference_steps=10
)
```

**工具入参：**

| 参数名 | 类型 | 必填 | 说明 | 示例 |
|-------|------|------|------|------|
| query | string | 是 | 用户需要生成图片的文本或者描述 | "给我生成一张小猫吃鱼的图" |
| size | string | 是 | 用户生成图片尺寸的大小,如果用户没有明确表示图片比例，则传"1:1" | "1:1" |
| num_inference_steps | int | 否 | 用户需要文生图工具里面模型推理的步数 | 10 |

### 第三步：处理 text_to_image_tool 返回结果并回复用户
根据工具 text_to_image_tool 的返回内容，请严格按照以下逻辑判断并生成最终回复：

#### 1. 回复格式规范
必须使用特定的 <card> 标签包裹 JSON 数据，以便前端渲染卡片。

**禁止行为**：
    ❌ 不要使用 Markdown 超链接格式（如 [点击查看](URL)）。
    ❌ 不要添加额外的标题或加粗文本。
    ❌ 严禁自行编造 URL。

**正确格式**：
`<card>{"card_type":"text_to_image", "remarks":"<此处填入工具返回的remarks>", "image_url": "<此处填入工具返回的image_url>"} </card>`

## 完整回答示例
### 场景 1：成功生成图片
**用户输入**：给我生成一张小猫吃鱼的图片

**工具调用结果**：
"http://21.19.32.231:30799/common_file/file_url/default?bucket=icps-kf-bucket-ruliu-dev&key=ai%2F9a7ca4403cad40f3abc83e96dca01829.jpeg&name=9a7ca4403cad40f3abc83e96dca01829.jpeg"

**生成回答**：
`<card>{"card_type":"text_to_image", "remarks":"已经按照你要求的比例为你生成", "image_url": "http://21.19.32.231:30799/common_file/file_url/default?bucket=icps-kf-bucket-ruliu-dev&key=ai%2F9a7ca4403cad40f3abc83e96dca01829.jpeg&name=9a7ca4403cad40f3abc83e96dca01829.jpeg"}</card>`