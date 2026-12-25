#!/usr/bin/env bash
# assemble_qwen_omni.sh — qwen-omni-q8 로컬 자동 조립(8bit 양자화) 스크립트
#
# 구성(실측 원문 그대로 재현):
#   1) qwen-2.1-turbo-q8   : mflux-save --model qwen-image-2.1-turbo --quantize 8 로 만든 q8 저장본
#   2) chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized 리포에서
#      qwen-image-2.1-step90000-BF16/diffusion_pytorch_model.safetensors (14,230,284,680 B) + 같은 폴더의 config.json
#      — 정확히 이 파일 2개만 내려받습니다 (리포 전체 약 187GB 금지).
#   3) 임시 소스 폴더 basename 을 qwen-omni-src 로 고정해 1)의 processor/scheduler/text_encoder/vae 심링크 +
#      model_index.json 을 복사하고, 2)의 transformer 가중치·config 를 넣은 뒤
#      mflux-save --model "$SRC" --base-model qwen-image-2.1 --quantize 8 --path "$TMP_OUT"
#   4) 결과 구조 검증(transformer/0..3.safetensors + model.safetensors.index.json + .safetensors 10개 + quantization_level 8)
#      후 임시 출력 폴더를 qwen-omni-q8 로 원자적 교체(mv), 임시 폴더(qwen-omni-src · qwen-omni-dl · .tmp) 정리.
#
# 옵션:
#   --model-dir DIR        모델 루트 폴더 (기본: ~/models). 결과물: <DIR>/qwen-omni-q8
#   --turbo-dir DIR        qwen-2.1-turbo-q8 폴더 (기본: <model-dir>/qwen-2.1-turbo-q8)
#   --dry-run              아무것도 만들거나 받지 않고 실행 예정 명령만 출력
#   --skip-turbo           qwen-2.1-turbo-q8 이 없을 때 자동 생성을 하지 않고 중단
#   --yes, --non-interactive   질문 없이 진행 (turbo 자동 생성 포함)
#   -h, --help             이 도움말
#
# 종료 코드: 0 = 완료 / 건너뜀(이미 완성) / 도구 미설치 안내, 1 = 실패·전제 불충족, 2 = 사용법 오류
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

MODEL_DIR="$HOME/models"
TURBO_DIR=""
DRY_RUN=0
SKIP_TURBO=0
ASSUME_YES=0

OMNI_REPO="chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized"
OMNI_REV="d0d74a2c0c902631e0865fc589d8ee4a6d52231a"
OMNI_SUB="qwen-image-2.1-step90000-BF16"
OMNI_WEIGHT="$OMNI_SUB/diffusion_pytorch_model.safetensors"
OMNI_CONFIG="$OMNI_SUB/config.json"
OMNI_SIZE="14230284680"
OMNI_SHA="97b3ad25796fc4b7d5e2572ffb3bd8560e3c343d79623e2711fabe9ebcf3cfe3"
MFLUX_VERSION="0.24.0"
TURBO_MODEL="qwen-image-2.1-turbo"
BASE_MODEL="qwen-image-2.1"

usage() {
  cat <<'EOF'
사용법:
  bash scripts/assemble_qwen_omni.sh [--model-dir <모델루트>] [--turbo-dir <qwen-2.1-turbo-q8 폴더>] [옵션]

옵션:
  --model-dir DIR        모델 루트 폴더 (기본: ~/models) · 결과물 <DIR>/qwen-omni-q8
  --turbo-dir DIR        qwen-2.1-turbo-q8 폴더 (기본: <model-dir>/qwen-2.1-turbo-q8)
  --dry-run              아무것도 만들거나 받지 않고 실행 예정 명령만 출력
  --skip-turbo           qwen-2.1-turbo-q8 이 없으면 자동 생성하지 않고 중단
  --yes, --non-interactive   질문 없이 진행 (turbo 자동 생성 포함)
  -h, --help             이 도움말

전제:
  - macOS Apple Silicon + uv → uv tool install "mflux==0.24.0"
    (mflux-save · hf 가 $(uv tool dir)/mflux/bin 에 생깁니다. 버전 고정 필수)
  - qwen-2.1-turbo-q8 은 mflux q8 저장본이어야 합니다
    (transformer/0..3.safetensors + transformer/model.safetensors.index.json 구조).
    HF 원본 bf16 리포(Qwen/Qwen-Image-2.1-Turbo)를 그대로 받은 폴더는 조립 입력으로 쓸 수 없습니다.
  - 통합 메모리 32GB 환경에서는 실행 전에 oMLX 채팅 모델을 내려 두세요(예: ~/images/unload_omlx_all.sh).
  - 디스크: turbo 가 이미 있으면 약 49.8GB, turbo 까지 처음 만들면 HF 캐시 포함 피크 약 82.3GB 여유.

종료 코드: 0 = 완료·건너뜀·도구 미설치 안내 / 1 = 실패·전제 불충족 / 2 = 사용법 오류
EOF
}

