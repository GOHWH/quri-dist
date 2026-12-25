#!/usr/bin/env bash
# install.sh — Quri 배포용 올인원팩 설치 마법사
#
# 기본 동작은 DRY-RUN(아무것도 변경하지 않음)입니다. 실제 반영은 --apply 를 붙일 때만 합니다.
#
# 예:
#   bash scripts/install.sh                                  # 대화형 + DRY-RUN
#   bash scripts/install.sh --dry-run --non-interactive --config configs/install-config.sample.env
#   bash scripts/install.sh --apply                          # 대화형으로 값 확인 후 반영
#
# 반영(--apply) 내용:
#   1) 비밀값 파일(~/.quri/secrets.env, chmod 600) 생성/유지 (OMLX_API_KEY · MCPO_API_KEY 등)
#   2) templates/ 치환 → ~/owui_shared, ~/qwen-workspace, ~/upscalers, ~/images/unload_omlx_all.sh, ~/.quri, ~/.quri/servers
#   3) 모델 폴더 심링크(~/models/<모델명> → 지정한 모델 폴더)
#   4) scripts/register_owui.py --apply (클린 시드 등록; 개인 DB 복제 없음)
#      모델 드롭다운에는 {{AI_NAME}} v3(smart_router_v3) 1개만 표시 — 나머지 모델 행
#      (Swift-Qwen4·Muse-Glimmer·Holo2-4B-4bit 등)은 삭제하지 않고 is_active=0 + meta.hidden=true 로 숨김
#   5) scripts/verify.sh (설치 후 헬스 체크)
#
# 도구 구성: 내장 Python 도구 12개 + 로컬 MCP 서버 2개 = 총 14개 (외부 PC 원격 제어 도구 제외)
#   - 내장 14: ask_glimmer, find_ui_coord, image_gen, image_edit, image_gen_qwen, image_show,
#              video_gen, web_tools, python_exec, mac_status, doc_media_tools, info_tools
#   - 로컬 서버 2: server:cua-driver, server:qwen-local-tools (mcpo :MCPO_PORT 하나로 묶임)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PACK_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
TEMPLATES_DIR="$PACK_DIR/templates"

MODE="dryrun"
NONINTERACTIVE=0
CONFIG_FILE=""
ALLOW_PORT_CONFLICT=0
ROTATE_SECRETS=0

USER_NAME="사용자"
USER_ADDRESS="사용자"
AI_NAME="큐리"
PERMISSION_TIER="2"
MODEL_PRESET="standard"
MODEL_DIRS="$HOME/models"
OWUI_PORT="3000"
OMLX_PORT="8000"
HOLO2_PORT="8766"
MCPO_PORT="8001"
IMAGE_PORT="8444"
STATUS_PORT="8003"

usage() {
  cat <<'EOF'
Quri 설치 마법사 (도구 16개 = 내장 14개 + 로컬 MCP 서버 2개)
  --apply                 실제로 반영 (없으면 DRY-RUN)
  --dry-run               변경 없이 계획만 출력 (기본)
  --non-interactive       질문 없이 --config/옵션/기본값 사용
  --config FILE           KEY=VALUE 설정 파일 (configs/install-config.sample.env 참고)
  --user-name NAME        사용자 이름
  --user-address ADDR     사용자 호칭
  --ai-name NAME          AI 이름 (기본: 큐리)
  --tier 1|2|3            권한 단계
                            1 = 읽기·대화 전용 안전 모드 (내장 6개 활성 · 16개 중 6개)
                            2 = 표준 모드·추천 (내장 14개 활성 · 로컬 서버 2개는 등록만)
                            3 = 파워 모드 (내장 14 + 로컬 서버 2 = 16개 전부 활성)
  --preset lite|standard|full
  --model-dir DIR         모델 루트 폴더 (여러 번 지정 가능)
  --port-owui N           Open WebUI 포트 (기본 3000)
  --port-omlx N           oMLX 포트 (기본 8000)
  --port-holo2 N          Holo2 워커 포트 (기본 8766)
  --port-mcpo N           mcpo 로컬 MCP 서버 포트 (server:cua-driver · server:qwen-local-tools, 기본 8001)
  --port-image N          이미지 서버 포트 (기본 8444)
  --port-status N         상태 페이지 포트 (기본 8003)
  --allow-port-conflict   포트 충돌이 있어도 적용 강행
  --rotate-secrets        기존 비밀값 파일을 새 랜덤 값으로 교체
  -h, --help
EOF
}

# ---------- 1차: --config 먼저 찾기 ----------
PREV=""
for a in "$@"; do
  if [[ "$PREV" == "--config" ]]; then CONFIG_FILE="$a"; fi
  PREV="$a"
done

