# Industry Skill Distiller

把目标目录中的 PDF、DOCX 存储行业报告蒸馏为面向通用 ReAct Agent 的 `SKILL.md`。

当前实现是可运行的第一阶段骨架：

- 报告登记、哈希去重和增量缓存；
- DOCX 标准库解析，以及 Docling / `pypdf` / `pdftotext` 可选 PDF 后端；
- 公司内部 OpenAI-compatible LLM API 适配（标准库 HTTP，不依赖外部 SDK）；
- 单篇画像、方法卡和跨报告方法库的结构化蒸馏；
- `portable-package` / `portable-single-file` Skill 编译；
- MCP capability contracts、确定性 Mock MCP 和故障场景；
- 原子发布、敏感信息扫描和标准库单元测试。

## 快速验证

创建本地环境并安装轻量 PDF 解析依赖：

```bash
python3 -m venv .venv
./.venv/bin/pip install -e '.[documents-lite]'
```

无需真实 LLM 即可执行：

```bash
PYTHONPATH=src ./.venv/bin/python -m unittest discover -s tests -v
PYTHONPATH=src ./.venv/bin/python -m industry_skill_distiller demo --workspace /tmp/industry-skill-demo
```

真实运行前：

1. 复制并调整 `config/pipeline.example.json`。
2. 将 PDF/DOCX 放入配置的 `reports_dir`。
3. 通过公司密钥管理设置 `INDUSTRY_LLM_BASE_URL`、`INDUSTRY_LLM_API_KEY`、`INDUSTRY_LLM_MODEL`。
4. 将 `allowed_base_url_hosts` 改为公司批准的 LLM 网关主机。
5. 执行：

```bash
PYTHONPATH=src ./.venv/bin/python -m industry_skill_distiller run --config config/pipeline.example.json
```

成功后，输出目录包含 `SKILL.md`、`references/index.json`、references、tool contracts 和 `manifest.json`。失败不会覆盖上一稳定版本。

## 当前真实样本验证

参考报告数量不是项目常量。Pipeline 每次扫描 `reports/`，按内容哈希登记和去重，再从当前资料集合重新生成方法卡、方法库、唯一标准报告蓝图及成熟度门禁。蓝图目录固定来自 `config/standard-industry-report-framework.json`，模型只负责为各章节生成方法、证据、可视化和交付契约，不再识别或发布多个主题。2026-07-30 批次发现 26 份 PDF；本次准确的解析数、方法卡数、章节方法覆盖、LLM 调用数和 Skill 版本以最新 `runs/<run_id>.json` 为准。

- 规范化缓存同时校验文件哈希、normalized schema 和 parser contract；解析器升级会强制重建结构信息；
- 单篇蒸馏缓存继续纳入完整规范化文档哈希，支持画像和方法卡分块级断点续跑；
- 报告级蒸馏支持配置化的有限并发，单篇内部顺序和跨报告合成顺序保持确定；
- 目录、图表、方法来源锚点、主题边界和篇幅均进入成熟度门禁；
- 编译成功后通过精确镜像和哈希校验原子部署到 IntelligentOffice，失败保留上一稳定版本；
- `references/distillation-provenance.md` 提供文档 ID 到报告标题的审计映射。

## MCP 接入

- `mcp/contracts/tools.json` 是生产与 Mock 共用的工具契约。
- `config/mcp-bindings.*.json` 把 Skill 的语义能力映射到实际工具名。
- `MockMCPServer` 提供正常、空、过期、冲突、分页、限流、超时、无权限、坏 Schema 和提示注入场景。
- 真实新闻、市场数据和公司披露客户端应注册到 `ProductionMCPRouter`；该边界会验证输入输出并拒绝 `is_mock=true`。

## Reference 渐进加载

- `portable-package` 会生成 `references/index.json`，为每份方法资料提供稳定的 `reference_id`、文件名和加载时机。
- 不能自动读取 Markdown 相对链接的 ReAct 宿主，应提供实现 `analysis_reference.get` 语义能力的只读工具，通过 `reference_id` 获取内容。
- reference reader 必须使用目录白名单，不接受任意文件路径；报告事实仍须来自新闻、市场数据和公司披露工具，不能把历史报告方法资料当作最新证据。
- `portable-single-file` 继续内联 reference，适用于没有资源工具能力的宿主。

## 当前边界

- DOCX 可直接用标准库解析；PDF 优先使用可选 Docling，其次尝试 `pypdf` 或系统 `pdftotext`。轻量模式能抽取正文，但复杂表格和图表的版面语义仍建议用 Docling。
- 已用当前 notebook 配置完成真实 LLM 健康检查；公司部署仍必须通过环境变量或 secret manager 注入凭证。
- 生产新闻、行情和披露上游尚未指定，因此当前只提供契约、路由边界和 Mock。
- 参考 ReAct Harness 用于验证工具动作和降级，不替代公司的生产 Agent。

## 安全

不要执行或提交 `my_llm_service.ipynb` 中的明文凭证。测试脚本也不应把凭证写入配置、日志或产物；迁移到公司环境前应轮换该凭证，并只通过环境变量或公司 secret manager 注入。

完整设计见 [工程方案](docs/storage-industry-analysis-skill-engineering-plan.md)。