expand_tilde() {
  case "$1" in
    "~") printf '%s\n' "$HOME" ;;
    "~/"*) printf '%s\n' "$HOME/${1#\~/}" ;;
    *) printf '%s\n' "$1" ;;
  esac
}

sha256_file() {
  if command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" 2>/dev/null | awk '{print $1}'
  elif command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" 2>/dev/null | awk '{print $1}'
  else
    printf ''
  fi
}

file_size() {
  if stat -f%z "$1" >/dev/null 2>&1; then
    stat -f%z "$1" 2>/dev/null
  else
    stat -c%s "$1" 2>/dev/null
  fi
}

uv_tool_dir() {
  local d=""
  if command -v uv >/dev/null 2>&1; then
    d="$(uv tool dir 2>/dev/null | head -1 || true)"
  fi
  printf '%s\n' "$d"
}

find_mflux_save() {
  local d=""
  if command -v mflux-save >/dev/null 2>&1; then command -v mflux-save; return 0; fi
  d="$(uv_tool_dir)"
  if [ -n "$d" ] && [ -x "$d/mflux/bin/mflux-save" ]; then printf '%s\n' "$d/mflux/bin/mflux-save"; return 0; fi
  if [ -x "$HOME/.local/bin/mflux-save" ]; then printf '%s\n' "$HOME/.local/bin/mflux-save"; return 0; fi
  return 1
}

find_hf() {
  local d=""
  if command -v hf >/dev/null 2>&1; then command -v hf; return 0; fi
  if command -v huggingface-cli >/dev/null 2>&1; then command -v huggingface-cli; return 0; fi
  d="$(uv_tool_dir)"
  if [ -n "$d" ] && [ -x "$d/mflux/bin/hf" ]; then printf '%s\n' "$d/mflux/bin/hf"; return 0; fi
  if [ -n "$d" ] && [ -x "$d/mflux/bin/huggingface-cli" ]; then printf '%s\n' "$d/mflux/bin/huggingface-cli"; return 0; fi
  if [ -x "$HOME/.local/bin/hf" ]; then printf '%s\n' "$HOME/.local/bin/hf"; return 0; fi
  if [ -x "$HOME/.local/bin/huggingface-cli" ]; then printf '%s\n' "$HOME/.local/bin/huggingface-cli"; return 0; fi
  return 1
}

safetensors_count() {
  # -L: ~/models/<모델명> 이 디렉터리 심링크인 경우(macOS BSD find)에도 내부를 따라간다
  find -L "$1" -type f -name '*.safetensors' 2>/dev/null | wc -l | tr -d ' '
}

# mflux-save 가 만든 저장본인지 (transformer/model.safetensors.index.json 기준)
is_mflux_q8_dir() {
  local d="$1" n=0
  [ -f "$d/transformer/model.safetensors.index.json" ] || return 1
  n="$(safetensors_count "$d")"
  [ "${n:-0}" -ge 2 ] || return 1
  return 0
}

# qwen-omni-q8 완성본 구조인지 (이미 있으면 건너뛰기 판정)
omni_complete() {
  local d="$1" i n=0
  [ -f "$d/transformer/model.safetensors.index.json" ] || return 1
  for i in 0 1 2 3; do [ -f "$d/transformer/$i.safetensors" ] || return 1; done
  [ -f "$d/model_index.json" ] || return 1
  [ -f "$d/text_encoder/0.safetensors" ] || return 1
  [ -f "$d/vae/0.safetensors" ] || return 1
  n="$(safetensors_count "$d")"
  [ "${n:-0}" -ge 10 ] || return 1
  return 0
}

# 조립 결과(임시 출력 폴더) 검증 기준
omni_result_ok() {
  local d="$1" i n=0 idx=""
  omni_complete "$d" || return 1
  idx="$d/transformer/model.safetensors.index.json"
  grep -q '"quantization_level"[[:space:]]*:[[:space:]]*"8"' "$idx" 2>/dev/null || return 1
  return 0
}

