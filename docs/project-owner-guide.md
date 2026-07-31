# Industry Analysis 项目 Owner 讲解手册

> 从多篇参考报告到可运行的存储行业研究报告 Skill
> 适用对象：首次接触本项目的产品、研发、算法、研究、测试与管理人员  
> 文档版本：v1.2｜更新日期：2026-07-30

---

## 0. Owner 的一句话

本项目不是把若干报告拼进 Prompt，也不是让模型模仿某一篇报告；它面向 `reports/` 中数量可变的参考资料集合，把其中的**问题树、分析方法、证据要求、写作套路和质量标准**蒸馏为结构化资产，再把这些方法映射到行内唯一标准报告框架并编译成可移植 Skill。运行时由 IntelligentOffice 直接加载唯一蓝图，不再选择主题；系统调用既有数据工具取得事实证据，并在质量门禁通过后只交付完整报告正文。

> 当前版本只发布 `standard-industry-report` 一份蓝图。其目录、顺序、名称和必选/可选属性由 `config/standard-industry-report-framework.json` 锁定；历史研报结构只用于蒸馏方法，不能改变最终报告目录。

## 1. 三十秒讲清项目

### 1.1 要解决的问题

通用大模型可以写出“像报告的文字”，但很容易出现四类问题：

1. 结构浅：执行摘要后只有周期、供需、投资建议三段，缺少目录、研究方法和多维论证。
2. 方法弱：参考报告中的周期定位、量价拆分、供需平衡、竞争映射等方法没有真正进入生成过程。
3. 证据散：重复调用工具，取回的数据没有变成章节结论、表格和情景测算。
4. 交付短：旧版默认 2,500—4,000 字，无法覆盖当前参考报告集合中位数约 21,048 字、24 页的结构与论证密度。

### 1.2 项目给出的答案

项目将流程拆成两个彼此解耦、又能闭环的系统：

| 系统 | 发生时间 | 主要职责 | 核心产物 |
|---|---|---|---|
| 离线蒸馏与编译 | 参考资料变更时 | 从报告中提炼“怎么研究、怎么组织、怎么验收” | report profile、method cards、method library、theme blueprints、portable Skill |
| 在线报告生成 | 每次用户请求时 | 加载标准蓝图、取得事实、执行分析、通过门禁、交付正文 | 工具事件、证据账本、标准行业报告 |

### 1.3 当前成果数字

- 样本规模不是系统常量；当前重蒸馏批次为 `reports/` 中 26 份存储行业参考 PDF，后续可继续增量扩充。
- 样本画像：当前批次正文约 2,537—59,631 字（中位数 21,048 字）、2—82 页（中位数 24 页）；短周报与长篇深度报告在同一集合中分别建模。
- 结构识别：单篇识别 0—55 个目录项（中位数 11 个）、2—232 个正文视觉对象（中位数 24 个）；最复杂样本识别 23 张表格。
- 主题：当前运行版本的方向数量由本轮参考报告全文蒸馏产生，不预设固定数量；重新蒸馏时必须通过主题边界与跨报告支撑门禁。
- 篇幅：按每个主题所关联参考报告的篇幅与目录密度分别反推，不再使用 2,500—4,000 字固定上限，也不把全体样本压成一个统一长度。
- 运行时能力：新闻、指标快照、时间序列、公司披露、确定性计算、标准图表 6 类能力。
- 自动验证：本轮蒸馏 pipeline 45 项测试、IntelligentOffice 存储报告专项 28 项测试全部通过；测试数量是当前代码快照，不作为架构常量。
- 真实 API 回归：本轮从 `127.0.0.1:9000` 发起完整请求，生成 27,626 字报告；28 个工具调用均有前端事件和参数，12 个结构化图表事件成功输出，5 个一级章、12 个二级节、4 个三级小节无缺失，运行错误为 0，最终交付审计通过。

## 2. 系统边界：三类信息不能混

### 2.1 方法知识

