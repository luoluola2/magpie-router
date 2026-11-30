# 供应商档案

这些是由用户确认的接入语义，用于形成提案，不是当前配额快照，也不授予修改供应商、账号或密钥的权限。

| Provider | 接入方式 | 路由评估语义 |
| --- | --- | --- |
| `workbuddy` | 未充值的 Free plan，存在限时免费模型和赠送积分 | 优先发现与验证新的免费候选；区分真正免费、消耗赠送积分与无价格信息，不将整站标记等同于每模型免费 |
| `opencode-go` | 两份相同基础订阅，对应两个独立 API 密钥 | 按密钥观察各自窗口、可用模型和失败情况，再评估路由；两个密钥不是无限的同一池，也不能由单次余额判断优先级。自动池只接受白名单路径：`deepseek-v4.1-flash`、`gemini-4-argon`、`qwen4-max` 与 2026-11-19 起的免费路径 `hy4-flash-free`（2026-11-30 移除已结束的 `glm-5.3` 促销段与不再供应的 `longcat-2.5-free`） |
| `trae-cn` | 字节系 Trae CN 账号，提供 DeepSeek 等服务 | 与 WorkBuddy 同类：先核实免费期限与计费方式。当前只使用 `deepseek-v4.1-flash-max`，价格未知不当作免费 |
| `codex` | ChatGPT Plus 订阅 | 订阅窗口资源；结合其模型能力、窗口节奏及实际任务表现评估，不当作按量付费 API |
| `grok` | Grok Pro 订阅 | 订阅窗口资源；长上下文等能力必须与实时暴露状态一起验证，不据套餐名称推断服务保证。2026-11-19 起 `grok-4.7@500k:xhigh` 进入 `pool-build` 第二位；周窗口读数 19%（2026-11-18）是四层结构里最空闲的已付额度 |
| `app-yylx-io-10275`（鱼鱼连线-A\，鱼鱼快跑） | Claude 按量 API 中转 | 价格、缓存和未确认的账户倍率见 `cost-model.md`；仅明确指定时使用 |
| `deepseek` | DeepSeek 官方按量 API | 按 `cost-model.md` 的高峰、非高峰和缓存价格计算；仅明确指定时使用 |
| `opencode-zen-free` | 用户确认当前为免费模型渠道 | 限免和目录可能变化；具体路径及规格见 `free-models.md` |
| `our-free-model` | 用户确认当前为免费模型渠道，2026-11-16 已无法服务 | 按各模型路径核实能力和服务情况；渠道耗尽时从路由移除，不保留死路径；具体记录见 `free-models.md` |

## 证据规则

- `magpie model price <provider/model>` 的显式零价格可证明该路径当时标价为零；`no price is known` 是未知，不是免费。
- Provider 的 `free=yes` 只影响 magpie 的 Free first / Cheapest 路由。对 WorkBuddy 做逐模型经济性判断时，还需价格、赠送积分和实时窗口证据。
- `magpie provider account-models opencode-go` 可区分两个密钥的可用模型。配额接口或密钥用量证据用于观察各窗口，不能把它们合并成单一账户结论。
- `magpie provider` 的展示可能只列一个掩码密钥，不能据此否定第二个密钥的存在。
- 套餐与接入方式会变化；当用户说明或实时证据与此表冲突时，先报告并更新档案，不自动修改账号或密钥。
- `trae-cn` 与 `opencode-go/qwen4-max` 的模型价格当前未知（`price_known=0`）；未知不等于免费，评估成本前需重新读取。
- `workbuddy/kimi-k3.1-pro` 的 $2/$10 来自供应商列表，属于 Free plan 内的积分消耗，不是新增现金支出。2026-11-18 用户在 WorkBuddy 取消勾选该模型，路径不再暴露（`provider_offers` 标 `stale`），已从 `pool-build`、`pool-reason` 移除；重新启用前不要把它当作可用候选。
- 按量计费供应商（`app-yylx-io-10275`、`deepseek`）与仅速度更快的同类变体默认不进入自动池。
