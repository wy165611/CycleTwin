# Qwen4 A10 完整复刻快照与环境基线

> 本文件仅记录可复现的硬件规格、目录布局、公开模型来源、校验值、编译/启动参数与联调步骤，**不含**任何实例 ID、IP、SSH 别名、NAS 域名、私钥、API key 或本地私有路径。

---

## 1. 基础硬件与系统基线

- **OS**：`Ubuntu 22.04.5 LTS (Jammy Jellyfish)`
- **GPU**：`NVIDIA A10`，显存 `24564 MiB`，Compute Capability `8.6`，驱动 `580.178.04`
- **CUDA / 编译链**：`/usr/local/cuda-13.0/bin/nvcc`（`13.0.88`）、`GNU 11.4.0`、`cmake`（`3.22.1` / `4.5.1` 均验证可编译）
- **系统 Python**：`Python 3.12.13`
- **系统关键包**：`torch 2.13.0`、`vllm 0.27.1`、`transformers 5.16.1`、`compressed-tensors 0.17.0`、`triton 3.7.1`、`accelerate 1.14.0`、`safetensors 0.8.0`、`modelscope 1.40.x`、`huggingface-hub 1.29–1.33`
- **建议磁盘预留**：≥ `60G`（仅部署 Qwen4）；如需额外缓存 Qwen3-14B-AWQ 权重，建议 ≥ `100G`

---

## 2. 目标目录布局（`/mnt/workspace/qwen4-35b-a3b/`）

```text
/mnt/workspace/
├── keep_alive.py                      # 可选轻量保活脚本（见 keep_alive.example.py）
└── qwen4-35b-a3b/
    ├── model/                         # 0755 root:root，三份 GGUF 权限须为 0644
    │   ├── Qwen4-35B-A3B-16GB-VRAM-Q8E.gguf
    │   ├── mmproj-Qwen4-35B-A3B-Q8_0.gguf
    │   └── mtp-Qwen4-35B-A3B-Q4_K_M.gguf
    ├── llama.cpp/
    │   └── build/bin/llama-server     # CUDA 86 Release 编译产物
    ├── ct-venv/                       # Python 3.12.13 独立虚拟环境（requirements-ct-venv.txt）
    ├── ct-fix5/                       # CycleTwin 代码副本（排除 .git/.DS_Store/._*）
    ├── run/                           # 0700 nobody:nogroup (uid/gid 65534)
    │   ├── api_key                    # 0600 nobody:nogroup，由 Python secrets 生成
    │   └── home/.nv/ComputeCache/     # 0700 nobody:nogroup
    ├── logs/                          # 0755 root:root
    ├── keyfile.py                     # 复制自 agent/a10/phase3/keyfile.py (0644)
    ├── verify_qwen4.py                # 复制自 agent/a10/qwen4/verify.py (0644)
    ├── mem_sampler.py                 # 复制自 agent/a10/qwen4/mem_sampler.py (0755)
    ├── serve.sh                       # 参考 agent/a10/qwen4/serve.example.sh (0755)
    └── download_models.sh             # 参考 download_models.example.sh (0755)
```

---

## 3. 模型权重、精确字节数与实测 SHA-256

来源仓库：`Xylolabs/Qwen4-35B-A3B-GGUF`（ModelScope revision `18c5b92737a23cb9d7834d3ec30d47861941022f`；HF revision `abae6e98caaf7ac1dc42de4e41644e7131f8b920`）。

| 文件名 | 精确字节数 | 实测 SHA-256 |
| :--- | ---: | :--- |
| `Qwen4-35B-A3B-16GB-VRAM-Q8E.gguf` | `36366429792` | `07ce315b35208cc7501075cbc055e012fcabb14797968be262adc8ffa574abd9` |
| `mmproj-Qwen4-35B-A3B-Q8_0.gguf` | `614194528` | `6f9358287d3c21e03d3b37675a12ac295d90cb924027874ee37fe7929e992435` |
| `mtp-Qwen4-35B-A3B-Q4_K_M.gguf` | `1303576544` | `ef4f78f67a203efeeec9027e971a1407fd34d7efd067dc4a4c86baa567b071a8` |

下载与校验脚本见 [download_models.example.sh](download_models.example.sh)。国内实例建议优先使用 ModelScope 通道。

---

## 4. `llama.cpp` 编译基线与兼容验证

两个版本均已在本环境验证可兼容 `serve.sh` + `--spec-type draft-mtp --spec-draft-n-max 3`：

| 版本 | 说明 | 产物 |
| :--- | :--- | :--- |
| `b13359` (`123d31f7860916dead7eb13753be014a36ee9e43`, `1.1.1-dev`) | 初始基线锁定版本 | `llama-server` + `llama-cli` + `lib*.so` |
| `v1.2.0-dev` | 新实例复用预编译版本实测兼容 | `llama-server` + `lib*.so` |

