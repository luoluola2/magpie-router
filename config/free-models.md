# 免费模型维护记录

## 2026-11-10：候选与路由

用户确认 OpenCode Zen Free 和 Our Free Model 目前提供免费模型。免费状态、额度、速率限制和上游供应情况可能变化；以实际渠道条款为准，不以模型名称中的 `free` 推断永久免费。

以下路径已加入 `group/pool-fallback`，位于原有免费候选之后、Codex 和 Grok 订阅候选之前。Light 直接使用该池，其他任务组将其作为恢复路径。顺序表示配置偏好，不代表质量排名。

| 路径 | 观测到的上下文 | 观测到的视觉能力 | 备注 |
| --- | --- | --- | --- |
| `opencode-zen-free/mimo-v2.6-flash-free` | 200,000 | 支持 | Zen 新暴露路径 |
| `opencode-zen-free/deepseek-v4.1-flash-free` | 258,624 | 支持 | Zen 新暴露路径，尚未证明实现能力达到主力基准 |
| `our-free-model/mimo-v2.6-flash-free` | 1,048,576 | 支持 | 与 Zen 同名路径的容量声明不同，需按路径分别核对 |
| `our-free-model/deepseek-v4.1-flash-free` | 128,000 | 不支持 | 容量和视觉声明与 Zen 路径不同 |

数据来自当日 `magpie model spec`；视觉、工具调用、容量、模型质量、限流和渠道独立性均未经真实请求验证。Our Free Model 的免费语义来自用户确认；OpenCode 官方 Zen 文档说明免费模型及活动期限可能变化，当前页面并未逐项核实本机插件提供的所有模型。

参考：OpenCode Zen 官方文档 <https://opencode.ai/docs/zh-cn/zen>，2026-11-10 查阅。

## 2026-11-16：低能力免费模型迁入应急池

用户确认任务的最低能力要求是 DeepSeek V4.1 Flash `low`；低于该下限的免费小模型不再参与正常选路，统一集中到新建的 `pool-emergency`（公布 262,144，`order`/`turn`）：

| 路径 | 观测到的上下文 | 位置 | 说明 |
| --- | --- | --- | --- |
| `opencode-zen-free/mimo-v2.6-flash-free` | 200,000 | `pool-emergency` 首位 | 无推理档位，低于能力下限 |
| `openrouter/nvidia/nemotron-3.5-lightning:free` | 262,144 | `pool-emergency` | 低于能力下限 |
| `openrouter/google/gemma-4-26b-a4b-it:free` | 未核实 | `pool-emergency` | 低于能力下限 |
| `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` | 未核实 | `pool-emergency` 末位 | 低于能力下限 |

同一轮移除：`our-free-model/*`（渠道返回 `Free usage limit reached`，已耗尽）、`openrouter/cohere/north-mini-code:free`（已下架）、`workbuddy/hy4free`（免费期结束）。`pool-fallback` 重建为不低于能力下限的达标恢复链（`opencode-zen-free/deepseek-v4.1-flash-free` → `opencode-go/longcat-2.5-free` → WorkBuddy → Trae CN → OpenCode Go → Codex Luna → Grok）。

## 2026-11-16：WorkBuddy Hy4 flash 免费路径

`workbuddy/hy4flash-free` 是 hy4free 结束后新增的免费路径，实测规格：上下文 960k、输出上限 64k、支持图片、推理档位 `high`、显式 `$0/$0`。规格与 `pool-general` 现有 Flash:low 候选同级，因此放在该池首位作为日常免费候选；它不进入 `pool-fallback`，也不代表质量已验证。

| 路径 | 上下文 | 输出 | 视觉 | 推理 | 价格 | 位置 |
| --- | ---: | ---: | --- | --- | --- | --- |
| `workbuddy/hy4flash-free` | 960,000 | 64k | 支持 | `high` | `$0/$0` | `pool-general` 首位；`pool-vision`、`pool-compact`、`pool-tests` 末位 |

