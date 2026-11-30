# 任务层可同层互引，Jev 仍是特例

2026-11-30 曾尝试把总路由的意图判断下沉为独立任务 `group/task-intent`，并为其建立资源池 `group/pool-intent`（成员 `group/model-jev`）。`route apply` 被 magpie 拒绝：

```
模型聚合 · Jev holds decision models, which answer System One, not a conversation:
it can be pool-intent's classifier, not one of its models
```

结论：Jev 聚合组只能当分类器，不能当普通资源池成员。因此放弃意图判断任务与资源池，回到 `entry-work → task-* → pool-* → 模型层`；总入口仍直接持有 12 条意图规则，分类器直接写 `typesafe/jev-latest`。Jev 维持特例：聚合组不进入四层规范，需要时由分类器直接引用官方供应商路径。

同时保留本轮唯一的规范放宽：**任务层内的任务可以按意图互相引用**。依据是用户要的互联网式分层——上层路由相邻下层，同层成员之间可通信。落点：

- `spec.py` 的任务层成员校验允许引用同层任务，其他层仍只允许相邻下层；
- `compare.py` 的拓扑检查对任务→任务放行；
- 资源池归属统计只登记真正指向 `pool` 的引用，避免同层任务被当成资源池。

限制：同层互引仍不得形成环（`application_order` 检测），任务组仍须以 Fallback、应急池结尾。当前没有任务组实际使用该引用，先记录能力，不预先造组。

回滚：删除 `spec.py` / `compare.py` 中的同层放行分支即可，规范与线上无需改动。