load_config() {
  local file="$1" line key val
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%$'\r'}"
    [[ -z "$line" || "$line" == \#* ]] && continue
    [[ "$line" != *"="* ]] && continue
    key="${line%%=*}"
    val="${line#*=}"
    key="$(echo "$key" | tr -d '[:space:]')"
    val="${val#"${val%%[![:space:]]*}"}"
    val="${val%"${val##*[![:space:]]}"}"
    if [[ "$val" == \"*\" && "$val" == *\" ]]; then val="${val:1:${#val}-2}"; fi
    if [[ "$val" == \'*\' && "$val" == *\' ]]; then val="${val:1:${#val}-2}"; fi
    case "$key" in
      USER_NAME) USER_NAME="$val" ;;
      USER_ADDRESS) USER_ADDRESS="$val" ;;
      AI_NAME) AI_NAME="$val" ;;
      PERMISSION_TIER) PERMISSION_TIER="$val" ;;
      MODEL_PRESET) MODEL_PRESET="$val" ;;
      MODEL_DIRS) MODEL_DIRS="$val" ;;
      OWUI_PORT) OWUI_PORT="$val" ;;
      OMLX_PORT) OMLX_PORT="$val" ;;
      HOLO2_PORT) HOLO2_PORT="$val" ;;
      MCPO_PORT) MCPO_PORT="$val" ;;
      IMAGE_PORT) IMAGE_PORT="$val" ;;
      STATUS_PORT) STATUS_PORT="$val" ;;
      *) echo "WARN: 설정 파일의 알 수 없는 키 무시: $key" >&2 ;;
    esac
  done < "$file"
}

if [[ -n "$CONFIG_FILE" ]]; then
  if [[ ! -f "$CONFIG_FILE" ]]; then echo "ERROR: 설정 파일 없음: $CONFIG_FILE" >&2; exit 2; fi
  load_config "$CONFIG_FILE"
fi

# ---------- 2차: CLI 옵션 ----------
MODEL_DIR_LIST=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --apply) MODE="apply"; shift ;;
    --dry-run) MODE="dryrun"; shift ;;
    --non-interactive) NONINTERACTIVE=1; shift ;;
    --config) shift 2 ;;
    --user-name) USER_NAME="${2:-}"; shift 2 ;;
    --user-address) USER_ADDRESS="${2:-}"; shift 2 ;;
    --ai-name) AI_NAME="${2:-}"; shift 2 ;;
    --tier) PERMISSION_TIER="${2:-}"; shift 2 ;;
    --preset) MODEL_PRESET="${2:-}"; shift 2 ;;
    --model-dir) MODEL_DIR_LIST+=("${2:-}"); shift 2 ;;
    --port-owui) OWUI_PORT="${2:-}"; shift 2 ;;
    --port-omlx) OMLX_PORT="${2:-}"; shift 2 ;;
    --port-holo2) HOLO2_PORT="${2:-}"; shift 2 ;;
    --port-mcpo) MCPO_PORT="${2:-}"; shift 2 ;;
    --port-image) IMAGE_PORT="${2:-}"; shift 2 ;;
    --port-status) STATUS_PORT="${2:-}"; shift 2 ;;
    --allow-port-conflict) ALLOW_PORT_CONFLICT=1; shift ;;
    --rotate-secrets) ROTATE_SECRETS=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: 알 수 없는 옵션: $1" >&2; usage; exit 2 ;;
  esac
done

# MODEL_DIRS 파싱: 콜론 또는 쉼표 구분 (CLI --model-dir 가 있으면 우선)
if [[ "${#MODEL_DIR_LIST[@]}" -gt 0 ]]; then
  MODEL_DIRS_ARR=("${MODEL_DIR_LIST[@]}")
else
  MODEL_DIRS_NORM="${MODEL_DIRS//:/,}"
  OLDIFS="$IFS"; IFS=','
  MODEL_DIRS_ARR=()
  for d in $MODEL_DIRS_NORM; do
    d="$(echo "$d" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
    [[ -n "$d" ]] && MODEL_DIRS_ARR+=("$d")
  done
  IFS="$OLDIFS"
fi

# 대화형 입력 도우미
ask() {
  # $1=변수명 $2=질문 $3=기본값
  local __var="$1" __q="$2" __def="$3" __ans=""
  if [[ "$NONINTERACTIVE" -eq 1 || ! -t 0 ]]; then return 0; fi
  read -r -p "$__q [$__def]: " __ans || true
  if [[ -n "$__ans" ]]; then printf -v "$__var" '%s' "$__ans"; fi
}

is_tty() { [[ "$NONINTERACTIVE" -eq 0 && -t 0 ]]; }

echo "=============================================================="
echo " Quri 배포용 올인원팩 설치 마법사 · 모드=$([[ "$MODE" == "apply" ]] && echo "APPLY(실반영)" || echo "DRY-RUN(변경 없음)")"
echo " 팩: $PACK_DIR"
echo "=============================================================="

# ---------- [1/6] 사용자 이름·호칭 ----------
echo
echo "[1/6] 사용자 이름·호칭"
ask USER_NAME "  사용자 이름" "$USER_NAME"
ask USER_ADDRESS "  사용자 호칭 (예: 길동아, 홍길동 님)" "$USER_ADDRESS"

# ---------- [2/6] AI 이름 ----------
echo "[2/6] AI 이름"
ask AI_NAME "  AI 이름" "$AI_NAME"