回答“应该分析什么、用什么方法、章节如何组织、达到什么质量”。它来自历史参考报告，经蒸馏后进入 Skill。方法知识不是当前市场事实，不能直接作为最新结论。

### 2.2 事实证据

回答“现在发生了什么”。它由运行时工具返回，包括价格、库存、市场规模、新闻和公司披露。当前仓库为了本机演示使用固定场景数据；接生产时应通过相同 capability contract 替换为真实数据适配器，而无需重写 Skill。

### 2.3 交互事件

回答“Agent 正在做什么”。存储报告场景会抑制过程性正文和内部推理，但 `tool_use` / `tool_result` 事件仍发送给前端，让用户看到正在调用的工具；最后只输出清洗后的正式报告正文。

## 3. 总体架构

```text
多篇参考 PDF / DOCX（数量可变）
    │
    ▼
登记去重 → 解析规范化 → 单篇画像 / 方法卡 → 跨报告方法库 → 标准章节方法映射 → 唯一蓝图
    │                                                │
    └────────────── 可审计的中间产物 ───────────────┘
                                                     │
                                                     ▼
                                            Skill 编译与原子发布
                                                     │
                                                     ▼
用户请求 → 意图识别 → 直接加载唯一标准蓝图 → 预加载方法 → ReAct 取证
                                                     │
                                                     ▼
                                         章节检查 + 质量门禁
                                                     │
                                                     ▼
                                         完整行业报告正文
```

架构的关键点是“方法与事实分离”：离线阶段沉淀稳定的研究方法，在线阶段获取有时效性的事实。两者通过能力契约和章节级交付契约连接。

## 4. 离线蒸馏 Pipeline

### 4.1 阶段 1：预检、登记与去重

Pipeline 首先校验目录、Schema、LLM 配置和工具契约；随后扫描 `reports/` 中的 PDF/DOCX，以内容哈希去重，并给每篇文档分配稳定 `document_id`。

主要依据：

- `src/industry_skill_distiller/preflight.py`
- `src/industry_skill_distiller/ingest/registry.py`
- `src/industry_skill_distiller/pipeline.py::DistillationPipeline.run`
- 产物：`work/registry/documents.json`

### 4.2 阶段 2：解析与规范化

解析器按 Docling、pypdf、pdftotext 的可用情况降级，将正文转换为统一 `NormalizedDocument`，并保留 `span_id`、页码、目录层级、表格及图片/图表候选等证据定位。解析失败的文档进入 quarantine，不污染后续结果。

缓存不能只由 PDF 文件哈希决定。当前规范化产物同时记录 `schema_version=1.3` 与 `parser_contract=storage-report-parser/2026-07-30-v1`；解析算法或结构合同变化时，即使原文件未变也会强制重建。单篇蒸馏缓存还纳入完整规范化文档哈希，避免继续复用没有目录和视觉信息的旧 profile/method cards。

主要依据：

- `src/industry_skill_distiller/ingest/parsers.py`
- `src/industry_skill_distiller/models.py`
- `schemas/normalized-document.schema.json`
- 产物：`work/normalized/<document_id>.json`

### 4.3 阶段 3：单篇报告画像 report profile

每篇报告先生成一个整体画像，而不是立即做摘要。画像记录：

- `primary_theme` / `secondary_themes`：报告主次主题；
- `objective` / `audience` / `core_questions`：研究目的、读者和必答问题；
- `section_roles` / `chapter_patterns`：目录结构及各章节职责；
- `argument_flow`：论证如何从证据走向结论；
- `exhibit_patterns`：常用表格、图表和量化展示；
- `writing_style`：成熟报告的表达方式；
- `document_statistics`：正文字符数与页数。

主要依据：

- `src/industry_skill_distiller/distill/service.py::extract_report`
- `src/industry_skill_distiller/distill/prompts.py`
- `schemas/report-profile.schema.json`
- 产物：`work/per-report/<document_id>.json` 的 `profile` 字段

### 4.4 阶段 4：方法卡 method cards

