# Minimal configuration template. Copy outside the checkout and keep the copy private (0600).
# Never commit real keys, host identifiers or private paths.
# Default is fully offline: leave CT_ENABLE_MODEL=0.
export CT_INDEX="$HOME/.local/share/cycletwin-agent/index"
export CT_DATA_ROOT="$HOME/.local/share/cycletwin-agent/datasets"
export CT_DATASETS=""
# For manual records, set CT_PARAMS to a JSON object with the four reviewed values.
export CT_PARAMS=""
export CT_BGE_DIR=""
export CT_ENABLE_MODEL=0
# To route implicit intent through a verified OpenAI-compatible model, set
# CT_ENABLE_MODEL=1 and fill the placeholders in the private copy only:
#   CT_BASE_URL  loopback http://127.0.0.1:PORT/v1, or an HTTPS endpoint
#   CT_MODEL     served model name, e.g. ct-candidate
export CT_BASE_URL=""
export CT_MODEL=""
export CT_TIMEOUT=30
# Explicit Qwen4 multimodal tool-calling route (opt-in, not default):
#   CT_ENABLE_MODEL=1
#   CT_MODEL_MODE=qwen4          # default is intent (legacy text-only classification)
#   CT_BASE_URL=http://127.0.0.1:8770/v1
#   CT_MODEL=ct-qwen4-candidate
# Qwen4 mode requires a fixed loopback http://127.0.0.1:PORT/v1 URL and accepts
# at most one PNG/JPEG/WebP image (<=4 MiB, max side 2048) per auto-mode request.
# Image observation is available via the explicit "图片观察" UI entry or the same
# natural-language image-only prompt; it is not detection or measurement.
# Never write the API key into this file. Export CT_API_KEY from a restricted
# (0600) file read inside the server process, or from a secret manager, only
# when CT_ENABLE_MODEL=1. The key is never sent to the page or written to logs.
