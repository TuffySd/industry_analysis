# Industry Analysis 项目 Owner 讲解手册

> 从 8 份参考报告到可运行的存储行业研究报告 Skill  
> 适用对象：首次接触本项目的产品、研发、算法、研究、测试与管理人员  
> 文档版本：v1.0｜更新日期：2026-07-29

---

## 0. Owner 的一句话

本项目不是把 8 份报告拼进 Prompt，也不是让模型模仿某一篇报告；它把参考报告中的**研究主题、问题树、章节职责、分析方法、证据要求、写作套路和质量标准**蒸馏为结构化资产，再编译成可移植 Skill。运行时由 IntelligentOffice 根据用户主题选择相应蓝图，调用数据工具取得事实证据，并在质量门禁通过后只交付完整报告正文。

## 1. 三十秒讲清项目

### 1.1 要解决的问题

通用大模型可以写出“像报告的文字”，但很容易出现四类问题：

1. 结构浅：执行摘要后只有周期、供需、投资建议三段，缺少目录、研究方法和多维论证。
2. 方法弱：参考报告中的周期定位、量价拆分、供需平衡、竞争映射等方法没有真正进入生成过程。
3. 证据散：重复调用工具，取回的数据没有变成章节结论、表格和情景测算。
4. 交付短：默认 2,500—4,000 字，明显低于参考报告 18,770—57,721 字、27—82 页的成熟度。

### 1.2 项目给出的答案

项目将流程拆成两个彼此解耦、又能闭环的系统：

| 系统 | 发生时间 | 主要职责 | 核心产物 |
|---|---|---|---|
| 离线蒸馏与编译 | 参考资料变更时 | 从报告中提炼“怎么研究、怎么组织、怎么验收” | report profile、method cards、method library、theme blueprints、portable Skill |
| 在线报告生成 | 每次用户请求时 | 识别主题、取得事实、执行分析、通过门禁、交付正文 | 工具事件、证据账本、主题化行业报告 |

### 1.3 当前成果数字

- 样本：8 份存储行业参考 PDF。
- 蒸馏：8/8 解析成功，形成 35 张方法卡。
- 主题：归纳为 5 个报告方向。
- 篇幅：按各主题参考报告中位数的 60%—85%设定，目标约 20,000—32,000 字。
- 运行时工具：新闻、指标快照、时间序列、公司披露、确定性计算 5 类能力。
- 基础验证：蒸馏 pipeline 24 项测试；IntelligentOffice 存储报告专项 14 项测试。

## 2. 系统边界：三类信息不能混

### 2.1 方法知识

回答“应该分析什么、用什么方法、章节如何组织、达到什么质量”。它来自历史参考报告，经蒸馏后进入 Skill。方法知识不是当前市场事实，不能直接作为最新结论。

### 2.2 事实证据

回答“现在发生了什么”。它由运行时工具返回，包括价格、库存、市场规模、新闻和公司披露。当前仓库为了本机演示使用固定场景数据；接生产时应通过相同 capability contract 替换为真实数据适配器，而无需重写 Skill。

### 2.3 交互事件

回答“Agent 正在做什么”。存储报告场景会抑制过程性正文和内部推理，但 `tool_use` / `tool_result` 事件仍发送给前端，让用户看到正在调用的工具；最后只输出清洗后的正式报告正文。

## 3. 总体架构