# ---------- [3/6] 권한 3단계 ----------
echo "[3/6] 사용 권한 3단계 (도구 16개 = 내장 14개 + 로컬 MCP 서버 2개)"
echo "  1) 읽기·대화 전용 안전 모드 — 6/14 활성"
echo "     켜짐(내장 6): ask_glimmer, image_show, web_tools, info_tools, mac_status, doc_media_tools"
echo "     꺼짐(8): image_gen, image_edit, image_gen_qwen, video_gen, find_ui_coord, python_exec, server:cua-driver, server:qwen-local-tools"
echo "  2) 되돌리기 쉬운 로컬 작업 허용 표준 모드 (추천) — 14/16 활성"
echo "     켜짐(내장 14 전부): ask_glimmer, find_ui_coord, image_gen, image_edit, image_gen_qwen, image_show, video_gen, web_tools, python_exec, mac_status, doc_media_tools, info_tools, koharu_translate, personal_search"
echo "     꺼짐(로컬 서버 2): server:cua-driver, server:qwen-local-tools — mcpo에 등록만 되고 비활성(위험 명령은 확인)"
echo "  3) 셸·화면 제어 포함 파워 모드 — 16/16 활성"
echo "     켜짐(내장 14 + 로컬 서버 2): 위 14개 + server:cua-driver, server:qwen-local-tools"
ask PERMISSION_TIER "  선택 (1/2/3)" "$PERMISSION_TIER"

# ---------- [4/6] 모델 프리셋 · 경로 ----------
echo "[4/6] 모델 프리셋·경로"
echo "  lite(약 60.5GB) / standard(약 68.2GB) / full(약 253.5GB)"
ask MODEL_PRESET "  프리셋 (lite/standard/full)" "$MODEL_PRESET"
if is_tty; then
  echo "  모델 루트 폴더를 입력하세요. 여러 개면 콜론(:) 또는 쉼표(,)로 구분합니다."
  ask MODEL_DIRS "  모델 폴더" "$MODEL_DIRS"
  MODEL_DIRS_NORM="${MODEL_DIRS//:/,}"
  OLDIFS="$IFS"; IFS=','
  MODEL_DIRS_ARR=()
  for d in $MODEL_DIRS_NORM; do
    d="$(echo "$d" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
    [[ -n "$d" ]] && MODEL_DIRS_ARR+=("$d")
  done
  IFS="$OLDIFS"
fi

# 입력 검증
case "$PERMISSION_TIER" in 1|2|3) ;; *) echo "ERROR: 권한 단계는 1,2,3 중 하나여야 합니다: $PERMISSION_TIER" >&2; exit 2 ;; esac
case "$MODEL_PRESET" in lite|standard|full) ;; *) echo "ERROR: 프리셋은 lite, standard, full 중 하나여야 합니다: $MODEL_PRESET" >&2; exit 2 ;; esac
for p in "$OWUI_PORT" "$OMLX_PORT" "$HOLO2_PORT" "$MCPO_PORT" "$IMAGE_PORT" "$STATUS_PORT"; do
  if ! [[ "$p" =~ ^[0-9]+$ ]] || (( p < 1 || p > 65535 )); then echo "ERROR: 잘못된 포트: $p" >&2; exit 2; fi
done
if [[ -z "$AI_NAME" || "$AI_NAME" == *"{{"* ]] || [[ -z "$USER_NAME" || "$USER_NAME" == *"{{"* ]] || [[ -z "$USER_ADDRESS" || "$USER_ADDRESS" == *"{{"* ]]; then
  echo "ERROR: 이름/호칭에 빈 값이나 {{ }} 는 쓸 수 없습니다." >&2; exit 2
fi
if [[ "${#MODEL_DIRS_ARR[@]}" -eq 0 ]]; then MODEL_DIRS_ARR=("$HOME/models"); fi

echo
echo "  모델 검증 (읽기 전용): scripts/check_models.py --preset $MODEL_PRESET"
CHECK_ARGS=()
for d in "${MODEL_DIRS_ARR[@]}"; do CHECK_ARGS+=(--model-dir "$d"); done
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/quri-install.XXXXXX")"
trap 'rm -rf "$TMP_DIR"' EXIT
CHECK_JSON="$TMP_DIR/models.json"
set +e
python3 "$SCRIPT_DIR/check_models.py" --preset "$MODEL_PRESET" "${CHECK_ARGS[@]}"
CHECK_RC=$?
python3 "$SCRIPT_DIR/check_models.py" --json --preset "$MODEL_PRESET" "${CHECK_ARGS[@]}" > "$CHECK_JSON" 2>/dev/null
set -e
if [[ "$CHECK_RC" -ne 0 ]]; then
  echo "  WARN: 선택한 프리셋의 일부 모델이 아직 없습니다. MODELS_GUIDE.md 를 보고 먼저 받으세요."
  echo "        (설치는 계속 진행하며, 없는 모델은 심링크를 건너뜁니다.)"
else
  echo "  OK: 선택한 프리셋 모델이 모두 확인되었습니다."
fi

