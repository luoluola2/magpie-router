# 路由调度总表

2026-11-11：唯一的 v4 目标配置见 `routing.json`；实际状态以 Magpie 为准，使用 `magpie-router route diff` 比较。旧版规范不再受支持。

业务链采用 `entry-work → task-* → pool-* → 模型层`。任务层内的任务可按意图互相引用（同层互通），但仍只能经资源池间接调度模型，且不得形成环。资源池的成员要么是 **Model Group**（`group/model-*`，聚合同一模型的多条渠道），要么是 **Model Entry**（直接写的 `provider/model` 单渠道路径）；单渠道模型不建组。Jev 是 Magpie 原生辅助分类器，任务入口和 Work 直接引用 `typesafe/jev-latest`；该辅助引用不属于业务成员链。不把 Jev 做成模型聚合：2026-11-30 实测两条 Jev 路径都是 `not served now`，含它们的组不会出现在网关的模型清单里，无法验证上下文（详见 `docs/adr/0006-model-layer-aggregation.md`）。详见 `docs/jev-migration.md`。

## 任务入口

| 任务 | 默认资源池 | 额外选择 |
| --- | --- | --- |
| 通用问答 `task-general` | general → reason → fallback | 技术推导、复杂解释与多因素比较优先 reason |
| 架构 `task-architect` | reason → build → fallback | 代码示例、可行性验证和具体落地步骤优先 build |
| 实现 `task-implement` | build → fallback | 常规实现 |
| 强化实现 `task-implement-strong` | build-strong | 仅 Sol:xhigh；自身不接普通兜底，Work 命中后允许降级到 `task-implement` |
| 评审 `task-review` | reason → build → fallback | 实际代码行为与调用链优先 build |
| 测试 `task-tests` | tests → build → fallback | 集成、端到端及跨组件测试优先 build |
| 视觉 `task-vision` | vision → fallback | 视觉理解 |
| 摘要 `task-compact` | compact → fallback | 压缩、整理 |
| SOTA `task-sota` | sota | 仅手动 |

Work 的 12 条规则依次覆盖压缩、显式强化文字、强化意图、评审、架构、纯测试、常规实现、视觉、摘要、通用问答、闲聊与图片。Jev 失败时意图不匹配，确定性条件与默认通用入口仍可用。

除 `task-sota` 外，每个任务组的末位都是 `pool-emergency`；它只在前序达标候选全部失败后自动使用，是降质兜底而不是正常候选。

**降级边界（2026-11-11 决定）：** 用户接受「自动强化 + 允许降级」，`task-implement-strong` 已加入 Work 成员。Magpie 的规则只提升首选项，命中后组内其他成员仍是候选；强化规则用 `use=task-implement-strong,task-implement` 显式声明次级候选，Sol:xhigh 失败时回退普通实现链，此后还可能继续回退其他任务组。因此不再要求「强化任务绝不降级」，也不宣称首选独占；取舍见 `docs/adr/0002-strong-routing-degradation-boundary.md`。

**一二层规则（Magpie 0.1.3521 起）：**

| 机制 | 用途 | 落点 |
| --- | --- | --- |
| `intent-sure=0.5` | Work 含强化意图，用高于默认 0.4 的阈值，减少普通实现被低置信判成强化实现 | 仅 Work |
| `when=message contains …` | 无需分类器的确定性覆盖；仅关键词匹配，不理解为语义 | Work 的显式强化；四个任务组的默认池前移 |
| `use=a,b` | 一条规则内声明有序候选，b 在 a 失败后先于后续规则 | Work 及各任务组的次级目标 |
| `use-effort=low` | 单条规则降低推理级别 | Work 闲聊规则 |

任务组的两条规则顺序固定：`when=` 表达式在前、意图规则在后；意图规则仍带 `classifier=typesafe/jev-latest`。这四个任务组不含强化候选，`intent-sure=0.3` 仍用于降低漏匹配（上游 #5101 记录 0.4 下 16.5% 被拒）。不使用未验证的 `tokens=`、时间/目录/代理限定和 `pause=`。`when="effort >= …"` 与既有 `effort=` 条件在 CLI 回读中同形，规范不采用。两个阈值与真实请求分流效果尚未验证。