```text
8 份参考 PDF
    │
    ▼
登记去重 → 解析规范化 → 单篇画像 / 方法卡 → 跨报告方法库 / 主题蓝图
    │                                                │
    └────────────── 可审计的中间产物 ───────────────┘
                                                     │
                                                     ▼
                                            Skill 编译与原子发布
                                                     │
                                                     ▼
用户请求 → 意图识别 → 主题澄清/路由 → 预加载方法与蓝图 → ReAct 取证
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

解析器按 Docling、pypdf、pdftotext 的可用情况降级，将正文转换为统一 `NormalizedDocument`，并保留 `span_id`、页码和证据定位。解析失败的文档进入 quarantine，不污染后续结果。

主要依据：

- `src/industry_skill_distiller/ingest/parsers.py`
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

Pipeline 将全部方法卡做归一化、去重和跨报告合成，形成：分析维度、报告骨架、推理模式、写作规则、质量规则和 capability requirements。这里保留共识，也保留适用条件与差异，避免八篇报告被平均成一套空泛模板。

主要依据：

- `src/industry_skill_distiller/distill/service.py::synthesize`
- `schemas/method-library.schema.json`
- 产物：`work/cross-report/method-library.json`

### 4.6 阶段 6：主题化报告蓝图

这是蒸馏资产真正影响运行时输出的核心。系统按报告主旨聚类为 5 个主题；每个主题不是一个标题，而是一份章节级交付合同，包含：默认标题、读者、决策问题、完整目录、每章目标、证据要求、分析方法、必交付结果、写作要求和质量门禁。

主要依据：

- `src/industry_skill_distiller/distill/service.py::synthesize_report_blueprints`
- `schemas/report-blueprints.schema.json`
- 产物：`work/cross-report/report-blueprints.json`

### 4.7 阶段 7：验证、编译与原子发布

编译器检查方法库要求的 capability 是否在 MCP 契约中声明，将方法资产组织为渐进加载的 references，生成 `SKILL.md`、工具契约、蓝图 JSON 和 manifest。新版本先写 candidate，通过结构校验和敏感信息扫描后再原子替换稳定目录；失败不会覆盖上个可用版本。

主要依据：

- `src/industry_skill_distiller/compile/compiler.py`
- `src/industry_skill_distiller/compile/validator.py`
- `mcp/contracts/tools.json`
- 产物：`dist/generate-storage-industry-report/`

## 5. 五类报告主题

当用户只说“帮我生成一份存储报告”时，系统不会立即取数，而是先让用户选择方向；如果请求中已经明确“周期”“HBM”“国产替代”等唯一方向，则直接匹配。

| 主题 ID | 用户看到的方向 | 主要回答什么 | 目标篇幅 |
|---|---|---|---:|
| `cycle-investment` | 周期供需与投资价值 | 价格、库存、供需拐点、盈利弹性和投资映射 | 21,000—30,000 字 |
| `ai-hbm-growth` | AI/HBM 技术演进与成长空间 | 内存墙、技术路线、需求测算、竞争格局和价值迁移 | 21,000—30,000 字 |
| `domestic-chain` | 国产替代与产业链机会 | 国内原厂、控制器、模组、设备材料和替代节奏 | 21,000—30,000 字 |
| `storage-technology-outlook` | 数据存储技术与 2030 趋势 | 介质、架构、软件定义、安全、绿色和生态演进 | 22,000—32,000 字 |
| `industry-landscape` | 行业全景与竞争格局 | 定义、规模、技术、供需、应用、厂商和中国市场 | 20,000—28,000 字 |

主题蓝图运行时位置：`intelligentoffice/src/tools/skills/generate-storage-industry-report/references/report-blueprints.json`。

## 6. 在线报告生成流程

### 6.1 意图识别与 Skill 命中

用户消息先进入 IntentEngine，识别为 `FINANCE.STORAGE_INDUSTRY_REPORT` 后映射到 `generate-storage-industry-report`。入口位于 `intelligentoffice/src/intent/one_agent.py::stream_reply`。

### 6.2 主题路由门禁

`resolve_storage_report_theme()` 检查主题 ID、主题名、别名以及上一轮用户选择的序号：

- 泛化请求且无唯一主题：返回五项选择，保存“等待主题”状态，结束本轮；此时不调用数据工具。
- 已明确唯一主题：记录 `storage_report_theme_id`，继续执行。
- 下一轮回复“2”“第二个”等：结合历史中的澄清文案恢复 Skill 和主题。

代码：`intelligentoffice/src/tools/local_tools/storage_industry_report_tools.py` 与 `intelligentoffice/src/intent/one_agent.py:191-270`。

### 6.3 确定性预加载方法资料

宿主把 6 类核心 reference 直接注入 system prompt：报告骨架、分析维度、来源政策、推理模式、写作指南和质量标准。这样执行是否遵循方法，不再依赖模型“记不记得主动读文件”。

同时，唯一主题蓝图以高优先级章节契约注入，明确禁止删章、合并为三段式短报告。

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

`pre_reasoning` hook 会不断检查缺少的必需工具；工具齐备后再注入逐章质量检查提示。`post_acting` hook 记录已调用工具，Agent 最多迭代 20 轮。

代码：`intelligentoffice/src/intent/one_agent.py:900-966`。

### 6.5 前端可见性与最终输出

存储报告运行时采用“final-only”策略：

- 中间分析文本和 thinking 不展示；
- 每次 `tool_use` 仍通过 `__TOOL_USE__{...}__` 流事件发送；
- 工具结果仍通过 `__TOOL_RESULT__{...}__` 发送；
- 最后一轮只发送 `clean_storage_report_output()` 清洗后的报告正文。

代码：`intelligentoffice/src/intent/one_agent.py:580-660`、`700-740`。

## 7. Skill 为什么能够真正影响输出

影响不是来自一句“请参考这些报告”，而是五层约束共同工作：

1. **主题选择层**：先选研究问题，不允许泛化请求直接落到万能模板。
2. **章节合同层**：每章都有目标、问题、证据、方法和必交付结果。
3. **证据能力层**：蓝图明确所需工具，hook 阻止证据不全时交付。
4. **篇幅与展项层**：目标字数、章节数、表格数、定量展示数、来源数来自参考报告统计。
5. **输出治理层**：隐藏中间过程、保留工具状态、只交付正式正文。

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
| 工具能力合同 | `mcp/contracts/tools.json` | 语义能力与输入输出边界 |
| 编译结果 | `dist/generate-storage-industry-report/` | 可移植 Skill 包 |
| IO 内嵌 Skill | `intelligentoffice/src/tools/skills/generate-storage-industry-report/` | 服务实际加载的 Skill 与 references |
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

先输入“帮我生成一份存储报告”，展示五主题澄清；再选择“2”或直接输入“生成 AI/HBM 技术演进报告”。演示时强调三个可见结果：主题被锁定、工具调用事件连续出现、最终只出现正式报告正文。

## 11. 质量门禁

每个主题蓝图都有独立门禁，至少覆盖：

- 7—8 个一级章节；
- 20,000—32,000 字中文有效正文；
- 4—7 项定量展示；
- 5—7 个 Markdown 表格；
- 7—10 条来源；
- 强制的情景展望、风险提示、数据来源与口径章节。

篇幅不是拍脑袋决定，而是按主题关联参考报告的正文字符数中位数折算，并用“每个一级章节至少约 2,500 字”校正下限。

## 12. 当前边界与产品化路线

### 12.1 当前边界

- 本机 IntelligentOffice 的行业新闻、市场数据和公司披露工具返回固定演示场景数据，适合流程展示，不等同于生产数据源。
- 复杂 PDF 的表格、图片和版面语义仍可能在轻量解析后丢失；高质量重蒸馏建议启用 Docling。
- 当前主题只覆盖已上传 8 份存储行业样本所能支撑的范围。
- LLM 仍可能在极长报告中出现章节不均衡，因此门禁是必要约束，不是绝对质量保证。

### 12.2 生产化优先级

1. 将 5 个 capability 接到真实且获批的数据源，同时保留现有契约。
2. 增加报告自动评分：章节覆盖率、证据覆盖率、数字一致性、来源新鲜度和长度合规。
3. 建立“参考报告增量进入—人工复核—Skill 版本发布”的治理流程。
4. 在前端展示主题、工具状态和最终报告下载，不展示内部提示与思考。
5. 扩展到其他行业时复用 pipeline，只替换行业 taxonomy、参考报告和工具绑定。

## 13. 五分钟讲解话术

1. **第一分钟：问题。** 通用模型能写文字，但不会自然继承专业报告的目录、问题树、分析方法和篇幅成熟度。
2. **第二分钟：离线。** 8 份报告先被拆成可追溯 span，再生成单篇画像和方法卡，最后归纳为方法库与 5 套主题蓝图。
3. **第三分钟：在线。** 用户先选主题；系统预加载相应章节合同，并要求工具证据齐备后才能写最终报告。
4. **第四分钟：体验。** 前端能看到工具正在调用，但看不到冗长中间过程；最终拿到的是一份完整正文。
5. **第五分钟：价值。** 同一套方法可版本化、审计和复用；未来替换真实数据源或扩展到新行业，不需要把逻辑重新写死在一个 Prompt 里。

## 14. 常见问题

### Q1：为什么不能直接把 8 份报告做 RAG？

RAG 擅长找内容，不天然提炼章节职责、论证链和质量规则，也无法保证模型覆盖完整目录。本项目保留 RAG/工具取证的价值，但先把方法显式结构化。

### Q2：report profile 存在哪里？

完整 pipeline 运行后存于 `work/per-report/<document_id>.json` 的 `profile` 字段；分阶段缓存还会保存在 `work/stage-cache/<document_id>/profile.json`。它是编译期资产，不是每次在线请求生成。

### Q3：为什么用户的泛化请求要反问主题？

8 份报告虽然同属存储行业，但研究目标不同。先确定主题才能选择正确问题树、目录、证据和篇幅；否则只能生成折中的“万能短报告”。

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