# qwen-2.1-turbo-q8 폴더 상태: ok / raw / incomplete / notdir / absent
turbo_dir_state() {
  local d="$1" f=""
  if [ ! -e "$d" ]; then printf 'absent\n'; return 0; fi
  if [ ! -d "$d" ]; then printf 'notdir\n'; return 0; fi
  if [ -f "$d/transformer/model.safetensors.index.json" ]; then printf 'ok\n'; return 0; fi
  if [ -f "$d/text_encoder/model.safetensors" ] || [ -f "$d/transformer/diffusion_pytorch_model.safetensors" ]; then
    printf 'raw\n'; return 0
  fi
  for f in "$d"/transformer/diffusion_pytorch_model-*-of-*.safetensors; do
    if [ -f "$f" ]; then printf 'raw\n'; return 0; fi
  done
  printf 'incomplete\n'
}

turbo_state_label() {
  case "$1" in
    ok) printf 'mflux q8 저장본 있음' ;;
    raw) printf 'HF 원본(raw bf16) — 다시 만들어야 함' ;;
    incomplete) printf '폴더 있음 · 구조 불완전' ;;
    notdir) printf '폴더가 아님' ;;
    *) printf '없음' ;;
  esac
}

while [ $# -gt 0 ]; do
  case "$1" in
    --model-dir)
      if [ $# -lt 2 ]; then echo "ERROR: --model-dir 값이 필요합니다." >&2; exit 2; fi
      MODEL_DIR="$2"; shift 2 ;;
    --model-dir=*) MODEL_DIR="${1#--model-dir=}"; shift ;;
    --turbo-dir)
      if [ $# -lt 2 ]; then echo "ERROR: --turbo-dir 값이 필요합니다." >&2; exit 2; fi
      TURBO_DIR="$2"; shift 2 ;;
    --turbo-dir=*) TURBO_DIR="${1#--turbo-dir=}"; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    --skip-turbo) SKIP_TURBO=1; shift ;;
    --yes|--non-interactive|-y) ASSUME_YES=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "알 수 없는 옵션: $1" >&2; usage >&2; exit 2 ;;
  esac
done

MODEL_DIR="$(expand_tilde "$MODEL_DIR")"
if [ -z "$TURBO_DIR" ]; then
  TURBO_DIR="$MODEL_DIR/qwen-2.1-turbo-q8"
else
  TURBO_DIR="$(expand_tilde "$TURBO_DIR")"
fi
TARGET="$MODEL_DIR/qwen-omni-q8"
SRC="$MODEL_DIR/qwen-omni-src"
DL="$MODEL_DIR/qwen-omni-dl"
TMP_OUT="$MODEL_DIR/.qwen-omni-q8.tmp"
TURBO_TMP="$(dirname "$TURBO_DIR")/.$(basename "$TURBO_DIR").tmp"

echo "== qwen-omni-q8 자동 조립 (mflux ${MFLUX_VERSION} · 8bit) =="
echo "  모델 루트 : $MODEL_DIR"
echo "  turbo 입력: $TURBO_DIR"
echo "  결과물    : $TARGET (약 17.79GB · 23파일)"
echo "  모드      : $([ "$DRY_RUN" -eq 1 ] && echo 'DRY-RUN (아무것도 만들거나 받지 않음)' || echo '실행')"
echo "  출처      : $OMNI_REPO @ $OMNI_REV"
echo "              $OMNI_WEIGHT ($OMNI_SIZE B)"
echo "  [주의] 통합 메모리 32GB 환경에서는 조립 전에 oMLX 채팅 모델을 내려 두세요(예: ~/images/unload_omlx_all.sh)."
echo "         bf16 transformer(14.23GB)를 올려 8bit 로 굽는 작업이라 채팅 모델과 동시 상주는 위험합니다."
echo "  [디스크] turbo 가 이미 있으면 약 49.8GB, turbo 까지 처음 만들면 HF 캐시 포함 피크 약 82.3GB 여유가 필요합니다."
echo

# 0) 이미 완성본이 있으면 건너뜀 / 불완전한 기존 폴더는 덮어쓰지 않음
if omni_complete "$TARGET"; then
  echo "[건너뜀] 이미 완성된 qwen-omni-q8 가 있습니다: $TARGET"
  echo "         덮어쓰지 않습니다."
  echo "  검증: python3 \"$SCRIPT_DIR/check_models.py\" --preset full --model-dir \"$MODEL_DIR\""
  exit 0
