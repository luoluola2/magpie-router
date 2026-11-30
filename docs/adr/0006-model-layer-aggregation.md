# 模型层按档位聚合多渠道供应

2026-11-30 决定：为「同一 Model 由多条 Provider Offer 提供」的情况建第四层模型聚合（**Model Group**，`group/model-*`）。资源池对多渠道模型引用聚合组，对单渠道模型直接写路径（**Model Entry**）。模型层只收录多渠道模型；模型聚合自身只引用 `provider/model`，不再嵌套组。

初版曾给每个单渠道模型也建一个单成员组，属冗余：它只做转引，没有表达任何策略。规则因此收紧——模型层的组必须聚合两条以上渠道。

原因是同一模型由多个供应商提供时（`deepseek-v4.1-flash` 有 5 条自动路径、`hy4flash` 有 3 条），路径会平铺在 `pool-*` 里。加一条渠道要改多个池，池的成员顺序也混着「档位」和「渠道」两种语义，复查时无法判断哪个池缺少哪一段。

取舍：

- **按档位分组**。Magpie 的 `group/<id>` 成员不能带 `:effort`（0.1.5052 帮助只对 `provider/model` 定义了档位后缀），所以档位必须写进组内成员。组按「模型 × 档位」拆：`model-deepseek-max`、`model-deepseek-low`。同一模型的两个档位是两个组，池按自己的成本契约选组。代价是组数上升与成员列表重复；档位以线上实际存在的路径为准，不按模型名后缀推断（`trae-cn/deepseek-v4.1-flash-max` 同时有 `:low` 与 `:max` 两条实测路径）。
- **单渠道不建组**。只有多渠道 Model 建组；Terra、Sol、Astra、Grok、Gemini、Qwen4 等单渠道模型由资源池直接写 `provider/model`。为纯度给每个模型造单成员组只是把散乱换个位置，还多出十几组需要同步。
- **不启用 Magpie 原生 `auto-<model>`**。原生组不落盘、不能写 `[MR]` note、`route diff` 无法跟踪，也不能按档位拆分。自建的代价是新增渠道要 `models+=`。
- **组内顺序只保留一处**。组一旦被多个池引用，顺序全池共享；`pool-general` 与 `pool-emergency` 原先对 hy4 顺序的需求不同，合并后取同一个 `order`。顺序不再表达每个池各自的偏好。
- **Jev 不聚合**。它是 Magpie 的辅助分类器，`classifier=<provider/model>|group/<id>` 两种写法都允许，但 2026-11-30 实测 `typesafe/jev-latest` 与 `opencode-go/jev-1.14` 在组里都是 `not served now`，含它们的组不会出现在网关的 `/v1/models` 清单中，`route apply` 因此无法校验上下文（报错 `模型元数据缺少 group/model-jev`）。分类器仍直接写 `typesafe/jev-latest`，分类调用不受这个服务限制。

配套约束：每个模型聚合必须被资源池引用；同一聚合的成员必须处于同一档位；`OPENCODE_GO_POOL_MODELS` 白名单继续作用于资源池里的单渠道路径。

代价是规范从 21 组增长到 23 组，`route diff` 的噪声变大；收益是增减渠道只改一个组，池的成员列表只表达任务策略。若将来 Magpie 支持在组引用上写档位，应重新评估是否合并同模型的两个档位组，而不是静默保留两套写法。