长文档会按 span 分块，每个分块提取可复用的方法卡。方法卡关注的是“方法”，例如周期底部如何判断、市场空间如何拆分、公司比较采用哪些指标、遇到冲突数据如何处理。每张卡必须保留 `evidence_ids`，可回溯到来源报告中的具体段落。

主要依据：

- `src/industry_skill_distiller/distill/service.py::_chunk_spans`
- `src/industry_skill_distiller/distill/service.py::extract_report`
- `schemas/method-cards.schema.json`
- 分块缓存：`work/stage-cache/<document_id>/method-cards-*.json`

### 4.5 阶段 5：跨报告方法库

Pipeline 将全部方法卡做归一化、去重和跨报告合成，形成：分析维度、报告骨架、推理模式、写作规则、质量规则和 capability requirements。这里保留共识，也保留适用条件与差异，避免多篇异质报告被平均成一套空泛模板。

主要依据：

- `src/industry_skill_distiller/distill/service.py::synthesize`
- `schemas/method-library.schema.json`
- 产物：`work/cross-report/method-library.json`

### 4.6 阶段 6：唯一标准报告蓝图

这是蒸馏资产真正影响运行时输出的核心。系统不会直接拿 `primary_theme` 或报告标题聚类，而是把每篇报告全部正文分块得到的方法卡压缩为 `whole_document_signals`，再结合完整目录、报告画像和方法库划分研究视角。生成出的主题必须处在相同抽象层级，每个主题至少有多篇报告的全文核心支撑，并显式记录纳入范围、排除范围、降级为小节的具体议题及与相邻主题的区别。每个主题最终形成一份章节级交付合同，包含默认标题、读者、决策问题、完整目录、每章目标、证据要求、分析方法、必交付结果、写作要求和质量门禁。

主要依据：

- `src/industry_skill_distiller/distill/service.py::synthesize_report_blueprints`
- 固定框架：`config/standard-industry-report-framework.json`
- 映射 Schema：`schemas/section-method-mapping.schema.json`
- 蓝图 Schema：`schemas/standard-report-blueprint.schema.json`
- 产物：`work/cross-report/standard-report-blueprint.json`

该阶段仍综合单篇画像、方法卡、跨报告方法库和来源报告统计，生成章节目标、必答问题、证据要求、适用分析方法、来源锚点、候选可视化、篇幅及质量门禁。与旧版唯一不同的是不再做主题聚类，而是对固定目录逐章生成完整交付契约。

### 4.7 阶段 7：验证、编译与原子发布

编译器检查方法库要求的 capability 是否在 MCP 契约中声明，将方法资产组织为渐进加载的 references，生成 `SKILL.md`、工具契约、蓝图 JSON 和 manifest。编译通过后，部署器先构造 candidate，拒绝符号链接，逐文件校验字节和哈希，再原子替换 IntelligentOffice 中的稳定 Skill；任何失败都会回滚并保留上个可用版本。

宿主专属规则不再修改编译产物。IntelligentOffice 的工具名映射、最终正文可见性、默认数据截止日和演示场景规则放在 Skill 目录之外的 runtime adapter 中。这样 `dist/` 与服务实际加载的 Skill 可以保持逐字节一致，manifest 也不会因为人工二次修改而失真。

主要依据：

- `src/industry_skill_distiller/compile/compiler.py`
- `src/industry_skill_distiller/compile/deployer.py`
- `src/industry_skill_distiller/compile/validator.py`
- `intelligentoffice/src/tools/runtime-adapters/generate-storage-industry-report.md`
- `mcp/contracts/tools.json`
- 产物：`dist/generate-storage-industry-report/`

## 5. 当前报告主题

当用户只说“帮我生成一份存储报告”时，系统直接加载 `standard-industry-report` 蓝图。用户补充的行业、产品、地域、时间范围和重点问题作为标准章节内的研究参数，不触发主题选择，也不能改变固定目录。参考报告集合变化后需要重新蒸馏，以更新各章节的方法、证据、可视化和覆盖缺口。