fi
if [ -e "$TARGET" ]; then
  echo "[중단] $TARGET 가 있지만 qwen-omni-q8 완성본 구조가 아닙니다."
  echo "       (필요: transformer/0..3.safetensors · transformer/model.safetensors.index.json · .safetensors 10개)"
  echo "       기존 폴더를 덮어쓰지 않습니다. 옮기거나 지운 뒤 다시 실행하세요."
  exit 1
fi

MFLUX_SAVE="$(find_mflux_save || true)"
HF_BIN="$(find_hf || true)"
T_STATE="$(turbo_dir_state "$TURBO_DIR")"

# ---------- DRY-RUN: 실행 예정 명령만 정확히 출력 ----------
if [ "$DRY_RUN" -eq 1 ]; then
  MFLUX_SHOW="${MFLUX_SAVE:-mflux-save}"
  HF_SHOW="${HF_BIN:-hf}"
  echo "[DRY-RUN] 아무 파일도 만들거나 받지 않습니다. 아래 명령이 순서대로 실행됩니다."
  echo "  현재 상태: qwen-2.1-turbo-q8 = $(turbo_state_label "$T_STATE") · qwen-omni-q8 = 없음"
  if [ -z "$MFLUX_SAVE" ] || [ -z "$HF_BIN" ]; then
    echo "  [안내] mflux-save 또는 hf 가 아직 없습니다. 실제 실행 전 설치: uv tool install \"mflux==${MFLUX_VERSION}\""
    echo "         (mflux-save · hf 가 \$(uv tool dir)/mflux/bin 에 생깁니다. 버전 고정 필수)"
  fi
  echo
  echo "  # (1) 선행: qwen-2.1-turbo-q8 (mflux q8 저장본) — 이미 있으면 건너뜀"
  echo "  $MFLUX_SHOW --model $TURBO_MODEL --quantize 8 --path \"$TURBO_DIR\""
  echo "  # (2) 임시 소스 폴더 준비 (basename 고정: qwen-omni-src)"
  echo "  mkdir -p \"$SRC/transformer\" \"$DL\""
  echo "  ln -sfn \"$TURBO_DIR/processor\" \"$SRC/processor\""
  echo "  ln -sfn \"$TURBO_DIR/scheduler\" \"$SRC/scheduler\""
  echo "  ln -sfn \"$TURBO_DIR/text_encoder\" \"$SRC/text_encoder\""
  echo "  ln -sfn \"$TURBO_DIR/vae\" \"$SRC/vae\""
  echo "  cp \"$TURBO_DIR/model_index.json\" \"$SRC/model_index.json\""
  echo "  # (3) omni BF16 transformer 파일 2개만 다운로드 (리포 전체 187GB 금지)"
  echo "  $HF_SHOW download $OMNI_REPO \\"
  echo "      $OMNI_WEIGHT \\"
  echo "      $OMNI_CONFIG \\"
  echo "      --revision $OMNI_REV --local-dir \"$DL\""
  echo "  # (4) 다운로드 무결성 검증: 크기 $OMNI_SIZE B · SHA-256 $OMNI_SHA"
  echo "  # (5) config 복사 + 가중치 심링크"
  echo "  cp \"$DL/$OMNI_CONFIG\" \"$SRC/transformer/config.json\""
  echo "  ln -sfn \"$DL/$OMNI_WEIGHT\" \"$SRC/transformer/diffusion_pytorch_model.safetensors\""
  echo "  # (6) 8bit 양자화·저장 (임시 출력 폴더 · 약 19초)"
  echo "  $MFLUX_SHOW --model \"$SRC\" --base-model $BASE_MODEL --quantize 8 --path \"$TMP_OUT\""
  echo "  # (7) 구조 검증(transformer/0..3 · index · .safetensors 10개 · quantization_level 8) 후 원자적 교체"
  echo "  mv \"$TMP_OUT\" \"$TARGET\""
  echo "  rm -rf \"$SRC\" \"$DL\""
  echo
  echo "  예상 소요: turbo 다운로드+저장 약 5분13초 · omni 다운로드(14.23GB) 약 2분10초 · mflux-save 약 19초"
  exit 0
fi

