---
name: translation_text
description: 智能翻译，帮助用户进行翻译文本内容工作，翻译文档，翻译图片内容，Use When:当用户输入翻译什么内容或者翻译文档或者给我翻译一下这个图片的内容的时候
license: MIT
metadata:
  source: skill-dir
  tools:
    - document_content_extra
    - analyze_image
    - translation_text_tool
---

# 智能翻译 Skill

## 功能描述

本技能用于对用户输入的内容或者文档进行专业性翻译。

## 使用方法

当用户输入帮我翻译什么内容或者给我翻译一下这个文档或者给我翻译一下这个图片的内容自动触发。

### 触发关键词
- "翻译"
- "帮我翻译一下这个文档"

### 用户输入示例
- "帮我翻译成英文：大漠孤烟直，长河落日圆"
- "帮我翻译：落霞与孤鹜齐飞，秋水共长天一色"
- "帮我翻译一下这个文档:http://storage.internal/files/work_report.docx"
- "帮我翻译一下这个图片里面的内容:https://example.com/image.jpg"

## 分析流程（CoT）

### 选择链路

- 1.如果用户只说翻译纯文本内容，选择链路A来进行执行
- 2.如果用户翻译文档内容，选择链路B来进行执行
- 3.如果用户翻译图片内容的时候，选择链路C来进行执行

## 链路A
### 第一步：获取用户所需翻译文本内容

从用户输入中提取以下信息：

| 参数 | 提取规则 |
|------|---------|
| 用户需要翻译的文本 | 用户提交的问题中，核心需要翻译的内容原文|
| 用户需要翻译的语种 | 用户提交的问题中，核心需要翻译语种的要求如果没有要求默认`英语`,输入格式都为中文|

### 第二步：调用 translation_text_tool 工具

使用提取到需要翻译的文本内容：

**调用示例：**
```python
result = translation_text_tool(
    query="大漠孤烟直，长河落日圆",
    language_type="德语"
)
```

**工具入参：**

| 参数名 | 类型 | 必填 | 说明 | 示例 |
|-------|------|------|------|------|
| query | string | 是 | 用户需要翻译的文本 | "大漠孤烟直，长河落日圆" |
| language_type | string | 是 | 翻译语种要求 | "德语" |

### 第三步：根据 translation_text_tool 工具返回的翻译结果，按以下规则回复

1. **语义结构**：结果一定要通顺，不要有其他无关信息
2. **语言风格**：正式、专业

## 完整回答示例

**用户输入**：把"大漠孤烟直，长河落日圆"翻译成德语

**工具调用结果**：
"In der Wüste steht der einsame Rauch gerade auf, über dem langen Fluss geht die Sonne rund"

**生成回答**：
翻译结果是："In der Wüste steht der einsame Rauch gerade auf, über dem langen Fluss geht die Sonne rund"

## 链路B

### 执行思路
    -1.调用document_content_extra 工具解析文档链接获得文档结果
    -2.把document_content_extra 工具解析文档链接获得文档结果全部作为query，翻译语言要求作为language_type输入，调用 translation_text_tool 工具,最终得到翻译结果
    -3.把翻译结果直接返回出去

### 第一步：调用 document_content_extra 工具

#### 1. 识别文件信息和文件下载地址

从用户输入中提取以下信息：
| 参数 | 提取规则 |
|------|------|
| `file_name` | 用户输入中提取文件名称 |
| `download_url` | 从用户输入中提取文件的下载地址(注意：抽取的下载地址不能出现中文，必须和用户输入的下载地址保持一致) | 

#### 2. 调用文件内容抽取工具
调用 `document_content_extra` 工具文件内容抽取。

**请求示例：**
```python
results = document_content_extra{
  "file_name": "工作汇报.docx",
  "download_url": "http://storage.internal/files/work_report.docx"
}
```

#### 3. 获取并返回结果
工具执行成功后将文档解析内容作为第二步工具的参数传入进去。

### 第二步：调用 translation_text_tool 工具

#### 1. 调用翻译工具
调用 `translation_text_tool` 翻译工具。

**请求示例：**
```python
result = translation_text_tool(
    query = 第一步工具的结果所有内容，禁止自己更改,
    language_type=用户翻译语言的要求
)
```

#### 2. 获取翻译后的内容并返回结果
翻译工具执行成功后返回结果。

### 第三步：根据 translation_text_tool 工具返回的翻译结果，按以下规则回复

1. **语义结构**：结果一定要通顺，不要有其他无关信息
2. **语言风格**：正式、专业

## 链路C

### 执行思路
    -1.调用 analyze_image 工具解析图片链接获得图片解析结果
    -2.把analyze_image 工具解析图片链接获得图片解析的结果全部作为query，翻译语言要求作为language_type输入，调用 translation_text_tool 工具,最终得到翻译结果
    -3.把翻译结果直接返回出去

### 第一步：调用 analyze_image 工具

#### 1. analyze_image工具参数说明
**参数：**
- `image_url` (string, optional): 图片的URL地址
- `image_base64` (string, optional): Base64编码的图片数据
- `image_path` (string, optional): 本地图片文件路径
- `filename` (string, optional): 文件名，用于标识图片来源

**注意：**
- 三种输入方式至少提供一种
- 优先级：`image_url` > `image_base64` > `image_path`
- 工具会自动使用内置的详细提示词进行全面分析

#### 2. 调用图片解析工具
调用 `analyze_image` 工具文件图片解析内容。

**调用示例 1 - URL方式：**
```python
result = analyze_image(
    image_url="https://example.com/image.jpg"
)
```

**调用示例 2 - URL方式（带文件名）：**
```python
result = analyze_image(
    image_url="https://example.com/image.jpg",
    filename="产品图片.jpg"
)
```

#### 3. 获取并返回结果
工具执行成功后将图片解析内容作为第二步工具的参数传入进去。

### 第二步：调用 translation_text_tool 工具

#### 1. 调用翻译工具
调用 `translation_text_tool` 翻译工具。

**请求示例：**
```python
result = translation_text_tool(
    query = 第一步工具的结果所有内容，禁止自己更改,
    language_type=用户翻译语言的要求
)
```

#### 2. 获取翻译后的内容并返回结果
翻译工具执行成功后返回结果。

### 第三步：根据 translation_text_tool 工具返回的翻译结果，按以下规则回复

1. **语义结构**：结果一定要通顺，不要有其他无关信息
2. **语言风格**：正式、专业


## 输出最终结果
1.输出最终结果的时候不要有多余的描述只输出翻译工具翻译的结果
