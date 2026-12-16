# Qwen4 (Qwen4-35B-A3B-GGUF) A10 部署与接入记录

仅用于离线审阅与复跑；所有测试数据均为合成，不含密钥、真实私件或权重。最终实测见 [results.json](results.json)。

## 当前状态（2026-12-16）

- 旧 `Qwen3-14B-AWQ` 权重已按用户明确指示删除 2 个 safetensors 分片（`9,976,690,240` 字节，文件系统释放 `9,976,700,928` 字节 ≈ 9.29 GiB）。删除前核对：旧服务 PID 14858 已不存在、8766 未监听、真实路径为 `/mnt/workspace/qwen3-14b/model`、文件均为普通非链接文件、SHA256 与阶段三 `agent/a10/phase3/results.json` 一致。旧配置、密钥、`model.safetensors.index.json`、tokenizer 及其他文件保留；如需回滚 Qwen3 需重新下载旧权重并校验。
- 新部署目录：`/mnt/workspace/qwen4-35b-a3b`，`llama.cpp` 锁定 `b13359`（`123d31f7860916dead7eb13753be014a36ee9e43`），在隔离构建目录用预装 `/usr/local/cuda-13.0/bin/nvcc`（CUDA 13.0.88，PATH 中未见 nvcc，未改系统）以 `CMAKE_CUDA_ARCHITECTURES=86` 构建。
- 模型：`Xylolabs/Qwen4-35B-A3B-GGUF`（HF revision `abae6e98caaf7ac1dc42de4e41644e7131f8b920`，魔搭镜像 revision `18c5b92737a23cb9d7834d3ec30d47861941022f`）。直连 HF 超时；单连接 curl 约 1.2 MB/s；改用魔搭官方 `modelscope download --max-workers 8` 并行通道实测约 109–122 MB/s，36.37 GB 主体约 5 分半完成。全部文件 SHA256 对照 HF LFS/MANIFEST 验证一致。
- 服务：`llama-server` 仅监听 `127.0.0.1:8770`，模型别名 `ct-qwen4-candidate`，单槽 16K、F16 KV、CPU mmap Q8 n-gram（`-ot per_layer_token_embd=CPU`，`--load-mode mmap --lazy-mode auto`）、图片 token 上限 2116（下限 1024）、MTP 关闭基线后逐档实测 1→2→3 全部通过，最终保留最高通过档 `--spec-draft-n-max 3`。
- 权限：服务以 `nobody`（uid 65534，`setpriv --reuid=65534 --regid=65534 --clear-groups`）运行；API key 由 `keyfile.py` 校验 0600 受限文件后通过 `--api-key-file` 读取，密钥不进入命令行、日志或 Git；未公开端口、未改 SSH/驱动/防火墙、未关停或重启实例。

## 固定版本、哈希与配置

| 组件 | 值 |
|---|---|
| llama.cpp | tag `b13359`, commit `123d31f7860916dead7eb13753be014a36ee9e43` |
| llama-server 二进制 SHA256 | `f82527e0da183e6178a60a627aad8f16d3d9250908f4b8ab4492d2b25ba45cc0` |
| 主体 `Qwen4-35B-A3B-16GB-VRAM-Q8E.gguf` | 36,366,429,792 B; `07ce315b35208cc7501075cbc055e012fcabb14797968be262adc8ffa574abd9` |
| 视觉 `mmproj-Qwen4-35B-A3B-Q8_0.gguf` | 614,194,528 B; `6f9358287d3c21e03d3b37675a12ac295d90cb924027874ee37fe7929e992435` |
| MTP `mtp-Qwen4-35B-A3B-Q4_K_M.gguf` | 1,303,576,544 B; `ef4f78f67a203efeeec9027e971a1407fd34d7efd067dc4a4c86baa567b071a8` |
| GPU / 驱动 / CUDA | NVIDIA A10 23028 MiB, SM 8.6; driver 580.178.04; CUDA 13.0 上限 |
| 服务配置 | `serve.example.sh`；最终参数见其中 `--ctx-size 16384 --parallel 1 --cache-type-k/v f16 --image-min-tokens 1024 --image-max-tokens 2116 --override-tensor per_layer_token_embd=CPU --fit off --no-context-shift --no-webui --no-slots` |

## 实测结果（合成夹具）

- 鉴权：`/health` 200；未认证与错误密钥访问 `/v1/models`、`/v1/chat/completions` 均 401；认证 `/v1/models` 200 且真实模型标签 `ct-qwen4-candidate`。
- 整卡峰值（`nvidia-smi` 连续采样）：基线 MTP 关 `15595 MiB`；MTP 1 `16677 MiB`；MTP 2 `16679 MiB`；MTP 3 `16679 MiB`；均 ≤ `19073 MiB`，最终档余量 `2394 MiB`。
- 基线流式：首字延迟 TTFT `0.118 s`、整题 `1.072 s`、85 completion tokens、客户端约 `89.1 tok/s`，服务端 `predicted_per_second 88.1`；非流式整题 `1.382 s`、`87.9 tok/s`。MTP 各档结果见 `results.json`。
- 视觉对照：合成红/蓝方块图片回答“红色/蓝色”；合成有/无黑色裂缝道路图回答“有/无”；2048×2048 合成图回答“蓝色”；图片 token 约 1058–2150，证明确实走视觉管线。
- 工具：文本“病害/骑行”与图片+工具（`auto` 与 `required` 两种 `tool_choice`）均返回真实 `finish_reason=tool_calls`，仅出现已注册只读工具（`knowledge`/`distress`/`cycling`/`draft`），参数为空对象，未执行任意外部工具。
- 上下文边界：15506 raw tokens 满上下文提示实际 `prompt_tokens=15529`，正确回答末尾编号 `6041`；16451 raw tokens 超限请求被显式 400 `exceed_context_size_error` 拒绝；接近上限（16279 prompt + 105 生成 = 16384）以 `finish_reason=length` 明确结束，无静默截断。
- 应用接入（独立分支 `feat/agent-qwen4` 基于 PR #14 head `7fc3ce7`）：真机联测 C1–C8 通过——文本/图片经 Qwen4 真实 `tool_calls` 选择任务，本地 RAG 与匿名统计决定原文、页码、数值；图片类型/大小/维度与 URL 字段校验 400；错误密钥与不可达服务回退 `model_unavailable` 本地规则；默认 `CT_ENABLE_MODEL=0` 完全离线且拒绝图片。Agent 回归测试本地与远程 Linux 均 `95 passed`。

