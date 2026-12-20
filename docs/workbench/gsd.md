# GSD 与车道假设

本文说明 `workbench/video/gsd.py` 的计算方式、车道误差合成和 `assumptions` 字段。
代码是准绳。文档与代码不一致时，以代码行为为准。

## 单帧 GSD

- 公式：`GSD = 2·H·tan(HFOV/2) / (width_px·dzoom)`，单位 m/px（`nadir_gsd`）。
- `H` 是 SRT 中的相对高度（rel_alt）。它不是路面离地高，本模块不估计深度，也不验证精度。
- HFOV 取 DJI Flip 名义值 69.7265°，未标定。
- 只使用与帧时间最近、且在 500 ms 容差内的 SRT 记录（cue）。
- 无单位的 rel_alt 按米处理，并在该帧的 `warnings` 中标记 `rel_alt_unit_assumed_m`。
- 缺少 dzoom 时取 1.0，并标记 `dzoom_missing_default_1`。

## 高度误差

- 未提供 `altitude_error_m` 时取占位值 1.0 m，`altitude_error_status` 为 `待实测标定`。提供时为 `supplied`。
- 尺度误差界按 1 px 长度计，两端各计 `EDGE_PX`（2 px）：`scale.error_bound_m = GSD · (2·EDGE_PX + altitude_error_m / H)`。
- 病害长度误差界同理：`long_error_bound_m = GSD · (2·EDGE_PX + L_px · altitude_error_m / H)`，`L_px` 为病害长边的像素数。

## 车道误差

`lane.error_m` 是路宽的最坏情况误差界（`measure_lane`）。三项线性相加，每个误差源只计一次：

1. 边缘项：`2 · EDGE_PX · GSD`，两侧各 `EDGE_PX` px。
2. 宽度离散项：`width_spread_m`，即 lane.py 给出的截面宽度 p90 − p10。
3. 宽度高度项：`width_m · altitude_error_m / H`。

`lane.py` 的 `error_m` 把边缘项与离散项按平方和合并，gsd.py 不使用它。`scale.error_bound_m` 不计入车道误差：它的边缘项和高度项分别与第 1 项、第 3 项重复。

### 数值例

H = 30 m，W = 3840 px，HFOV = 69.7265°（DJI Flip 标称，未标定），dzoom = 1，`altitude_error_m` = 1.0 m（占位值）。

- GSD = 2 · 30 · tan(34.86325°) / 3840 = 0.0108853 m/px
- 2.0 m 路宽 = 183.7 px。矩形车道的离散项为 0。
- 边缘项 = 4 · 0.0108853 = 0.043541 m
- 高度项 = 2.0 · 1.0 / 30 = 0.066667 m
- `lane.error_m` = 0.043541 + 0 + 0.066667 = 0.110208 m

## assumptions 字段

每次车道计算都返回 `assumptions`，字段如下（`lane_assumptions`）：

- `configurable`：恒为 `true`。`travel_direction` 与 `traffic` 可经 `lane_settings` 覆盖，API 字段见 `jobs.py` 的 `LANE_KEYS`。返回的是本次实际使用的值。
- `travel_direction`：`travel_up`（默认）、`travel_down`、`travel_right`、`travel_left`。
- `traffic`：`right_hand`（默认）或 `left_hand`。
- `motor_side`：机动车侧所在的图像一侧。
  - 有分隔线（检测到的 `lane_divider`，或手动线的 `divider_px`）时为 `lane_divider`，由分隔线决定机动车侧。
  - 否则由 `travel_direction` 与 `traffic` 推出，取值为 `image_up`、`image_down`、`image_left` 或 `image_right`。
  - 默认 `travel_up` 加 `right_hand` 时为 `image_left`。

`divider_type` 是车道设置，不在 `assumptions` 中。它在 `lane` 结果的 `divider_type` 字段返回。

## 手工车道

- `POST /api/video/lane` 带 `id`、`frame`、`line_a_px`、`line_b_px` 时，结果替换之前的手工车道，无论之前的状态是否为 `ok`。
- `POST /api/video/lane` 带 `{"id": ..., "clear": true}` 时清除手工车道，回到模型检测的车道。无模型车道时 `lane.status` 为 `unavailable`。
- `lane.source` 为 `manual`（手工车道）或 `model`（模型检测）。前端仅在 `manual` 时显示“清除手工车道”。
