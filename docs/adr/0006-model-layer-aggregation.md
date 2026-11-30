# 模型层按档位聚合多渠道供应

2026-11-30 决定：四层结构的第四层从「直接写供应商路径」改为显式模型层，成员分两类——**Model Group**（`kind=model-group`，聚合同一 Model 的多条 Provider Offer）与 **Model Entry**（`kind=model`，单渠道直接引用一条路径）。资源池只引用模型层，不再平铺供应商路径；模型层自身只引用 `provider/model`，不再嵌套组。

原因是同一模型由多个供应商提供时（`deepseek-v4.1-flash` 有 5 条自动路径、`hy4flash` 有 3 条、Jev 有 2 条），路径会平铺在 `pool-*` 里。加一条渠道要改多个池，池的成员顺序也混着「档位」和「渠道」两种语义，复查时无法判断哪个池缺少哪一段。

取舍：

- **按档位分组**。Magpie 的 `group/<id>` 成员不能带 `:effort`（0.1.5052 帮助只对 `provider/model` 定义了档位后缀），所以档位必须写进组内成员。组按「模型 × 档位」拆：`model-deepseek-max`、`model-deepseek-low`。同一模型的两个档位是两个组，池按自己的成本契约选组。代价是组数上升，且 `trae-cn/deepseek-v4.1-flash-max` 这种天然 max 变体只能进 max 组，`pool-tests`/`pool-compact` 因此少一条 low 候选。
- **单渠道不聚合**。只有多渠道 Model 建组；Terra、Sol、Astra、Gemini、Qwen4 等单渠道仍以 `kind=model` 的模型项或直接路径存在。若为纯度给每个模型造单成员组，只是把散乱换个位置。
- **不启用 Magpie 原生 `auto-<model>`**。原生组不落盘、不能写 `[MR]` note、`route diff` 无法跟踪，也不能按档位拆分。自建的代价是新增渠道要 `models+=`。
- **组内顺序只保留一处**。组一旦被多个池引用，顺序全池共享；`pool-general` 与 `pool-emergency` 原先对 hy4 顺序的需求不同，合并后取同一个 `order`。顺序不再表达每个池各自的偏好。
- **路由层不直连模型层模型**。`entry-work` 与四个任务组的 `classifier` 改为 `group/model-jev`，Magpie 允许组作为分类器（`classifier=<provider/model>|group/<id>`）；但含分类器模型的组不能作为普通成员，所以 `model-jev` 只做分类器。

配套约束：`kind=model-group` 必须被资源池或分类器引用；模型层成员必须都来自同一档位；`OPENCODE_GO_POOL_MODELS` 白名单继续作用于模型项，聚合组内的 OpenCode Go 路径单独放行（`jev-1.14` 属分类器路径，不在自动池）。

代价是规范从 21 组增长到 32 组，`route diff` 的噪声变大；收益是增减渠道只改一个组，池的成员列表只表达任务策略。若将来 Magpie 支持在组引用上写档位，应重新评估是否合并同模型的两个档位组，而不是静默保留两套写法。
