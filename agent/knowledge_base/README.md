# CycleTwin 正式文献知识库

本目录只公开 45 份 PDF 的文献清单、公开来源、文件大小和 SHA-256，以及重建脚本。不分发 PDF、索引或私有数据。未入库与重复条目另列在 [sources.json](sources.json)。

## 从仓库根目录重建

准备 Python 3.11+ 和项目 Agent 依赖。下载模式使用 curl。部分原件还需要 Poppler（pdftocairo、pdftoppm）、Ghostscript 和 Tesseract（chi_sim、eng）。不需要大模型、GPU 或密钥。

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
