# 车道几何

本文说明 `workbench/video/lane.py` 的 d 轴约定、如何为检测模型标注 `bike_lane` 和 `lane_divider`，以及当前局限。

## 1. d 轴约定

坐标与[数据契约](../road-contracts.md)一致：

- `s` 沿行进方向递增，`s = 0` 为路段起点。
- `d` 从机动车侧边线为 0 起算，向路缘侧递增，单位米。负值位于机动车侧边线之外。

这对应 `contracts.py` 的 `SpatialRecord.axes = "s_forward_d_to_curb"`。非 C 级米制记录只能使用这个轴，`image_xy` 只用于 C 级（非米制）记录。`lane.to_road_frame(points_px, lane)` 输出的 `(s, d)` 就是这个坐标系，`lane` 参数为 `from_detections` 或 `from_manual_lines` 返回的 `LaneGeometry`。

`CrossingBoundary`（`priority_grading_v0.py`）只是文字声明，字段为 `has_crossable_boundary`、`boundary_type` 和 `boundary_description`，不含坐标。机非分界线的位置由 `LaneGeometry.divider_d_m` 给出，与 d 同一坐标系。把它写入 `CrossingBoundary` 目前需要人工完成，代码没有自动映射。

### 无 lane_divider 时的默认方向

仅凭车道面无法判断行进方向和机动车侧，代码采用以下默认：

- 图像上方为行进方向，即 `s` 指向图像上方。
- 机动车侧在行进方向左侧（右侧通行），因此 `d` 指向图像右侧，路缘在右侧。

这个默认只在前视、车道大致竖直向上时与真实方向一致。俯拍视频的路线方向未知，需要按拍摄路线核对。车道接近水平时，“上方”不唯一，微小倾斜会使行进方向在左右之间翻转。手动两线沿用同一默认，因为它没有 divider。

### 有 lane_divider 时

离 divider 中心较近的那条车道边线被视为机动车侧（d = 0）。divider 应贴近机非分界线。`divider_d_m` 为 divider 中心的 d 中位数，单位米。

## 2. 标注与训练

### 类名

`LaneClasses` 默认值为 `lane="bike_lane"`、`divider="lane_divider"`。类名必须与训练权重中的类名完全一致。`projection.py` 调用 `from_detections` 时没有传入 `classes`，因此使用默认值。要改名，可以修改 `LaneClasses` 默认值，或在调用处传入 `classes=LaneClasses(lane=..., divider=...)`。

### 标注方式

使用多边形标注，不用矩形框。

- `bike_lane`：非机动车道的整块面，沿两侧边线标注，不含路缘石和机动车道。车辆压住的部分不要标入，否则会产生缺口。同一条车道应标为一个连续面，被切成多块或中间有洞时，`lane.py` 会 hold。
- `lane_divider`：机非分界线，画成细长多边形，宽度覆盖线条即可。位于机动车侧边线处或紧邻其外侧。

### 训练 YOLO-seg

标签为 Ultralytics 实例分割格式：每个多边形一行，`类别编号 x1 y1 x2 y2 ...`，坐标归一化到 0 到 1。数据配置示例：

```yaml
path: /绝对路径/dataset
train: images/train
val: images/val
names:
  0: bike_lane
  1: lane_divider
```

训练命令（参数按数据量调整）：

```bash
yolo segment train model=<预训练的 *-seg 权重> data=lane.yaml imgsz=640 epochs=100
```

部署时设置 `CT_VIDEO_WEIGHTS`（`.pt` 文件的绝对路径），并可设置 `CT_VIDEO_CONF`（默认 0.25）、`CT_VIDEO_IMGSZ`（默认 640）和 `CT_VIDEO_DEVICE`。工作台从权重读取类别名称，不预设类别表。

### 工作台：用独立的 YOLO 分割权重自动勾画当前帧

适用单类 **bike_lane** 的本地 YOLO11n-seg 权重。车道模型与病害模型是两个文件：只配置车道时不要设置 `CT_VIDEO_WEIGHTS`，视频仍能抽帧。权重必须是自己生成或信任的本地 `.pt`，不接收浏览器路径、模型上传或远程下载。仓库不分发模型或采集影像。

在项目根目录、已激活的 Python 环境中：

```sh
python -m pip install -r agent/requirements.txt -r workbench/requirements-yolo.txt
export CT_LANE_WEIGHTS="/绝对路径/weights/best.pt"
python -m workbench --port 8765
```

打开 `http://127.0.0.1:8765/#/inspection`，**不要加 --demo**。上传 MP4 → 选抽样帧 → **自动勾画本帧** → 查看候选 → 选择目标车道，点顶点再点画面调整，也可输入坐标、插入或删除顶点 → **确认本帧轮廓**。同一帧同时保留一条已确认的目标车道，不自动把相邻车道合并。用“放弃候选”放弃草稿，或用“撤销本帧已确认轮廓”恢复此前输入。未配置、无有效轮廓或推理失败时，可直接手工画边线。手工边线优先于已确认的车道面。