# 영상·업스케일 스크립트 기본 경로 (check_models.json 에서 실제 위치를 찾으면 그 경로 사용)
FIRST_MODEL_ROOT="${MODEL_DIRS_ARR[0]}"
FIRST_MODEL_ROOT="${FIRST_MODEL_ROOT/#\~/$HOME}"
_MDIRS=()
while IFS= read -r _md; do _MDIRS+=("$_md"); done < <(python3 - "$CHECK_JSON" "$FIRST_MODEL_ROOT" <<'PY'
import json, os, sys
try:
    data = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    data = {"models": []}
root = sys.argv[2]
found = {}
for m in data.get("models", []):
    if m.get("status") == "OK" and m.get("found_path"):
        found[m.get("name")] = m["found_path"]
ltx25 = found.get("ltx-2.5-q8") or os.path.join(root, "ltx-2.5-q8")
ltx10 = found.get("LTX-2.3-10Eros-MLX-q8") or os.path.join(root, "LTX-2.3-10Eros-MLX-q8")
textenc = found.get("text-encoders")
gemma3 = os.path.join(textenc, "gemma-3-12b-it-4bit") if textenc else os.path.join(root, "text-encoders", "gemma-3-12b-it-4bit")
print(ltx25)
print(ltx10)
print(gemma3)
PY
)
LTX25_MODEL_DIR="${_MDIRS[0]:-$FIRST_MODEL_ROOT/ltx-2.5-q8}"
LTX10EROS_MODEL_DIR="${_MDIRS[1]:-$FIRST_MODEL_ROOT/LTX-2.3-10Eros-MLX-q8}"
GEMMA3_DIR="${_MDIRS[2]:-$FIRST_MODEL_ROOT/text-encoders/gemma-3-12b-it-4bit}"

# ---------- [5/6] 포트 확인 ----------
echo "[5/6] 포트 충돌 확인"
port_in_use() {
  python3 - "$1" <<'PY'
import socket, sys
port = int(sys.argv[1])
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.settimeout(0.3)
try:
    rc = s.connect_ex(("127.0.0.1", port))
finally:
    s.close()
sys.exit(0 if rc == 0 else 1)
PY
}
next_free_port() {
  python3 - "$1" <<'PY'
import socket, sys
p = int(sys.argv[1])
for cand in range(p + 1, p + 40):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.2)
    rc = s.connect_ex(("127.0.0.1", cand))
    s.close()
    if rc != 0:
        print(cand); break
PY
}
PORT_CONFLICT=0
check_port() {
  local name="$1" port="$2"
  if port_in_use "$port"; then
    local alt; alt="$(next_free_port "$port")"
    echo "  WARN: $name 포트 $port 이(가) 이미 사용 중입니다."
    if [[ "$MODE" == "dryrun" ]]; then
      echo "        (DRY-RUN) 대체 후보: $alt — 실제 설치 시 --port-$(echo "$name" | tr '[:upper:]' '[:lower:]') $alt 로 지정하세요."
    fi
    PORT_CONFLICT=1
  else
    echo "  OK: $name 포트 $port 사용 가능"
  fi
}
check_port "OWUI" "$OWUI_PORT"
check_port "OMLX" "$OMLX_PORT"
check_port "HOLO2" "$HOLO2_PORT"
check_port "MCPO" "$MCPO_PORT"
if [[ "$PORT_CONFLICT" -eq 1 && "$MODE" == "apply" && "$ALLOW_PORT_CONFLICT" -ne 1 ]]; then
  echo "ERROR: 포트 충돌이 있습니다. --port-* 로 빈 포트를 지정하거나 충돌 서비스를 멈춘 뒤 다시 실행하세요." >&2
  exit 1
fi

# ---------- [6/6] 비밀값 ----------
echo "[6/6] 비밀값 파일 (평문 내장 없음 · 랜덤 생성) + 로컬 MCP 서버 2개 연결"
QURI_DIR="$HOME/.quri"
SECRET_FILE="$QURI_DIR/secrets.env"
if [[ -f "$SECRET_FILE" && "$ROTATE_SECRETS" -ne 1 ]]; then
  echo "  기존 비밀값 파일을 유지합니다: $SECRET_FILE"
else
  echo "  생성 예정: $SECRET_FILE (chmod 600, openssl rand -hex 32 × 5)"
  echo "    OMLX_API_KEY · WEBUI_SECRET_KEY · MCPO_API_KEY · CUA_DRIVER_API_KEY(=MCPO_API_KEY) · MAC_MCP_TOKEN"
fi
echo "  로컬 MCP 서버 2개 (mcpo :$MCPO_PORT 하나로 묶음, bearer 키는 위 파일의 MCPO_API_KEY):"
echo "    · server:cua-driver       → http://127.0.0.1:$MCPO_PORT/cua-driver"
echo "    · server:qwen-local-tools → http://127.0.0.1:$MCPO_PORT/qwen-local-tools"
if [[ "$PERMISSION_TIER" == "3" ]]; then
  echo "    활성: 3단계(파워 모드) — 두 서버 모두 켜짐"
else
  echo "    활성: ${PERMISSION_TIER}단계 — 두 서버 모두 등록만 되고 비활성 (3단계에서 켜짐)"
fi
if is_tty; then
  echo "  원하면 기존 환경변수 OMLX_API_KEY 등을 직접 넣을 수 있지만, 기본은 자동 랜덤 생성입니다."
fi

# 렌더링 값 준비
MODEL_ROOT="${MODEL_DIRS_ARR[0]}"
MODEL_ROOT="${MODEL_ROOT/#\~/$HOME}"
AI_SSD_DIR="${AI_SSD_DIR:-$(dirname "${MODEL_DIRS_ARR[1]:-/Volumes/AI_SSD/models}")}"
TIER_NAME="표준 모드"
[[ "$PERMISSION_TIER" == "1" ]] && TIER_NAME="읽기·대화 전용 안전 모드"
[[ "$PERMISSION_TIER" == "3" ]] && TIER_NAME="파워 모드"
IMAGE_BASE_URL="http://127.0.0.1:$IMAGE_PORT"
CUA_DRIVER_BIN="$HOME/.local/bin/cua-driver"
QURI_SERVERS_DIR="$QURI_DIR/servers"
TTS_PORT="8012"

