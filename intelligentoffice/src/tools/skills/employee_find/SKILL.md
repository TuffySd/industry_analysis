---
name: employee_find
description: |
  人员查找技能。当用户需要找人时触发，分为两种场景：
  1. 以事找人：通过业务/系统/问题找负责人
  2. 以名找人：通过姓名查员工信息

  以事找人：employee_find_with_knowledge（单次调用，内部完成知识库检索+员工信息查询）
  以名找人：employee_name_query

  所有输出必须是 card 格式。
metadata:
  source: skill-dir
  category: 基础办公
  intent: BASE.EMPLOYEE_FIND
  tools:
    - employee_find_with_knowledge
    - employee_name_query
---

# 人员查找 Skill

## 核心规则

1. 知识库检索结果为空 → 输出空card
2. 员工信息查询返回 404 → 输出 `当前未找到与您描述相匹配的岗位人员。`（无需card）
3. 其余情况 → 最终回复必须包含 `<card>...</card>`
4. 最终结果数量：3-5条，不超过8条
5. 工具调用间禁止输出中文
6. 以名找人只调 `employee_name_query`

## 执行流程

### 以事找人（如"OA负责人是谁"、"call浦系统音视频的负责人"）

```
步骤1: 提取关键字（多关键字以空格分隔）
       - 保留实质性业务名词
       - 去除前缀干扰词（"请问"、"帮我查下"等）
       - 去除结尾通用词（"负责人"、"接口人"、"系统"等）

       示例：
       "call浦系统音视频的负责人" → 关键字"call浦 音视频"
       "OA负责人是谁" → 关键字"OA"
       "统一协同办公系统的负责人"->关键字"统一协同办公"

步骤2: 调用 employee_find_with_knowledge(query, keyword=关键字)
       ├─ 返回空 → 输出空card
       └─ 有结果 → 直接输出 card
```

### 以名找人（如"刘晔晖的信息"）

```
调用 employee_name_query(name=姓名, query_type="exact")
├─ 返回 404 → 输出 `当前未找到与您描述相匹配的岗位人员。`
└─ 找到 → 直接输出 card
```

## 关键字提取

| 用户问题 | 关键字 | 说明 |
|---------|--------|------|
| "call浦系统的负责人" | call浦 | 系统名 |
| "call浦系统音视频的负责人" | call浦 音视频 | 多关键字 |
| "OA负责人是谁" | OA | 独立业务 |
| "刘晔晖的信息" | 刘晔晖 | 触发以名找人 |

## 工具入参

### employee_find_with_knowledge

| 参数 | 类型 | 必填 | 说明 |
|-----|------|------|------|
| query | string | 是 | 用户原始问题 |
| keyword | string | 是 | 核心关键字，**多关键字以空格分隔**，如 `"call浦 音视频"` |
| intent | string | 否 | 默认 `"BASE.EMPLOYEE_FIND"` |
| top_k | integer | 否 | 默认15 |
| rerank_k | integer | 否 | 默认10 |

### employee_name_query

| 参数 | 类型 | 必填 | 说明 |
|-----|------|------|------|
| name | string | 是 | 员工姓名 |
| query_type | string | 否 | `"exact"` 或 `"fuzzy"` |
| query | string | 否 | 用户问题，用于精排 |

## 返回格式

### employee_find_with_knowledge

```json
{
  "code": 200,
  "data": {
    "knowledge_info": {
      "doc_reference_json": [{ "corpus": "A：工号,imid。", "relevance": 0.95, ... }],
      "query_conditions": { "query": "", "keyword": "", "top_k": 15, "rerank_k": 10 }
    },
    "persons": [...]
  },
  "card": "<card>...</card>"
}
```

**doc_reference_json 关键字段：**
- `corpus`：格式 `A：8位工号,6-9位imid。`

### employee_name_query

```json
{
  "code": 200,
  "card": "<card>...</card>",
  "data": [...]
}
```

## card 格式

```json
{
  "card_type": "staff-card",
  "persons": [
    {
      "name": "张三",
      "department": "总行科技发展部",
      "jobLabels": "智能办公",
      "jobDescription": "系统开发负责人",
      "email": "zhangsan@spdb.com",
      "employeeId": "17770003",
      "imid": "250844"
    }
  ],
  "text_fallback": "用户原始问题"
}
```

**空card：** `<card>{"card_type":"staff-card","persons":[],"text_fallback":"..."}</card>`

**404：** 输出文本 `当前未找到与您描述相匹配的岗位人员。`（无card）