#!/bin/zsh
# run-mcpo.sh — 로컬 MCP 서버 2개(server:cua-driver · server:qwen-local-tools)를
# 한 포트({{MCPO_PORT}})로 묶어 실행하는 mcpo 래퍼.
# API 키는 ~/.quri/secrets.env (chmod 600)의 MCPO_API_KEY 를 환경변수로만 읽습니다.
set -euo pipefail

export PATH="$HOME/.local/bin:$HOME/mcpo-venv/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
KEY_FILE="{{KEY_FILE}}"
if [[ ! -f "$KEY_FILE" ]]; then
  echo "ERROR: 비밀값 파일이 없습니다: $KEY_FILE" >&2
  exit 1
fi
MCPO_API_KEY="$(sed -n 's/^MCPO_API_KEY=//p' "$KEY_FILE" | head -1 | tr -d '"')"
if [[ -z "${MCPO_API_KEY:-}" ]]; then
  echo "ERROR: $KEY_FILE 에 MCPO_API_KEY 가 없습니다." >&2
  exit 1
fi
export MCPO_API_KEY

exec "$HOME/mcpo-venv/bin/mcpo" \
  --host 127.0.0.1 \
  --port {{MCPO_PORT}} \
  --strict-auth true \
  --config "{{QURI_SERVERS_DIR}}/mcpo-config.json"
