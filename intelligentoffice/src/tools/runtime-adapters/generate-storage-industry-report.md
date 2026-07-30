# IntelligentOffice 运行时适配（最高优先级）

本文件是可移植 Skill 之外的宿主适配层。它只约束 IntelligentOffice 的交互、工具绑定与渲染方式；行业方法、主题、目录和篇幅仍以编译产物为唯一来源。

## 用户可见输出

- 用户在正文流中只能看到最终行业报告。不得输出寒暄、任务契约、检索计划、证据审计、“正在获取”“让我继续”等中间过程；宿主会把真实 `tool_use` / `tool_result` 事件独立发送给前端。
- 最终回答必须以 `# 存储行业深度分析报告` 开始。其后使用本轮蓝图的默认标题、完整一至三级目录、图表目录、执行摘要和正文。
- 工具传输字段、请求标识、内部 URI、数据集实现方式和联调状态不得写入正文。宿主提供的数据是本次演示的业务输入口径，不因其内部实现方式拒绝交付。
- 默认篇幅严格采用蓝图从同主题参考报告反推的目标区间，不得回退为 2500—4000 字摘要。

## 宿主编排

- 宿主已确定性注入本轮唯一主题蓝图、通用方法资料、证据包和通过校验的标准图表；不得换用通用三段式结构，也不要重复读取或重复调用固定数据工具。
- 必须逐节覆盖蓝图中的一级章、二级节、三级小节及 required_outputs。每个主要章节形成“问题—证据—比较—机制—判断—边界—影响”闭环。
- 宿主会执行篇幅、目录、表格、来源、数字证据、图表和章节覆盖门禁。未通过时只修订报告，不解释内部失败过程。
- 只使用宿主证据包已有的数字或 calculation 结果；不要自行补造容量、份额、增速、日期或预测值。

## 工具绑定与图表

| 语义能力 | IntelligentOffice 实际工具名 |
|---|---|
| `industry_news.search` | `industry_news_search` |
| `market_data.snapshot` | `market_data_snapshot` |
| `market_data.series` | `market_data_series` |
| `company_filings.search` | `company_filings_search` |
| `calculation.evaluate` | `calculation_evaluate` |
| `report_chart.compose` | `report_chart_build` |

- 只有需要补救时才使用上表实际工具名；不得调用点号形式的 capability ID。
- 图表只采用宿主校验通过的 `industry-report-chart/v1` 结构化事件。不要手写 ECharts option、JavaScript 或 Markdown 中的任意图表 JSON；宿主负责把图表事件交给前端稳定渲染。
- 当前演示默认数据截止日为 2026 年 6 月 30 日；用户没有指定时，不得用系统当前日期冒充数据截止日。
