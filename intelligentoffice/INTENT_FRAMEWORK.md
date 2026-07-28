# 意图识别框架分析

## 一、整体架构

```
┌─────────────────────────────────────────────────────────────────┐
│                        IntentEngine                              │
│                    (intent_engine.py)                            │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐           │
│  │ RewriterPipeline│→│IntentClassifier│→│ SkillMapper   │           │
│  │   (改写管道)   │  │  (意图分类器)  │  │  (技能映射)   │           │
│  └──────────────┘  └──────┬───────┘  └──────────────┘           │
│                           ↓                                      │
│              ┌────────────────────────┐                          │
│              │  IntentTreeBuilder      │                          │
│              │  (意图树构建器)          │                          │
│              └────────────────────────┘                          │
└─────────────────────────────────────────────────────────────────┘
                              ↓
         ┌────────────────────┴────────────────────┐
         ↓                                         ↓
   models.py (数据模型)              taxonomy.py (意图分类体系)
   - IntentNode                    - IntentDefinition
   - TreeNode                      - IntentTaxonomy
   - IntentTree                    - DEFAULT_TAXONOMY
   - SwitchSignal/SwitchEvent
```

## 二、数据模型 (models.py)

| 模型 | 用途 |
|------|------|
| `IntentNode` | LLM输出的原子意图节点 |
| `TreeNode` | 意图树中的节点 |
| `IntentTree` | 多层意图树结构，支持多意图&切换 |
| `SwitchSignal` | 意图切换信号（由上游COT/策略识别） |
| `UserContext` | 用户上下文（user_id, risk_level, profile_tags） |

**意图关系类型** (`IntentRelation`):
- `SEQUENTIAL` - 顺序执行
- `OVERRIDE` - 覆盖之前的意图
- `ABANDON` - 放弃之前的意图
- `CONTRAST` - 对比/对照
- `PARALLEL` - 并行

## 三、意图分类体系 (taxonomy.py + intent_definitions.json)

意图识别简化为**3类**：

| 类别 | 类型 | 说明 |
|------|------|------|
| 闲聊 | `CHAT` | 日常闲聊、问候等非业务对话 |
| 知识问答 | `KNOWLEDGE_QA` | 金融知识、概念、术语解释，如"什么是市盈率"、"MACD是什么意思" |
| 指标问答 | `INDEX_QA` | 查询和分析各类金融指标、数据，如估值、财报、技术指标等 |

## 四、意图分类器 (classifier.py)

```python
# 分类器层次
IntentClassifier          # 主分类器（优先LLM，失败回退规则）
├── LLMIntentClassifier   # LLM分类器（调用DashScope/OpenAI）
└── RuleIntentClassifier  # 规则分类器（关键词匹配）
```

**分类流程**:
1. 优先使用LLM分类，失败时回退到规则
2. 规则分类优先级：有股票实体 > 闲聊关键词 > 知识问答关键词 > 指标问答关键词 > 默认闲聊

**关键词示例**:
- CHAT: `你好`、`谢谢`、`在吗`、`再见`
- KNOWLEDGE_QA: `什么是`、`市盈率`、`MACD`、`估值`
- INDEX_QA: `股价`、`行情`、`资金流向`、`财务数据`

## 五、意图树构建器 (builder.py)

将 `IntentNode` 列表 + `SwitchSignal` + `UserContext` 构建为 `IntentTree`。

**处理逻辑**:
- `SEQUENTIAL` → 添加为ROOT子节点
- `OVERRIDE/ABANDON` → 清除ROOT子节点，替换为新节点
- `CONTRAST` → 创建对比分支

## 六、使用指南

### 1. 基本用法（通过IntentEngine）

```python
from src.intent.intent_engine import get_intent_engine, IntentEngineResult

# 获取意图引擎单例
engine = get_intent_engine()

# 执行完整流程
result: IntentEngineResult = engine.process(
    text="贵州茅台现在估值高吗？",       # 用户输入
    user_id="user123",
    session_id="session456",
    user_profile={"risk_tolerance": "moderate"},
)

# 访问结果
print(result.intent_type)       # e.g., "INDEX_QA"
print(result.stock_entities)    # [{"code": "600519", "name": "贵州茅台", "market": "SH"}]
print(result.skill_names)       # ["valuation_analysis"]
print(result.is_fallback)       # False
```

### 2. 分步调用

```python
# 只做问题改写
rewrite_result = engine.rewrite_only(
    text="茅台怎么样",
    user_id="user123",
    session_id="session456",
)

# 只做意图分类
from src.intent.intent_recognizer.models import UserContext
user_ctx = UserContext(user_id="user123", risk_level="moderate")
classified = engine.classify_only("贵州茅台估值高吗", user_ctx)

# 只构建意图树
tree = engine.build_intent_tree(classified, user_ctx, prev_tree=prev_tree)
```

### 3. 直接使用分类器

```python
from src.intent.intent_recognizer.classifier import IntentClassifier
from src.intent.intent_recognizer.models import UserContext

classifier = IntentClassifier()

user_ctx = UserContext(
    user_id="user123",
    risk_level="moderate",
    profile_tags={"investor_type": "value"},
)

result = classifier.classify(
    text="帮我分析一下宁德时代",
    user_ctx=user_ctx,
    entities={"stock": [{"code": "300750", "name": "宁德时代", "market": "SZ"}]},
)

print(result.primary_intent_type)  # "INDEX_QA"
print(result.is_fallback)          # False
```

### 4. 意图树操作

```python
# 获取当前活跃意图节点
active_leaf = intent_tree.get_active_leaf()

# 遍历树
def traverse(node):
    print(f"{node.type}")
    for child in node.children:
        traverse(child)

traverse(intent_tree.root)
```

### 5. 配置开关

在 `.env` 或 `config.py` 中：

```env
ENABLE_INTENT_CLASSIFICATION=true   # 启用意图识别
ENABLE_STRATEGY_EXECUTION=true      # 启用Skill映射
ENABLE_ENTITY_RECOGNITION=true      # 启用NER
ENABLE_SEMANTIC_REWRITE=true        # 启用语义改写
ENABLE_TERM_NORMALIZATION=true      # 启用术语标准化
ENABLE_CONTEXT_ENRICHMENT=true      # 启用上下文增强
```

## 七、扩展指南

### 新增自定义意图

1. 在 `intent/config/intent_definitions.json` 添加意图定义：

```json
{
  "intent_type": "MY_CUSTOM.INTENT",
  "intent_name": "自定义意图",
  "category": "自定义",
  "description": "描述..."
}
```

2. 在 `taxonomy.py` 的 `build_default_taxonomy()` 中添加对应条目

3. 在 `classifier.py` 的关键词表和规则中添加匹配规则

### Skill 映射

意图到技能的映射在 `tools/skills/intent_skill_mapping.json` 中配置：

```json
{
  "intent_type": "INDEX_QA",
  "intent_name": "指标问答",
  "skills": ["valuation_analysis", "financial_analysis", ...],
  "strategy_priority": {
    "core": ["valuation_analysis"],
    "secondary": ["financial_analysis"],
    "supplementary": []
  }
}
```

### 切换信号处理

支持三种切换类型，通过 `SwitchType` 定义：

- `ABANDON` - 放弃当前意图，切换到新意图
- `OVERRIDE` - 覆盖当前意图
- `CONTRAST` - 保留原意图，新增对比分支