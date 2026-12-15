# 文献问答的原文证据检查

[新题集](evidence.psv) 在 3315deed569b966436c4ba582cfe72a07110a95c 固定，SHA-256 为 `be237cea8055fecbe3ab637fc63b6243fff07eb9c89f5341002660fb9c60d40f`。与原 32+4 题分开，四份正文和页序不变。8 道正题均以北京标准正文为依据。8 道负题仅指这四份材料无法支撑，含说明误作正文 2 道、条号错误 2 道、错误前提兼追问 1 道和相关主题缺事实 3 道。没有用这些题调整实测后的规则。

## 运行边界

- /ask 的 knowledge 事件先取原检索候选，随后独立检查原文。条号和标准类问题在自动模式优先走知识入口。模型不能提供答案、证据或覆盖检查。通过时只展示一段原文，并标明文件、PDF 页序和字符偏移。拒答时返回 no_evidence、空 citations 和“没有足够依据”。草稿的文献步骤也受相同约束。
- 小库中按活动版本和文件摘要读取本地索引片段，顺序还原同页重叠文本。对中文编号条文另做全文定位，允许补回向量前三漏掉的正文。要求行首条号、短完整首句、规范措辞和同一分句中的问题要素，检查数值和部分适用条件。显式条号必须相同，多个条号或多个满足条件的正文均不引用。跳过点线目录，从单独的“条文说明”标题页起排除后文。命中同号说明但正文不足时明确提示说明不能代替正文。
- 非条文材料只在候选中尝试字面主题或明确的能否关系。规则无法证明语义蕴含，不处理跨页条件、复杂表格或多条合并。标题缺失、异体排版、同义改写和上下文省略均有风险。按次扫描小库有耗时成本，不适合大库。合成演示笔记已改为明确写出测速限制，未改真实语料。正文引用不表示试点适用或工程建议。

## 复测

在仓库根目录运行，使用已安装 Agent 依赖的 Python。corpus 指向仓库外已核验的[四份 PDF](README.md)。新建独立索引，不混入其他文件。需要保留旧提交的 Git 历史。

```bash
set -eu
: "${corpus:?absolute path of the four PDFs}"
work="$(mktemp -d)"
mkdir "$work/old"
git archive 8477c29238a5331c202c3cdeb5da474cb35e8ae7 | tar xf - -C "$work/old"
export CT_ENABLE_MODEL=0 CT_DATASETS="" CT_PARAMS="" CT_BGE_DIR="" CT_INDEX="$work/lex"
export CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
py="$CT_VENV/bin/python"
replay() {
  "$py" -m agent.rag "$corpus/beijing.pdf" "$corpus/delft.pdf" "$corpus/maintenance.pdf" "$corpus/uav.pdf"
  PYTHONPATH="$work/old" "$py" agent/benchmark/gate.py "$corpus" > "$work/$1-before.json"
  PYTHONPATH="$PWD" "$py" agent/benchmark/gate.py "$corpus" > "$work/$1-after.json"
}
replay lex
"$py" -m pytest -q
git diff --check 8477c29238a5331c202c3cdeb5da474cb35e8ae7 HEAD
```

如需 CPU 对照，先按 [BGE_CPU.md](BGE_CPU.md) 准备专用 Python 和核验过的本地导出。沿用上面定义的 replay，改用独立索引。

```bash
py="$BGE_VENV/bin/python"
export CT_INDEX="$work/dense" CT_BGE_DIR="$model"
"$py" -c 'from pathlib import Path; import sys; from agent.benchmark.bge_cpu import check_export; check_export(Path(sys.argv[1]))' "$model"
replay dense
```

跑具实际启动回环 HTTP 服务，仅传 question 和固定 intent=knowledge。输出逐项核对 SHA、页序和偏移，citations 每行为文件名、文件页、起点、长度、片段 SHA-256。加 --review 可在本地标准错误流查看首条原文供复核，请勿公开。题号只用于记录输出。参考答案和锚点不进入运行时。

## 结果判读

旧版将前三候选全部列为引用，并在回答中指向第一条。故以首条是否直接支持问题来评价实际展示，同时单列检索前三的正确文件和页码命中。将 ok 但首条不能支持问题计为错答风险，包含无据题误引。旧版并未生成具体错误数值。新版每次至多显示一段，向量检索代码未改变，额外的条文查找可越过原前三。支持性由开发者逐题比对指定正文、条件及数值，未经独立盲审。没有按主题相近、页码相同或可重定位自动判为支持。

- 默认词项原始 Top-1 为 5/8，Top-3 为 6/8。旧版 P01、P02、P03、P07、P08 的首条直接支持。P06 的正文仅排第三。N01 命中第 93 页说明，N02 的前三包括第 64 页说明，二者均不足以证明正文有对应要求。
- 新版词项引用 P02、P03、P05、P07，分别为第 24、24、29、37 页。P05 原前三未命中，按条号补回。P01、P04、P06、P08 错拒，涉及省略“的”、标识名称扩写、“应位于”与“应安排在”、“顺序”与“次序”等差异。P01 和 P08 是原先能直接支持的损失。没有用这批问题补同义词表。
- 8 道硬负例新版词项均没有引用，包含 N03 问错条但检索到同一文件第 24 页的情况。拒答不等于证明文献未讨论相关主题。规则优先减少误引，正题可答率仍低，不能据此小样本宣布总体验收。
- 验证了回环 /ask 与 360px 浏览器自动模式的 P02 正文、N06 无依据、N01 说明混淆。后两者无引用卡片，N01 显示说明不可替代正文。合成模拟浏览器回归在 1280 和 360 像素均通过。全量 pytest 194 通过、0 失败、0 跳过。

## 两种编码器的对照

|路径|原检索 Top-1 / Top-3（各 8 题）|正题直接支持 / 错引 / 错拒（共 8）|负题误引 / 正确拒绝（共 8）|直接支持 / 所有返回 ok|原文重定位|
|---|---|---|---|---|---|
|词项旧版|5 / 6|5 / 3 / 0|8 / 0|5/16|48/48|
|词项新版|5 / 6|4 / 0 / 4|0 / 8|4/4|4/4|
|BGE-M3 CPU 旧版|5 / 7|4 / 4 / 0|7 / 1|4/15|45/45|
|BGE-M3 CPU 新版|5 / 7|4 / 0 / 4|0 / 8|4/4|4/4|

共 4 × 16 次 HTTP 请求，全部完成。BGE 采用[前次的离线权重和 CPU 配置](BGE_CPU.md)。其旧版首段直接支持 P01、P03、P04、P06。P02 首段虽在第 24 页，却止于 6.2.3，不含被问的 6.2.4。P07 首段为第 93 页说明。负题中旧版仅 N01 无候选。新版两种编码器的输出相同，原因是此组正文依据可从活动页独立定位，不能解释为向量质量相同。

[逐题核对表](evidence-results.json) 保存两条路径各自的首段支持清单、HTTP 元数据及输出文件 SHA-256，未包含文献内容。可在执行 replay 后用以下命令复核对应的结果。若需要核验语义，请在本地对照原页及 --review 输出。

```bash
"$py" - "$work" <<'PY'
import hashlib, json, pathlib, sys
for name, expected in json.load(open("agent/benchmark/evidence-results.json")).items():
    path = pathlib.Path(sys.argv[1], name + ".json")
    if not path.exists():
        print(name, "not run")
        continue
    assert hashlib.sha256(path.read_bytes()).hexdigest() == expected["sha256"]
    print(name, "matched")
PY
```
