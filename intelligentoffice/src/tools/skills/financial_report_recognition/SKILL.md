---
name: financial_report_recognition
description: |
  财报复杂表格识别技能。识别用户上传的财报图片或仅含财报表格页的 PDF，输出 HTML table 编码。
metadata:
  source: skill-dir
  category: 文档处理
  intent: 财报识别
  tools:
    - extract_financial_report_pdf
    - recognize_financial_report_tables
---

# 财报识别 Skill

## 铁律

命中财报识别意图后必须调用工具，禁止凭空识别或只回复操作说明。最终原样返回工具的 HTML 识别结果，不要把 HTML 放进 Markdown 代码块，也不要自行修订金额、科目或合计值。

## 输入解析

- 从用户原文提取所有 `<img_urlN>...</img_urlN>`（N 可省略或为任意正整数）中的 URL，保持原顺序和出现次数。1 至 15 个图片标签均属于“一组图片”；多个图片标签不是混传，URL 完全相同也合法，禁止去重或拒绝。
- 从 `<doc_url>...</doc_url>` 提取 PDF URL。
- 只支持 `png/jpg/jpeg/webp/bmp/tif/tiff` 图片或 `pdf`。URL 可带 query/fragment；优先按 URL path 后缀判断，无后缀下载地址也可从 query 中的文件名后缀判断。
- 只有没有附件、图片标签与 PDF 标签同时出现、多个 PDF、标签为空、或出现其他文件类型时，才不调用识别工具，并明确提示：`财报识别仅支持一组图片或单个 PDF 文件，请调整附件后重新上传。`
- 单次图片最多 15 张；超过时提示用户拆分上传。

## 图片流程

调用一次：

`recognize_financial_report_tables(image_urls=[按原顺序提取的 URL])`

例如，用户同时提供 `<img_url1>https://example.com/a.png</img_url1><img_url2>https://example.com/a.png</img_url2>` 时，必须正常调用 `recognize_financial_report_tables(image_urls=["https://example.com/a.png", "https://example.com/a.png"])`，不得返回附件类型提示。

工具内部按每批最多 3 张图片并发请求财报多模态模型。成功后原样输出工具返回的 HTML；失败则原样输出错误文本。

## PDF 流程

严格顺序执行：

1. `extract_financial_report_pdf(pdf_url=<doc_url>)`
2. 若返回 `error`，原样回复并结束。PDF 超过 15 页时会要求用户移除无关页。
3. 读取返回的 `job_id`，调用 `recognize_financial_report_tables(pdf_job_id=<job_id>)`。
4. 第二个工具会在内部将页面转为 Base64，并在成功或失败后清理该任务的全部暂存文件。原样输出识别结果。

不得把临时路径或任务 ID 展示给用户，不得把上一次请求的任务 ID 用于本次请求。

## 输出与异常

- 工具成功输出由 HTML 注释和一个或多个 `<table>...</table>` 构成，直接返回。
- 工具返回以 `错误：` 开头的内容时，原样返回，不补造识别结果。
- 如果某页模糊、不是表格或模型无法识别，保留工具给出的对应页错误信息，其他页结果仍正常返回。