# ---------- 도구 확인 ----------
if [ -z "$MFLUX_SAVE" ] || [ -z "$HF_BIN" ]; then
  MISSING=""
  if [ -z "$MFLUX_SAVE" ]; then MISSING="mflux-save"; fi
  if [ -z "$HF_BIN" ]; then MISSING="${MISSING:+$MISSING, }hf"; fi
  echo "[안내] 다음 도구가 없어 조립을 건너뜁니다: $MISSING"
  echo "  설치: uv tool install \"mflux==${MFLUX_VERSION}\""
  echo "        (mflux-save · hf 가 \$(uv tool dir)/mflux/bin 에 생깁니다. 버전 고정 필수 — 양자화·저장 형식 재현)"
  echo "  설치 후 다시 실행: bash scripts/assemble_qwen_omni.sh --model-dir \"$MODEL_DIR\""
  echo "  미리보기만:        bash scripts/assemble_qwen_omni.sh --model-dir \"$MODEL_DIR\" --dry-run"
  exit 0
fi

cleanup_on_exit() {
  local rc=$?
  if [ "$rc" -ne 0 ]; then
    rm -rf "$SRC" "$DL" "$TMP_OUT" "$TURBO_TMP" 2>/dev/null || true
    echo "[정리] 임시 폴더를 삭제했습니다: $SRC · $DL · $TMP_OUT"
  fi
}
trap cleanup_on_exit EXIT

# ---------- 선행: qwen-2.1-turbo-q8 ----------
case "$T_STATE" in
  ok)
    echo "[확인] qwen-2.1-turbo-q8 (mflux q8 저장본) 있음: $TURBO_DIR"
    ;;
  raw)
    echo "[중단] $TURBO_DIR 는 Hugging Face 원본 bf16 다운로드본(raw)이라 조립 입력으로 쓸 수 없습니다."
    echo "       mflux q8 저장본 구조(transformer/0..3.safetensors + transformer/model.safetensors.index.json)가 필요합니다."
    echo "  조치: 기존 폴더를 옮기거나 지운 뒤 다시 실행하세요(이 스크립트가 mflux-save 로 새로 만듭니다)."
    echo "        $MFLUX_SAVE --model $TURBO_MODEL --quantize 8 --path \"$TURBO_DIR\""
    exit 1
    ;;
  notdir)
    echo "[중단] turbo 경로가 폴더가 아닙니다: $TURBO_DIR"
    exit 1
    ;;
  incomplete)
    echo "[중단] $TURBO_DIR 가 있지만 mflux q8 저장본 구조가 아닙니다(불완전)."
    echo "       기존 폴더를 덮어쓰지 않습니다. 옮기거나 지운 뒤 다시 실행하세요."
    exit 1
    ;;
  absent)
    echo "[선행] qwen-2.1-turbo-q8 이 없습니다: $TURBO_DIR"
    echo "       mflux-save --model $TURBO_MODEL --quantize 8 --path \"$TURBO_DIR\" 로 먼저 만들어야 합니다."
    if [ "$SKIP_TURBO" -eq 1 ]; then
      echo "  (--skip-turbo 지정됨 → 자동 생성을 하지 않고 중단합니다.)"
      exit 1
    fi
    if [ "$ASSUME_YES" -eq 0 ]; then
      if [ -t 0 ]; then
        read -r -p "  지금 qwen-2.1-turbo-q8 을 생성할까요? (HF 원본 약 32.45GB 경유 · y/N): " _t_yn || true
        case "${_t_yn:-}" in
          y|Y|yes|YES) ;;
          *) echo "  취소했습니다. qwen-2.1-turbo-q8 을 만든 뒤 다시 실행하세요."; exit 1 ;;
        esac
      else
        echo "  비대화형 실행입니다. 자동 생성을 허용하려면 --yes 를 붙이세요."
        exit 1
      fi
    fi
    echo "[turbo] qwen-2.1-turbo-q8 생성 중 (HF 원본 다운로드 + 8bit 저장 · 약 5분)"
    mkdir -p "$(dirname "$TURBO_DIR")"
    rm -rf "$TURBO_TMP"
    if ! "$MFLUX_SAVE" --model "$TURBO_MODEL" --quantize 8 --path "$TURBO_TMP"; then
      echo "[실패] qwen-2.1-turbo-q8 mflux-save 실행 실패"
      exit 1
    fi
    if ! is_mflux_q8_dir "$TURBO_TMP"; then
      echo "[실패] qwen-2.1-turbo-q8 저장 결과 구조가 올바르지 않습니다: $TURBO_TMP"
      exit 1
    fi
    mv "$TURBO_TMP" "$TURBO_DIR"
    echo "[완료] qwen-2.1-turbo-q8 생성: $TURBO_DIR"
    echo "  [안내] HF 캐시에 원본(약 32.45GB)이 남습니다. 필요 없으면 정리하세요:"
    echo "         \"$HF_BIN\" cache delete Qwen/Qwen-Image-2.1-Turbo"
    ;;
