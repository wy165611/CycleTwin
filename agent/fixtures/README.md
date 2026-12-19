# 六类合成输入

从仓库根目录运行，目标必须是新目录。脚本不读取 CT_DATA_ROOT、用户数据或索引，勿将其指向实测目录。输出仅供接口测试，全部 source 为 synthetic。使用完毕后按需清理临时目录。

```sh
bundle="$(mktemp -d)/synthetic"
"$CT_VENV/bin/python" -m agent.fixtures.generate "$bundle"
"$CT_VENV/bin/python" sections.py "$bundle/synthetic.road.json"
"$CT_VENV/bin/python" pilot_stats.py "$bundle/synthetic.pilot.jsonl"
```

|文件|含义与限制|
|---|---|
|synthetic.road.json|沿用 examples/central.json 和 sections.Request 0.1，显式标记示例坑槽类型。病害轮廓、道路长度和宽度单位 m，s 顺向、d 向路缘。B 级仅限具名合成情景。|
|track.json|单条手工构造的匀减速直行轨迹。t_s 为相对秒，s_m、d_m 为局部米，纵向速度 m/s、纵向加速度 m/s²。时间严格递增，点在道路内。|
|synthetic.pilot.jsonl|复用 examples/pilot-synthetic.jsonl 五条独立匿名编码。offset_m 单位 m，速度 m/s，双断面用 m 和 s。越线三态，含停车、推行和排除例。由 pilot_stats 校验并聚合，不与 track 按人配对。|
|environment.json|同一道路的路面和光照分类，grade_ratio 为无量纲纵坡比。|
|risk.json|仅引用同情景的轨迹及病害 ID，无风险分数。|
|simulation.json|正步长和时长（秒）、初始速度（m/s）及横向位置（m），无轨迹预测。|

除原有道路和骑行输入外，其余文件仅为合成样本约定，未冻结生产接口。风险与仿真测试只提交 task 对应的白名单意图和授权数据集 ID，接口应返回 not_implemented，未加载参数求解。轨迹来自解析公式，无视频测速、模型推理或实测标定。
