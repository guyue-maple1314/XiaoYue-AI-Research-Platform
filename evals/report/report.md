# ResearchBench-Embodied 评测与消融报告（T18）

生成时间：2026-10-24 18:24　样本：8 例（2 题 × 4 配置）

## 指标定义（全部可由原始日志重算）
- **完成率**：`phase == completed` 且无异常。
- **结论一致率**：报告结论与统计判定一致（支持→正文含「支持」且无否定；未支持→正文含「未支持/不支持」类表述）。
- **引用覆盖率**：关键结论句带可解析 evidence 引用的比例（`reporting.audit`）。
- **工具调用/错误**：事件总线 `tool_call` 与 `error` 计数。
- **token**：评测窗口内网关账本增量（`call_ledger.id > 起始 id`）。注意：相同提示词会命中网关缓存，后跑的配置 token 偏低，跨配置对比仅作参考（见缓存列）。
- **HITL**：自动模式下为 0（人工审批次数在 `approval_request` 事件中统计）。

## 消融对比

| 配置 | 样本 | 完成率 | 结论一致率 | 引用覆盖率 | 平均活跃角色 | run 成功率 | 平均 token | 平均耗时(s) |
|---|---|---|---|---|---|---|---|---|
| full | 2 | 100% | 100% | 91% | 7.0 | 100% | 52619 | 416 |
| single_agent | 2 | 100% | 100% | 95% | 1.0 | 100% | 33348 | 124 |
| no_memory | 2 | 100% | 100% | 95% | 7.0 | 100% | 38842 | 308 |
| no_review | 2 | 100% | 100% | 96% | 6.0 | 100% | 38524 | 326 |

## 逐题结果

| 题号 | 配置 | 尝试 | 完成 | 统计判定 | 结论一致 | 引用 | runs | 角色 | token | 耗时(s) |
|---|---|---|---|---|---|---|---|---|---|---|
| Q01 | full | 1 | ✓ | 未支持 | 100% | 91% | 24/24 | 7 | 46829 | 411.4 |
| Q01 | no_memory | 1 | ✓ | 未支持 | 100% | 90% | 8/8 | 7 | 24052 | 220.8 |
| Q01 | no_review | 1 | ✓ | 未支持 | 100% | 100% | 6/6 | 6 | 33633 | 284.2 |
| Q01 | single_agent | 3 | ✓ | 未支持 | 100% | 100% | 12/12 | 1 | 33960 | 64.5 |
| Q08 | full | 1 | ✓ | 未支持 | 100% | 92% | 12/12 | 7 | 58409 | 419.7 |
| Q08 | no_memory | 1 | ✓ | 未支持 | 100% | 100% | 12/12 | 7 | 53632 | 394.9 |
| Q08 | no_review | 1 | ✓ | 未支持 | 100% | 92% | 6/6 | 6 | 43415 | 368.7 |
| Q08 | single_agent | 3 | ✓ | 未支持 | 100% | 90% | 12/12 | 1 | 32736 | 183.8 |

## 对比图表
![chart_completion.png](chart_completion.png)
![chart_consistency.png](chart_consistency.png)
![chart_citation.png](chart_citation.png)
![chart_tokens.png](chart_tokens.png)

## 历史失败尝试（已被后续成功重跑取代，保留为鲁棒性证据）
- Q01/single_agent（129.6s）：ValidationError: 1 validation error for ExperimentDSL
statistical_tests.0
  Input should be 't_test', 'mannwhitneyu', 'wilcoxon', 'bootstrap', 'permutation', 'c
- Q08/single_agent（153.8s）：ValidationError: 1 validation error for ExperimentDSL
statistical_tests.0
  Input should be 't_test', 'mannwhitneyu', 'wilcoxon', 'bootstrap', 'permutation', 'c