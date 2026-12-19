# 文献问答的原文证据检查

[新题集](evidence.psv) 在 3315deed569b966436c4ba582cfe72a07110a95c 固定，SHA-256 为 `be237cea8055fecbe3ab637fc63b6243fff07eb9c89f5341002660fb9c60d40f`。与原 32+4 题分开，四份正文和页序不变。8 道正题均以北京标准正文为依据。8 道负题仅指这四份材料无法支撑，含说明误作正文 2 道、条号错误 2 道、错误前提兼追问 1 道和相关主题缺事实 3 道。本轮按交接报告用这 16 题定位误拒并回归，题目未改动。

[留出题集](holdout.psv) 在 5fb671e 固定，SHA-256 为 `c472fcb1224298fec5b5ddba2c84b675dae072c19a4a2fa4f0dec1cadcb0c87e`。共 13 题：6 道有据同义改写、2 道错条号、2 道说明冒充正文、3 道主题相似但四份材料没有所问事实。该批题目在规则修改完成后编写并先提交，未用于调整规则，规则修改期间也没有查看其输出。

[正反配对集](pairs.psv) 在 967797a 固定，SHA-256 为 `800405ae4b16400572542e328013b4b36f0997c267135406d31545ad529509ca`。共 10 题、5 对：有据问法与对应的错误前提，覆盖否定、方向、数值与单位、适用条件。该批题目在本轮规则修改完成后编写并先提交，未用于调整规则。

[末轮小题集](final.psv) 在 3a8ee58 固定，SHA-256 为 `f1fc27ea3127a2e058597c6ef0fdb19ad201f499fa05aa36984f83bed2a92ccd`。共 6 题、3 对：完整单位、数值归属对象、条件与例外不得拼接。该批题目在末轮规则修改完成后编写并先提交，未用于调整规则。

[连接词验证集](scope.psv) 在 fb9f924 固定，SHA-256 为 `1ee9e215c27d87b02413398b4eac789735be2be94ccc7911f7218aa1cd8ed5fa`。共 4 题：共用主语可答、指定对象可答、换对象不误引、主语跨分句未重复时保守拒答。该批题目在规则修改完成后编写并先提交，未用于调整规则。

## 运行边界

