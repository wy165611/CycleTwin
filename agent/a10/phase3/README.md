# 阶段三：A10 上部署并验证 Qwen3-14B-AWQ

在既有授权的 A10 实例上，用预装运行时部署官方 `Qwen/Qwen3-14B-AWQ`，只在远程回环地址启动一个带认证的 OpenAI 兼容服务，供下一阶段使用。未接入 CycleTwin 默认路径，未训练，不构成科研验证。

## 预检（实跑，只读）

- 主机：指定 DSW A10 实例（SSH 别名 `dsw-a10`），Ubuntu 22.04.5，8 CPU，29 GiB 内存。
- GPU：NVIDIA A10 ×1，驱动 580.178.04，CUDA 13.0，总显存 23028 MiB；预检时未用 0 MiB、空闲 22588 MiB、无其他计算进程。
- 磁盘：`/` 与 `/mnt/workspace` 各 96 GiB 可用。
- 账户：系统只有 `root` 与 `nobody`，没有普通登录账户。为不改动系统设置，服务用 `setpriv --reuid=65534 --regid=65534 --clear-groups` 以 `nobody` 运行。
- 预装运行时（未新增系统依赖）：Python 3.12.13、vllm 0.27.1、torch 2.13.0+cu130、transformers 5.16.1、tokenizers 0.23.1、safetensors 0.8.0。

## 模型

- 仓库 `Qwen/Qwen3-14B-AWQ`，HF revision `31c69efc29464b6bb0aee1398b5a7b50a99340c3`，许可证 Apache-2.0；AWQ 4-bit（group 128、gemm），架构 `Qwen3ForCausalLM`，原生上下文 32768。
- 两个权重文件（约 4.99 GB 各一）SHA-256 与 HF LFS 元数据一致：`668eb0f1356638310db286f4819b223c12e3916934123f1a81b2b2c0e148c6a2`、`c3c1625df80fe01211038bfa520629ebde6adf776556aa80cd49696d986d6657`；全部 13 个文件见 [results.json](results.json)。
- 下载来源：HF 直连不可达；`hf-mirror.com` 的元数据接口可用并给出上述 revision 与 LFS SHA-256，但权重直链返回 502；最终从 ModelScope 上同名官方仓库 `Qwen/Qwen3-14B-AWQ` 下载，13 个文件的 SHA-256 与 HF LFS 值逐一比对一致。模型目录无自定义 Python 代码，`trust_remote_code` 未开启。
- 部署目录：`/mnt/workspace/qwen3-14b/{model,cache,run,logs}`，由专用脚本 `serve.sh` 启动。

## 启动

模板见 [serve.example.sh](serve.example.sh)。要点：

- 监听仅 `127.0.0.1:8766`（脚本拒绝非回环地址）；`--served-model-name ct-candidate --quantization awq --max-model-len 1024 --gpu-memory-utilization 0.85 --tensor-parallel-size 1 --max-num-seqs 1`。
- 临时密钥由受限文件（0600，属 `nobody`）读取，经环境变量 `VLLM_API_KEY` 注入；不出现在命令行、日志或仓库中（已用 grep 对日志、`/proc/<pid>/cmdline`、脚本计数为 0）。
- 离线环境变量 `HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`、`VLLM_NO_USAGE_STATS=1`；缓存与临时目录都在专用目录内。
- 实测时间：进程 01:42:11 CST 启动，01:45:06 CST HTTP 就绪（约 3 分钟）；加载权重 9.44 GiB、耗时 6.66 s；启动后显存 18071 MiB 已用 / 4518 MiB 空闲。

## 验证（实跑，仅合成短问题）

- `GET /health` → 200。
- 未认证 `GET /v1/models` → 401；错误密钥 `POST /v1/chat/completions` → 401。
- 认证 `GET /v1/models` → 200，模型 `ct-candidate`，`max_model_len` 1024。
- 认证 `POST /v1/chat/completions`（`chat_template_kwargs.enable_thinking=false`）：
  - 「只回答一个数字：2+2等于几？」→ 200，content `4`，0.08 s，prompt 23 / completion 2 tokens。
  - 「列出三个质数，用逗号分隔。」→ 200，content `2, 3, 5`，0.16 s，prompt 23 / completion 8 tokens。
- 版本指纹：`system_fingerprint` 为 `vllm-0.27.1-03ed973d`。

## 停止

```bash
kill "$(cat /mnt/workspace/qwen3-14b/run/server.pid)"
sleep 2
pgrep -af 'vllm serve /mnt/workspace/qwen3-14b' || echo stopped
nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv
```

停止进程不等于关机；不关闭实例。需要撤销临时密钥时删除 `/mnt/workspace/qwen3-14b/run/api_key` 后重启服务。

## 限制与未做

- 只验证了单卡单并发、短上下文（1024）、合成短问答；未测长上下文、并发、吞吐或回答质量。
- 思考模式仅在请求里通过 `enable_thinking=false` 关闭；未配置 reasoning parser 或工具协议。
- 未接入 CycleTwin 客户端，默认离线路径（`CT_ENABLE_MODEL=0`）未改；未训练；不宣称科研验证，也不代表已评估中英文文献问答。
- 复用系统预装 vLLM/torch 运行时，未做独立虚拟环境（避免重复安装）；隔离依靠专用目录与 `nobody` 账户。
- 模型文件经 ModelScope 镜像获取（hf-mirror 大文件 502），完整性以与 HF LFS SHA-256 一致为准。
