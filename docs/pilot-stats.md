# 匿名观测的离线统计

在仓库根目录按 README 安装依赖。以下两条命令等价，仅用于复现[合成示例](../examples/pilot-synthetic.jsonl)。示例参数不代表行业标准或实测结论。

```sh
.venv/bin/python pilot_stats.py examples/pilot-synthetic.jsonl
.venv/bin/python pilot_stats.py examples/pilot-synthetic.jsonl \
  --offset-m 0.25 --slowdown 0.15 --crossing-rate 0.05 --missing-warn 0.10
```

## 输入

本地 UTF-8 JSON Lines 文件，每行一名匿名观测对象，七个键均必填。操作者在上游流程中按事先确定的区间和口径，整理同一人进入影响区前的自由流、位置及速度基线，以及病害窗口内的偏移、最低速度和越线编码。先处理遮挡、重复观测及其他干扰。无病害对照可分文件单独汇总，不能与病害窗口混作同一分母。脚本不推断窗口、身份、病害原因或轨迹，不从 2 FPS 巡检图测速。

| 字段 | 取值与单位 |
|---|---|
| source | synthetic 或 manual，同一文件禁止混合。人工输入必须显式提供四个参数。 |
| upstream_free | yes 纳入，no 计入 excluded_nonfree，unknown 单列为 unknown_free_flow。后两者均不进指标分母。仅按上游状态筛选。 |
| offset_m | 同一人相对上游基线的窗口横移，单位 m。可给绝对量或带符号值，取绝对值。遮挡或无法判断填 null。 |
| crossing | yes 确认越线，no 确认未越线，unknown 不可判定。不得由横移或其他字段代填。 |
| response | riding 用速度值计算。distress_stop、distress_push、distress_stop_and_push 分别表示已确认由病害引起的停车、推行或二者，均按 100% 减速编码，基线或最低速度可为 null。unknown 表示减速反应不可判定，包括无法确认停车或推行原因。 |
| upstream | 单人上游速度输入，缺失填 null。逐帧法为 `{"method":"frames","speeds_mps":[3,4,7]}`，取非空、非负 m/s 序列的中位数，偶数项取中间两值均值。双断面法为 `{"method":"gates","distance_m":8,"elapsed_s":2}`，正距离 m 除以正时间差 s，得到区间均速 m/s。每人只选一种方法。 |
| min_speed_mps | 病害窗口最低速度，非负 m/s，无法判断填 null。已确认的停车或推行优先使用上述编码，不把推行速度观测为零。 |

横移绝对值达到 offset-m 即记发生。骑行减速按 (上游速度 − 窗口最低速度) / 上游速度计算，达到 slowdown 即记发生。正常加速产生负值，计为确认未减速。缺任一速度或上游中位数为零时减速不可判定，零基线另计数并警告。单项缺失不影响其他项。speed_counts 中 frames、gates 仅统计真正使用该算法的纳入人数。stops、pushes 可重叠，coded_full_reduction 每人只计一次。

## 输出与异常

标准输出为单个 JSON，记录来源、参数、筛选计数和各指标的独立统计。每个指标中 yes、no、unknown 的和等于纳入总数 N。比率以 0–1 输出。

- denominator = yes + no，rate = yes / denominator。无可判定对象时主率为 null。
- missing_rate = unknown / N。仅在严格超过 missing-warn 时置 missing_warning，不改分母或记录。
- lower = yes / N，upper = (yes + unknown) / N。它们对应全部未知均未发生和全部未知均发生两种极端情况，并非置信区间。N 大于零但全部缺失时为 [0, 1]。N 为零时率、上下界、警示和阈值比较均为 null。
- 仅对越线群体率比较 crossing-rate。下界达到阈值记 at_or_above，上界严格小于阈值记 below，其他情况记 uncertain。合成回归中 50 人、2 次越线、5 条未知，主率为 2/45，缺失率为 10%，上下界为 4% 和 14%，不能确定是否达到 5%。

退出 0 表示汇总完成，仍需检查 warnings 和各项 missing_warning。空文件返回零纳入和未知来源。参数须有限且为正，比例不超过 1。非法数值、混用方法、未知枚举、漏填键、重复键、额外字段、空白行或读入失败均拒绝整批，退出 2，标准错误提供提示，不输出部分结果。仅支持 Linux 常规文件，拒绝末级符号链接。输入请保留在私有目录。