<!-- GENERATED_THEME_TABLE_START -->
| 主题 ID | 用户看到的方向 | 主要回答什么 | 目标篇幅 |
|---|---|---|---:|
| `theme-semiconductor-memory-cycle` | 半导体存储产业周期供需与价格拐点研判 | 判断存储行业所处的周期位置，论证周期反转或上行的确定性，并给出价格弹性预测。 | 18,000—28,000 字 |
| `theme-ai-storage-tech-evolution` | AI算力驱动下的存储技术演进与增量空间测算 | 剖析AI算力对高端存储的结构性拉动，量化测算新兴场景带来的单机价值量与市场规模增量。 | 20,000—31,000 字 |
| `theme-enterprise-storage-architecture` | 企业级数据存储系统架构重构与软件定义存储市场渗透 | 分析IT系统架构重构逻辑，评估软件定义存储(SDS)及分布式存储在典型行业的渗透率与市场规模。 | 24,000—37,000 字 |
<!-- GENERATED_THEME_TABLE_END -->

重新编译后的标准蓝图运行时位置：`intelligentoffice/src/tools/skills/generate-storage-industry-report/references/report-blueprint.json`。

## 6. 在线报告生成流程

### 6.1 意图识别与 Skill 命中

用户消息先进入 IntentEngine，识别为 `FINANCE.STORAGE_INDUSTRY_REPORT` 后映射到 `generate-storage-industry-report`。入口位于 `intelligentoffice/src/intent/one_agent.py::stream_reply`。

### 6.2 主题路由门禁

`resolve_storage_report_theme()` 检查主题 ID、主题名、别名以及上一轮用户选择的序号：

- 泛化请求且无唯一主题：返回当前蓝图中的候选主题，保存“等待主题”状态，结束本轮；此时不调用数据工具。
- 已明确唯一主题：记录 `storage_report_theme_id`，继续执行。
- 下一轮回复“2”“第二个”等：结合历史中的澄清文案恢复 Skill 和主题。

代码：`intelligentoffice/src/tools/local_tools/storage_industry_report_tools.py` 与 `intelligentoffice/src/intent/one_agent.py:191-270`。

### 6.3 确定性预加载方法资料

宿主把 6 类核心 reference 直接注入 system prompt：报告骨架、分析维度、来源政策、推理模式、写作指南和质量标准。这样执行是否遵循方法，不再依赖模型“记不记得主动读文件”。

同时，唯一主题蓝图以高优先级章节契约注入，明确禁止删章、漏掉三级小节或合并为三段式短报告。宿主 adapter 也会作为独立高优先级约束注入；缺失或为空时直接报错，不静默降级。

代码：

- `load_storage_analysis_method_pack()`
- `render_storage_report_blueprint()`
- `intelligentoffice/src/intent/one_agent.py:820-848`

### 6.4 ReAct 取证与工具门禁

运行时将蓝图所需 capability 映射为具体工具：

| 语义能力 | 本机工具 | 作用 |
|---|---|---|
| `industry_news.search` | `industry_news_search` | 获取日期窗口内行业动态 |
| `market_data.snapshot` | `market_data_snapshot` | 获取指标在基准日的横截面 |
| `market_data.series` | `market_data_series` | 获取价格、库存等可比时间序列 |
| `company_filings.search` | `company_filings_search` | 获取厂商披露和资本开支表述 |
| `calculation.evaluate` | `calculation_evaluate` | 执行确定性的增速、份额和情景计算 |

对存储报告，宿主先通过 `prepare_storage_report_runtime_inputs()` 一次性准备本轮事实、确定性计算和标准图表，并同步构建请求级证据账本。每一项准备动作仍转换为 `tool_use` / `tool_result` 流事件供前端展示；模型不再靠自由规划反复调用同一数据工具。通用 hook 仍保留为能力完整性保护，但本场景的主要取证路径是确定性的宿主编排。

代码：`intelligentoffice/src/intent/one_agent.py` 的宿主取证段，以及 `intelligentoffice/src/tools/local_tools/storage_industry_report_tools.py::prepare_storage_report_runtime_inputs`。

