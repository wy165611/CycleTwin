# CT-REPAIR-RANK-P0 合成原型：净宽损失对照与行为风险实验排序

本模块是独立的离线合成原型，不读取视频、真实数据或私有资料，不调用 LLM，也不占用远程 GPU。[研究工作台](workbench/README.md)的演示模式调用 `evaluate` 比较两种排序，可调整实验权重。输出仅用于软件演示，不能当作真实路段安全或养护效果证据。预留的 `agent_read_only_view(report)` 仍未接入 Agent。

## 运行

在仓库根目录使用已有 Python 环境（依赖同 `requirements.txt`；不要为本原型安装新环境）：

```sh
.venv/bin/python repair_priority.py examples/repair-priority-synthetic.json
.venv/bin/python repair_priority.py examples/repair-priority-synthetic.json \
  --weight-crossing 0.1 --weight-offset 0.45 --weight-slowdown 0.45
.venv/bin/python -m pytest -q tests/test_repair_priority.py
```

标准输出为单个 UTF-8 JSON 对象；按 `candidate_id` 排序并使用 `sort_keys=True` 输出，重复运行可逐字节比较。输入读取失败或校验失败退出 2，标准错误输出受控错误且不输出部分结果。输入必须是普通本地文件，拒绝末级符号链接。

## 输入边界

单一 JSON 文件，`schema_version` 为字符串 `0.1`，顶层与每个候选都必须显式声明 `source: "synthetic"`。`weights` 必填且为实验输入，非负、有限、总和大于 0；默认不内置权重，CLI 可覆盖单项或全部权重。

每个候选包含 `candidate_id`、`source`、`scenario_id`、`road`、`distresses`、`station_m` 和 `observations`，严格复用既有契约：

- 几何记录复用 `contracts.Road` / `Distress` 与 `require_metric`，拒绝 C 级非米制输入、合成记录冒称 A 级、重复 ID、无效轮廓等。
- 观测复用 `pilot_stats.Observation` 的七个必填字段和严格枚举；每批候选内只允许 `source: "synthetic"`，拒绝 `manual`/`measured`/`scenario` 等非合成来源。
- 未通过格式、范围或契约校验的输入整批拒绝，不进入计算。

## 输出口径

- **① 净宽损失对照排序**：调用 `cross_section.cross_section` 计算单个断面，显示 `max_clear_m`、`loss_m = width - max_clear_m`、`loss_ratio = 1 - max_clear_m / width`；按 `loss_ratio` 降序对照排序。相等值归为同组并列，组内按 `candidate_id` 稳定输出。
- **② 行为风险实验排序**：复用 `pilot_stats.aggregate`，沿用原口径：
  - `offset_m = 0.25`：个体横移绝对值达到 0.25 m 记发生；`offset_m: null` 记未知。
  - `slowdown = 0.15`：骑行个体相对减速 `(上游速度 - 窗口最低速度) / 上游速度` 达到 15% 记发生；已确认由病害引起的停车/推行按 100% 减速计入分子，并在 `speed_counts` 中单列 `stops`、`pushes`、`coded_full_reduction`。
  - `crossing_rate = 0.05`：作为**群体越线发生率**判据，对群体率与敏感性区间比较 `below`/`at_or_above`/`uncertain`，不把 5% 当作个体判据。个体越线只编码 `yes`/`no`/`unknown`。
  - `missing_warn = 0.10`：沿用 `pilot_stats` 的缺失警示，仅提示，不改变分母。
- 每项显示 `numerator`、`no`、`unknown`、`denominator = numerator + no`、`included`、`rate`、`missing_rate`、`lower = numerator / included`、`upper = (numerator + unknown) / included`、权重与 `score_contribution`。有效性分母不含遮挡/不可判定；`lower`/`upper` 是未知全部未发生/全部发生时的极端敏感性区间，不是置信区间。
- 实验评分 `score = Σ normalized_weight_i × rate_i`，各 `score_contribution` 之和等于 `score`；同时输出 `score_sensitivity` 上下界与每项贡献上下界。权重仅作显式可配置实验输入，示例权重与任何数值均不代表科研结论。

## “暂不能排序”与并列

以下任一情况使行为风险排序返回 `status: "hold"`、`label: "暂不能排序"`、`groups: []` 和 `hold_reasons`，不强行排序：

- 候选无观测（`no_observations`）或无纳入观测（`no_included_observations`）；
- 三项全部不可判定（`all_undeterminable`）或权重为正的指标有效分母为 0（`insufficient_evidence_<指标>`）；
- 越线敏感性区间跨越 5% 群体判据（`crossing_rate_sensitivity_straddles_5pct`）；
- 两个候选的评分敏感性区间重叠，且并非双方区间都退化为同一个确定分数，顺序无法稳健区分（`candidate_a/candidate_b:score_sensitivity_interval_overlap`）。

净宽损失相等的候选作为并列组输出；行为风险中仅当双方评分敏感性区间都退化为同一个确定分数时才作为确定并列组输出，同一组共享 `rank`，组内 `candidate_ids` 按字典序稳定排序；点估计相同但任一区间未退化时仍按区间重叠返回“暂不能排序”。并列只表示当前合成输入数值相等，不暗示真实优劣。净宽损失排序与行为风险排序相互独立；行为风险证据不足时仍可查看净宽损失对照，但不可把二者混为同一结论。

## 合成示例与局限

`examples/repair-priority-synthetic.json` 用同批两个显式合成候选展示反转：`synthetic-center` 净宽损失率 0.64 高于 `synthetic-curb` 的 0.28，净宽损失排序把前者排在前面；行为风险实验评分分别为 0.09 与 0.44，行为排序把后者排在前面。该反转、停车/推行计数和权重敏感性均由合成夹具演示，不代表真实路段或科研结果。

未验证真实轨迹、实拍尺度、真实权重、统计显著性、样本量或任何现场排序。该实验与 Agent 的工具调用独立。请勿向该入口提交真实数据、许可材料、密钥、模型权重或索引。
