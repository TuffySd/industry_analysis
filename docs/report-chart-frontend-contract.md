# 行业报告图表前端接入协议

## 接入结论

存储行业报告图表使用 `industry-report-chart/v1`，后端通过 AG-UI `CUSTOM` 事件发送：

```json
{
  "type": "CUSTOM",
  "name": "industry_report_chart",
  "value": {
    "messageId": "消息 ID",
    "contract": "industry-report-chart/v1",
    "chart": {}
  }
}
```

`chart` 的完整约束见
[`report-chart.schema.json`](../schemas/report-chart.schema.json)。历史消息会把同一对象
持久化为 `industry-chart` fenced block，前端加载历史正文时可以使用同一解析器恢复图表。

## 为什么采用 ECharts 安全适配层

Apache ECharts 能覆盖报告所需的折线、柱状、堆叠柱、面积、饼图、散点和瀑布图，
但前端不能直接执行模型生成的任意 ECharts option。后端协议只允许标题、分类、数值
序列、单位、来源和洞察等白名单数据，不允许 formatter 函数、HTML、事件处理器或
JavaScript。前端负责把这组安全数据映射为固定的 ECharts option。

## TypeScript 映射示例

```ts
type ReportChart = {
  schema_version: "industry-report-chart/v1";
  renderer: "echarts";
  chart_id: string;
  chart_type: "line" | "bar" | "stacked_bar" | "area" | "pie" |
    "scatter" | "waterfall";
  title: string;
  subtitle?: string;
  unit?: string;
  x_axis_name?: string;
  y_axis_name?: string;
  categories: string[];
  series: Array<{ name: string; unit?: string; data: Array<number | null> }>;
  waterfall_roles?: Array<"start" | "increase" | "decrease" | "total">;
  source_refs: Array<{
    label: string;
    as_of_date: string;
    scope: string;
    uri?: string;
  }>;
  insight: string;
};

export function toEChartsOption(chart: ReportChart) {
  const isPie = chart.chart_type === "pie";
  if (isPie) {
    return {
      title: { text: chart.title, subtext: chart.subtitle || "" },
      tooltip: { trigger: "item" },
      legend: { bottom: 0 },
      series: [{
        name: chart.series[0].name,
        type: "pie",
        data: chart.categories.map((name, index) => ({
          name,
          value: chart.series[0].data[index],
        })),
      }],
    };
  }

  const baseType = ["line", "area"].includes(chart.chart_type)
    ? "line"
    : chart.chart_type === "scatter" ? "scatter" : "bar";
  return {
    title: { text: chart.title, subtext: chart.subtitle || "" },
    tooltip: { trigger: "axis" },
    legend: { bottom: 0 },
    xAxis: { type: "category", name: chart.x_axis_name, data: chart.categories },
    yAxis: { type: "value", name: chart.y_axis_name || chart.unit },
    series: chart.series.map((item) => ({
      name: item.name,
      type: baseType,
      data: item.data,
      stack: chart.chart_type === "stacked_bar" ? "total" : undefined,
      areaStyle: chart.chart_type === "area" ? {} : undefined,
    })),
  };
}
```

瀑布图应由前端固定适配器补齐透明占位序列，不接受后端传入自定义渲染函数。

## 渲染与容错

1. 仅处理 `contract === "industry-report-chart/v1"` 的事件。
2. 使用 JSON Schema 或等价类型校验后再渲染，禁止把未知字段透传给 ECharts。
3. 以 `messageId + chart_id` 作为幂等键；重复事件更新同一图，不重复插入。
4. 图表加载失败时显示标题、来源和 `insight`，不要让整份报告渲染失败。
5. 图下固定展示来源、数据截止日和洞察；URI 只有在 `http/https` 白名单通过后才可点击。
6. 历史消息解析 fenced block 时使用同一 Schema 和安全映射，不执行代码块内容。