### 6.5 分阶段长文生成与最终修复

取得完整证据后，宿主根据当前蓝图动态生成 2—3 个连续章节批次，而不是写死章节数。每批目标长度由蓝图最低篇幅、一级章、二级节和三级小节权重共同分配；每个 `subsections` 项都必须落成实际 `#### x.y.z` 标题。模型网关若发生可判定的瞬时断流，隐藏草稿阶段最多有限重试 3 次，不重复前端工具事件。最后再补齐核心数据表和来源索引，执行结构修复、无证据数值清理及最终审计。

代码：`intelligentoffice/src/intent/one_agent.py::_storage_report_stage_plan` 及阶段生成/修复逻辑。

### 6.6 前端可见性与最终输出

存储报告运行时采用“final-only”策略：

- 中间分析文本和 thinking 不展示；
- 每次 `tool_use` 仍通过 `__TOOL_USE__{...}__` 流事件发送；
- 工具结果仍通过 `__TOOL_RESULT__{...}__` 发送；
- 通过最终审计后，文本与标准图表按原顺序输出；图表使用 `industry-report-chart/v1` 契约转换为前端 `CUSTOM` 事件；
- 未通过最终审计时只返回阻断提示，不展示半成品；通过后才持久化并发送 `clean_storage_report_output()` 清洗后的完整正文。

代码：`intelligentoffice/src/intent/one_agent.py` 的事件转译、分章生成、重试、审计与最终输出逻辑。

## 7. Skill 为什么能够真正影响输出

影响不是来自一句“请参考这些报告”，而是五层约束共同工作：

1. **主题选择层**：先选研究问题，不允许泛化请求直接落到万能模板。
2. **章节合同层**：每章都有目标、问题、证据、方法和必交付结果。
3. **证据能力层**：蓝图明确所需工具，hook 阻止证据不全时交付。
4. **篇幅与展项层**：目标字数、章节数、表格数、定量展示数、来源数来自参考报告统计。
5. **输出治理层**：隐藏中间过程、保留工具状态、在最终审计通过后只交付正式正文。

这五层分别作用于“选题、结构、证据、成熟度、用户体验”，缺任何一层都会退化为普通 LLM 长文本。

## 8. 关键资产与代码地图

| 想了解的问题 | 先看哪里 | 说明 |
|---|---|---|
| 整体工程设计 | `docs/storage-industry-analysis-skill-engineering-plan.md` | 完整架构、数据对象、评测与治理方案 |
| Pipeline 主流程 | `src/industry_skill_distiller/pipeline.py` | 串联预检、登记、解析、蒸馏、验证和编译 |
| 单篇/跨篇蒸馏 | `src/industry_skill_distiller/distill/service.py` | profile、method cards、method library、blueprints |
| 蒸馏提示策略 | `src/industry_skill_distiller/distill/prompts.py` | 结构化抽取和主题聚类要求 |
| 数据对象合同 | `schemas/*.json` | 所有中间产物的机器可校验 Schema |
| Skill 编译 | `src/industry_skill_distiller/compile/compiler.py` | references、manifest、原子发布 |
| Skill 部署 | `src/industry_skill_distiller/compile/deployer.py` | 精确镜像、哈希校验、原子切换与回滚 |
| 工具能力合同 | `mcp/contracts/tools.json` | 语义能力与输入输出边界 |
| 编译结果 | `dist/generate-storage-industry-report/` | 可移植 Skill 包 |
| IO 内嵌 Skill | `intelligentoffice/src/tools/skills/generate-storage-industry-report/` | 服务实际加载的 Skill 与 references |
| IO 运行适配 | `intelligentoffice/src/tools/runtime-adapters/generate-storage-industry-report.md` | 宿主工具名、可见性和演示数据边界 |
| 主题与本地工具 | `intelligentoffice/src/tools/local_tools/storage_industry_report_tools.py` | 主题解析、蓝图渲染、场景数据工具 |
| Agent 主链路 | `intelligentoffice/src/intent/one_agent.py` | 意图、主题门禁、Prompt 注入、hooks、流事件 |
| 专项测试 | `tests/`、`intelligentoffice/tests/tools/test_storage_industry_report_tools.py` | 离线 pipeline 与运行时工具行为 |

