#!/usr/bin/env bash
# Offline renderer only. This script has no execution mode.
set -eu
reject() { echo "Invalid offline plan. Review agent/a10/README.md." >&2; exit 2; }
[[ $# == 0 ]] || reject
[[ ${CT_LOCAL_MODEL:-} =~ ^/[A-Za-z0-9_./-]+$ && ${CT_LOCAL_MODEL} != *..* ]] || reject
[[ ${CT_MODEL_REVISION:-} =~ ^[0-9a-f]{40}$ ]] || reject
[[ ${CT_RUNTIME_VERSION:-} == 0.10.2 ]] || reject
[[ ${CT_PORT:-} =~ ^[1-9][0-9]{3,4}$ ]] || reject
(( CT_PORT >= 1024 && CT_PORT <= 65535 )) || reject
[[ ${CT_CONTEXT:-} =~ ^[1-9][0-9]{0,4}$ ]] || reject
(( CT_CONTEXT <= 32768 )) || reject
[[ ${CT_MEMORY_FRACTION:-} =~ ^0\.[0-9]{1,3}$ && ! ${CT_MEMORY_FRACTION} =~ ^0\.0+$ ]] || reject
plan=(vllm serve "$CT_LOCAL_MODEL" --served-model-name ct-candidate
      --host 127.0.0.1 --port "$CT_PORT" --quantization awq
      --max-model-len "$CT_CONTEXT" --gpu-memory-utilization "$CT_MEMORY_FRACTION"
      --tensor-parallel-size 1 --max-num-seqs 1)
printf 'DRY RUN ONLY | unverified revision %s | vLLM %s\n' "$CT_MODEL_REVISION" "$CT_RUNTIME_VERSION"
printf 'Requires offline artifacts, restricted egress and server VLLM_API_KEY. No execution.\n'
printf 'Preview: %q ' "${plan[0]}"
printf '%q ' "${plan[@]:1}"
printf '\n'