- 只在用户点击时加载独立 CPU 模型（输入 640，置信度下限 0.25）。视频端只保存缩小后的预览帧；按预览帧推理后分别按宽、高映射回原始帧像素坐标。简化后的轮廓是可编辑估计而非真值，遮挡、影像缩小或跨路段会影响效果。
- 黄色表示**待确认**，不会进入病害列表、道路几何或评级；绿色表示**已确认**。换帧丢弃草稿，已确认结果按帧保存到该任务。视频服务关闭后临时任务会清除；先用工作台的“导出 → JSON”保存 `video.frames[].reviewed_outline`（轮廓、是否编辑、候选原置信度、权重校验值、像素面积和画面占比）。
- 面积占比 = 选中多边形的像素面积 / 全帧像素面积，不是平方米或净宽。只有既有 GSD/参考帧条件满足时，已确认轮廓才可供原几何流程使用。不要求有病害模型或 SRT 才能勾画。此功能不改变既有 GSD、净宽门槛或养护融合规则。

## 3. 计算方法与状态

`from_detections`：

1. `bike_lane` 轮廓取并集，保留面积最大的一块。
2. 在多边形内部采样，用 PCA 求主轴。主轴方向按“图像上方优先”取向，并由 divider 决定 d 的正向。
3. 沿主轴等距取 25 条横断面，两端各去掉 5%。每条断面与多边形相交的长度乘以 GSD，得到该处宽度。
4. `width_m` 为宽度中位数，`width_spread_m` 为 p90 − p10，`length_m` 为多边形沿主轴的范围。

`from_manual_lines`：两条折线分别为两侧边线。轴取两线方向的平分线，在每条断面上量两线的法向距离，乘以 GSD 后取中位数。`length_m` 取两线的重叠段，不提供 `divider_d_m`。

误差：`error_m = sqrt(width_spread_m² + (2 px · GSD · √2)²)`。边缘定位每侧按 ±2 px 计，两侧合成时乘 √2。

| 状态 | 触发条件 | reasons |
|---|---|---|
| unavailable | 没有 bike_lane 检测 | `lane_not_detected` |
| unavailable | bike_lane 只有框，没有轮廓 | `lane_contour_missing` |
| unavailable | 轮廓无效或面过小 | `lane_geometry_invalid`、`lane_too_small` |
| hold | 第二块面积 ≥ 总面积的 5% | `lane_fragmented` |
| hold | 面内有洞，或某条断面被切成多段 | `lane_occluded` |
| hold | (p90 − p10) / 中位数 > 0.15 | `width_spread_high` |
| hold | 长轴与短轴标准差之比 < 2 | `lane_not_elongated` |
| hold | 手动两线不重叠或交叉 | `lines_not_overlapping`、`lines_cross` |

hold 时仍返回数值便于查看，但 `projection.py` 只在 `ok` 时使用几何。

非法输入（GSD 非正或非有限、手动折线不单调）抛出 `ValueError`。`projection.py` 会把它转换为 hold。

手动两线的入口是工作台的 `lane` 操作，参数为帧号和两条折线的像素端点。

## 4. 局限

- **GSD 假设平面正射**：GSD 来自 `gsd.py` 的单帧俯拍公式，依赖 SRT 中的相对高度，文件中标注为 relative altitude，不是地面高度。`error_m` 只含边缘定位误差，没有包含高度误差和 GSD 本身的误差。需要时由调用方把 `gsd.py` 的 `altitude_error_m` 合并进去。
- **透视**：远近宽度不同，会触发 `width_spread_high` 并 hold。代码不做透视校正。
- **遮挡**：只能识别面内的洞和被切断的断面。车辆压在边缘只会表现为缺口，并体现在宽度波动中。`lane.py` 不读取其他类的检测来判断遮挡。
- **阈值未标定**：0.15、5%、标准差比 2、±2 px 和 25 条断面都是经验值，尚未在真实视频上验证。
- **方向依赖拍摄条件**：没有 divider 时，d 的正负由默认约定决定，见第 1 节。
- **只看单帧**：车道几何只用一帧，不推断整条航线的线形和断面变化。

### 可选：本地网页验收

仅在自己的机器上运行，使用可信权重和第一帧含清晰完整车道的短 MP4，不会提交影像。另安装 `playwright`；机器有 Chrome 时：

```sh
python -m workbench.check_outline --weights /绝对路径/best.pt --video /绝对路径/测试短片.mp4 --channel chrome
```

该检查使用临时工作台，从上传、模型推理、修改候选到确认、刷新、撤销和手工入口。通过仅证明链路正常，不是分割精度或跨路段验证。
