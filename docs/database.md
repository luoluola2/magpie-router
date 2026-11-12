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
| `model_catalog` | 每个当前相关模型路径的规格、报价、计费分类、采集时间和同步状态 |

`groups.layer` 仅在规范包含对应组 ID 时填入 `entry`、`task` 或 `pool`；其他实时组为 `unknown`。该列不表示实时请求一定按期望拓扑工作。`desired_routes` 保留目标，`apply_log` 保留执行结果，不能只凭目标推断已经部署。

`model_catalog` 只保留每个模型路径的最新成功值，不追加历史；模型的 `context`／`max output` 是模型自身规格，与路由组的公布上下文分开。未知报价（`price_known=0`）不等于零价，订阅与额度路径的展示价标为 `reference`，现金成本判断仍以官方账价与套餐规则为准。某次刷新中单个模型命令或解析失败时保留上次成功值，把该行标为 `stale` 并记录失败原因；`catalog_completeness` 记录当次供应商目录是否完整。

同步替换当前组、成员和规则，保留历史观测和应用日志；模型档案由独立命令替换。旧库在初始化时追加 `intent_sure`、`expressions_json` 和 `use_effort` 列，已有行使用空值，不删除历史记录。项目只保存配置、模型观测与回滚证据，不保存凭据、配额、原始请求或会话内容。