render_file() {
  # $1=src $2=dest
  python3 - "$1" "$2" "$USER_NAME" "$USER_ADDRESS" "$AI_NAME" "$PERMISSION_TIER" "$MODEL_ROOT" "$OWUI_PORT" "$OMLX_PORT" "$HOLO2_PORT" "$MCPO_PORT" "$SECRET_FILE" "$TEMPLATES_DIR/permission_tier_${PERMISSION_TIER}.md" "$IMAGE_BASE_URL" "$STATUS_PORT" "$LTX25_MODEL_DIR" "$LTX10EROS_MODEL_DIR" "$GEMMA3_DIR" "$CUA_DRIVER_BIN" "$QURI_SERVERS_DIR" "$TTS_PORT" "$AI_SSD_DIR" <<'PY'
import sys
src, dst = sys.argv[1], sys.argv[2]
(user_name, user_addr, ai_name, tier, model_root, owui, omlx, holo2, mcpo, key_file, tier_file,
 image_base_url, status_port, ltx25, ltx10, gemma3, cua_bin, servers_dir, tts_port, ai_ssd_dir) = sys.argv[3:23]
text = open(src, "r", encoding="utf-8").read()
rep = {
    "{{USER_NAME}}": user_name,
    "{{USER_ADDRESS}}": user_addr,
    "{{AI_NAME}}": ai_name,
    "{{PERMISSION_TIER}}": tier,
    "{{MODEL_ROOT}}": model_root,
    "{{OWUI_PORT}}": owui,
    "{{OMLX_PORT}}": omlx,
    "{{HOLO2_PORT}}": holo2,
    "{{MCPO_PORT}}": mcpo,
    "{{KEY_FILE}}": key_file,
    "{{IMAGE_BASE_URL}}": image_base_url,
    "{{STATUS_PORT}}": status_port,
    "{{LTX25_MODEL_DIR}}": ltx25,
    "{{LTX10EROS_MODEL_DIR}}": ltx10,
    "{{GEMMA3_DIR}}": gemma3,
    "{{CUA_DRIVER_BIN}}": cua_bin,
    "{{QURI_SERVERS_DIR}}": servers_dir,
    "{{TTS_PORT}}": tts_port,
    "{{AI_SSD_DIR}}": ai_ssd_dir,
}
for k, v in rep.items():
    text = text.replace(k, v)
if "{{PERMISSION_TIER_SECTION}}" in text:
    tier_txt = open(tier_file, "r", encoding="utf-8").read().strip()
    text = text.replace("{{PERMISSION_TIER_SECTION}}", tier_txt)
open(dst, "w", encoding="utf-8").write(text)
PY
}

# 렌더 대상 목록: "src|dest"
render_targets() {
  cat <<EOF
$TEMPLATES_DIR/smart_router_v3_pipe.py|$HOME/owui_shared/smart_router_v3_pipe.py
$TEMPLATES_DIR/model_switcher.py|$HOME/owui_shared/model_switcher.py
$TEMPLATES_DIR/glimmer_bridge.py|$HOME/owui_shared/glimmer_bridge.py
$TEMPLATES_DIR/find_ui_coord_tool.py|$HOME/owui_shared/find_ui_coord_tool.py
$TEMPLATES_DIR/holo2_worker.py|$HOME/owui_shared/holo2_worker.py
$TEMPLATES_DIR/ask_glimmer.py|$HOME/owui_shared/ask_glimmer.py
$TEMPLATES_DIR/image_gen.py|$HOME/owui_shared/image_gen.py
$TEMPLATES_DIR/image_edit.py|$HOME/owui_shared/image_edit.py
$TEMPLATES_DIR/image_gen_qwen.py|$HOME/owui_shared/image_gen_qwen.py
$TEMPLATES_DIR/image_show.py|$HOME/owui_shared/image_show.py
$TEMPLATES_DIR/video_gen.py|$HOME/owui_shared/video_gen.py
$TEMPLATES_DIR/web_tools.py|$HOME/owui_shared/web_tools.py
$TEMPLATES_DIR/python_exec.py|$HOME/owui_shared/python_exec.py
$TEMPLATES_DIR/mac_status.py|$HOME/owui_shared/mac_status.py
$TEMPLATES_DIR/doc_media_tools.py|$HOME/owui_shared/doc_media_tools.py
$TEMPLATES_DIR/info_tools.py|$HOME/owui_shared/info_tools.py
$TEMPLATES_DIR/cua_image_window_filter.py|$HOME/qwen-workspace/cua_image_window_filter.py
$TEMPLATES_DIR/glimmer_router_filter.py|$HOME/qwen-workspace/glimmer_router_filter.py
$TEMPLATES_DIR/run_ltx_25.sh|$HOME/qwen-workspace/run_ltx_25.sh
$TEMPLATES_DIR/run_ltx_10eros.sh|$HOME/qwen-workspace/run_ltx_10eros.sh
$TEMPLATES_DIR/unload_omlx_all.sh|$HOME/images/unload_omlx_all.sh
$TEMPLATES_DIR/upscale_image.sh|$HOME/qwen-workspace/upscale_image.sh
$TEMPLATES_DIR/upscale_video.sh|$HOME/qwen-workspace/upscale_video.sh
$TEMPLATES_DIR/upscale_pipe.py|$HOME/upscalers/upscale_pipe.py
$TEMPLATES_DIR/upscale_image.py|$HOME/upscalers/upscale_image.py
$TEMPLATES_DIR/koharu_translate.py|$HOME/owui_shared/koharu_translate.py
$TEMPLATES_DIR/personal_search.py|$HOME/owui_shared/personal_search.py
$TEMPLATES_DIR/koharu_job.py|$HOME/qwen-workspace/koharu/koharu_job.py
$TEMPLATES_DIR/koharu_mcp.py|$HOME/qwen-workspace/koharu/koharu_mcp.py
$TEMPLATES_DIR/koharu_config.toml|$HOME/qwen-workspace/koharu/config.preset.toml
$TEMPLATES_DIR/koharu_config.toml|$HOME/.koharu/config.toml
$TEMPLATES_DIR/koharu_no_text_cache.json|$HOME/qwen-workspace/koharu/no_text_cache.json
$TEMPLATES_DIR/pinned_rules.yaml|$HOME/qwen-workspace/memory/pinned_rules.yaml
$TEMPLATES_DIR/consolidate_memory.py|$HOME/qwen-workspace/memory-consolidation/consolidate_memory.py
$TEMPLATES_DIR/qwen_local_tools.py|$QURI_DIR/servers/qwen_local_tools.py
$TEMPLATES_DIR/mcpo-config.template.json|$QURI_DIR/servers/mcpo-config.json
$TEMPLATES_DIR/run-mcpo.sh|$QURI_DIR/servers/run-mcpo.sh
$TEMPLATES_DIR/com.quri.mcpo-qwen.plist.template|$QURI_DIR/servers/com.quri.mcpo-qwen.plist
$TEMPLATES_DIR/system_prompt.template.md|$QURI_DIR/system_prompt.md
$TEMPLATES_DIR/owui_seed.json|$QURI_DIR/owui_seed.json
EOF
}