关键 CMake 编译参数（`Release` / `CUDA 86`）：

```text
CMAKE_BUILD_TYPE=Release
CMAKE_CUDA_ARCHITECTURES=86
CMAKE_CUDA_COMPILER=/usr/local/cuda-13.0/bin/nvcc
BUILD_SHARED_LIBS=ON
GGML_CUDA=ON
GGML_CUDA_FA=ON
GGML_CUDA_FA_ALL_QUANTS=OFF
GGML_CUDA_FA_QUANTS=q4_0-q4_0;q8_0-q8_0;f16-f16;bf16-bf16;f8_e4m3-f8_e4m3
GGML_CUDA_GRAPHS=ON
GGML_CUDA_NCCL=ON
GGML_CUDA_COMPRESSION_MODE=size
GGML_NATIVE=ON
LLAMA_CURL=OFF
```

> 注：因开启 `GGML_NATIVE=ON`，跨代 x86 CPU 迁移建议基于锁定 commit 重新编译。

---

## 5. NAS / NFSv3 与降权运行注意事项

- `serve.sh` 通过 `setpriv --reuid=65534 --regid=65534 --clear-groups` 以 `nobody:nogroup` 运行。
- `model/*.gguf` 权限必须为 `0644`（若从 `umask 077` 下载目录移动，须显式 `chmod 0644`），确保 `nobody` 可读。
- `run/api_key` 权限必须为 `0600`、属主 `nobody:nogroup`，`run/` 及子目录权限 `0700`、属主 `nobody:nogroup`。
- 实测在阿里云 NAS NFSv3 挂载的 `/mnt/workspace` 下，上述 `chown` 与 `setpriv` 降权检查（`keyfile.py --check` 与读取模型魔数 `GGUF`）均正常通过。
- 不要覆盖新实例自带的平台运行时目录（如 `.configs/`、`.local/share/dsw-*`、`.qwen/`）。
- Ubuntu 22.04 默认自带 `ffprobe 4.4.2`；跑全量 `pytest` 时，`ct-fix5` 中 `agent/` 等 285 项通过，涉及 FFmpeg 7.1 `fd` 协议的 6 项（`tests/test_inspection.py`、`tests/test_workflow.py`）需升级 FFmpeg 后才会通过。

---

## 6. 实测冒烟基准（`llama.cpp v1.2.0-dev` + `draft-mtp`）

- 加载耗时（`mmap` + `per_layer_token_embd=CPU` + `mmproj` + `mtp`）：`25.3 s`
- 接口检查：`GET /health` → `200 {"status":"ok"}`，`GET /v1/models` → `200`（`ct-qwen4-candidate`），`POST /v1/chat/completions` → `200`
- 推理表现：生成速度 `86.45 tok/s`（`11.57 ms/tok`），MTP 草稿接受率 `11/12`（`91.7%`），平均接收长度 `3.75`
- 显存占用：空闲监听 `16440 MiB / 24564 MiB`，推理时 `16510–16538 MiB / 24564 MiB`；停服后 `2 s` 回落至 `0 MiB`

---

## 7. 将云端 Qwen4 接入本地新前端（`feat/agent-web-redesign`）

```bash
# 1) 云端后台启动（完全脱离 SSH）
ssh <dsw-host> "setsid -f bash -c '/mnt/workspace/qwen4-35b-a3b/serve.sh > /mnt/workspace/qwen4-35b-a3b/logs/serve_live.log 2>&1' </dev/null >/dev/null 2>&1"

# 2) 本机建立回环 SSH 端口转发（建议独立终端或守护进程）
ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
  -L 127.0.0.1:8770:127.0.0.1:8770 <dsw-host>

# 3) 本机启动新前端（密钥仅读入子 shell 内存，不打印、不落盘）
set -euo pipefail
umask 077
cd <cycletwin-web-redesign-dir>
export CT_INDEX="<knowledge-base-index-dir>"
export CT_ENABLE_MODEL=1
export CT_MODEL_MODE=qwen4
export CT_BASE_URL="http://127.0.0.1:8770/v1"
export CT_MODEL="ct-qwen4-candidate"
export CT_TIMEOUT=60
export CT_API_KEY="$(ssh <dsw-host> 'cat /mnt/workspace/qwen4-35b-a3b/run/api_key' | tr -d '\r\n')"
test -n "$CT_API_KEY"
exec <ct-venv-python> -m agent.server --port 8766
```

启动后访问 `http://127.0.0.1:8766`；`GET /status` 应返回 `model_enabled: true`、`model_mode: "qwen4"`、`vision_enabled: true`。
