#!/usr/bin/env bash
# Phase 3 template: check health, auth rejection, model list and a synthetic chat.
set -euo pipefail
BASE="${CT_P3_BASE:-http://127.0.0.1:8766}"
KEY_FILE="${CT_P3_KEY_FILE:?set CT_P3_KEY_FILE to the service key file}"
KEY="$(cat "$KEY_FILE")"
code() { curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }

echo "health: $(code "$BASE/health")"
echo "unauth models: $(code "$BASE/v1/models")"
echo "wrong key chat: $(code -H 'Authorization: Bearer wrong-key' -H 'Content-Type: application/json' \
  -d '{"model":"ct-candidate","messages":[{"role":"user","content":"hi"}],"max_tokens":8}' \
  "$BASE/v1/chat/completions")"
echo "auth models: $(code -H "Authorization: Bearer $KEY" "$BASE/v1/models")"
curl -sS -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -d '{"model":"ct-candidate","messages":[{"role":"user","content":"只回答一个数字：2+2等于几？"}],"max_tokens":24,"temperature":0,"chat_template_kwargs":{"enable_thinking":false}}' \
  -w '\nHTTP %{http_code} time=%{time_total}s\n' --max-time 60 "$BASE/v1/chat/completions"
