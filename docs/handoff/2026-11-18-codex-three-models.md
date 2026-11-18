# 交接：Codex 三模型切换与榜单证据接入

- 更新：2026-11-18
- 适用：接手 magpie-router 路由维护的下一个会话

## 当前事实

- Codex 侧只启用三个模型：`codex/gpt-6.2-sol`、`codex/gpt-6.2-astra`、`codex/gpt-6.1-terra`。Astra 仅在手动 SOTA（`group/pool-sota`）使用，不进入自动链。
- `workbuddy/kimi-k3.1-pro` 与 `workbuddy/glm-5.3` 已被用户在 WorkBuddy 取消勾选，路径不再暴露；`pool-build`、`pool-reason` 已移除前者。
- `opencode-go/glm-5.3` 经评估**未入池**：在 AA 综合指数、参考价、最大输出、视觉四轴上都劣于同 provider 的 `opencode-go/deepseek-v4.1-flash`，属被支配候选。评估记录见 `state/evidence/glm-5.3-2026-11-18.md`（不跟踪）。
- 两个榜单 MCP 已接通：`artificial-analysis`（OAuth，回调必须 `localhost`，15 个工具）、`llm-stats`（`Authorization: Bearer` 的 API key，11 个工具）。两者在 magpie library 里以 `direct` 直连，不经 hub。

## 能力证据现状（`config/scores.json`，8 条）

| 维度 | 模型 | 倍率 | 依据 |
| --- | --- | --- | --- |
| coding | gemini-4-argon | 1.36 | terminal-bench-4.0 同榜相除 |
| coding | claude-opus-5-5 | 1.35 | 官方模型卡对比（无路径，仅留档） |
| coding | gpt-6.1-terra | 1.19 | terminal-bench-4.0 同榜相除 |
| coding | qwen4-max | 1.15 | terminal-bench-4.0 同榜相除 |
| coding | deepseek-v4.1-flash | 1.00 | 基准 |
| reasoning | gpt-6.2-astra | 1.90 | AA 综合指数 62.1 / 32.6（非 reasoning 专项） |
| reasoning | gpt-6.2-sol | 1.76 | AA 综合指数 57.3 / 32.6（非 reasoning 专项） |
| reasoning | glm-5.3 | 0.97 | AA 综合指数 31.7 / 32.6 |

## 已知缺口

- **6.2 系列没有 coding 倍率**：`llm-stats` 对它们 0 行，AA 免费档不给 Coding/Agentic 子指数。要补需要 AA Pro 档或同榜 terminal-bench 读数。
- **两个 reasoning 倍率来自综合指数**，不是 reasoning 专项，已在 evidence 字段注明，不能当编码能力使用。
- **`claude-opus-5-5` 无对应路径**（鱼鱼 Opus 已按量计费退出自动池），保留记录仅为历史对照。
- `state/db` 与 `state/evidence` 不跟踪；SQLite 需用 `models sync` + `models scores` 重建。

## 下一步建议

1. 若拿到 AA Pro 档，补 6.2 系列的 Coding 子指数，再看 `pool-build` 是否该让 Sol 前移。
2. `pool-build` 现以 Terra 打头（低成本段 $1/$5），Sol（$2/$10）与 Astra（$8/$40）属高能力段；三段并存符合前沿分段，不要为了"更强"把 Astra 抬进自动池。
3. 定期核对 `provider_offers` 的 `stale` 行，路径恢复暴露时再评估是否回池。
