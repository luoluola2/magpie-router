# SQLite 配置镜像

默认路径为 `state/db/magpie-router.db`，可用 `MAGPIE_ROUTER_DB` 覆盖；数据库、WAL 和 SHM 不进入 Git。运行 `magpie-router db sync` 更新实时观测并追加期望规范；模型参数与报价由独立的 `magpie-router models sync` 刷新，普通路由同步不会查询模型目录。

| 表 | 当前内容 |
| --- | --- |
| `groups` | 组 ID、显示名、层级、调度、粘性、分类器、公布上下文和意图置信度 |
| `members` | 有序成员引用、当时可用标记及供应商描述 |
| `rules` | 有序规则目标、条件 JSON、`when` 表达式 JSON 和规则推理强度 |
| `observations` | 每次 CLI 观测原文及目录完整性 |
| `desired_routes` | 按时间追加的完整规范 JSON |
| `apply_log` | 每组应用前后的 JSON、成功标记和错误 |
| `models` | 规范模型本身的上下文、最大输出、视觉、推理档位、规格来源和采集时间；`context_tokens`／`max_output_tokens` 是同一规格的数值形式，供阈值查询与排序 |
| `model_scores` | 能力证据：模型、维度（coding/reasoning/vision）、相对基准的倍率、证据摘要、来源与测量日期 |
| `provider_offers` | 供应商路径、关联 `models.model_id`、该路径的规格覆盖值、报价、缓存价、阶梯价、计费分类和同步状态 |
| `maintenance_runs` | 每次长期维护的时间、范围、目录状态、候选数、提案数、结论、证据路径和摘要 |

`groups.layer` 仅在规范包含对应组 ID 时填入 `entry`、`task` 或 `pool`；其他实时组为 `unknown`。该列不表示实时请求一定按期望拓扑工作。`desired_routes` 保留目标，`apply_log` 保留执行结果，不能只凭目标推断已经部署。

能力证据的唯一来源是 `config/scores.json`，`magpie-router models scores` 整体替换 `model_scores`，`magpie-router models tiers` 按倍率阈值换算梯度。倍率由人给出：不同榜单的量表无法直接相除，程序只校验、换算与落库；证据原文保留在 `evidence` 列以便溯源。

`models` 的对象是模型本身，每个规范模型一行；同一模型的不同供应商路径通过 `provider_offers.model_id` 关联，价格与规格差异只写在供应商表，不混入模型表。两表都只保留最新成功值，不追加历史；模型的 `context`／`max output` 是模型自身规格，与路由组的公布上下文分开。容量同时存展示文本（`context`／`max_output`）和 token 数（`*_tokens`）：文本供人阅读，数值供 `WHERE context_tokens >= …` 之类的分级查询，两者都由同一次解析写入，未知值为 `NULL` 而不是 `unknown`。模型规格基准先按已知字段数选择，再比较容量；供应商表把不同于模型基准的规格写入 `*_override` 列。未知报价（`price_known=0`）不等于零价，订阅与额度路径的展示价标为 `reference`，现金成本判断仍以官方账价与套餐规则为准。单项命令或解析失败时保留上次成功值，把该行标为 `stale` 并记录脱敏后的退出码与首行诊断；`catalog_completeness` 记录当次供应商目录是否完整。模型清单截断、行格式无法识别或供应商目录不完整时，缺席的旧报价同样标为 `stale` 并保留，不删除模型或报价；只有能证明清单完整时才删除缺席项。

同步替换当前组、成员和规则，保留历史观测和应用日志；模型与供应商两张表由独立命令刷新，旧的 `model_catalog` 单表在初始化时删除并由刷新重建。旧库在初始化时追加 `intent_sure`、`expressions_json` 和 `use_effort` 列，已有行使用空值，不删除历史记录。`maintenance_runs` 只追加一行摘要；候选明细、额度原文和价格原文留在 `state/evidence/`，不进入数据库。项目只保存配置、模型观测、维护摘要与回滚证据，不保存凭据、配额、原始请求或会话内容。
