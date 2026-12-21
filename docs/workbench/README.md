# CycleTwin 系统前端

[返回项目首页](../../README.md) · [系统范围](../../PRODUCT.md) · [界面设计规范](../../DESIGN.md) · [桌面预览](overview.png) · [手机预览](mobile.png)

## 启动

在仓库根目录运行。项目使用 Python 3.12，前端是原生 HTML、CSS 和 ES 模块，无需安装 Node.js、前端打包器或外部字体。

```sh
sh agent/install.sh
sh run.sh --demo
```

打开 [http://127.0.0.1:8765/](http://127.0.0.1:8765/)。首次安装会创建共享 Python 环境。若已使用自己的虚拟环境，可在激活后改用以下命令。

```sh
python -m pip install -r agent/requirements.txt -r requirements-test.txt -r workbench/requirements-video.txt
python -m workbench --demo
```

`--demo` 使用合成示例，不加载 YOLO 或调用远端模型。手动上传视频只做抽帧预览。可用 `--port 8766` 切换端口。关闭进程会清除演示目录和 Agent 内存会话。服务仅监听 IPv4 回环地址，适合单人本机使用。

## 从路段到报告

| 页面 | 操作与数据来源 |
| --- | --- |
| 研究工作台 `/#/overview` | 在页头选中央病害或贴路缘病害。点击或拖动路面，或使用滑杆和方向键选择断面。轴测与俯视共享位置。 |
| 巡检流程 `/#/inspection` | 上传 MP4 或试跑合成视频，查看[逐帧识别与复核](video.md)；[自动勾画非机动车道](lane.md)使用单独的车道分割权重。另可单独运行原合成巡检，或导入 `workflow.py` 的 JSON 输出。区分通过、失败与跳过，逐项给出原因。 |
| 病害档案 `/#/distress` | 按编号或类型查找记录，核对局部坐标、几何表达、深度与尺度，定位最近的已计算断面。 |
| 断面净宽 `/#/sections` | 核对占用、自由总宽、最大连续净宽和损失率，表格保留原断面顺序和重复值。 |
| 骑行统计 `/#/cycling` | 查看纳入条件、越线、横移、减速、未知数、各自的有效分母和敏感性上下界。 |
| 养护排序 `/#/priority` | 仅演示模式可运行。调整越线、横移和减速权重后重新计算，对比净宽损失与行为评分。可恢复示例权重。 |
| Agent 研究助手 `/agent` | 进入后才建立或恢复对话。读取当前已授权的数据集选择，不自动提交问题。从左上角回到此前模块。 |

**建议先核对一组可复算的差异。** 打开 3 m 断面，中央病害把 1.80 m 的自由宽度分成两段，各 0.90 m。切换为贴路缘病害后，自由总宽不变，最大连续净宽增至 1.80 m。对应损失率从 64% 降到 28%。移动到 0 m 或 6 m 处，两种情景均为 2.50 m。

道路图是按路长、路宽归一化的局部坐标示意。演示中每隔 0.1 m 调用 [cross_section.py](../../cross_section.py) 独立计算，表格中仍为原始三个断面。授权文件只使用指定断面，图上点选吸附到最近的已算位置。图形不能证明纵向通行能力或现场安全。

两种演示情景复用同一份 [匿名骑行示例](../../examples/pilot-synthetic.jsonl)。改变病害位置不会改变骑行样本。[养护实验](../repair-priority.md) 另用两组候选的合成观测。排序结果只反映给定样本、判据与实验权重。证据不足时保留暂停排序状态。

## 授权资料与独立服务

去掉 `--demo` 后，按 [Agent 的本地资料说明](../../agent/README.md) 设置 `CT_DATA_ROOT`、`CT_DATASETS` 和必要的 `CT_PARAMS`。资料目录须在仓库外，使用已获授权、已脱敏的文件。每个授权 ID 对应以下可独立缺省的文件。

- `<ID>.road.json` 遵循 [断面输入](../../examples/central.json) 与 [道路契约](../road-contracts.md)。
- `<ID>.pilot.jsonl` 遵循 [观测说明](../pilot-stats.md)。人工记录需明确提供全部四项阈值。

系统模式不配置 `CT_INDEX` 和 `CT_BGE_DIR` 时，使用临时空文献库，可先做道路与骑行分析。空数据、文件缺失和校验失败不会填入演示记录。文献索引、模型、视觉能力和独立 Agent 继续遵循 [原有配置](../../agent/README.md)。只启动 Agent 仍使用 `sh agent/run.sh --demo`。

授权道路和骑行文件沿用每个输入文件 16 MiB 的控制。为限定交互计算量，页面单批道路支持最多 500 个断面、10,000 个顶点，断面数乘顶点数不超过 100,000。超过时可用原始 `sections.py` 分析。工作台不接收任意文件路径、模型地址或命令。

## 巡检与导出

[视频巡检](video.md)使用 PyAV，可选择直接加载 best.pt 或访问独立推理服务。页面按任务关联档案、净宽情景、骑行观测、养护复核、Agent 和报告。

旧版 `workflow.py` 的完整抽帧流程依赖 Linux 的 `renameat2` 和支持 `fd` 协议的 FFmpeg、ffprobe。没有这些依赖时，其他分析仍可使用。可以把已有命令行报告保存至本人控制的私有目录，再在页面中导入。

```sh
python workflow.py --demo > "$REPORT"
```

`REPORT` 需事先设置为新报告的输出路径。导入上限为 1 MiB，只在当前页面解析已知状态、数值和原因，不传回服务。离开页面或刷新前请导出需要的报告。

“导出报告”可下载 JSON 或打开浏览器打印对话框保存为 PDF，包含所选断面、各独立分析摘要和来源标识。导出不包含逐人原始记录、对话、模型密钥或原始视频。报告可能含授权 ID 和文件摘要，请在本地妥善保管。

## 开发与验证

- [workbench/web](../../workbench/web) 提供页面、导航、图形、统计、巡检和导出。页面与 Agent 位于同一源，沿用原有内容安全策略。
- [workbench/api.py](../../workbench/api.py) 列出允许的静态资源和接口。[reports.py](../../workbench/reports.py) 复用仓库计算模块和服务器端只读授权。前端无需另写净宽或排序算法。
- `POST /api/overview` 只接收已授权的 `dataset`。演示专用的 `POST /api/inspection` 仅接收空对象，`POST /api/priority` 接收空对象或包含三项非负权重的 `weights`。接口要求同源 JSON，主体不超过 8192 字节。`POST /api/priority/v0` 单独放宽：主体不超过 2 MiB，所有病害轮廓顶点合计不超过 2000（`MAX_TOTAL_VERTICES`），超过时返回 `hold`，原因为 `vertex_limit_exceeded`，不进入计算。其他路由仍为 8192 字节。
- 浏览器可以并行请求静态文件，Agent 仍顺序处理会话写入。工作台与 Agent 独立运行时使用同一套环境和测试依赖。

新增模块时，先在 `workbench/web/app.js` 的 `routes`、`navigation()` 和 `render()` 中接入路由、导航和视图。新增 ES 模块需加入 `workbench/api.py` 的静态资源表。可沿用 `ui.js` 的图标、空状态、转义与格式化方法。若希望从 Agent 返回新模块，也需更新 `agent/web/app.js` 中 `workbenchSelection()` 的允许列表。数据计算放在 Python 侧，并为缺失值和未授权输入添加回归用例。

在已激活的 Python 环境中运行下列检查。浏览器验收脚本会自行创建临时演示和本机随机端口，退出时关闭。

```sh
python -m pytest -q tests/test_video.py tests/test_workbench.py agent/tests
python -m pip install playwright
python -m playwright install chromium webkit
python -m workbench.check_browser --browser chromium --widths 1440 1280 390 320
python -m workbench.check_browser --browser webkit --widths 1440 390 360
python -m workbench.check_video --browser chromium --widths 1440 390 320
```

已安装 Google Chrome 时也可传 `--browser chrome`。浏览器验收包含情景切换、定位、统计、重算、巡检结果与失败处理、JSON 下载、打印内容、Agent 问答及刷新后返回。演示仅验证软件行为。
