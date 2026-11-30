# magpie-router 工程约定

## 必备技能（最高优先级）

`magpie-setup` 和 `magpie-quota` 是本项目最重要的两个技能（用户级，`~/.agents/skills/<name>/SKILL.md`，不复制进仓库）。涉及 magpie 的任务先加载对应技能，再盘点、下结论或执行变更。

- **配置与执行 → `magpie-setup`**：用户要求配置或修改 magpie，或用自己的话描述设置目标（供应商与密钥、订阅账号、路由组与规则、资源库、网关密钥、Agent 默认模型）时，按该技能走 `magpie` CLI：先只读盘点，再用 `--help` 核对命令形式，改完回读结果。命令形式以技能为准；能否变更、变更范围以本文件的批准与独立授权边界为准，两者冲突时以本文件为准。
- **额度与用量 → `magpie-quota`**：查询余额、用量、重置时间，归因限流或配额错误，在长任务或高成本任务前评估，或比较渠道成本时，按该技能读取当前读数。读数只是带采集时间的 Evidence：原始额度、余额与账号信息只进忽略跟踪的 `state/evidence/`，仓库内只保留脱敏结论。
- **长期复查 → `magpie-maintain`**：用户显式要求复查模型市场、全面评估或长期跟踪路由时，按该技能刷新模型档案、发现新候选并形成待批准提案。模型档案可自动刷新；路由写入仍须本次明确批准。它不发推理请求，不扫描全部供应商目录。

`skills/magpie-router/SKILL.md` 负责策略、变更计划与验证：quota 提供现状证据，setup 提供配置命令，项目技能负责决策与回读。

## 目标与边界

- `magpie` 是供应商、账户、密钥及路由配置的事实来源；通过 CLI 变更，通过 CLI 或只读网关元数据观测，不直接编辑它的配置文件。
- 本项目维护策略、证据摘要、变更计划与可复用 Agent 流程，不实现第二个模型代理。
- 先读 `GLOSSARY.md`；改变领域语义时同步更新它，重要且难逆的取舍写入 `docs/adr/`。

## 路由变更

- 所有实时路由组用 `magpie group set <组id> note=…` 写一句职责说明，不重复显示名；纳入四层结构的以 `[MR]` 开头，没有该标记的组不属于本仓，路由变更默认跳过、不改动其配置。
- 默认只读。应用配置前必须给出变更、依据、影响及回滚方式，并获得本次明确批准。
- 一次计划对应一份完整规范差异；仅本次已批准并出现在 `route diff` 中的组可以写入。应用前重新观测，基线漂移、无效成员和无法验证的结果均视为失败。
- 供应商、账号、密钥、网关密钥及 Agent 默认模型需要独立明确授权，不随路由优化自动修改。
- 单次额度或延迟读数只说明当时状态。长期策略应综合能力、成本、配额节奏、稳定性、上下文及任务类型。
- **按帕累托前沿评估，不按单榜排序**：能力、成本、延迟、额度四轴互相冲突，不存在能把所有目标打满的单一排序。每个资源池应“覆盖前沿的哪一段”，而不是把单榜第一名抬进池；被支配的候选（另一候选全部不差且至少一轴更好）不应占正常池位，未被支配但更贵更慢的候选属于另一段，保留它。“前沿分段”发生变化时同步更新 `config/routing-overview.md`，否则复查时容易被重新压成单一序列。术语见 `GLOSSARY.md` 的 Pareto Front、Dominance、Front Section。
- 长期维护只跟踪当前建档供应商和 `[MR]` 组中的模型路径；新候选先写入 `state/evidence/`，不自动进入规范。每次维护在 SQLite 追加一行摘要，不保存额度原文或凭据。
- **路由、上下文或能力调整**：读取 `config/routing-overview.md` 中的当前基准、公布上下文与兜底边界，并对照 `config/routing.json` 和实时配置。
- **渠道或成本比较**：读取 `config/providers.md` 与 `config/cost-model.md`，核对相关供应商的当前资料。
- **能力评估**：比较模型能力、价格、速度或上下文时，先用 Library 中的 `artificial-analysis` 与 `llm-stats` MCP 取带采集时间的读数，不凭记忆报分数。读数只进 `state/evidence/`；`config/scores.json` 的倍率仍由人给出，名次不能单独决定资源池归属。只有同一榜单、同一版本、同一推理档位的分数才能换算倍率。人类偏好以 LMArena 网页为准。Artificial Analysis 已用 OAuth 登录（回调主机须为 `localhost`，`127.0.0.1` 会被服务端拒绝）；`llm-stats` 的 OAuth 动态注册返回 403，需改用 `Authorization: Bearer` 的 API key，否则其工具不可用。`llm-stats` 的 `compare-run` 会消耗网关额度，未经明确要求不要调用。

## 代码与验证

- 使用 Python 标准库，保持无第三方运行时依赖；支持 Python 3.10+ 和 Windows。
- 手写函数使用简洁的中文 docstring，说明职责、重要参数、返回值及副作用。
- 对外部命令输出进行边界解析，失败时保留诊断信息，不把解析失败当成空配置。
- 在干净环境先运行 `uv sync`，再用 `uv run python -m unittest discover -s tests -v`；涉及 CLI 时运行 `uv run magpie-router --help` 和只读 smoke test。

## 文件与协作

- 运行数据库、快照、脱敏证据与工作项保存在忽略跟踪的 `state/`；`.local/` 仅保存用户级全局规范稿等本机文件，也禁止跟踪。
- 不提交凭据、magpie 备份、完整会话、原始请求、个人使用记录或本机绝对路径。
- 工作项和决策记录遵循 `docs/agents/issue-tracker.md` 与 `docs/agents/domain.md`。
- 修改 `config/routing.json` 后，用 `publish_artifact` 更新 artifact `dvkn4sh6apliiyeq25ilfhdabm`（http://127.0.0.1:3425/a/dvkn4sh6apliiyeq25ilfhdabm/）：把 `docs/architecture.html` 中的 `__SPEC__` 替换为当前 `routing.json` 内容，发布新版本。
- 提交采用 `type: 一句中文动宾描述`，每个提交聚焦一个逻辑变更。
- 完成一个可独立验证的逻辑变更并通过相关检查后，及时创建本地 Git 提交；仅暂存本次核实的文件或改动，不混入无关成果。推送仍需明确授权。