未验证：免费期限、速率限制、真实工具调用与代码质量。若实测明显弱于 Flash:low，应降到 `pool-general` 末尾或移入 `pool-emergency`。

本路径已在四个池中复用（通用、视觉、摘要、测试），因此 WorkBuddy 免费通道一旦限流或到期，这几个池会同时失去该候选；恢复层与强化池不放它，以保留独立路径。

## 2026-11-19：OpenCode Go Hy4 flash 免费路径

`opencode-go/hy4-flash-free` 与 WorkBuddy 的同名路径是**同一模型的两条独立额度**，不是两个能力不同的候选。本机核对（`models sync`，2026-11-19）：上下文 983,040、输出上限 65,536、支持图片、推理档位 `none/high`、参考价 `$0/$0`（`subscription_allowance`）。它与 WorkBuddy 那条的上下文略有差异（983,040 对 960,000），其余规格一致。

| 路径 | 上下文 | 输出 | 视觉 | 推理 | 价格 | 位置 |
| --- | ---: | ---: | --- | --- | --- | --- |
| `opencode-go/hy4-flash-free` | 983,040 | 64k | 支持 | `none/high` | `$0/$0` | `pool-general` 第二位；`pool-tests`、`pool-compact` 末位；`pool-fallback` 第三位 |

与 WorkBuddy 那条不同，这条**进入 `pool-fallback`**：它是跨供应商的恢复路径，WorkBuddy 通道失效时仍可用。`MODEL_ALIASES` 已把两条路径都映射到 `hy4flash`，模型表只有一行。

未验证：免费期限、速率限制、真实工具调用与代码质量。免费期结束即从四个池与白名单一并移出。

## 2026-11-30：免费路径归纳到模型聚合

第四层模型聚合落地后，免费路径不再直接平铺在 `pool-*` 中，而是经模型聚合引用：

| 路径 | 所属模型聚合 | 说明 |
| --- | --- | --- |
| `workbuddy/hy4flash-free` | `group/model-hy4-flash-free` | 与 OpenCode Go、OpenCode Zen Free 两条同名路径同组，`order` 不限谁先 |
| `opencode-go/hy4-flash-free` | 同上 | 跨供应商恢复路径，与 WorkBuddy 那条仍是独立额度 |
| `opencode-zen-free/hy4-flash-free` | 同上 | 本次新增的第三条同模型渠道 |
| `opencode-zen-free/deepseek-v4.1-flash-free` | `group/model-deepseek-low` | 放在组首，使 `pool-tests`/`pool-compact` 也能用免费额度 |

聚合后四个池（通用、视觉、摘要、测试）与恢复、应急池共用同一个 hy4 组，WorkBuddy 通道限流或到期时这些位置会同时退化，不再有单独的兜底排序。

停用待复核（不删供应商配置，也不再进入新组）：

- `opencode-go/longcat-2.5-free`：供应商不再提供该模型，旧 `pool-fallback` 中的成员属死路径。
- `our-free-model/deepseek-v4.1-flash-free`、`our-free-model/hy4-flash-free`：渠道提示需在控制台重新启用，未确认是暂时还是永久失效。

## 定期维护

1. 只读检查供应商目录和模型暴露状态，比较新增、下架及规格变化；目录不完整时标注 `partial`。
2. 对新候选记录供应商路径、资料日期、上下文、输出上限、视觉、工具能力、价格来源和不确定性；不同供应商的同名模型分别核实。
3. 检查供应商条款、免费期限和数据使用约定；不得把未知价格认定为免费，也不自动将新增模型接入路由。
4. 根据任务、质量证据、成本及窗口选择资源池；先保存实际配置，再逐组调整、回读并同步数据库与本记录。
5. 免费候选保留故障恢复，不因此声称更高质量、独立额度或实际成功率。
6. 低于能力下限的免费模型只能进入 `pool-emergency`；前序候选全部失败时它才会被自动使用。