echo
echo "----- 적용 계획 -----"
echo "  사용자: $USER_NAME (호칭: $USER_ADDRESS)"
echo "  AI 이름: $AI_NAME"
echo "  권한: ${PERMISSION_TIER}단계 — $TIER_NAME"
TIER_ON="6/16 (내장 6: ask_glimmer, image_show, web_tools, info_tools, mac_status, doc_media_tools)"
[[ "$PERMISSION_TIER" == "2" ]] && TIER_ON="14/16 (내장 14개 전부 · 로컬 서버 2개는 등록만 비활성)"
[[ "$PERMISSION_TIER" == "3" ]] && TIER_ON="16/16 (내장 14개 + 로컬 서버 2개 전부)"
echo "  도구: 내장 14개 + 로컬 MCP 서버 2개 = 16개 (외부 PC 원격 제어 도구 제외)"
echo "  권한 ${PERMISSION_TIER}단계 활성 도구: $TIER_ON"
echo "  로컬 서버: server:cua-driver · server:qwen-local-tools → http://127.0.0.1:$MCPO_PORT/{cua-driver,qwen-local-tools}"
echo "             API 키: $SECRET_FILE 의 MCPO_API_KEY (자동 랜덤 생성 · chmod 600)"
echo "  프리셋: $MODEL_PRESET · 모델 루트: ${MODEL_DIRS_ARR[*]}"
echo "  모델 목록: 표시 1종({{AI_NAME}} v3 = smart_router_v3) · 숨김 $(python3 -c "import json;d=json.load(open('$TEMPLATES_DIR/owui_seed.json'));print(sum(1 for v in d.get('models',{}).values() if int(v.get('is_active',1))==0))")행 (is_active=0 + meta.hidden=true · 행 삭제 없음)"
echo "  포트: Open WebUI=$OWUI_PORT oMLX=$OMLX_PORT Holo2=$HOLO2_PORT mcpo=$MCPO_PORT image=$IMAGE_PORT status=$STATUS_PORT"
echo "  헬퍼: ~/images/unload_omlx_all.sh (755 · LTX 스크립트가 호출하는 oMLX 전체 언로드 · 실패 시 LTX 중단)"
echo "  사용자 설정: ui.collapseIntermediateSteps=true (중간 단계 접기 · 관리자 계정이 있을 때 반영)"
echo "  추가(7판): koharu_translate(만화 번역)·personal_search(개인 파일 검색) · 메모리 Tier1 pinned_rules.yaml · Koharu 래퍼 ~/qwen-workspace/koharu"
echo "  비밀값 파일: $SECRET_FILE (chmod 600)"
echo