## 模型层

第四层只建「同一模型由多条渠道提供」的组，成员一律是 `provider/model`，不再嵌套组。单渠道模型不建组：资源池直接写它的路径（Model Entry），带不带的档位由池自己决定。只为转引而存在的单成员组是冗余。路径别名与模型身份的证据仍以 `docs/adr/0004-model-and-provider-offers.md` 为准。

| 模型聚合 | 档位 | 成员 | routing |
| --- | --- | --- | --- |
| `group/model-deepseek-max` | max | WorkBuddy、OpenCode Go、Trae CN | smart |
| `group/model-deepseek-low` | low | OpenCode Zen Free、WorkBuddy、OpenCode Go、Trae CN | order（免费在前） |
| `group/model-hy4-flash-free` | 不限 | WorkBuddy、OpenCode Go、OpenCode Zen Free | order |

Jev 不建聚合组：它是 Magpie 的辅助分类器，两条路径（`typesafe/jev-latest`、`opencode-go/jev-1.14`）实测都不可服务，组里没有可服务成员时也不进入网关模型清单，无法校验上下文。分类器仍直接写 `typesafe/jev-latest`。

按档位拆组的原因：Magpie 的 `group/<id>` 成员不能带 `:effort`，档位只能固定在组内成员上，而池的成本契约恰恰依赖档位（`pool-tests` 只要 low）。代价是同一模型出现两个组，成员列表重复。Trae CN 两条档位都有实测存在的路径（`:low` 与 `:max`），因此同时进入两个组；这一点以线上配置为准，不按模型名里的 `-max` 推断档位。

单渠道模型（Terra、Sol、Astra、Grok、Gemini、Qwen4）在资源池里直接写路径，例如 `pool-build` 的 `codex/gpt-6.1-terra`、`pool-sota` 的 `codex/gpt-6.2-astra`。组的顺序与 routing 全池共享：`pool-general` 与 `pool-emergency` 原先对 hy4 顺序的要求不同，合并后取同一个 `order`。

## 资源池和成本

成员顺序、推理强度、上下文与规则文本以 `routing.json` 为准。资源池分三层：主力池（`pool-general`、`pool-reason`、`pool-build`、`pool-build-strong`、`pool-tests`、`pool-compact`、`pool-vision`）、达标恢复池（`pool-fallback`）与降质应急池（`pool-emergency`）。主力与恢复两层的每个候选都不低于 DeepSeek V4.1 Flash `low`（下称能力下限）；只有 `pool-emergency` 低于该下限。免费候选的路径证据和复核步骤见 `free-models.md`。

同等能力的候选优先用 `routing=smart`，由 Magpie 在成员之间按额度窗口选择：`pool-general`、`pool-reason`、`pool-build`、`pool-tests`、`pool-compact`、`pool-vision` 均为 smart。`pool-fallback`、`pool-emergency`、`pool-build-strong` 保留 `order`，因为顺序本身就是策略——先免费后订阅、固定降质顺序、强化实现先用 Sol:xhigh。

`pool-build` 依次引用 Terra、Grok 4.7@500k:xhigh 与 `model-deepseek-max`（2026-11-30 聚合后 Trae、WorkBuddy、OpenCode Go 三条 Flash:max 路径都收在该组内）；原 `pool-build-reserve` 已并入本池并退役。`pool-build-strong` 以 Sol:xhigh 为首选，Gemini 4 Argon:high 与 Qwen4 Max:high 为次级；强化入口失败时由 Work 规则回退普通实现。`pool-reason` 引用 Sol、`model-deepseek-max` 与 Grok 4.7@500k。`pool-general` 与 `pool-fallback` 不再包含 Codex Luna（2026-11-18 起 Codex 仅启用 Sol、Astra、Terra 三条）。