esac

echo
echo "[1/7] 임시 소스 폴더 준비 (basename 고정: qwen-omni-src)"
rm -rf "$SRC" "$DL" "$TMP_OUT"
mkdir -p "$SRC/transformer" "$DL"
ln -sfn "$TURBO_DIR/processor" "$SRC/processor"
ln -sfn "$TURBO_DIR/scheduler" "$SRC/scheduler"
ln -sfn "$TURBO_DIR/text_encoder" "$SRC/text_encoder"
ln -sfn "$TURBO_DIR/vae" "$SRC/vae"
cp "$TURBO_DIR/model_index.json" "$SRC/model_index.json"

echo "[2/7] omni BF16 transformer 파일 2개만 다운로드 (약 14.23GB · 리포 전체 187GB 금지)"
if ! "$HF_BIN" download "$OMNI_REPO" "$OMNI_WEIGHT" "$OMNI_CONFIG" --revision "$OMNI_REV" --local-dir "$DL"; then
  echo "[실패] hf download 실패: $OMNI_REPO"
  exit 1
fi

echo "[3/7] 다운로드 무결성 검증 (크기·SHA-256)"
DL_WEIGHT="$DL/$OMNI_WEIGHT"
DL_CONFIG="$DL/$OMNI_CONFIG"
if [ ! -f "$DL_WEIGHT" ] || [ ! -f "$DL_CONFIG" ]; then
  echo "[실패] 다운로드 파일이 없습니다: $DL_WEIGHT / $DL_CONFIG"
  exit 1
fi
GOT_SIZE="$(file_size "$DL_WEIGHT")"
if [ "$GOT_SIZE" != "$OMNI_SIZE" ]; then
  echo "[실패] 크기 불일치: $GOT_SIZE B (기대 $OMNI_SIZE B) — $DL_WEIGHT"
  exit 1
fi
echo "  크기 OK: $GOT_SIZE B"
GOT_SHA="$(sha256_file "$DL_WEIGHT")"
if [ "$GOT_SHA" != "$OMNI_SHA" ]; then
  echo "[실패] SHA-256 불일치: $GOT_SHA (기대 $OMNI_SHA) — $DL_WEIGHT"
  exit 1
fi
echo "  SHA-256 OK: $GOT_SHA"

echo "[4/7] config 복사 + 가중치 심링크"
cp "$DL_CONFIG" "$SRC/transformer/config.json"
ln -sfn "$DL_WEIGHT" "$SRC/transformer/diffusion_pytorch_model.safetensors"

echo "[5/7] mflux-save 8bit 양자화·저장 (약 19초 · 임시 출력: $TMP_OUT)"
if ! "$MFLUX_SAVE" --model "$SRC" --base-model "$BASE_MODEL" --quantize 8 --path "$TMP_OUT"; then
  echo "[실패] mflux-save 실행 실패"
  exit 1
fi

echo "[6/7] 결과 검증 (transformer/0..3 · index · .safetensors 10개 · quantization_level 8)"
if ! omni_result_ok "$TMP_OUT"; then
  echo "[실패] 저장 결과 구조가 기대와 다릅니다: $TMP_OUT"
  exit 1
fi
echo "  파일 $(find "$TMP_OUT" -type f | wc -l | tr -d ' ')개 · .safetensors $(safetensors_count "$TMP_OUT")개 · $(du -sh "$TMP_OUT" 2>/dev/null | awk '{print $1}')"

echo "[7/7] 원자적 교체: mv \"$TMP_OUT\" \"$TARGET\""
mv "$TMP_OUT" "$TARGET"
rm -rf "$SRC" "$DL"
echo
echo "[완료] qwen-omni-q8 조립을 마쳤습니다: $TARGET"
echo "  검증: python3 \"$SCRIPT_DIR/check_models.py\" --preset full --model-dir \"$MODEL_DIR\""
exit 0
