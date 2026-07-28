---
name: image_to_image
description: |
  图生图技能，具备从用户输入中提取参考图片url和编辑描述的能力，根据用户提供的图片（链接或base64）及语言描述，来生成图片。
  use_when: 用户需要基于现有图片进行修改、风格迁移、内容编辑、生成新图片或参考生成时触发。
license: MIT
metadata:
  source: skill-dir
tools:
  - image_to_image_tool
---

# 图生图 Skill

## 功能描述

本技能用于根据用户提供的参考图片链接以及语言描述指令，调用`image_to_image_tool`生成符合用户要求的图片，并返回给用户新的图片url。

## 使用方法

当用户明确需要基于一张图片进行生成或编辑时自动触发。

### 触发关键词

“图生图”、“基于图片生成”、“编辑图片”、“参考这张图”、“把这张图改成”、“图片重绘”、“图片修改”

### 用户输入示例

- “图生图，参考这张图片 https://example.com/pic.png，把它变成梵高风格的油画。”
- “编辑图片：把 https://example.com/pic1.png 图片背景换成海滩。”
- “基于这张图片：https://example.com/pic2.png，把猫的眼睛变成蓝色，添加一副墨镜。”

## 分析流程（CoT）

### 第一步：识别用户的输入信息
- 1.识别用户最近6轮对话是否有`<card>{"card_type":"text_to_image", "remarks":"xxxxx", "image_url": "xxxxx"}</card>`标签
- 2.识别用户query是否涉及修改历史图片信息，如果涉及则工具传参的image_url为历史对话中相对应结果的image_url，如果不涉及则按正常流程从用户query中获取image_url

从用户输入中提取以下必要信息：

| 参数 | 提取规则 |
|------|----------|
| 参考图片 | 用户提供的图片链接（URL）|
| 编辑描述 | 用户对图片修改的自然语言描述 |

### 第二步: 用户query描述改写

**【文字编辑 prompt 优化规则 - 必读】**

当用户 query 中包含在图片中添加文字或改写文字的需求时，将 query 中的文字用 `"` 包裹

**示例：**
| 原始 query | 改写 query |
| --- | --- |
| 在图中加上恭喜发财字样 | 在图中加上"恭喜发财"字样 |
| 增加浦发银行、SPDB等内容 | 增加"浦发银行"、"SPDB"等内容 |

**非文字编辑场景**（风格迁移、内容编辑等），query 正常使用用户描述即可，不需要套用上述模板。

### 第三步：调用 `image_to_image_tool` 工具

将提取到的参考图片url和编辑描述作为参数，调用图生图生成接口。
- 用户号已由系统自动通过工具闭包注入，**不要**自行传 `u_id` / `EmployeeNo`  等任何参数。

**调用示例：**
```python
result = image_to_image_tool(
    query="背景色换成蓝色",
    image_url="https://example.com/pic2.png"
)
```

**工具入参：**

| 参数名 | 类型 | 必填 | 说明 | 示例 |
|-------|------|------|------|------|
| query | string | 是 | 用户需要生成图片的文本或者描述 | "背景色换成蓝色" |
| image_url | string | 是 | 传入的图片url | "https://example.com/pic2.png" |

### 第四步：根据 image_to_image_tool 工具返回的图片base64结果，按以下规则回复

1. **输出结构**：返回给用户的结果一定要这样：
    - 输出为格式为：`<card>{"card_type":"image_to_image", "image_url": "http://21.19.32.231:30799/common_file/file_url/default?bucket=icps-kf-bucket-ruliu-dev&key=ai%2F9a7ca4403cad40f3abc83e96dca01829.jpeg&name=9a7ca4403cad40f3abc83e96dca01829.jpeg"}</card>`
    - **不要**使用 `[点击查看](URL)` 这种超链接格式，也不要加粗标题。
    - 输出 `<card>...</card>`

## 完整回答示例

**用户输入**：把这张图片：https://example.com/pic2.png 的背景色换成蓝色

**工具调用结果**：
"https://example.com/pic4.png"

**生成回答**：
`<card>{"card_type":"image_to_image", "image_url": "https://example.com/pic4.png"} </card>`