---
name: magpie-maintain
description: 长期跟踪 magpie 的模型、供应商报价和路由。用户显式调用后，刷新模型档案、发现建档供应商和 [MR] 组中的新候选、按能力/成本/额度/拓扑评估当前路由，并形成待批准提案。用于模型市场变化后的复查、定期路由体检，或用户要求全面评估并动态调整路由。
disable-model-invocation: true
---

# 长期维护 magpie 路由

用户显式调用后执行一次完整复查。magpie 是实时事实来源，`config/routing.json` 是唯一期望路由。先读 `GLOSSARY.md`、`AGENTS.md`、`config/routing-overview.md`；成本判断再读 `config/providers.md`、`config/cost-model.md`、`config/free-models.md`。额度按 `magpie-quota`，配置命令按 `magpie-setup`。

不发推理请求，不运行 `magpie provider test`，不扫描约 612 条完整供应商目录，不把 `group/deepseek` 纳入本仓路由。没有本次明确批准，不改路由、供应商、账号、密钥或 Agent 默认模型。

## 步骤

1. 运行 `uv run magpie-router models sync`，回读 `uv run magpie-router models --json`。核对模型数、报价数、`stale` 和 `catalog_completeness`。`partial`、截断或解析失败时保留旧值，不把缺席路径当成下架。
2. 对 `MODEL_ALIASES` 中已登记的供应商，只读列出其模型目录，并读取全部 `[MR]` 实时组。对照 `models`、`provider_offers` 和当前规范，找出新出现或已消失的路径。原始候选写入 `state/evidence/maintenance-<UTC>.md`，不写入仓库或 SQLite。
3. 运行 `uv run magpie-router route diff` 和 `uv run magpie-router audit`。评估只看四项：能力与规格、价格与免费路径、当前额度及最近 7 天窗口（异常时按 `magpie-quota` 查到 45 天）、规则与拓扑。能力数字先向 `artificial-analysis` 与 `llm-stats` MCP 取带采集时间的读数，写入 `state/evidence/`；单次榜单名次、额度或延迟不能单独成为长期策略，也不能直接改写 `config/scores.json`。
4. 只为有明确证据的问题形成提案：不可用成员、同模型更优路径、规格或兜底边界冲突、已确认下架。每个提案写基线、目标、依据、影响和回滚；不预授权。提案前先判断支配关系：只有某候选在能力、成本、延迟、额度上全部不差且至少一项更好时，才算被支配；仅“单榜分数低”或“只是更快”都不构成换池理由。池应覆盖前沿的不同段，压缩成员数会缩小覆盖。
5. 路由、上下文或能力事实变化时，直接更新 `config/routing-overview.md` 与 `GLOSSARY.md`。`config/providers.md`、`config/cost-model.md`、`config/free-models.md` 只给出差异提案，确认后才改。
6. 重要且难逆的取舍写入下一份 `docs/adr/`。普通候选进出、报价刷新和文档措辞不写 ADR。
7. 用 `record_maintenance()` 追加一行运行摘要：范围、目录状态、候选数、提案数、证据相对路径和结论。不写入候选明细、额度原文、价格原文或凭据。
8. 在对话中给出结论、未验证项和待批准提案。仅当本轮修改了跟踪文件、测试与 `uv run magpie-router --help` 通过时，创建本地提交；不推送。无跟踪文件变化时不提交。

## 完成标准

- 模型档案已刷新，或明确说明失败并保留上次值。
- 新候选和额度原文只在 `state/evidence/`，SQLite 只有一行摘要。
- 路由提案均附证据、影响和回滚；未批准的路由没有写入。
- 报告区分已确认、候选、未知和未验证。
