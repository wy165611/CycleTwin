# 本地巡检 MP4 盘点与 2 FPS 抽帧

仅处理一份本地普通 MP4 文件。仅在 Linux 上验证，使用 Python 3.12、FFmpeg 和 ffprobe 7.1.5，需支持可寻址的 fd 协议、MOV 解封装和 JPEG 编码。导出还需系统和目标文件系统支持 renameat2 的 RENAME_NOREPLACE。缺少这些能力时停止，不降级为覆盖式写入。

在仓库根目录执行。把示例路径换成本地获准处理的素材与私有输出位置。输出父目录必须已存在，末级目录必须不存在。请把原片、抽帧和清单保存在公开仓库之外。

```sh
python inspection.py --input /private/clip.MP4 --source unknown --probe-only
python inspection.py --input /private/clip.MP4 --source unknown --output /private/clip-frames
```

- 显式声明来源 real、synthetic 或 unknown。程序不验证拍摄设备、授权或真实性。只读盘点输出 JSON，不落盘。两种模式均计算完整原文件 SHA-256，选择首个非封面视频流。记录原始像素宽高、流索引、平均帧率和 r_frame_rate 原始有理数字符串。时长以秒计，优先视频流（stream）。字段缺失、null 或 N/A 时回退到容器（container）。两者均缺失时 duration_s 和 duration_source 均为 null。遇到非有限、非正或非法时长立即拒绝，不用另一来源掩盖错误。帧率 0/0 表示未知，不能据此推算逐帧时间。
- 以 O_NOFOLLOW 和 O_NONBLOCK 只读打开，拒绝末级符号链接。用 fstat 检查同一描述符为常规文件，限定 fd 输入协议与 MOV 解封装器，禁用外部轨道引用。不传入媒体路径作为 URL，不请求设备身份、GPS 等标签，不向输出复制容器元数据。画面可能包含个人信息，仍须按许可限制访问。
- 导出不自动旋转画面。原视频时间轴移到首帧起点，用 `setpts=PTS-STARTPTS,fps=2:round=up` 重采样。输出 JPEG 从 frame-00000001.jpg 连续编号。manifest.json 记录来源、原片哈希、探测值、滤镜、实际帧数和逐张序列。sample_time_s 是输出网格 (序号 − 1) / 2，source_pts_s 为 null。滤镜可丢帧或重复帧，不能据此还原原帧号、拍摄时间、骑行速度或加速度。请保留原始 MP4。
- 在同一父目录的私有临时目录生成全套文件，复核序列与视频哈希后原子发布。目标已存在（含空目录或悬空链接）会拒绝。成功退出 0，标准输出为 JSON 摘要。文件、工具或解码错误退出 2，标准错误给出原因。常规失败清理暂存目录，断电或强制终止可能留下 .inspection- 前缀的私有暂存目录。
- 复核命令为 `python -m pytest -q tests/test_inspection.py`。仅使用临时合成视频，对比同一环境的两次输出。未实测 DJI 原片、可变帧率和长时录像，不保证不同编码器版本字节一致。