- /ask 的 knowledge 事件先取原检索候选，随后独立检查原文。条号和标准类问题在自动模式优先走知识入口。模型不能提供答案、证据或覆盖检查。通过时只展示一段原文，并标明文件、PDF 页序和字符偏移。拒答时返回 no_evidence、空 citations 和“没有足够依据”。草稿的文献步骤也受相同约束。
- 小库中按活动版本和文件摘要读取本地索引片段，顺序还原同页重叠文本。对中文编号条文另做全文定位，允许补回向量前三漏掉的正文。要求行首条号、短完整首句、规范措辞和同一分句中的问题要素，检查数值和部分适用条件。显式条号必须相同，多个条号或多个满足条件的正文均不引用。跳过点线目录，从单独的“条文说明”标题页起排除后文。命中同号说明但正文不足时明确提示说明不能代替正文。
- 词项覆盖前做有限归一：删去“的地得之其时处者”等虚词，把“要、须、需要”与“应”、“次序”与“顺序”视为同一表述；问题省略正文的一小段限定语时，允许正文多出不超过 3 个字符。该容差只允许插入，插入内容不得含否定、方向、数值或单位、强制程度或条件用字；正面情态词落在“不应、不得”等否定之内时（如“应取消”位于“不应取消”）不算命中。数值与完整单位一起核对，单位结尾后不得再接字母、数字或“/”，所以 20km 不接受 20km/h 的前缀命中。归一与容差只作用于词项覆盖；条号、说明页排除、数值单位、上限下限和“必须/严禁”检查不变。
- 同一条号下逐句检查：首句之后，只要句子自身包含规范措辞并通过全部词项、数值和条件检查，也可作为依据；引用从条号起包含前文，不拼接其他条文或说明页。同一句按逗号切成要求单元，对象、要求、数值和适用条件必须落在同一个单元内，不再因“且、并、或”等连接词把相邻分句并成一个单元。只有逗号后的分句以（可带“且、并、或、同时、另、还、亦”的）情态词直接开头、没有自带对象时，才继承前一个分句仅由主语构成的片段，且该片段含数字或条件（大于、小于、时、若、如、当）时不继承。因此换对象的分句不会拿到前一分句的要求，无法确认共用对象时分别核对。
- 规则无法证明语义蕴含，不处理跨页条件、复杂表格或多条合并。标题缺失、异体排版和上下文省略仍有风险；中间位置的条件、代词回指、主语跨两个逗号未重复（如 5.4.4 的过街带宽度）会保守拒答。按次扫描小库有耗时成本，不适合大库。合成演示笔记已改为明确写出测速限制，未改真实语料。正文引用不表示试点适用或工程建议。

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
"$py" -m agent.rag "$corpus/beijing.pdf" "$corpus/delft.pdf" "$corpus/maintenance.pdf" "$corpus/uav.pdf"
PYTHONPATH="$work/old" "$py" agent/benchmark/gate.py "$corpus" > "$work/lex-before.json"
PYTHONPATH="$PWD" "$py" agent/benchmark/gate.py "$corpus" > "$work/lex-after.json"
PYTHONPATH="$PWD" "$py" agent/benchmark/gate.py "$corpus" --questions agent/benchmark/holdout.psv > "$work/lex-holdout.json"
PYTHONPATH="$PWD" "$py" agent/benchmark/gate.py "$corpus" --questions agent/benchmark/pairs.psv > "$work/lex-pairs.json"
PYTHONPATH="$PWD" "$py" agent/benchmark/gate.py "$corpus" --questions agent/benchmark/final.psv > "$work/lex-final.json"
PYTHONPATH="$PWD" "$py" agent/benchmark/gate.py "$corpus" --questions agent/benchmark/scope.psv > "$work/lex-scope.json"
"$py" -m pytest -q
git diff --check 8477c29238a5331c202c3cdeb5da474cb35e8ae7 HEAD
```

如需 CPU 对照，先按 [BGE_CPU.md](BGE_CPU.md) 准备专用 Python 和核验过的本地导出。沿用上面定义的索引与 gate.py，改用独立索引。本次未重跑 BGE 两条路径，对照表中的 BGE 行仍是交接提交的记录。

```bash
py="$BGE_VENV/bin/python"
export CT_INDEX="$work/dense" CT_BGE_DIR="$model"
"$py" -c 'from pathlib import Path; import sys; from agent.benchmark.bge_cpu import check_export; check_export(Path(sys.argv[1]))' "$model"
PYTHONPATH="$PWD" "$py" agent/benchmark/gate.py "$corpus" > "$work/dense-after.json"
```

跑具实际启动回环 HTTP 服务，仅传 question 和固定 intent=knowledge。输出逐项核对 SHA、页序和偏移，citations 每行为文件名、文件页、起点、长度、片段 SHA-256。加 --review 可在本地标准错误流查看首条原文供复核，请勿公开。题号只用于记录输出。参考答案和锚点不进入运行时。

## 结果判读

旧版将前三候选全部列为引用，并在回答中指向第一条。故以首条是否直接支持问题来评价实际展示，同时单列检索前三的正确文件和页码命中。将 ok 但首条不能支持问题计为错答风险，包含无据题误引。旧版并未生成具体错误数值。新版每次至多显示一段，向量检索代码未改变，额外的条文查找可越过原前三。支持性由开发者逐题比对指定正文、条件及数值，未经独立盲审。没有按主题相近、页码相同或可重定位自动判为支持。

- 默认词项原始 Top-1 为 5/8，Top-3 为 6/8。本轮未改检索器和阈值，该组数值不变。旧版 P01、P02、P03、P07、P08 的首条直接支持。P06 的正文仅排第三。N01 命中第 93 页说明，N02 的前三包括第 64 页说明，二者均不足以证明正文有对应要求。
- 本次词项引用 P01 至 P08，分别为第 19、24、24、26、29、31、37、40 页，每段均通过回环 /ask 输出并逐条核对为指定条文。P05 仍按条号补回。四条误拒的诊断结果都是“正文已定位、被词项覆盖判定拦下”，不是检索失败：P01 问题省略“的”；P04 问题用“要”而正文用“应”，且问题用类别名“路面标识”、正文为“路面自行车标识”；P06 省略“处”和“的”；P08 用“顺序”而正文为“次序”。规则只对后两类做显式等价或有限插入，未为任何题目单独加词。
- 8 道硬负例新版词项均没有引用，包含 N03 问错条但检索到同一文件第 24 页的情况。拒答不等于证明文献未讨论相关主题。规则优先减少误引。
- 留出题集上，本次对 6 道有据题全部答对（H01 至 H06），7 道负例全部无引用，0 误引；上一轮为 4/6，错拒 H04、H05。交接版对同一批只答对 H06（1/6），负例同样 7/7。
- H04 所问内容在第 5.2.6 条第二句，现按句检查，第二句自身包含主语、规范措辞和全部词项，引用时从条号起带上前一句；同一内容在条文说明第 66 页重复出现，仍按说明排除。H05 的 6.2.6 条只有一个句子，逗号后的“宜采用透水沥青路面”继承逗号前的主语“非机动车道路面”，通过全部检查后才引用。两题均未单独加词。
- 相反语义不再计为有据：两条错误前提“第8.6.3条平面交叉口要设置右转渠化岛。”“第6.2.2条应取消城市道路两侧非机动车道。”均返回 no_evidence、空引用；中性问法“第8.6.3条平面交叉口能否设置右转渠化岛？”仍引用第 31 页原文“不应设置右转渠化岛”，由使用者自行判读。
- 正反配对集 5 道有据题全部引用正确条文（G01 第 21 页、G03 第 23 页、G05 第 27 页、G07 第 27 页、G09 第 36 页），5 道配对负例全部无引用。三组负例合计 8 + 7 + 5 = 20 道，0 误引。
- 末轮三个反例均返回 no_evidence、空引用：“第9.2.1条路内机动车停车泊位的宽度不宜小于0.5m吗？”（0.5m 约束缓冲区）、“第6.2.11条自行车专用路的设计速度不应大于20km吗？”（单位不完整）、“第4.5.2条条件受限时，圆曲线的红线加宽应设置在圆曲线的内侧。”（条件与一般要求拼接）。对应正例仍可答：缓冲区宽度第 32 页、20km/h 第 24 页、一般规则与条件受限例外分别在第 19 页。
- 末轮小题集 3 道有据题（F01 第 29 页、F03 第 21 页、F05 第 40 页）全部引用正确条文，3 道配对负例全部无引用。
- 原有三组 19 道正例继续全部引用，20 道负例继续无引用；加上末轮 3 道正例和 3 道负例，共 22 道正例、23 道负例，0 误引。三组原有题集的输出与上一轮逐字节一致。
- 连接词换对象反例“第6.2.11条照明设施的设计速度不应大于20km/h吗？”返回 no_evidence、空引用；正对照“第6.2.11条自行车专用路的设计速度不应大于20km/h吗？”仍引用第 24 页原文。去掉连接词无条件合并后，45 道原题（16 + 13 + 10 + 6）的输出仍与上一轮逐字节一致：22/22 正例正确引用、0/23 负例误引。
- 连接词验证集（scope.psv）4 题：S01 第 7.2.6 条共用主语引用第 27 页，S02 第 12.2.6 条出口道对象引用第 36 页；S03 换写成进口道的 1.0m～1.5m 无引用；S04 第 5.4.4 条过街带宽度因主语跨两个逗号未重复而保守拒答，属已知错拒。
- 全量 pytest 共 217 项。远程 Linux 用 conda-forge FFmpeg 7.1.1（含 fd 协议）运行：217 通过、0 失败。本机 macOS 运行（仅用环境变量指向已有的 Homebrew x265 4.2 动态库，未安装新软件）：212 通过、5 失败；不设该变量时为 208 通过、4 失败、5 错误，原因是 Homebrew ffmpeg 的 x265 依赖悬空。5 项失败均为环境限制：4 项依赖 Linux 专属 renameat2（tests/test_inspection.py 的 test_probe_extract_and_repeat 与 test_no_replace_even_if_destination_appears_late，tests/test_workflow.py 的 test_demo 与 test_operator_paths_and_no_overwrite），1 项依赖大小写敏感文件系统（tests/test_label_audit.py::test_ambiguous_missing_orphan_and_determinism）。代码失败 0；agent 的 31 项测试全部通过。

## 两种编码器的对照

|路径|原检索 Top-1 / Top-3（各 8 题）|正题直接支持 / 错引 / 错拒（共 8）|负题误引 / 正确拒绝（共 8）|直接支持 / 所有返回 ok|原文重定位|
|---|---|---|---|---|---|
|词项旧版|5 / 6|5 / 3 / 0|8 / 0|5/16|48/48|
|词项交接版|5 / 6|4 / 0 / 4|0 / 8|4/4|4/4|
|词项本次|5 / 6|8 / 0 / 0|0 / 8|8/8|8/8|
|BGE-M3 CPU 旧版|5 / 7|4 / 4 / 0|7 / 1|4/15|45/45|
|BGE-M3 CPU 交接版|5 / 7|4 / 0 / 4|0 / 8|4/4|4/4|

词项三行分别对应 8477c29、f2306dd 和本次提交。BGE 两行为交接提交的记录，本次没有可用的冻结 CPU 导出，未重跑，也不据此断言新数值；选择逻辑不读取编码器输出，但仍以实测为准。旧版共 4 × 16 次 HTTP 请求；本次词项新增 16 次回环请求、留出集 13 次、配对集 10 次、末轮 6 次和连接词 4 次，全部完成。

以上题集以中文编号规范和同批四份材料为主，也含少量英文论文题；结论只针对这些材料，不能据此宣称已验证所有中英文文献。

[逐题核对表](evidence-results.json) 保存两条路径各自的首段支持清单、HTTP 元数据及输出文件 SHA-256，未包含文献内容。[留出题集对照](holdout-results.json) 保存 13 题的交接版与首轮状态、引用元数据和题集 SHA-256。[上一轮结果](round2-results.json)、[末轮结果](final-results.json) 与[连接词验证](scope-results.json) 分别保存各轮题集的分子分母与输出 SHA-256。可在执行 replay 后用以下命令复核对应的结果；未重跑的路径会显示 not run。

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

如需核验语义，请在本地对照原页及 --review 输出。
