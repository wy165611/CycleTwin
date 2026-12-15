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
# Never write the API key into this file. Export CT_API_KEY from a restricted
# (0600) file read inside the server process, or from a secret manager, only
# when CT_ENABLE_MODEL=1. The key is never sent to the page or written to logs.
