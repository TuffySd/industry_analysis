# IntelligentOffice 开发与迭代指南

本文记录项目中新增业务场景、工具、模型配置及回归测试时需要同步修改的文件。代码结构变化后，应在同一次提交中更新本文。

## 1. Git 迭代规范

开始修改前：

```bash
git status
git switch -c feature/<简短场景名>
```

提交前：

```bash
git diff --check
python -m pytest -q <相关测试文件>
git status --short
git diff --cached
```

按独立、可回滚的逻辑单元提交，不要把多个无关需求放进同一个提交。推荐提交格式：

```text
feat: 新增财报识别场景
fix: 兼容下载链接中的 PDF 后缀
test: 补充多图片附件回归用例
docs: 更新场景接入说明
chore: 调整工程配置
```

禁止提交 `.env`、密钥、Token、用户上传文件、日志、临时任务目录和本地模型权重。提交前至少检查一次：

```bash
git status --short
git diff --cached --stat
```

## 2. 新增业务场景检查清单

一个完整场景通常经过“意图识别 → Skill 映射 → 工具注册 → Agent 调用 → 前端展示”。按需修改以下文件：

1. `src/intent/config/intent_definitions.json`
   - 新增稳定且唯一的 `intent_type`、中文名称、描述和典型问法。
   - 典型问法应覆盖单轮、多轮、附件标签及容易混淆的相邻意图。
2. `src/tools/skills/intent_skill_mapping.json`
   - 将 `intent_type` 映射到一个主 Skill；确认 `core`、`secondary`、`supplementary` 顺序。
3. `src/tools/skills/<skill_name>/SKILL.md`
   - frontmatter 中声明名称、用途和工具。
   - 正文明确输入提取、工具调用顺序、互斥条件、错误处理和最终输出格式。
   - 对容易误判的边界条件给出正例和反例，不只写抽象规则。
4. `src/tools/skill-config.yml`
   - 注册 Skill 目录及其依赖的 `local_tools`、`mcp_tools`。
5. `src/tools/agent-config.yml`
   - 如果该 Skill 应由默认或专用 Agent 使用，将名称加入对应 `skills`。
6. `src/tools/local_tools/<scene>_tools.py`
   - 工具参数使用明确类型和默认值；在工具边界再次校验，不依赖 LLM 保证参数正确。
   - 网络调用必须设置连接/读取超时、限制下载大小，并返回可定位的错误。
   - 临时文件按用户和会话隔离，在成功和失败路径都清理。
7. `src/tools/local_tools/registry.py`
   - 注册本地工具 key；该 key 必须与 `skill-config.yml` 的 `local_tools` 一致。
8. `src/tools/tool_name_mapping.json`
   - 为每个面向用户展示的工具补充中文名称。
9. `src/app/config.py` 与部署环境变量
   - 场景专用模型或外部服务使用独立配置前缀，避免误复用其他场景的 URL/鉴权。
   - 仓库只记录变量名、默认策略和示例，不记录真实凭据。
10. `tests/`
    - 至少覆盖正常路径、边界输入、非法输入、下游失败和配置路由。
    - 用户反馈的 badcase 应原样固化为回归用例。

修改 JSON/YAML 后应执行解析校验，并重启服务。`SkillBox` 会缓存 Skill 提示词，仅修改 `SKILL.md` 而不重启时可能仍使用旧内容。

## 3. 附件场景注意事项

- 带 `<img_url>`、`<doc_url>`、`<doc_name>` 的用户输入必须保留原文，不能让语义改写删除、合并或改写 URL。
- 标签编号可有可无时，两种格式都要测试；多附件要保留顺序和重复项。
- URL 的 path、query、fragment 要分别解析，不能用字符串末尾简单判断扩展名。
- 扩展名只用于预检；下载后仍应校验文件签名、大小、页数或图片解码结果。
- 不在回复或日志中暴露本地临时路径、一次性任务 ID、鉴权头及完整敏感 URL。

## 4. 配置与密钥管理

- 本地服务配置放在被忽略的 `.env`。
- `src/env/*.txt` 当前属于部署时注入的环境配置，含真实凭据，不进入 Git。
- MCP JSON 中使用 `${ENV_NAME}` 占位符，禁止写入静态 Token 或 OAuth client secret。
- 新增配置项时，在 `src/app/config.py` 定义读取逻辑，并说明缺省值是“安全失败”还是回退到公共服务。
- 独立场景优先使用独立的 `SCENE_MODEL_URL`、`SCENE_MODEL_API_KEY`、`SCENE_MODEL_NAME`，防止模型名和服务地址错配。

财报识别场景必须配置以下三个变量，场景代码不会回退到 `DASHSCOPE_*` 或 `PIC_REC_MODEL_*`：

```bash
FINANCIAL_REPORT_MODEL_API_KEY="Bearer <财报模型密钥>"
FINANCIAL_REPORT_MODEL_URL="https://<财报模型服务>/v1"
FINANCIAL_REPORT_MODEL_NAME="<支持图片输入的模型名>"
```

`FINANCIAL_REPORT_MODEL_API_KEY` 是完整的 HTTP `Authorization` header 值。修改后必须重启服务。

## 5. 大文件与运行时目录

以下内容默认不由普通 Git 管理：

- `src/tools/local_tools/avatar_tool/*.onnx`
- `src/intent/rewriter/entity-recognition/m3e-small/`
- `src/intent/rewriter/entity-recognition/src/faiss_lib/faiss_index/*.faiss`
- `logs/`、`uploads/`、各 Skill 的 `tmp/`

模型和索引应由部署制品、对象存储或 Git LFS 提供，并记录版本与校验和。不要直接提交超过托管平台限制的二进制文件。

## 6. 测试与排障

优先运行修改点对应的最小测试集，再运行完整测试。当前项目虚拟环境示例：

```bash
/home/ubuntu/miniconda3/envs/intelligentoffice-py312/bin/python -m pytest -q tests
```

排查工具调用问题时按顺序确认：

1. 意图是否命中正确的 `intent_type`。
2. `active_skill` 和加载的工具列表是否正确。
3. 传给 Agent 的文本是否仍包含完整附件标签。
4. 工具事件中的参数与工具实际收到的参数是否一致。
5. 模型 URL、模型名和鉴权是否来自同一套场景配置。
6. 下游错误属于 DNS、连接、超时、HTTP 状态、响应格式还是业务校验。

修复后将原始输入加入回归测试，并在提交说明中记录根因，而不只描述表面报错。
