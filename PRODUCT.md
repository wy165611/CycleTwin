# CycleTwin
<!-- impeccable:product-schema 1 -->

## Platform
web

## Users
面向使用 CycleTwin 检查非机动车道病害与骑行观测的研究人员。

## Product Purpose
提供一个统一的操作入口。研究人员可以先核对巡检、病害记录、断面净宽与匿名观测，再比较合成候选的养护实验排序。需要检索资料或提问时，主动进入 Agent。

## Operating Context
单人使用的本地 Web 服务。演示基于仓库的 `examples/` 目录，实际工作只读取操作者明确授权的数据。既有命令行流程和独立研究助手均可继续使用。

## Capabilities and Constraints
- 同一路段的独立断面可以切换查看。尺度等级、数据来源、不可判定和已跳过的步骤必须可见。
- 观测采用各项独立的有效分母，保留未知数量和敏感性上下界。
- 养护排序只接受合成实验。静态几何和演示数据都不能证明现场安全或研究效果。
- 未配置资料和失败步骤各自显示，不能用示例自动补齐。
- 本地路径、模型凭据、原始影像和个人记录均不进入仓库。

## Evidence on Hand
`sections.py`、`pilot_stats.py`、`repair_priority.py` 与 `workflow.py` 提供计算口径。`agent/` 提供独立的检索和问答界面，`examples/` 提供合成情景与匿名样本。