**前沿分段（2026-11-17，同榜 terminal-bench-4.0 与 deepswe-1.1）：** 池不按单榜排序，而按帕累托前沿分段。terminal-bench-4.0 上 Gemini 4 Argon（0.574）与 Astra（0.577）领先、Terra（0.503）次之、DeepSeek V4.1 Flash（0.423）最弱；deepswe-1.1 上顺序反转，DeepSeek（0.770）与 Gemini（0.779）打平且 DeepSeek 更便宜更快（输出 $1.2/1M、172 tok/s、TTFT 0.98s，对 Gemini 的 $10/1M、89 tok/s、TTFT 54.7s）。这不是矛盾而是前沿的两段：高能力段（Astra、Gemini、Terra）与低成本段（三条 DeepSeek 路径）。只有同时不差于另一候选且至少一轴更好的候选才算被支配；目前池内成员均未构成相互支配，因此不收紧成员数。读数见 `state/evidence/benchmark-2026-11-17T0543Z.md`；术语见 `GLOSSARY.md` 的 Pareto Front、Dominance、Front Section。OpenCode Go 只允许白名单路径（DeepSeek V4.1 Flash、Gemini 4 Argon、Qwen4 Max 与 Hy4 flash Free），GLM-5.3 促销段已于 2026-11-30 结束并移除，LongCat 2.5 Free 已不再供应。`pool-sota` 手动使用 Astra；鱼鱼 Opus 与官方按量 DeepSeek 属按量计费，不进入自动路径。

2026-11-18 按 Codex 只启用 GPT-6.2-Sol、GPT-6.2-Astra、GPT-6.1 Terra 三条重写引用：`pool-reason` 首选与 `pool-build-strong` 首位的 `gpt-6.1-sol` 换为 `gpt-6.2-sol`，`pool-sota` 的 `gpt-6-astra` 换为 `gpt-6.2-astra`，`pool-general` 与 `pool-fallback` 的 `gpt-6-luna` 移除（已不再暴露）。AA 综合指数：Astra Max 62.1、Sol Max 57.3、Terra Max 51.3，基准 DeepSeek V4.1 Flash 32.6；`config/scores.json` 只登记 Astra 1.90 与 Sol 1.76 两条 reasoning 证据，因为 AA 综合指数不是 reasoning 专项。`llm-stats` 对 6.2 系列尚无分项成绩，因此没有 coding 倍率。`gpt-6.1-sol`、`gpt-6-astra`、`gpt-6-luna` 三条路径在 `provider_offers` 标为 `stale`，`MODEL_ALIASES` 保留旧映射以便识别。

**临时补贴段（2026-11-18 至 2026-11-23 复查）：** OpenCode Go 的 Operation GLM 第二阶段把 Go 套餐的 GLM-5.3 月用量上限提到 $200（Go Plus $400），属 `Subsidized Price`：它是订阅内用量上限而不是可提现余额，额度用尽即失效，因此不改变 GLM-5.3 在能力、参考价、最大输出与视觉四轴上的被支配关系。按用户决定，本周把 `opencode-go/glm-5.3:high` 加入 `pool-build` 第二位，池保持 `smart`，由 magpie 按额度窗口自然优先，不新增规则也不改 `order`。GLM-5.3 最大输出 131k、视觉关闭、编码无同榜证据，长输出与视觉任务不应依赖它。复查时若促销结束、或 `magpie usage` 显示它没有独立额度，就把成员与 `OPENCODE_GO_POOL_MODELS` 中的 `glm-5.3` 一并移除。

2026-11-18 评估 `opencode-go/glm-5.3` 未入池：它在每一条可比轴上都不优于 `opencode-go/deepseek-v4.1-flash`（AA 综合指数 31.7 对 32.6、参考价 $1.4/$4.4 对 $0.15/$0.6、最大输出 131k 对 384k、视觉不支持），属于被支配候选；`llm-stats` 也没有它的分项成绩，无法证明编码轴领先。证据见 `state/evidence/glm-5.3-2026-11-18.md`。

2026-11-16 移除：`workbuddy/hy4free`（免费期结束）、`our-free-model/*`（渠道耗尽）、`openrouter/cohere/north-mini-code:free`（已下架）与 `app-yylx-io-10275/claude-opus-5-5`（按量计费）。同时长期不使用「仅仅更快」的同类变体（如 xAI `*-build-fast`）和按量计费模型。

