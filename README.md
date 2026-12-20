# CycleTwin · 非机动车道研究工作台

首页展示路段、病害、断面净宽和骑行指标。左侧可进入巡检、病害档案、专项分析或 **Agent 研究助手**，手机上从顶部打开导航。Agent 只在进入后建立对话，不参与工作台的指标计算。

![CycleTwin 研究工作台，仓库合成示例](docs/workbench/overview.png)

## 启动整个系统

在仓库根目录使用 Python 3.12 和现代浏览器。首次运行安装共享依赖，已有对应环境时可直接执行第二行。

```sh
sh agent/install.sh
sh run.sh --demo
```

打开 [本机工作台](http://127.0.0.1:8765/)。演示使用仓库合成数据，无需 GPU、模型密钥或真实资料。切换“中央病害”和“贴路缘病害”，在 3 m 处比较最大连续净宽 0.90 m 和 1.80 m。进入 [Agent](http://127.0.0.1:8765/agent) 后可从左上角返回。

已激活其他 Python 环境时，可安装 `python -m pip install -r agent/requirements.txt -r workbench/requirements-video.txt`，然后运行 `python -m workbench --demo`。服务仅监听本机回环地址。端口占用时加 `--port 8766`，按 Ctrl+C 退出。

[模块、数据接入、导出与验证说明](docs/workbench/README.md) · [手机界面](docs/workbench/mobile.png) · [独立 Agent 和模型配置](agent/README.md) · [养护排序实验](docs/repair-priority.md)

## 视频上传与病害识别

从 **巡检流程** 选择 MP4。演示模式下点“试跑合成视频”，可以直接查看逐帧标记，复核病害候选，核对断面图、养护清单和 Agent 的联动。无模型时上传自己的视频只会抽帧。

训练完成后，可在工作台加载可信的 Ultralytics YOLO 检测或分割权重。下例使用上面的共享环境，在本地资料模式启动。

```sh
export CT_VENV="${CT_VENV:-$HOME/.local/share/cycletwin-agent/venv}"
"$CT_VENV/bin/python" -m pip install -r workbench/requirements-yolo.txt
CT_VIDEO_WEIGHTS='/absolute/path/to/best.pt' sh run.sh
```

也可把推理服务独立放在 DSW。详见[两种部署方式、标定和导出说明](docs/workbench/video.md)。像素检测不会自动变成米制宽度。净宽需单帧平面标定，骑行统计要关联独立观测。关闭服务前请导出需要保留的结果。

## P0 本地工作流

Linux、Python 3.12，使用支持 fd 协议的 FFmpeg 和 ffprobe（已测 7.1.5）。在仓库根目录创建环境后，用一条命令运行合成演示。

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements-test.txt
.venv/bin/python workflow.py --demo
```

演示在临时目录生成 2 秒合成视频，探测后按 2 FPS 导出 4 张图，配上合成矩形框检查格式，同时预检合成字幕和日志占位文件。报告另列两组独立的合成净宽示例。退出时清理临时文件。演示不接收操作员资料，不能验证真实检测或飞行数据。

## 本地资料调用示例

将下列环境变量设置为本人获准使用的本地路径及实际类别数。仅在视频来源已确认为实拍时使用 real，其他选项为 synthetic 或 unknown。

```sh
.venv/bin/python workflow.py --mp4 "$VIDEO" --source real --frames "$NEW_DIR" \
  --dataset "$DATA_ROOT" --classes "$CLASS_COUNT" --srt "$SRT" --log "$LOG"
```

- 可只选部分步骤。视频需同时指定 --mp4 和 --source。省略 --frames 时只探测。抽帧目录必须是已有父目录下的新目录。--dataset 和 --classes 一起使用，检查已有 images/、labels/，不会给新抽帧自动标注。SRT 和日志均可省略。
- 另加 --geometry-demo 才会附带标为 synthetic 的独立净宽示例，它不使用操作员素材，不填补缺失输入。保留各单模块入口，查看具体标注问题可单独运行 label_audit.py。
- 标准输出为 JSON。steps 中 passed 表示该项检查通过，skipped 表示未请求、缺少可选资料或前置失败，failed 表示执行失败或检查发现问题。任一步失败退出 1，其他独立项仍会运行。参数错误退出 2。无失败退出 0，全跳过时总状态为 skipped。已成功导出的帧不会因其他检查失败而删除。报告含视频摘要，请本地保管。

## 匿名试点统计（离线准备）

```sh
.venv/bin/python pilot_stats.py examples/pilot-synthetic.jsonl
```

[字段、单位和分母说明](docs/pilot-stats.md)。每人一行，先按上游自由流纳入，再分别统计横移、减速、越线。只处理预先编码的观测，不读取视频或从巡检图片测速。示例和默认参数仅用于合成回归。

## 单模块复跑

在仓库根目录用 Python 3.12 运行。以下两个示例均为合成情景，仅计算等宽直线路段上独立断面的几何净宽。

```sh
.venv/bin/python sections.py examples/central.json
.venv/bin/python sections.py examples/curb.json
.venv/bin/pytest -q
```

## JSON 输入和结果

以 [中央](examples/central.json) 或 [贴路缘](examples/curb.json) 为模板。输入 UTF-8 JSON 对象，版本 schema_version 为字符串 0.1。road 和 distresses 使用[道路与病害契约](docs/road-contracts.md)，无病害显式写空数组。stations_m 为非空数值数组，每个 s 在 0 至道路长度之间，含端点，保留顺序和重复值。B 级、推断或框代理须给出 scenario_id，C 级拒绝。示例中的误差界是合成占位值。

成功退出 0，标准输出为单个 JSON 对象。road、distresses 和 scenario_id 是整批共享的来源与情景信息，distresses 列出全部输入。sections 按请求顺序给出 s_m、自由总宽 total_free_m、最大连续净宽 max_clear_m 和损失率 loss_ratio。长度单位为米，损失率按 1 − 最大连续净宽 / 道宽计算。保留浮点精度，展示时可舍入。重复运行同一环境与输入可逐字节比较。文件读取、格式或用途校验失败退出 2，错误写入标准错误流，整批不输出结果。

| 合成示例，s = 3 m | 自由总宽（m） | 最大连续净宽（m） | 损失率 |
|---|---:|---:|---:|
| 中央 | 1.8 | 0.9 | 0.64 |
| 贴路缘 | 1.8 | 1.8 | 0.28 |

两例在 0 m 和 6 m 处均有 2.5 m 净宽。入口逐点调用[单断面模块](docs/cross-section.md)，不扣车宽或缓冲，不插值。断面列表不能证明纵向可达性、实际阻断、骑行反应或安全改善。

## P0 巡检视频本地盘点与抽帧

[巡检 CLI 使用说明](docs/inspection.md)提供单个 MP4 的只读盘点和 2 FPS 抽帧命令。需要 Linux、ffprobe 和 ffmpeg。仅用临时合成视频验证，未测试 DJI 实拍素材。输出不用于运动学分析。

## P0 人工矩形框标注检查

[只读 YOLO 检查入口](docs/label-audit.md)按镜像相对路径配对图像与标签。运行前须提供实际类别数量，程序不会猜测类别、修改文件或拆分数据集。

## P0 飞行资料预检

[本地 SRT 与飞行日志预检](docs/flight-preflight.md)检查字幕结构与明示单位。MP4 和日志仅查存在性，缺失可正常记录。未验证 DJI Flip 实拍格式。

## G0 状态 · 待审核

| 维度 | 可复核证据 | 尚待确认 |
|---|---|---|
| 软件 | 本页命令可复跑数据契约、断面回归与 CLI 测试 | 由人类审查解析基准、容差、版本和保护机制。当前回归测试尚未作为黄金测试冻结。 |
| 科研 | [定向证据与预登记清单](docs/p0-02.md)已整理。试点判据与统计口径已获教师认可。 | 由项目方私下留存对应版本与日期。软件演示未完成正式研究验证。 |
| 试点与许可 | 试点许可已确认。 | 现场材料、独立尺度参照与元数据仍须核验，许可记录不入库。 |
| 学校日期 | 中期、结题日期待定。 | 确定后更新日程，不阻塞当前工程任务。 |

软件测试通过不能替代科研和许可审查。G0 尚未判定通过，未启动 P1。请勿向公开仓库提交原片、坐标、个人信息或许可文件。

## P0-01 只读盘点（历史入口）

在解压目录内执行。Linux、Python 3.12.14 实测。入口仅用标准库，测试环境单独安装。

```sh
python -m venv .venv
.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements-test.txt
.venv/bin/python inventory.py
.venv/bin/python -m pytest -q -ra
```

默认从当前目录的 assets 读取，也可传 --root 指向已有、可信的本地目录。无需移动、上传或新建研究数据。只检查 根目录/{real,synthetic,unknown}/类别/ 下直接存放的常规文件，按扩展名计数。类别见 inventory.py 的 CATEGORIES。来源由目录声明，不验证真实性，无法确定应归 unknown。未按此结构存放、嵌套文件和文件链接不计。脚本不打开内容、不加载权重、不输出路径或配置值。

missing 表示目录未见，0 表示目录存在但无匹配文件。目录链接或非目录返回 invalid_or_link，访问失败返回 unreadable，二者退出 1。正常完成含缺失退出 0，仅表示检查完成。工具字段仅表示 PATH 可见。

## 2026-12-14 UTC 交接与变更清单

全部为新增文件。inventory.py 是入口，tests/test_inventory.py 使用临时占位文件，requirements-test.txt 固定 pytest，.gitignore 排除常见本地产物。本 README 说明复核步骤，inventory.md 记录盘点与教师待确认项，preflight.txt 是初始化前 工作区 实测，verification.txt 是工程内安装、依赖版本、入口与测试输出（公开版已移除内部目录信息）。pip 禁用不可写缓存，安装成功。虚拟环境及缓存不入包。

- 已实现并运行：本地只读盘点。pytest 通过 3，失败 0，跳过 0。
- 仅临时文件验证：缺失不创建、来源隔离、拒绝目录链接。无科研合成预实验或独立实测验证。
- 未实现：采集处理、训练、几何、仿真、接口和后续任务。黄金测试及 CI 未配置、未保护、未运行。
- 外部缺口：原始资产、许可、排期与教师审查。P0-01 止于交接，不能据此认定 P0 或 G1-H 通过。
