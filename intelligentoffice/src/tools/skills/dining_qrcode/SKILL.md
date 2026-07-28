---
name: dining_qrcode
description: |
  就餐二维码展示技能。用户表达"打开就餐二维码 / 刷码就餐 / 给我就餐码"等意图时触发，
  调用 get_dining_qrcode_url 拿到当前环境对应的 H5 地址，以 markdown 链接形式返回供用户点开扫码。
  Use when: 用户想拿就餐二维码扫码就餐（晚餐/午餐均可），不涉及申请、查询进度或审批。
metadata:
  source: skill-dir
  category: 行政办公
  intent: 就餐二维码
  tools:
    - get_dining_qrcode_url
---

# 就餐二维码展示 Skill

## 功能描述

返回当前部署环境对应的就餐二维码 H5 地址，用户点击链接即可在手机端展示二维码并完成刷码就餐。

## 触发场景

（必须含"二维码 / 刷码 / 扫码 / 就餐码"等关键词，且语境为就餐）：

- "打开就餐二维码"
- "我要刷码就餐"
- "给我就餐二维码"
- "就餐扫码"
- "就餐码在哪里"

不在本 skill 范围：

- "申请晚餐 / 订晚饭" → dining_application
- "查我的就餐申请进度" → dining_progress_query
- "审批就餐申请" → dining_approval

## 工具调用

### get_dining_qrcode_url

调用 `get_dining_qrcode_url` 拿到 H5 地址。

**入参**：无。

**示例返回**：

```json
{ "url": "https://app-icps.spdb.com.cn/h5/provider/ecard/page/00/ecard/checkSecurity.html?serviceName=ecardrel&hi_userdocumentTitle=true&hi_long_click_dialog=1" }
```

## 输出格式

输出 `<card>...</card>` 卡片，紧贴行首；**不要**输出 markdown 表格、**不要**包裹在 code block 里、**不要**在卡片前后追加任何自然语言总结。

模板（实际输出必须是**单行** JSON，下面为方便阅读做了换行示意）：

```
<card>{"card_type": "dinner_qrcode", "url": "..."}</card>
```

URL 必须**原样**使用工具返回的 `url`，不要拼接、改写、追加任何参数。

## 失败处理

工具返回包含 `error` 字段，或 `url` 为空、缺失，视为**调用失败**。

失败时**严禁编造 URL**：不要凭训练印象写出任何 H5 / app 链接，不要把历史返回值或 SKILL.md 示例当真实数据。

正确做法：如实告知用户"就餐二维码地址查询失败：<错误摘要>，请联系管理员"，**立即结束本轮回复**，不要再调用其它工具。

## 注意事项

- 一次调用即可完成，不要循环调多次。
- 本 skill 不接收任何业务参数（无地点 / 日期 / 工号），不要向用户索要这些信息。
- 不要在回复中暴露环境标识（"生产" / "uat"），只展示链接本身。