# ---------- 렌더링 (DRY-RUN은 임시 폴더에서 검증) ----------
echo "[렌더] 템플릿 치환 검증"
RENDER_OUT="$TMP_DIR/rendered"
mkdir -p "$RENDER_OUT"
i=0
while IFS='|' read -r src dst; do
  [[ -z "$src" ]] && continue
  i=$((i+1))
  out="$RENDER_OUT/$i.out"
  render_file "$src" "$out"
  left="$(grep -c '{{' "$out" || true)"
  if [[ "$left" != "0" ]]; then
    # owui_seed.json 의 {{OMLX_API_KEY}} · {{MCPO_API_KEY}} 는 등록 시 비밀값 파일에서 치환되므로 허용
    if [[ "$src" == *owui_seed.json ]]; then
      left2="$(grep -v -e '{{OMLX_API_KEY}}' -e '{{MCPO_API_KEY}}' "$out" | grep -c '{{' || true)"
      if [[ "$left2" != "0" ]]; then echo "  ERROR: 플레이스홀더 잔존: $src ($left2)"; exit 1; fi
    else
      echo "  ERROR: 플레이스홀더 잔존: $src ($left)"; exit 1
    fi
  fi
  if [[ "$src" == *.py ]]; then
    python3 -m py_compile "$out"
  fi
  if [[ "$src" == *.json ]]; then
    python3 -c "import json,sys; json.load(open(sys.argv[1], encoding='utf-8'))" "$out"
  fi
  if [[ "$MODE" == "apply" ]]; then
    mkdir -p "$(dirname "$dst")"
    if [[ -f "$dst" ]] && ! cmp -s "$out" "$dst"; then
      cp -p "$dst" "${dst}.bak-$(date +%Y%m%d-%H%M%S)"
    fi
    if ! cmp -s "$out" "$dst" 2>/dev/null; then
      cp "$out" "$dst.tmp"
      mv "$dst.tmp" "$dst"
      if [[ "$dst" == *.sh ]]; then chmod 755 "$dst"; else chmod 644 "$dst"; fi
      echo "  작성: $dst"
    else
      if [[ "$dst" == *.sh ]]; then chmod 755 "$dst"; fi
      echo "  동일(건너뜀): $dst"
    fi
  else
    echo "  (DRY-RUN) 렌더 OK: $(basename "$src") → $(echo "$dst" | sed "s|$HOME|~|g")"
  fi
done < <(render_targets)

if [[ "$MODE" == "apply" ]]; then
  for _kf in "$HOME/qwen-workspace/koharu/koharu_job.py" "$HOME/qwen-workspace/koharu/koharu_mcp.py" "$HOME/qwen-workspace/memory-consolidation/consolidate_memory.py"; do
    [[ -f "$_kf" ]] && chmod 755 "$_kf"
  done
  if [[ -f "$HOME/qwen-workspace/memory/pinned_rules.yaml" ]]; then
    mkdir -p "$HOME/qwen-workspace/memory/.tier1_golden"
    shasum -a 256 "$HOME/qwen-workspace/memory/pinned_rules.yaml" | awk '{print $1"  pinned_rules.yaml"}' > "$HOME/qwen-workspace/memory/pinned_rules.sha256"
    cp "$HOME/qwen-workspace/memory/pinned_rules.yaml" "$HOME/qwen-workspace/memory/.tier1_golden/pinned_rules.yaml"
    chmod 444 "$HOME/qwen-workspace/memory/pinned_rules.yaml" "$HOME/qwen-workspace/memory/pinned_rules.sha256" "$HOME/qwen-workspace/memory/.tier1_golden/pinned_rules.yaml"
    echo "  Tier1 pinned_rules.yaml sha256·444 + golden 사본 작성"
  fi
fi

# ---------- 모델 심링크 ----------
echo
echo "[모델] 심링크 계획 (~/models/<모델명> → 실제 폴더)"
LINK_PLAN="$TMP_DIR/links.tsv"
python3 - "$CHECK_JSON" "$TMP_DIR/links.tsv" <<'PY'
import json, os, sys
try:
    data = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    data = {"models": []}
rows = []
for m in data.get("models", []):
    if m.get("status") == "OK" and m.get("found_path"):
        real = os.path.realpath(m["found_path"])
        rows.append((m["name"], m["found_path"], real))
with open(sys.argv[2], "w", encoding="utf-8") as f:
    for name, found, real in rows:
        f.write(f"{name}\t{found}\t{real}\n")
print(f"  발견 모델 {len(rows)}개")
PY
if [[ -s "$LINK_PLAN" ]]; then
  while IFS=$'\t' read -r mname mfound mreal; do
    target="$HOME/models/$mname"
    cur_real="$(cd "$target" 2>/dev/null && pwd -P || true)"
    if [[ -n "$cur_real" && "$cur_real" == "$mreal" ]]; then
      echo "  연결됨: ~/models/$mname"
    elif [[ "$MODE" == "apply" ]]; then
      mkdir -p "$HOME/models"
      ln -sfn "$mreal" "$target"
      echo "  심링크: ~/models/$mname → $mreal"
    else
      echo "  (DRY-RUN) 심링크 예정: ~/models/$mname → $mreal"
    fi
  done < "$LINK_PLAN"
else
  echo "  (발견된 모델 없음 — 다음 단계로)"
fi

