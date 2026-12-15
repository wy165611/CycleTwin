# Copy outside the checkout. Source the private copy in the server shell only.
export CT_INDEX="$HOME/.local/share/cycletwin-agent/index"
export CT_DATA_ROOT="$HOME/.local/share/cycletwin-agent/datasets"
export CT_DATASETS=""
# For manual records, set CT_PARAMS to a JSON object with the four reviewed values.
export CT_PARAMS=""
export CT_BGE_DIR=""
export CT_ENABLE_MODEL=0
export CT_BASE_URL=""
export CT_MODEL=""
export CT_TIMEOUT=15
# Provide CT_API_KEY through the server environment only when explicitly enabled.
