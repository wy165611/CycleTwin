# 直线路段与病害输入草案 0.1

用 Python 3.12 执行 `python -m pip install -r requirements-test.txt` 和 `pytest -q`。运行依赖见 requirements.txt。入口为 contracts.py 的 Road、Distress 和 require_metric。可复用的合成示例见 [test_contracts.py](../tests/test_contracts.py)。

## 输入约定

- 每条记录显式给出 schema_version（字符串 0.1）、road_id、frame_id、来源类别与 source_id。ID 由提供方持久分配。同一 frame_id 指同一原点和方向，米制原点在路段起点机动车侧。s 沿行进方向递增，d 从机动车侧 0 向路缘侧 width 递增。允许负 d 和跨边界轮廓，后续另行裁剪。本版仅表达等宽直线，width 和 length 必须为有限正数，使用 scale.unit。
- 来源区分实测、人工标注、推断、合成、情景和未知。source_id 关联原始输入清单，source_sha256 可记录原件摘要。calibration_id 关联尺度依据、原坐标、控制点和变换版本。ID、摘要及证据内容的真实性需在数据交接时独立核对。
- 每个 distress_id 对应一个轮廓或一个 bbox_proxy。轮廓为有序坐标对，可省略闭合末点。Shapely 只检查单环多边形有效性与非退化。框按两轴的最小值、最大值排列，仅作近似包络，不代表真实占用或不可跨越。kind 未知用 null。depth_m 缺省为 null，实测零须与未知区分，填值须另附深度量测引用，不从单目图推算。

## 使用边界

先用 model_validate 或 model_validate_json 读取记录。未来每次米制操作前须调用 `require_metric(road, tuple(distresses), scenario_id=...)`。该函数检查道路与坐标系关联、批内 ID 重复和以下用途限制，拒绝时抛出 ValueError。入库校验本身不授予计算权限。

| 尺度 | 表达及用途 |
|---|---|
| A | 米、尺度依据、标定 ID、误差界（m）及独立验证通过记录。只在实测或人工标注且非框时允许省略情景 ID。推断即使基于 A 级标定也限具名情景。 |
| B | 米、尺度假设、标定 ID 和误差界（m）均必填。道路或任一病害为 B 时须提供非空情景 ID。合成与情景数据可用 B 声明假设，禁止声称 A。 |
| C | 只存像素或无量纲，可用原图 xy。未知来源仅允许此级。任何情景均不得进入米制操作。 |

这些是工程校验。误差界、独立验证是否合格、轮廓是否可信、情景假设及适用阈值均需数据与人工审查。本次未冻结科研参数，未实现净宽、接触或仿真。测试中的量测声明均由合成占位记录模拟。
