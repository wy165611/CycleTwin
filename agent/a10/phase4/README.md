# 阶段四：接入已验收的 Qwen 并做真机联测

在阶段三已验证的 A10 回环服务（`Qwen/Qwen3-14B-AWQ`，`ct-candidate`，1024 上下文）上，把真实 OpenAI 兼容接口接入 CycleTwin 的可选意图路由，并用合成夹具做真机 `/ask` 联测。默认 `CT_ENABLE_MODEL=0` 保持完全离线；不改运行中的模型服务、不重启、不公开端口、不新增入口；不进入第五阶段。

## 改动（仅 agent/）

- `agent/model.py`：`Compatible` 在构造时校验 URL（HTTPS 或回环 HTTP，禁止凭据/查询/片段）；新增 `disable_thinking`，为真时在请求体附加 `chat_template_kwargs: {"enable_thinking": false}`；分类提示按 240 字符截断，`max_tokens=24`、`temperature=0`，只发 system 与当前问题（不发历史、不发 tools/tool_choice、不宣称原生工具调用）；`CompletionRequest` 字段有长度与输出上限。模型文本仍只用于返回单一意图枚举，超时、HTTP 错误、空文本或非枚举文本回退到本地规则（`model_unavailable` → 文献检索）。
- `agent/server.py`：`CT_ENABLE_MODEL=1` 的真模型路由启用 `disable_thinking=True`；默认未设置时 `router=None`，完全不访问模型。
- `agent/a10/phase4/verify_live.py`：真机联测驱动。读取受限密钥文件（仅路径经参数传入，密钥在进程内读取、不打印），建立 0700 临时私有目录与合成 PDF/合成数据集，启动临时回环 `/ask` 服务（临时进程随驱动退出结束），按固定 case ID 断言并只输出状态与匹配布尔值，最后删除临时目录。不会停止或修改运行中的模型服务。
- `agent/tests/test_model.py`：CPU/假模型测试（配置拒绝、超时/503 回退、离线默认、思考关闭字段、提示上限、上下文不上送模型、经 HTTP 对接本地 `ct-mock` 文本路由）。

## 真机联测结果（实跑，合成夹具）

- 运行 SHA：`e56853a4585d60fec7b60192a7117d6dba2009ac`；UTC：`2026-12-15T19:34:54Z`；模型：`ct-candidate`；直连预检 `/health` = 200。
- 通过 **11 / 11**。每个 case 都要求 `routing` 为 `model`（C10 为 `context`），因此模型回退到本地规则不会被计为通过。
- 输入为纯合成问题与合成夹具（合成 PDF 与 `examples/` 合成数据集），未使用真实科研数据；结果只记录状态与匹配值，不记录密钥、提示上下文、原文摘录或原始模型文本。完整布尔明细见 [results.json](results.json)。

| case | 合成场景 | 预期 | 实测 |
|---|---|---|---|
| C01 | 中文短问·统计 | model / cycling / ok，cohort 4 | 通过 |
| C02 | 中文短问·风险 | model / risk / not_implemented，data 空 | 通过 |
| C03 | 中文短问·仿真 | model / simulation / not_implemented | 通过 |
| C04 | 中文短问·优化 | model / optimization / not_implemented | 通过 |
| C05 | 中文短问·草稿 | model / draft / 四步计划 / ok | 通过 |
| C06 | 英文短问·统计 | model / cycling / ok，cohort 4 | 通过 |
| C07 | 英文短问·病害查询 | model / distress / ok，count 1 且记录 ID 匹配 | 通过 |
| C08 | 有据原文与页码 | model / knowledge / ok，页 2、合成文档、摘录含预期片段、偏移与摘要存在 | 通过 |
| C09 | 无据拒答 | model / knowledge / no_evidence，citations 空、固定拒答文本 | 通过 |
| C10 | 多轮上下文（previous） | context / cycling / ok，cohort 4（不调用模型） | 通过 |
| C11 | 无 previous 的「再查一次」 | model / knowledge / no_evidence，固定拒答 | 通过 |

## CPU/假模型测试与回归

- `agent/tests/test_model.py`：9 项通过（含配置拒绝、超时/503 回退、默认离线不访问模型、`enable_thinking=false` 请求体、提示截断 240、无 tools 字段、previous 不发给模型、`ct-mock` HTTP 文本路由）。
- 本地 macOS：`agent/tests` 87 项全部通过；全量 246 项中 9 项为既有的 macOS 环境失败（ffmpeg/x265 本地悬空与 Linux 专属 `renameat2`、大小写不敏感文件系统），与本次改动无关。
- A10 Linux（`PATH=/tmp/ffenv/bin:$PATH`，FFmpeg 7.1.1 含 fd）：全量 **246 passed, 20 subtests passed**（`e56853a` 实测；含原 Phase 2 测试、阶段三 20 项验证测试与阶段四 9 项）。
- 前端/CLI 与第二阶段行为未改动，默认 `CT_ENABLE_MODEL=0` 路径不变。

## 安全复跑命令

本地 CPU 测试（无密钥）：

```bash
python3 -m pytest -q agent/tests/test_model.py agent/tests/test_mock.py agent/tests/test_core.py
python3 -m pytest -q
```

真机联测（经已有 SSH 通道在授权 A10 上；临时私有目录，密钥文件路径由操作者传入，勿写入命令行值）：

```bash
d="$(mktemp -d /tmp/p4.XXXXXX)"; chmod 700 "$d"
git clone -q --branch feat/agent-phase-4 https://github.com/wy165611/CycleTwin.git "$d/repo"
cd "$d/repo"
python agent/a10/phase4/verify_live.py \
  --key-file <restricted-key-file> \
  --base-url http://127.0.0.1:8766/v1 \
  --model ct-candidate --run-sha "$(git rev-parse HEAD)"
```

驱动只连接回环地址、完成后停止自身临时 `/ask` 进程并删除临时目录；模型服务保持运行。

## 边界与未做

- 题集与夹具全部为合成；未再跑四份公共 PDF 的原文基准，未引入真实科研数据，也未改科研判据。
- 模型仅参与意图分类，不生成自由文本答案；无证据时由本地固定拒答，不让模型编造；未验证长上下文、并发、吞吐或回答质量。
- 不宣称原生工具调用能力；`tools/tool_choice` 从不发给模型，仅接受纯意图枚举。
- `previous` 上下文留在本地、不发给模型；C10 的 `context` 路由不调用模型。
- 回退（`model_unavailable`）不计为真模型通过。
- 未进入第五阶段；未改动 A10 服务、SSH、防火墙或系统设置。