## 9. 产物追踪示例

以任意 `document_id` 为起点，可以沿以下链路审计：

```text
reports/<source.pdf>
  └─ work/registry/documents.json                 # 文件哈希与 document_id
      └─ work/normalized/<document_id>.json       # span 与页码
          └─ work/per-report/<document_id>.json   # profile + method cards
              └─ work/cross-report/*.json         # 跨报告方法库与主题蓝图
                  └─ dist/.../references/*         # 编译后的方法资料
                      └─ intelligentoffice/...     # 服务实际加载的内嵌副本
```

LLM 调用审计记录位于 `work/llm-calls/<run_id>.json`，每次完整执行状态位于 `runs/<run_id>.json`。

## 10. Owner 运行手册

### 10.1 快速验证离线工程

```bash
python3 -m venv .venv
./.venv/bin/pip install -e '.[documents-lite]'
PYTHONPATH=src ./.venv/bin/python -m unittest discover -s tests -v
PYTHONPATH=src ./.venv/bin/python -m industry_skill_distiller demo \
  --workspace /tmp/industry-skill-demo
```

### 10.2 使用真实 LLM 配置重新蒸馏

1. 把参考 PDF/DOCX 放入 `reports/`。
2. 复制并调整 `config/pipeline.example.json`。
3. 通过环境变量或密钥管理设置 `INDUSTRY_LLM_BASE_URL`、`INDUSTRY_LLM_API_KEY`、`INDUSTRY_LLM_MODEL`。
4. 将 `allowed_base_url_hosts` 配置为公司批准的网关。
5. 执行：

```bash
PYTHONPATH=src ./.venv/bin/python -m industry_skill_distiller run \
  --config config/pipeline.example.json
```

### 10.3 启动 IntelligentOffice 演示服务

```bash
cd intelligentoffice
./.venv/bin/python server.py
```

默认地址为 `http://127.0.0.1:9000`，API 文档通常位于 `/docs`。完整服务依赖数据库、Redis、模型网关等环境变量；本机应使用项目已有 `.env` 或 `.env.example` 配置，不要将密钥提交到 Git。

### 10.4 演示建议

先输入“帮我生成一份存储报告”，展示本版 Skill 从参考报告集合提炼出的同粒度研究视角；再回复某个序号，或直接点名其中一个方向并补充关注议题。演示时强调三个可见结果：研究视角被锁定、具体议题作为小节进入蓝图、最终只出现正式报告正文。

## 11. 质量门禁

每个主题蓝图都有独立门禁，而且门槛来自所关联参考报告的结构与展项统计，不是一组全行业共用的拍脑袋常量。至少覆盖：

- 完整覆盖当前蓝图的一至三级目录；本版各主题为 5 个一级章、12—15 个二级节、4—10 个三级小节；
- 达到本主题蓝图根据关联参考样本篇幅和目录密度反推的中文有效正文范围；本版为 18,000—37,000 字的主题化区间；
- 每个主题至少 12 个可渲染标准图表，且所有图表数值均可回溯到本轮证据账本；
- 至少 3 个 Markdown 表格；
- 至少 15—20 条可追溯来源条目；固定场景数据的来源索引由宿主按实际数据集确定性附加，而不是要求模型凑数；
- 强制的情景展望、风险提示、数据来源与口径章节。

蒸馏门禁还检查目录逐级覆盖、视觉方法卡数量、章节 source anchor 多样性、重复标题、泛化占位标题和主题边界重叠。运行时门禁逐项检查缺失的一至三级标题、篇幅、图表、表格、来源、必备结尾章节、数值一致性和图表证据绑定；失败时先进入修复轮，不向前端泄露半成品正文。

篇幅不是拍脑袋决定，而是按主题关联参考报告的正文字符数中位数折算，并结合目录密度校正下限。

## 12. 当前边界与产品化路线

