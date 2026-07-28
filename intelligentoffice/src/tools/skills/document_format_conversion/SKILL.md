---
name: document_format_conversion
description: |
  文档格式转换技能，用于智能文档场景。通过自然语言完成文档格式的相互转换。
  Use when: 用户需要转换文档格式、更改文件类型、或者将文档导出为特定格式时。
metadata:
  source: skill-dir
  category: 智能文档
  intent: 文档格式转换
  tools:
    - document_format_conversion
---

# 文档格式转换 Skill

## 功能描述

本技能用于处理用户对上传文档进行格式转换，支持 Office 文档（Word、Excel、PPT）、PDF、OFD、TXT 及常见图片格式之间的严格对应转换。

## 支持的转换范围

在执行转换前，必须严格校验用户输入的文件格式和目标转化格式是否下表相互匹配，**严禁凭空捏造表中不支持的转换链路**：

| 原始格式 | 支持转换的目标格式         |
| :--- |:------------------|
| **pdf** | ofd、png、jpg、jpeg  |
| **docx** | pdf、doc、docm、wps  |
| **docm** | pdf、doc、docx、wps  |
| **doc** | pdf、docx、docm、wps |
| **wps** | pdf、doc、docm、docx |
| **ppt** | pptx、pdf、ofd、txt  |
| **pptx** | ppt、pdf           |
| **xlsx** | pdf、xls           |
| **xls** | xlsx、pdf          |
| **txt** | pdf               |
| **png** | pdf、jpg、jpeg      |
| **jpg** | pdf、png、jpeg      |
| **jpeg** | pdf、png、jpg       |
| **ofd** | pdf               |

## 使用方法

当用户表达以下诉求时触发：
- "帮我把这个 pdf 转成 word"
- "将这份 pdf 文档转换成 ofd 格式"
- "把 ppt 转换成 pdf"
- "格式转换：目标格式为 docx"
- "请给我转换成pdf文件格式"

## 必填参数

| 参数 | 含义 | 示例 | 说明 |
|------|------|------|------|
| `file_name` | 文件名称 | `报告.docx` | 待转换的原始文件名称，需包含后缀名 |
| `download_url` | 文件的下载地址 | `http://.../src.docx`| 待转换原始文件的下载路径 |
| `target_format`| 目标转换格式 | `pdf` / `ofd` / `pptx` | 用户希望转换成的目标格式名称 |

## 铁律

当用户输入文档格式转化的请求，必须按照执行策略执行，并且必须调用`document_format_conversion`工具；

## 执行策略

### 用户文档格式转化请求不带文件下载链接
原封不动的回复以下标准话术引导用户：
   > 抱歉，无法进行格式转换，请上传格式转换文件。

### 用户文档格式转化请求带有文件下载链接

#### 1. 识别转换需求与文件信息

从用户输入中提取以下信息：
| 参数 | 提取规则 |
|------|------|
| `file_name` | 用户输入中提取文件名称 |
| `download_url` | 从用户输入中提取文件的下载地址(注意：抽取的下载地址不能出现中文，必须和用户输入的下载地址保持一致) | 
| `target_format`| 从用户输入中提取文档目标转换格式，若用户提及将文件转化为word或者图片，则目标格式统一为docx和png| 

#### 2. 调用文档格式转换工具
调用 `document_format_conversion` 工具执行转换操作。

**请求示例：**
```json
{
  "file_name": "工作汇报.docx",
  "download_url": "http://storage.internal/files/work_report.docx",
  "target_format": "pdf"
}
```

## 输出格式

### 用户文档格式转化请求不带文件下载链接
原封不动的回复以下标准话术引导用户：
   > 抱歉，无法进行格式转换，请上传格式转换文件。

### 格式转化工具转化成功

格式转化工具返回card信息，则表示文档格式转化成功，直接输出工具返回结果，无markdown、无解释文字、无代码块，并使用<card>标签包裹，输出示例如下

```
<card>{"card_type":"document_format_conversion","result":[{"target_file":"目标文件名","download_url":"转化后文件下载的url","type":"转化后的文件格式"}]}</card>
```

### 格式转化工具转化失败-不支持转化为目标格式

格式转化工具不返回card信息，则表示文档格式转化失败，直接输出工具转化失败结果，输出示例如下

```markdown
抱歉，目前系统不支持将 [原格式] 转换为 [目标格式]。当前 [原格式] 仅支持转换为：[列出支持的格式]。
```

### 格式转化工具转化失败-无法转换文件

格式转化工具不返回card信息，则表示文档格式转化失败，直接输出工具转化失败结果，输出示例如下

```markdown
抱歉，系统暂时无法完成转换。请检查文件内容是否完整，或稍后重新尝试。
```

## 注意事项

- 如果用户一次性上传多个文件，需逐一校验格式并调用工具，或询问用户是否全部转换。
- 部分转换（如图片转图片、PDF转图片）生成的结果可能为**压缩包（ZIP）格式**，在输出时需提示用户下载后解压。