## 复跑命令

```bash
# 1) 在 dsw-a10 上构建锁定版本（CUDA 13.0 绝对路径，不改 PATH/系统）
cd /mnt/workspace/qwen4-35b-a3b/llama.cpp
cmake -S repo -B build -G 'Unix Makefiles' -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=ON \
  -DCMAKE_CUDA_COMPILER=/usr/local/cuda-13.0/bin/nvcc -DCUDAToolkit_ROOT=/usr/local/cuda-13.0 \
  -DCMAKE_CUDA_ARCHITECTURES=86 -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF
cmake --build build --target llama-server llama-cli -j 8

# 2) 魔搭官方通道下载并核对 LFS SHA256（文件在 model/）
HF_REV=abae6e98caaf7ac1dc42de4e41644e7131f8b920
MS_REV=18c5b92737a23cb9d7834d3ec30d47861941022f
modelscope download Xylolabs/Qwen4-35B-A3B-GGUF Qwen4-35B-A3B-16GB-VRAM-Q8E.gguf mmproj-Qwen4-35B-A3B-Q8_0.gguf mtp-Qwen4-35B-A3B-Q4_K_M.gguf \
  --revision "$MS_REV" --local-dir /mnt/workspace/qwen4-35b-a3b/model --max-workers 8
sha256sum model/*.gguf   # 对照上表与 HF LFS MANIFEST

# 3) 准备受限密钥与启动（keyfile.py 来自 agent/a10/phase3/keyfile.py，复制到部署目录）
#    API key 由进程内 Python secrets 生成到 0600 文件，所有权 nobody；不要写入命令行或日志
cp agent/a10/phase3/keyfile.py /mnt/workspace/qwen4-35b-a3b/keyfile.py
# serve.example.sh 中 CT_Q4_DIR 指向部署目录；默认 MTP_N=3，CT_QW4_MTP_N=0 可关闭 MTP
setsid ./serve.sh > logs/serve_final.log 2>&1 < /dev/null &

# 4) 服务验证与取样（密钥文件路径经参数传入，进程内读取不打印）
python3 agent/a10/qwen4/mem_sampler.py logs/mem.log logs/mem.stop &
python3 agent/a10/qwen4/verify.py --key-file run/api_key --out logs/verify.json --log logs/serve_final.log
touch logs/mem.stop   # 读取 PEAK_MIB

# 5) 应用真机联测（Linux 隔离 venv 中运行）
ct-venv/bin/python agent/a10/qwen4/verify_live.py --key-file /mnt/workspace/qwen4-35b-a3b/run/api_key \
  --base-url http://127.0.0.1:8770/v1 --out logs/verify_live.json
ct-venv/bin/python -m pytest -q agent/tests
```

## 应用接入说明（`feat/agent-qwen4`）

- 默认 `CT_ENABLE_MODEL=0` 完全离线不变；显式设置 `CT_ENABLE_MODEL=1` 且 `CT_MODEL_MODE=qwen4` 才启用 Qwen4 多模态工具路由，`CT_BASE_URL` 必须是 `http://127.0.0.1:PORT/v1` 回环地址。
- 新请求可选 `image: {media_type: image/png|image/jpeg|image/webp, data: base64}`；服务端校验单张、类型、4 MiB、最长边≤2048、魔数匹配，不接受 URL 字段且不抓取 URL；图片不落盘、不回显。
- Qwen4 通过真实 `tool_calls` 只返回已注册任务名（空参数对象），本地 `agent/core.py` 继续执行只读工具，原文/页码/数值由本地 RAG 和统计结果决定；超时/连接失败/401 等回退本地规则，非法工具提案拒绝且不执行。
- 网页仅在 `vision_enabled=true` 时显示图片选择器，前端同样限制类型与 4 MiB；默认模式页面行为不变。

## 已知边界与后续

- 未尝试可选 32K 上下文（16K 已满足且峰值有 2394 MiB 余量）。
- 100 tok/s 仅为目标；实测约 70–98 tok/s 随 MTP 档位与题目变化，MTP 1 单次吞吐较高但按“逐档试并保留最后通过档”保留 MTP 3。
- 前端未跑完整无头浏览器自动化（本机未安装 Playwright/Chromium 驱动）；已完成 JS 语法检查、HTML/JS 资产检查与后端 HTTP 边界测试。
- 未合并任何 PR、未切换用户默认入口；等待 Dot 验收。
