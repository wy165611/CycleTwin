# A10 候选部署预检

仅用于离线审阅。plan.sh 只渲染候选命令，无执行分支。不会检查真实目录、下载权重、加载运行时、访问 GPU、读取密钥或启动端口。config.example.sh 留空关键项。以下数值仅测试参数解析，路径和版本摘要为假，不能据此估算显存或部署。

```bash
bash -n agent/a10/plan.sh
bash -n agent/a10/config.example.sh
env -i PATH="$PATH" bash agent/a10/plan.sh  # 预期退出 2
CT_LOCAL_MODEL=/placeholder/model CT_RUNTIME_VERSION=0.10.2 CT_PORT=9123 \
CT_MODEL_REVISION=0000000000000000000000000000000000000000 \
CT_CONTEXT=1024 CT_MEMORY_FRACTION=0.5 bash agent/a10/plan.sh
```

## 候选依据与下一阶段前置

- [Qwen 官方模型卡](https://huggingface.co/Qwen/Qwen3-14B-AWQ) 标注 Apache-2.0、4 位 AWQ、原生 32768 上下文，列出 vLLM 支持建议。模型名和许可须按拟用修订重新核实。模板只校验 40 位十六进制格式和不超过原生长度，不确认仓库、校验和或可用上下文。
- [NVIDIA A10 产品规格](https://www.nvidia.com/en-us/data-center/products/a10-gpu/) 标称 24 GB GDDR6。[vLLM 0.10.2 安装说明](https://docs.vllm.ai/en/v0.10.2/getting_started/installation/gpu.html) 列明默认 CUDA 12.8 构建及其他构建选项。该版本只是可追溯的参数参考，使用前需重新审查安全更新、驱动、CUDA、PyTorch、计算能力与 AWQ 内核支持。若变更运行时，应先复核参数并更新模板及测试。
- [serve 参数](https://docs.vllm.ai/en/v0.10.2/cli/serve.html) 对应本模板。单卡单并发仅为初始验证约束。分别预算权重、运行时、KV 缓存、激活和余量，核对实际可用显存与上下文上限。先短上下文，再按实测峰值决定是否增加。显存比例为操作者待定项，不能保证无 OOM。
- [服务端源码](https://github.com/vllm-project/vllm/blob/v0.10.2/vllm/entrypoints/openai/api_server.py) 提供 VLLM_API_KEY、/health 和 /v1/models。健康端点可不经认证，禁止公开监听。模板不把密钥写入命令或日志，也不代为设置认证。

## 仅供后续获准人员核查，本批未执行

1. 获得明确的云账户、区域、实例、预算上限、最长租期、停止责任人和数据授权。确认许可、不可变修订、模型及分词器文件清单和哈希、依赖锁与回退版本。仅用预置可信本地文件，关闭远程代码，限制出站，设置 HF_HUB_OFFLINE=1、TRANSFORMERS_OFFLINE=1 与 VLLM_NO_USAGE_STATS=1。
2. 在另行授权后，核对设备型号、驱动与空闲显存，验证运行时和内核。使用非特权服务账户，通过密钥管理器独立注入高熵 VLLM_API_KEY 与客户端 CT_API_KEY。缺少认证或私网隔离时禁止启动。仅允许同机回环或有访问控制的私有隧道，安全组禁止公网入站。
3. 核对监听地址。检查 /health 返回 200，未认证 /v1/models 被拒，认证后模型别名应为 ct-candidate。客户端 CT_BASE_URL 指向回环的 /v1。只用合成问题检查超时、输出格式、思考标记、工具模式和令牌上限，禁止传入私件。当前通用分类器要求纯意图字符串，模拟工具协议通过不代表真实模型可直接接入。
4. 遇到认证失败、显存不足、超时或超预算即停。切回 CT_ENABLE_MODEL=0 并重启助手，停止候选进程和隧道，回退已核验版本并撤销临时密钥。由责任人从云控制台关停或释放计费实例，核查磁盘、快照、IP 等残余计费项与账单，记录时间和凭据编号（不留秘密）。结束进程不等于停止云计费。

阶段三的实际部署、验证与停止步骤见 [phase3/README.md](phase3/README.md)。阶段四的 Qwen 真机联测见 [phase4/README.md](phase4/README.md)。阶段五的最终交接、验收与安全收尾见 [../HANDOVER.md](../HANDOVER.md) 与 [phase5/](phase5/)。
