# BGE-M3 CPU 冻结集复测

对照提交 `60ad8f7fff2e9735d863aa012ca4bf9f5635520e`。[四份 PDF](sources.json) 与 [题库](questions.psv) 不变。同环境重新运行词项基准，与 baseline.json 逐字节相同。额外入口仅对接已有 agent.rag.BGE 和原 evaluate，仍以每题首次正确文件及文件页序排名计分。只传 question，不传参考答案或定位词。每个编码器新建本地 Qdrant，仍按页切 340 字符、重叠 60、余弦检索最多三段。

保留代码中两条路径原有的过滤条件。词项阈值 0.08，另有词项重合检查。BGE 路径阈值 0.5，无词项后过滤。没有统一两者阈值、增加重排或调参，因此比较的是两条既有路径，不能将差异全部归因于向量。默认检索未改变。

## 结果与限制

[逐题 BGE 结果](bge_cpu.json) 与 [原词项结果](baseline.json) 只记录文件、PDF 页序、分数与排名等元数据。本次在同一环境复跑两条路径。四份文件共 752 段，均完成，36 题无跳过。按逐题 hits 的文件名与页码独立重算，汇总一致。此次 BGE 进程从校验到完成耗时约 7 分 27 秒，含索引构建和查询，不代表单次响应延迟。

|指标|词项基线|BGE-M3 CPU|
|---|---:|---:|
|全部有据题 Top-1|12/32（37.5%）|18/32（56.25%）|
|全部有据题 Top-3|18/32（56.25%）|26/32（81.25%）|
|中文查北京标准 Top-1、Top-3|4/12、8/12|3/12、9/12|
|英文查论文 Top-1、Top-3|8/18、10/18|14/18、16/18|
|中文查英文 Top-1、Top-3|0/2、0/2|1/2、1/2|
|有据题未返回候选|0/32|1/32|
|无依据题无候选（拒答代理）|1/4|2/4|
|有据题返回片段原文重定位|94/94|89/89|
|全部返回片段原文重定位|103/103|93/93|

BGE Top-3 比原基线多命中 8 题，主要来自英文题。中文规范 Top-1 少 1 题。定位按 SHA、PDF 文件页序、页内偏移和提取文本切片复核。片段能重定位不保证支持回答，正确页也可能只有部分相关文字。

- Top-3 未命中 B01、B03、B09、U01、U06、U07。B09 期望北京标准第 31 页，首条却为第 65 页（0.73917）。B11 的条文说明页排在指定正文第 34 页之前。U06 有依据但无候选。B09、U01、U06 是相对原基线丢失的三题。
- 跨语言 D07 命中 Delft 第 12 页，U07 首条为 UAV 第 6 页而非第 7 页。两题不足以推断一般跨语言能力。
- N03、N04 无候选。N01 蓝牙配对码与 N02 电池序列号仍误召回（首条分别为 0.54042 和 0.55549）。这里只观察检索是否为空，没有生成答案或判断其真伪。余弦分数未经置信校准。

本次没有据此更换默认方案。若要进一步验证，应另设独立题集，区分条文与说明、评估证据充分性并单独校准拒答阈值。

## 可信来源与复现

- [BAAI/bge-m3 主修订](https://huggingface.co/BAAI/bge-m3/tree/5617a9f61b028005a4858fdac845db406aefb181) 提供配置和分词文件，未提供 safetensors 主权重。只取同仓库 [Hugging Face SFconvertbot 的转换 PR #130](https://huggingface.co/BAAI/bge-m3/discussions/130) 中的 model.safetensors。该修订直接以所列主修订为父提交，复测时尚未合入 BAAI 主分支。[Transformers 转换逻辑](https://github.com/huggingface/transformers/blob/v4.57.3/src/transformers/safetensors_conversion.py) 校验公开转换 PR 的机器人身份。
- [十份文件哈希](bge.sha256) 固定实际字节，权重 SHA-256 与仓库 LFS 元数据核对。运行前拒绝缺失、额外、链接或哈希不符的文件。仅用 1024 维归一化稠密向量、CLS 池化、CPU FP32、批大小 4。不使用 .bin、.pt、远程自定义代码或生成式模型。
- 在仓库根目录用 Bash 执行。corpus 指向已有四份核验 PDF 的仓库外目录，获取方式见 [基线说明](README.md)。网络仅用于取得公开依赖、模型和语料，推理离线进行。Linux x86_64，Python 3.12.14。

```bash
set -eu
: "${corpus:?set corpus to an existing external PDF directory}"
work="$(mktemp -d)"
python3 -m venv "$work/venv"
py="$work/venv/bin/python"
export CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
"$py" -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.8.0+cpu
"$py" -m pip install -r agent/requirements.txt sentence-transformers==5.1.2 transformers==4.57.3 \
  safetensors==0.7.0 sentencepiece==0.2.1 tokenizers==0.22.2 numpy==2.5.5 huggingface-hub==0.36.2
model="$work/model"
mkdir -p "$model/1_Pooling"
while read -r digest file; do
  revision=5617a9f61b028005a4858fdac845db406aefb181
  if [[ "$file" == model.safetensors ]]; then revision=9a0624b896d81da7492a910ffa53731274b6cf3d; fi
  curl --fail --location --retry 2 "https://huggingface.co/BAAI/bge-m3/resolve/$revision/$file" -o "$model/$file"
  printf '%s  %s\n' "$digest" "$model/$file" | sha256sum -c -
done < agent/benchmark/bge.sha256
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 TOKENIZERS_PARALLELISM=false
"$py" -m agent.benchmark.run "$corpus" > "$work/lexical.json"
cmp "$work/lexical.json" agent/benchmark/baseline.json
"$py" -m agent.benchmark.bge_cpu "$corpus" "$model" > "$work/dense.json"
"$py" -c 'import json,sys; print(json.load(open(sys.argv[1]))["groups"])' "$work/dense.json"
```