### 12.1 当前边界

- 本机 IntelligentOffice 的行业新闻、市场数据和公司披露工具返回固定演示场景数据，适合流程展示，不等同于生产数据源。
- 解析器已标准化提取目录、表格和图片/图表候选，但扫描件、跨页复杂表和图内文字仍可能需要 Docling/OCR 增强与人工抽检。
- 当前主题边界只覆盖本轮 `reports/` 资料集合能够形成跨报告支撑的范围；增删样本后必须重新蒸馏和评审。
- LLM 仍可能在极长报告中出现章节不均衡，因此门禁是必要约束，不是绝对质量保证。
- 将参考报告内容发送给外部 LLM 网关执行真实重蒸馏，必须先取得数据出域授权；未授权时只能进行本地解析、代码测试和已有资产回归。

### 12.2 生产化优先级

1. 将新闻、快照、序列、披露、计算和标准图表 6 个 capability 接到真实且获批的数据源，同时保留现有契约。
2. 增加报告自动评分：章节覆盖率、证据覆盖率、数字一致性、来源新鲜度和长度合规。
3. 建立“参考报告增量进入—人工复核—Skill 版本发布”的治理流程。
4. 在前端展示主题、工具状态和最终报告下载，不展示内部提示与思考。
5. 扩展到其他行业时复用 pipeline，只替换行业 taxonomy、参考报告和工具绑定。

## 13. 五分钟讲解话术

1. **第一分钟：问题。** 通用模型能写文字，但不会自然继承专业报告的目录、问题树、分析方法和篇幅成熟度。
2. **第二分钟：离线。** `reports/` 中数量可变的参考报告先被拆成可追溯 span，再生成单篇画像和方法卡，最后归纳为方法库与主题蓝图。
3. **第三分钟：在线。** 用户先选主题；系统预加载相应章节合同，并要求工具证据齐备后才能写最终报告。
4. **第四分钟：体验。** 前端能看到工具正在调用，但看不到冗长中间过程；最终拿到的是一份完整正文。
5. **第五分钟：价值。** 同一套方法可版本化、审计和复用；未来替换真实数据源或扩展到新行业，不需要把逻辑重新写死在一个 Prompt 里。

## 14. 常见问题

### Q1：为什么不能直接把参考报告集合做 RAG？

RAG 擅长找内容，不天然提炼章节职责、论证链和质量规则，也无法保证模型覆盖完整目录。本项目保留 RAG/工具取证的价值，但先把方法显式结构化。

### Q2：report profile 存在哪里？

完整 pipeline 运行后存于 `work/per-report/<document_id>.json` 的 `profile` 字段；分阶段缓存还会保存在 `work/stage-cache/<document_id>/profile.json`。它是编译期资产，不是每次在线请求生成。

### Q3：为什么用户的泛化请求要反问主题？

多篇报告即使同属存储行业，研究目标也可能不同。先确定主题才能选择正确问题树、目录、证据和篇幅；否则只能生成折中的“万能短报告”。

### Q4：工具为什么看起来调用很多？

不同章节需要不同时间窗口、指标和公司。运行时 hook 强制至少覆盖必需工具，但应继续通过蓝图参数化和证据复用减少无意义重复调用。

### Q5：为什么正文不显示 Mock？

当前演示产品要求报告正文保持可演示性，因此输出清洗层会移除内部场景标记；但项目 Owner、研发和测试必须清楚当前数据边界。生产接入时应将本地固定数据实现替换为真实适配器。

### Q6：这个工程怎样迁移到别的行业？

保留登记、解析、画像、方法卡、跨报告合成、编译、能力契约和运行时门禁；替换参考报告、行业 taxonomy、source policy、主题蓝图和数据工具绑定即可。

---

## 附录：配套材料

- 纵向流程长图：`docs/industry-analysis-pipeline-long.svg` / `.png`
- 正式 Word 版：`docs/project-owner-guide.docx`
- 完整工程方案：`docs/storage-industry-analysis-skill-engineering-plan.md`