# ---------- 비밀값 생성 ----------
if [[ "$MODE" == "apply" ]]; then
  mkdir -p "$QURI_DIR" "$QURI_DIR/servers" "$HOME/owui_shared" "$HOME/qwen-workspace" "$HOME/upscalers" "$HOME/images" "$HOME/models"
  chmod 700 "$QURI_DIR"
  if [[ ! -f "$SECRET_FILE" || "$ROTATE_SECRETS" -eq 1 ]]; then
    umask 077
    _MCPO_KEY="$(openssl rand -hex 32)"
    {
      echo "# Quri secrets — chmod 600 · 절대 공유/커밋하지 마세요"
      echo "OMLX_API_KEY=$(openssl rand -hex 32)"
      echo "WEBUI_SECRET_KEY=$(openssl rand -hex 32)"
      echo "MCPO_API_KEY=$_MCPO_KEY"
      echo "CUA_DRIVER_API_KEY=$_MCPO_KEY"
      echo "MAC_MCP_TOKEN=$(openssl rand -hex 32)"
    } > "${SECRET_FILE}.tmp"
    mv "${SECRET_FILE}.tmp" "$SECRET_FILE"
    chmod 600 "$SECRET_FILE"
    echo "  생성: $SECRET_FILE (OMLX_API_KEY · WEBUI_SECRET_KEY · MCPO_API_KEY · CUA_DRIVER_API_KEY · MAC_MCP_TOKEN)"
  else
    chmod 600 "$SECRET_FILE"
    echo "  유지: $SECRET_FILE"
  fi
  # 비밀값 없는 설치 설정 저장 (verify.sh 가 읽음)
  {
    echo "USER_NAME=\"$USER_NAME\""
    echo "USER_ADDRESS=\"$USER_ADDRESS\""
    echo "AI_NAME=\"$AI_NAME\""
    echo "PERMISSION_TIER=\"$PERMISSION_TIER\""
    echo "MODEL_PRESET=\"$MODEL_PRESET\""
    echo "MODEL_DIRS=\"$(IFS=:; echo "${MODEL_DIRS_ARR[*]}")\""
    echo "OWUI_PORT=\"$OWUI_PORT\""
    echo "OMLX_PORT=\"$OMLX_PORT\""
    echo "HOLO2_PORT=\"$HOLO2_PORT\""
    echo "MCPO_PORT=\"$MCPO_PORT\""
    echo "IMAGE_PORT=\"$IMAGE_PORT\""
    echo "STATUS_PORT=\"$STATUS_PORT\""
  } > "$QURI_DIR/install.env"
  chmod 600 "$QURI_DIR/install.env"
  echo "  저장: $QURI_DIR/install.env"
  echo "  힌트: Open WebUI 실행 시 WEBUI_SECRET_KEY 를 위 파일에서 불러오세요."
  echo "  로컬 MCP 서버(3단계): CuaDriver.app 설치 후 bash ~/.quri/servers/run-mcpo.sh 로 mcpo(:$MCPO_PORT)를 실행하세요."
fi

# ---------- register_owui.py ----------
echo
echo "[DB] Open WebUI 클린 시드 등록"
REG_ARGS=(--tier "$PERMISSION_TIER" --secrets-file "$SECRET_FILE" --seed "$QURI_DIR/owui_seed.json" --system-prompt "$QURI_DIR/system_prompt.md")
if [[ "$MODE" == "apply" ]]; then
  set +e
  python3 "$SCRIPT_DIR/register_owui.py" "${REG_ARGS[@]}" --apply
  REG_RC=$?
  set -e
  if [[ "$REG_RC" -ne 0 ]]; then echo "  WARN: register_owui.py 가 완료되지 않았습니다(위 메시지 확인)."; fi
  echo "  모델 드롭다운: {{AI_NAME}} v3 1개만 표시 (나머지 모델은 is_active=0 + meta.hidden=true 로 숨김 · 삭제 없음)"
else
  # DRY-RUN: 렌더 결과가 임시 폴더에 있으므로 --home/$TMP 로 안내하지 않고, 실제 홈 기준 예정만 보여준다.
  echo "  (DRY-RUN) 적용 시 실행: python3 scripts/register_owui.py --apply --tier $PERMISSION_TIER"
  echo "  (DRY-RUN) 등록 대상: 함수 3종, 내장 도구 12종(권한 단계에 따라 활성/비활성), 로컬 MCP 서버 2종(3단계에서 활성), 모델 표시 1종({{AI_NAME}} v3) + 숨김 $(python3 -c "import json;d=json.load(open('$TEMPLATES_DIR/owui_seed.json'));print(sum(1 for v in d.get('models',{}).values() if int(v.get('is_active',1))==0))")행, 설정 $(python3 -c "import json;print(len(json.load(open('$TEMPLATES_DIR/owui_seed.json'))['config']))")개"
fi

# ---------- verify.sh ----------
echo
if [[ "$MODE" == "apply" ]]; then
  echo "[검증] scripts/verify.sh"
  bash "$SCRIPT_DIR/verify.sh" || echo "  WARN: verify.sh 가 일부 실패했습니다(위 결과 확인)."
else
  echo "[검증] (DRY-RUN) 적용 후 scripts/verify.sh 실행 예정"
fi

echo
echo "=============================================================="
if [[ "$MODE" == "apply" ]]; then
  echo " 설치 단계 완료. 다음: Open WebUI / oMLX / Holo2 워커를 실행하고,"
  echo "   3단계(파워 모드)면 bash ~/.quri/servers/run-mcpo.sh 로 로컬 MCP 서버 2개(cua-driver · qwen-local-tools)를 켠 뒤"
  echo "   bash scripts/verify.sh 로 헬스 체크하세요."
else
  echo " DRY-RUN 완료: 아무것도 변경하지 않았습니다."
fi
echo "=============================================================="
exit 0
