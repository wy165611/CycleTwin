# CycleTwin 正式文献知识库

本目录只公开 45 份 PDF 的文献清单、公开来源、文件大小和 SHA-256，以及重建脚本。不分发 PDF、索引或私有数据。未入库与重复条目另列在 [sources.json](sources.json)。

## 从仓库根目录重建

准备 Python 3.11+ 和项目 Agent 依赖。下载模式使用 curl。部分原件还需要 Poppler（pdftocairo、pdftoppm）、Ghostscript 和 Tesseract（chi_sim、eng）；在 macOS 上，针对 `sources.json` 中标记 `ocr_pages` 的局部含图页会优先调用系统原生 Apple Vision（`VNRecognizeTextRequest`，`.accurate`），非 macOS 环境自动回退 Tesseract。不需要大模型、GPU 或密钥。

```sh
python -m pip install -r agent/requirements.txt
python agent/knowledge_base/build.py \
  --pdf-dir "$HOME/CycleTwin-KB/originals" \
  --index "$HOME/CycleTwin-KB/index" --download
```

已有原件时，将 `--pdf-dir` 指向对应目录并省略 `--download`，即可离线建立。脚本不会覆盖已有 PDF；若来源地址或文件内容变化，报告失败而不自动接受新版本。结果见索引目录下的 `source-report.json`；任何一份失败会返回非零退出码。不要对正在被 Agent 使用的索引写入。

启动正式 Agent 时，把 `CT_INDEX` 指到重建的目录，不设 `CT_BGE_DIR`，也不用 `--demo`。纯本机检索示例：

```sh
CT_ENABLE_MODEL=0 CT_INDEX="$HOME/CycleTwin-KB/index" python -m agent.server --port 8765
```

超过单文件上限的副本按原 PDF 页序拆分，引用页码可通过 `orig-p` 文件名或报告中的页面区间换算。OCR 或页面转换副本用于检索，论文引用前请对照原件核对原文、页码和标准版本。会议摘要、机动车相关研究不等于骑行现场证据。

## 局部含图页 OCR 补录与空白页核验

此前 48 份入库文档共有 22 页提取不到文本层。经逐页核验：

- **7 页含图（已在 `sources.json` 标记 `ocr_pages` 并支持不可见文字层叠加）**：
  - `01-FHWA-LTPP-路面病害识别手册.pdf`：第 `114`（`left`）、`115`（`right`）、`117`、`118`、`119` 页（手绘病害平面图与扫描表格）；
  - `31-UCPRC-宏观构造与骑行质量.pdf`：原 PDF 第 `212` 页（拆分后 `orig-p123-245` 第 `90` 页，`E.1.4 In-Ride Survey: SLO-1`）；
  - `48-自行车流实验特征与建模.pdf`：第 `4` 页（时空轨迹图坐标轴标签）。
- **15 页纯物理空白页（保留原样，不伪造文字）**：`01-FHWA-LTPP-路面病害识别手册.pdf` 第 `12, 16, 28, 34, 38, 46, 48, 56, 74, 80, 98, 120, 142, 144, 145` 页（内容流字节数为 0 且无图片对象，已在 `physical_blank_pages` 记录）。

补录后实测入库无文本页总数由 `22` 降至 `15`（`01-FHWA`: `519 -> 535` 片段 / `20 -> 15` 无文本页；`31-UCPRC` 分段二: `519 -> 522` 片段 / `1 -> 0` 无文本页；`48`: `74 -> 75` 片段 / `1 -> 0` 无文本页）。
