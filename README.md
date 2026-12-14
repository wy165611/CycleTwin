# CycleTwin · P0 静态几何

在仓库根目录用 Python 3.12 运行。以下两个示例均为合成情景，仅计算等宽直线路段上独立断面的几何净宽。

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements-test.txt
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
| 科研 | [定向证据与预登记清单](docs/p0-02.md)已整理。当前示例仅为合成输入 | 教师确认基线、对照与恢复区间、纳排分母、标注复核、误差上限、行为阈值、区间算法和转向规则，记录签核版本与日期。 |
| 试点与许可 | [资产盘点](inventory.md)列有缺口，未核实实测材料和许可 | 用户私下确认主备点、机位、独立尺度参照、原始视频与元数据可得性。核实场地、拍摄、适用飞行许可、学校伦理或豁免、告知同意、访问与留存期限。 |
| 学校日期 | 未收到可核日程 | 用户与教师提供中期、结题、投稿及任务截止日期，确认可用工时、设备和复核人。 |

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
