#!/usr/bin/env bash
# download_models.sh — 프리셋별 모델 다운로드 보조 스크립트 (선택형)
# 기본은 아무것도 받지 않는 목록/모의 실행(--list, --dry-run)이며,
# --preset <lite|standard|full> --dest <DIR> 로 실제 다운로드를 시작할 때만 내려받습니다.
set -euo pipefail

PRESET=""
DEST=""
DRY_RUN=0
LIST=0

usage() {
  cat <<'EOF'
사용법:
  bash scripts/download_models.sh --list
  bash scripts/download_models.sh --preset lite|standard|full --dest <모델루트폴더> [--dry-run]

옵션:
  --list            프리셋별 모델 목록과 Hugging Face 저장소를 출력
  --preset NAME     lite | standard | full
  --dest DIR        모델을 받을 루트 폴더 (예: ~/models 또는 /Volumes/<VOLUME>/models)
  --dry-run         다운로드 명령만 출력하고 실행하지 않음 (기본 안전 동작과 동일)
  -h, --help        이 도움말

참고:
  - 공개 배포가 없거나 수동 변환이 필요한 모델은 MANUAL 로 표시되어 건너뜁니다.
  - MANUAL 모델(loras 5개 구성 약 2.0GB · qwen-omni-q8 로컬 q8 조립)의 출처·절차는 MODELS_GUIDE.md 를 보세요.
  - 다운로드 후 scripts/check_models.py 로 존재·최소 크기를 반드시 검증하세요.
  - Hugging Face CLI(faster) 'hf' 또는 'huggingface-cli' 가 필요합니다.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --list) LIST=1; shift ;;
    --preset) PRESET="${2:-}"; shift 2 ;;
    --dest) DEST="${2:-}"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "알 수 없는 옵션: $1" >&2; usage; exit 2 ;;
  esac
done

# fields: FOLDER|REPO|SUBPATH|NOTE  (파이프 구분 — 빈 필드가 유지되도록)
entries_for_preset() {
  case "$1" in
    lite)
      cat <<'EOF'
Swift-Qwen4-35B-A3B-Heretic-Multilingual-Fix-MLX-Splash-4bit|CreeJee/Swift-Qwen4-35B-A3B-Multilingual-Fix-MLX-Splash-4bit||메인 LLM — 공개 대응 변환본(파일 구성 확인 필요)
Qwen4-35B-A3B-Dflash2|RadixArk/Qwen4-35B-A3B-Dflash2||메인 LLM DFlash2 드래프터
Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit|mlx-community/Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit||Glimmer 1.5 30B 보조 LLM
Muse-Glimmer-1.5-30B-DFlash2-MLX-4bit|kaisers/Muse-Glimmer-1.5-30B-DFlash2-MLX-8bit||Glimmer DFlash2 드래프터(4bit 변환본 구성 확인)
Holo2-4B-4bit|mlx-community/Holo2-4B-4bit||GUI 좌표 워커
EOF
      ;;
    standard)
      cat <<'EOF'
z-image-turbo-4bit|Tongyi-MAI/Z-Image-Turbo||mflux 4bit 변환본
loras|MANUAL||5개 구성(약 2.0GB) — MODELS_GUIDE.md 참조 (Civitai 2 · HF 3)
EOF
      ;;
    full)
      cat <<'EOF'
ltx-2.5-q8|dgrauet/ltx-2.5-mlx-q8||영상 LTX 2.5 q8
LTX-2.3-10Eros-MLX-q8|TenStrip/LTX2.3-10Eros||영상 LTX 2.3 10Eros (MLX int8 변환본)
qwen-2.1-turbo-q8|Qwen/Qwen-Image-2.1-Turbo||Qwen-Image-2.1-Turbo (mflux q8 변환본)
qwen-omni-q8|MANUAL||로컬 q8 조립 — 원본 HF: chatrlabs/Qwen-Image-2.1-Uncensored-Omni (+ qwen-2.1-turbo-q8 text encoder/VAE)
text-encoders|mlx-community/gemma-3-12b-it-4bit|gemma-3-12b-it-4bit|LTX 텍스트 인코더 번들
EOF
      ;;
    *) echo "알 수 없는 프리셋: $1" >&2; return 1 ;;
  esac
}

all_entries() {
  for p in lite standard full; do
    echo "# ── $p ──"
    entries_for_preset "$p"
  done
}

if [[ "$LIST" -eq 1 || -z "$PRESET" ]]; then
  echo "Quri 모델 프리셋 목록 (누적형: standard=lite+standard, full=lite+standard+full)"
  all_entries | while IFS='|' read -r folder repo sub note; do
    if [[ "$folder" == \#* ]]; then echo "$folder"; continue; fi
    if [[ "$repo" == "MANUAL" ]]; then
      printf '  - %-58s %s\n' "$folder" "[수동] $note"
    else
      printf '  - %-58s %s\n' "$folder" "https://huggingface.co/$repo"
    fi
  done
  if [[ -z "$PRESET" ]]; then
    [[ "$LIST" -eq 1 ]] && exit 0
    echo
    echo "프리셋을 지정해 실행하세요: --preset lite|standard|full --dest <DIR> [--dry-run]"
    exit 0
  fi
fi

case "$PRESET" in
  lite) WANT_TIERS="lite" ;;
  standard) WANT_TIERS="lite standard" ;;
  full) WANT_TIERS="lite standard full" ;;
  *) echo "프리셋은 lite, standard, full 중 하나입니다." >&2; exit 2 ;;
esac

if [[ -z "$DEST" ]]; then
  echo "ERROR: --dest <모델루트폴더> 를 지정하세요." >&2
  exit 2
fi
DEST="${DEST/#\~/$HOME}"

HF_BIN=""
if command -v hf >/dev/null 2>&1; then HF_BIN="hf"; elif command -v huggingface-cli >/dev/null 2>&1; then HF_BIN="huggingface-cli"; fi
if [[ -z "$HF_BIN" && "$DRY_RUN" -eq 0 ]]; then
  echo "ERROR: huggingface CLI(hf 또는 huggingface-cli)가 없습니다. https://huggingface.co/docs/huggingface_hub/guides/cli 참고" >&2
  exit 1
fi
HF_BIN="${HF_BIN:-hf}"

echo "프리셋=$PRESET · 대상=$DEST · 모드=$([[ "$DRY_RUN" -eq 1 ]] && echo 'DRY-RUN' || echo '다운로드')"
if [[ "$DRY_RUN" -eq 0 ]]; then mkdir -p "$DEST" 2>/dev/null || true; fi

for tier in $WANT_TIERS; do
  echo
  echo "== $tier =="
  while IFS='|' read -r folder repo sub note; do
    [[ -z "$folder" ]] && continue
    target="$DEST/$folder${sub:+/$sub}"
    if [[ "$repo" == "MANUAL" ]]; then
      echo "  [건너뜀] $folder — $note"
      continue
    fi
    cmd=( "$HF_BIN" download "$repo" --local-dir "$target" )
    if [[ "$DRY_RUN" -eq 1 ]]; then
      echo "  [DRY-RUN] ${cmd[*]}"
    else
      echo "  [받는 중] $folder ← $repo"
      "${cmd[@]}"
    fi
  done < <(entries_for_preset "$tier")
done

echo
echo "완료 후 검증:"
echo "  python3 scripts/check_models.py --preset $PRESET --model-dir \"$DEST\""