固定订阅与按量成本分别评估。免费、赠费、未知价格及订阅窗口不合并为单一分数；实际成本依据见 `cost-model.md`、`providers.md`。

## 容量与验证边界

普通任务和 Work 公布 1,000,000 tokens，强化入口公布 500,000，`pool-emergency` 公布 262,144，`task-sota` 沿用 Astra 的 272,000；模型聚合按组内可见容量公布（DeepSeek 两个组 1,000,000、Hy4 960,000）。池的公布容量不代表每个候选均可处理该长度。用户报告 Magpie 会跳过上下文不足的模型，独立 Long 入口已移除。图片过滤、输出预留、自动路由质量和配额收益尚未独立验证。

Jev 已在合成文本下返回预期分类，但 Work 的完整真实请求分流效果尚未验证；Jev 标称 32k 上下文，不因外围组公布容量而扩大。`docs/routing-blueprint.drawio` 是可编辑总蓝图，路由结构及部署状态变化时同步维护。

`docs/architecture.html` 是路由四层架构的可视化模板，数据来自 `config/routing.json`。修改 `config/routing.json` 后，用 `publish_artifact` 更新 artifact `dvkn4sh6apliiyeq25ilfhdabm`（http://127.0.0.1:3425/a/dvkn4sh6apliiyeq25ilfhdabm/）：把模板中的 `__SPEC__` 替换为当前 `routing.json` 内容，发布新版本。

## 日常维护

用户显式调用 `magpie-maintain` 时复查当前建档范围：刷新模型与供应商报价，只在已建档供应商和 `[MR]` 组里发现新候选，并按能力、成本、额度和拓扑形成提案。候选和额度原文留在 `state/evidence/`，SQLite 只追加一行运行摘要。没有本次批准不改路由；供应商、成本模型和免费模型档案也只提案。按需观测目录、模型规格和价格，区分实际观测、用户确认和未知；新增或下架模型先形成建议。`magpie-router route diff` 用 `RETIRED` 标记明确退役但仍存在的旧组，用 `UNKNOWN` 标记未纳入规范的组；两者均不会自动删除。处理退役组前检查路由、分类器和客户端引用。`route apply --yes` 按依赖顺序应用整份规范的差异；执行前必须确认 diff 中每个组都在本次批准范围内，逐组核对基线、回读并同步 SQLite。不记录密钥、完整会话或原始请求。模型目录不完整时标记 `partial`。

**Grok 进入实现池（2026-11-19）：** 按用户要求把 `grok/grok-4.7@500k:xhigh` 加入 `pool-build` 第二位。Grok Pro 是已付订阅（$30/月，多个模型共享同一周窗口），2026-11-18 17:58 读数显示周窗口只用了 19%，是四层结构里最空闲的额度；把它从「仅 reason 与 fallback」扩到实现任务，是在不增加现金成本的前提下提高已购额度的利用率。AA 综合指数：Grok 4.7 Xhigh 35.5、High 35.2、Low 31.1，均高于基准 DeepSeek V4.1 Flash 32.6（Xhigh/High 两档），速度 67 tok/s、TTFT 54.9s 偏慢，属于「高能力、慢」的那一段。`llm-stats` 对 grok-4.7 无分项成绩（只到 grok-4.1），因此没有 coding 倍率；`config/scores.json` 也未登记它的 reasoning 倍率，待专项证据补齐。上下文 500k、视觉支持。

**Hy4 flash 免费路径（2026-11-19）：** OpenCode Go 新启用 `opencode-go/hy4-flash-free`，本机核对参考价 $0/$0、上下文 983,040、最大输出 65,536、视觉支持、推理 none/high，属 `Subsidized Price`：免费期结束或额度耗尽即退出。它与 `workbuddy/hy4flash-free` 是同一模型的两条独立额度路径，因此加入 `pool-general`、`pool-tests`、`pool-compact` 的免费段与 `pool-fallback` 的第三位，不改变能力下限。`MODEL_ALIASES` 已把两条路径都映射到 `hy4flash`，避免同一模型在两张表里各占一行。最大输出只有 64k，长输出任务仍应落在 DeepSeek 路径。
