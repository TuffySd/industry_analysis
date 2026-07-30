# 图表渲染协议

报告中的图表必须由语义能力 `report_chart.compose` 构建。每张图调用一次，并把宿主
绑定工具成功响应中的 `data.markdown_block` 原样放在相关分析段落之后。

## 标准协议

- 协议版本：`industry-report-chart/v1`
- 前端渲染器：Apache ECharts 安全适配层
- 支持类型：`line`、`bar`、`stacked_bar`、`area`、`pie`、`scatter`、`waterfall`
- 必需内容：图表 ID、标题、分类轴、数值序列、来源、数据截止日、统计口径和图后洞察
- 同一张图的 `series.data` 长度必须与 `categories` 一致。
- 每个来源填写 `label`、`as_of_date` 和 `scope`；可公开链接才填写 `uri`。
- 瀑布图额外填写与分类等长的 `waterfall_roles`，值只能为 `start`、`increase`、`decrease` 或 `total`。

## 安全边界

协议是 ECharts 的受限数据子集，不接受任意 ECharts option、formatter、HTML、
JavaScript 函数或事件处理器。前端只把白名单字段转换为 ECharts option，不执行
模型提供的代码。工具校验失败时修正数据，不能把非法 JSON 或代码块直接交付。

## 写作位置

图表必须紧邻它所支撑的结论：先用一段话说明观察问题，再放标准图表块，随后写
“图表说明”，解释趋势、比较、机制和限定条件。图表不是装饰，正文必须引用其标题
或图表 ID。目录之后必须增加“图表目录”，列出最终交付图表的标题及所属章节。

`portable-package` 产物的完整 JSON Schema 位于
`references/report-chart.schema.json`；单文件产物遵循上述字段约束。
