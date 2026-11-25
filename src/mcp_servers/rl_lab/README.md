# rl_lab MCP Server（T8，场景 A）

Gymnasium + MiniGrid + stable-baselines3 强化学习实验执行。

规划工具：

- `validate_experiment_dsl` — 实验方案 DSL 校验
- `run_training_matrix` — 按 环境×算法×奖励变体×种子 矩阵批量训练（向量化）
- `get_run_status` / `get_metrics` / `list_curves` — 进度与产物
- 统一产物 schema：`metrics.json` / `curves.csv` / `figures/` / `logs/` / `config.yaml`

研究问题库见 `evals/researchbench/rl/`。
