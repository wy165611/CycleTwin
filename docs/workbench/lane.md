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

### 当前集成的缺口

工作台只加载一个权重，而且不按标签过滤。`media.py` 把所有检测交给 `Candidates`，因此车道类会出现在病害候选和导出记录中。`projection.py` 的 `_scenario` 也会把 `live` 中的全部检测当作病害（`cls-<class_id>`）送入道路坐标，车道面会被计入病害。在按标签过滤补上之前，车道类和病害类放在同一权重里会污染现场统计。这个问题不在 `lane.py` 内，本次没有修改。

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
