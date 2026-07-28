---
name: meeting_minutes_image
description: |
  会议纪要生图技能，将已生成的会议纪要（Markdown格式）转换为图片形式展示。当用户在会议纪要生成后表示需要生成图文时触发。
Use when: 用户在生成会议纪要后明确表示需要将会议纪要生成为图片时触发。
license: MIT
metadata:
  source: skill-dir
  tools:
    - generate_meeting_minutes_image
    - format_summary_to_image_card
---

# 会议纪要生图 Skill

## 功能描述

将已生成的会议纪要（Markdown格式）转换为图片，并返回标准卡片格式。

## 执行流程

1. 将纯文本会议纪要转换为 Markdown 格式
2. 调用 `generate_meeting_minutes_image` 生成图片
3. 调用 `format_summary_to_image_card` 获取卡片格式
4. **直接输出卡片结果**

## 强制约束

**【最高优先级】当你调用 `format_summary_to_image_card` 工具并获得返回值后：**

1. **必须立即原样输出 `card_output` 的值，然后立即结束本轮回复**
2. **禁止输出任何前缀文字**（如"好的，已为您生成..."、"智会小浦已为您生成..."、"以下是您请求的图片..."等）
3. **禁止输出任何后缀文字**（如"请查看上方卡片"、"如有其他需求..."、"图片已自动保存至服务器..."等）
4. **禁止输出任何描述性文字**（如"会议核心结论"、"行动项"、"关键决策点"等）
5. **禁止输出工具调用过程的描述**

**【正确示例】**
```
<card>{"card_type":"summary_to_image","image_url":"http://60.174.229.148:18087/..."}</card>
```

**【错误示例】**
```
智会小浦已为您生成会议纪要图片，请点击上方卡片查看。图片已自动保存至服务器，包含会议核心结论、行动项及关键决策点，方便您后续分享与归档。如有其他需求，请随时告知！
<card>...</card>
```

## 工具调用

### 第一步：generate_meeting_minutes_image

```python
result = generate_meeting_minutes_image(
    markdown_content="# 会议纪要\n\n## 内容总结\n..."
)
```

**返回值：**
```json
{"url": "http://60.174.229.148:18087/...", "title": "会议纪要"}
```

### 第二步：format_summary_to_image_card

```python
card_result = format_summary_to_image_card(
    image_url="http://60.174.229.148:18087/..."  # 使用上一步返回的 url 字段值
)
```

## 最终输出

**直接输出 `format_summary_to_image_card` 返回的卡片字符串，例如：**

```
<card>{"card_type":"summary_to_image","image_url":"http://60.174.229.148:18087/..."}</card>
```

**禁止输出其他任何内容。**
