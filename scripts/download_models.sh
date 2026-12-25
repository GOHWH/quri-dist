#!/usr/bin/env bash
# download_models.sh — 프리셋별 모델 다운로드 보조 스크립트 (선택형)
# 기본은 아무것도 받지 않는 목록/모의 실행(--list, --dry-run)이며,
# --preset <lite|standard|full> --dest <DIR> 로 실제 다운로드를 시작할 때만 내려받습니다.
#
# 프리셋별 처리 방식:
#   - hf       : huggingface CLI(hf) 로 저장소 받기
#   - mflux    : mflux-save(mflux==0.24.0) 로 q8 저장본 직접 생성 (qwen-2.1-turbo-q8)
#   - assemble : scripts/assemble_qwen_omni.sh 로 로컬 q8 자동 조립 (qwen-omni-q8)
#   - loras    : 공개 HF LoRA 3종을 해당 파일 1개씩만 revision 고정으로 받고 SHA-256 검증 후 rename
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ASSEMBLE_HELPER="$SCRIPT_DIR/assemble_qwen_omni.sh"
MFLUX_VERSION="0.24.0"
TURBO_HF_REPO="Qwen/Qwen-Image-2.1-Turbo"

PRESET=""
DEST=""
DRY_RUN=0
LIST=0
FAILED=0
DONE=0
SKIPPED=0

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
  - Civitai 2종 LoRA(Z_Image_NSFW_Unlocked_V1 · Qwen_2.1_Unlocked_V1)는 수동 확보 안내만 출력합니다(직접 링크 없음).
  - 공개 HF LoRA 3종은 리포 전체가 아니라 해당 파일 1개씩만 revision 고정으로 받고 SHA-256 검증 후 로컬 이름으로 저장합니다.
  - qwen-2.1-turbo-q8 은 mflux-save(mflux==0.24.0) 로 q8 저장본을 직접 생성합니다.
  - qwen-omni-q8 은 scripts/assemble_qwen_omni.sh 가 자동 조립합니다(qwen-2.1-turbo-q8 + omni BF16 transformer).
  - 다운로드 후 scripts/check_models.py 로 존재·최소 크기를 반드시 검증하세요.
  - Hugging Face CLI 'hf' (또는 'huggingface-cli', mflux 도구 bin 포함) 가 필요합니다.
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

# 공통 필드 형식: kind|folder|a|b|c  (kind 별 의미)
#   hf       : a=repo, b=하위폴더(선택), c=설명
#   mflux    : a=mflux 모델키, b=quantize, c=설명
#   assemble : c=설명
#   loras    : c=설명
entries_for_preset() {
  case "$1" in
    lite)
      cat <<'EOF'
hf|Swift-Qwen4-35B-A3B-Heretic-Multilingual-Fix-MLX-Splash-4bit|CreeJee/Swift-Qwen4-35B-A3B-Multilingual-Fix-MLX-Splash-4bit||메인 LLM — 공개 대응 변환본(파일 구성 확인 필요)
hf|Qwen4-35B-A3B-Dflash2|RadixArk/Qwen4-35B-A3B-Dflash2||메인 LLM DFlash2 드래프터
hf|Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit|mlx-community/Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit||Glimmer 1.5 30B 보조 LLM
hf|Muse-Glimmer-1.5-30B-DFlash2-MLX-4bit|kaisers/Muse-Glimmer-1.5-30B-DFlash2-MLX-8bit||Glimmer DFlash2 드래프터(4bit 변환본 구성 확인)
hf|Holo2-4B-4bit|mlx-community/Holo2-4B-4bit||GUI 좌표 워커
EOF
      ;;
    standard)
      cat <<'EOF'
hf|z-image-turbo-4bit|Tongyi-MAI/Z-Image-Turbo||mflux 4bit 변환본
loras|loras|||HF 공개 LoRA 3종 자동(1.73GB) + Civitai 2종 수동 — MODELS_GUIDE.md 참조
EOF
      ;;
    full)
      cat <<'EOF'
hf|ltx-2.5-q8|dgrauet/ltx-2.5-mlx-q8||영상 LTX 2.5 q8
hf|LTX-2.3-10Eros-MLX-q8|TenStrip/LTX2.3-10Eros||영상 LTX 2.3 10Eros (MLX int8 변환본)
mflux|qwen-2.1-turbo-q8|qwen-image-2.1-turbo|8|mflux q8 저장본 생성 (HF 원본 Qwen/Qwen-Image-2.1-Turbo 32.45GB 경유 · mflux==0.24.0)
assemble|qwen-omni-q8|||로컬 q8 자동 조립 (scripts/assemble_qwen_omni.sh)
hf|text-encoders|mlx-community/gemma-3-12b-it-4bit|gemma-3-12b-it-4bit|LTX 텍스트 인코더 번들
EOF
      ;;
    *) echo "알 수 없는 프리셋: $1" >&2; return 1 ;;
  esac
}

# 공개 HF LoRA 3종 — repo|revision|원격 파일명|로컬 저장 파일명|bytes|sha256|설명
# (리포 전체 금지 · 정확히 해당 root 파일 1개씩만)
loras_entries() {
  cat <<'EOF'
chatrlabs/Qwen-Image-2.1-Uncensored-Omni-LoRA-v0.1|a0a789472436e4b350472cbcff63d8731324d2b4|chatrlabs-omni-turbo-8step-fp32.safetensors|chatrlabs-omni-turbo-8step-fp32.safetensors|671148320|77e8863bed85e7baebd31e242810a708e11071674e42b7c21b0ff9c88cd94b43|Omni Turbo 8-step (image_edit용 · 강도 1.0)
Muapi/retro-90-s-anime-style-lora-ltx-2.3|0bb5535189490cf15411d55febe80065518093fe|retro-90-s-anime-style-lora-ltx-2.3.safetensors|retro-90s-anime-ltx23.safetensors|705198960|fd3e6a2cc43ffc2619e880259940ac26985336b593230ad0657d04ccc0df4a26|retro-90s anime (video_gen anime용 · 트리거 ANIMSTY) — 이름 변경 저장
vrgamedevgirl84/LTX_2.3_Fantasy_Anime_Style_LoRa|b4853b426fb37c7f4f0c28bf477c98a25aafeba3|Fantasy_Anime.safetensors|fantasy-anime-ltx23.safetensors|352679880|8e0d80a8ee65a2d76057f6cdbc2ba125f56385624040bca67cadddd16d10187a|Fantasy Anime Style (예비 후보 · 트리거 f4nt4sy4n1m6) — 이름 변경 저장
EOF
}

# Civitai 2종 — 로컬 파일명|안내 (직접 링크 없음 · [수동])
lora_manual_entries() {
  cat <<'EOF'
Z_Image_NSFW_Unlocked_V1.safetensors|Civitai(The_Midnight_Lab 계열) — 직접 링크 없음 · 수동 확보
Qwen_2.1_Unlocked_V1.safetensors|Civitai(The_Midnight_Lab 계열) — 직접 링크 없음 · 수동 확보
EOF
}

list_tier() {
  local tier="$1" kind folder a b c repo rev rfile lname size sha rnote mname mnote
  while IFS='|' read -r kind folder a b c; do
    [ -z "$kind" ] && continue
    case "$kind" in
      hf)
        if [ -n "$b" ]; then
          printf '  - %-44s https://huggingface.co/%s (하위 %s)\n' "$folder" "$a" "$b"
        else
          printf '  - %-44s https://huggingface.co/%s\n' "$folder" "$a"
        fi
        ;;
      mflux)
        printf '  - %-44s [자동 생성] mflux-save --model %s --quantize %s (mflux==%s)\n' "$folder" "$a" "$b" "$MFLUX_VERSION"
        ;;
      assemble)
        printf '  - %-44s [자동 조립] scripts/assemble_qwen_omni.sh (chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized + qwen-2.1-turbo-q8)\n' "$folder"
        ;;
      loras)
        printf '  - %-44s [자동 3종] 공개 HF LoRA 1.73GB + [수동] Civitai 2종\n' "$folder"
        while IFS='|' read -r repo rev rfile lname size sha rnote; do
          [ -z "$repo" ] && continue
          printf '      · %-42s ← %s/%s @ %s (%s B)\n' "$lname" "$repo" "$rfile" "$rev" "$size"
        done < <(loras_entries)
        while IFS='|' read -r mname mnote; do
          [ -z "$mname" ] && continue
          printf '      · %-42s [수동] %s\n' "$mname" "$mnote"
        done < <(lora_manual_entries)
        ;;
    esac
  done < <(entries_for_preset "$tier")
}

if [[ "$LIST" -eq 1 || -z "$PRESET" ]]; then
  echo "Quri 모델 프리셋 목록 (누적형: standard=lite+standard, full=lite+standard+full)"
  for p in lite standard full; do
    echo "# ── $p ──"
    list_tier "$p"
  done
  if [[ "$LIST" -eq 1 ]]; then exit 0; fi
  echo
  echo "프리셋을 지정해 실행하세요: --preset lite|standard|full --dest <DIR> [--dry-run]"
  exit 0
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

find_hf_bin() {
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

find_mflux_save() {
  local d=""
  if command -v mflux-save >/dev/null 2>&1; then command -v mflux-save; return 0; fi
  d="$(uv_tool_dir)"
  if [ -n "$d" ] && [ -x "$d/mflux/bin/mflux-save" ]; then printf '%s\n' "$d/mflux/bin/mflux-save"; return 0; fi
  if [ -x "$HOME/.local/bin/mflux-save" ]; then printf '%s\n' "$HOME/.local/bin/mflux-save"; return 0; fi
  return 1
}

HF_BIN="$(find_hf_bin || true)"
if [[ -z "$HF_BIN" && "$DRY_RUN" -eq 0 ]]; then
  echo "ERROR: huggingface CLI(hf 또는 huggingface-cli)가 없습니다." >&2
  echo "  설치: uv tool install \"mflux==${MFLUX_VERSION}\" (mflux 도구 폴더에 hf 가 함께 설치됨)" >&2
  echo "        또는 uv tool install huggingface_hub · https://huggingface.co/docs/huggingface_hub/guides/cli" >&2
  exit 1
fi
HF_BIN="${HF_BIN:-hf}"

echo "프리셋=$PRESET · 대상=$DEST · 모드=$([[ "$DRY_RUN" -eq 1 ]] && echo 'DRY-RUN' || echo '다운로드')"
if [[ "$DRY_RUN" -eq 0 ]]; then mkdir -p "$DEST" 2>/dev/null || true; fi

run_hf() {
  local folder="$1" repo="$2" sub="$3"
  local target="$DEST/$folder${sub:+/$sub}"
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "  [DRY-RUN] $HF_BIN download $repo --local-dir \"$target\""
  else
    echo "  [받는 중] $folder ← $repo"
    if "$HF_BIN" download "$repo" --local-dir "$target"; then
      DONE=$((DONE+1))
    else
      echo "  [실패] $folder — 다운로드 실패: $repo"
      FAILED=$((FAILED+1))
    fi
  fi
}

run_mflux() {
  local folder="$1" model="$2" quant="$3"
  local target="$DEST/$folder"
  local mflux_save="" show="" tmp=""
  if [ -f "$target/transformer/model.safetensors.index.json" ]; then
    echo "  [건너뜀] $folder — 이미 mflux q$quant 저장본이 있습니다"
    SKIPPED=$((SKIPPED+1))
    return 0
  fi
  if [ -e "$target" ]; then
    echo "  [건너뜀] $folder — 폴더가 있지만 mflux q$quant 저장본 구조(transformer/model.safetensors.index.json)가 아닙니다 (덮어쓰지 않음)"
    echo "           HF 원본을 그대로 받은 폴더라면 옮기거나 지운 뒤 다시 실행하세요: rm -rf \"$target\""
    SKIPPED=$((SKIPPED+1))
    return 0
  fi
  mflux_save="$(find_mflux_save || true)"
  if [[ "$DRY_RUN" -eq 1 ]]; then
    show="${mflux_save:-mflux-save}"
    echo "  [DRY-RUN] $show --model $model --quantize $quant --path \"$target\""
    return 0
  fi
  if [ -z "$mflux_save" ]; then
    echo "  [안내] $folder — mflux-save(mflux==$MFLUX_VERSION)가 없어 건너뜁니다."
    echo "         설치: uv tool install \"mflux==$MFLUX_VERSION\""
    echo "         실행 예정 명령: mflux-save --model $model --quantize $quant --path \"$target\""
    SKIPPED=$((SKIPPED+1))
    return 0
  fi
  echo "  [생성 중] $folder ← mflux-save --model $model --quantize $quant (HF 원본 32.45GB 경유 · 약 5분)"
  tmp="$(dirname "$target")/.$(basename "$target").tmp"
  rm -rf "$tmp"
  if ! "$mflux_save" --model "$model" --quantize "$quant" --path "$tmp"; then
    echo "  [실패] $folder — mflux-save 실패"
    rm -rf "$tmp"
    FAILED=$((FAILED+1))
    return 0
  fi
  if [ ! -f "$tmp/transformer/model.safetensors.index.json" ]; then
    echo "  [실패] $folder — 저장 결과 구조가 올바르지 않습니다"
    rm -rf "$tmp"
    FAILED=$((FAILED+1))
    return 0
  fi
  mv "$tmp" "$target"
  DONE=$((DONE+1))
  echo "  [완료] $folder — $target"
  echo "         [안내] HF 캐시에 원본(약 32.45GB)이 남습니다. 정리하려면: \"$HF_BIN\" cache delete $TURBO_HF_REPO"
}

run_loras() {
  local folder="$1"
  local ldir="$DEST/$folder"
  local tmpdir="$ldir/.download-tmp"
  local repo rev rfile lname size sha rnote dest gsize gsha got mname mnote

  if [[ "$DRY_RUN" -eq 1 ]]; then
    while IFS='|' read -r repo rev rfile lname size sha rnote; do
      [ -z "$repo" ] && continue
      echo "  [DRY-RUN] $HF_BIN download $repo $rfile --revision $rev --local-dir \"$tmpdir\" → $lname ($size B · SHA-256 검증)"
    done < <(loras_entries)
    while IFS='|' read -r mname mnote; do
      [ -z "$mname" ] && continue
      echo "  [수동] $folder/$mname — $mnote"
    done < <(lora_manual_entries)
    return 0
  fi

  mkdir -p "$ldir"

  while IFS='|' read -r repo rev rfile lname size sha rnote; do
    [ -z "$repo" ] && continue
    dest="$ldir/$lname"
    if [ -f "$dest" ]; then
      gsize="$(file_size "$dest")"
      if [ "$gsize" = "$size" ]; then
        gsha="$(sha256_file "$dest")"
        if [ "$gsha" = "$sha" ]; then
          echo "  [건너뜀] $folder/$lname — 이미 있고 SHA-256 일치"
          SKIPPED=$((SKIPPED+1))
          continue
        fi
        echo "  [다시 받기] $folder/$lname — 기존 파일 SHA-256 불일치 (크기는 일치)"
      else
        echo "  [다시 받기] $folder/$lname — 기존 파일 크기 불일치 ($gsize B ≠ $size B)"
      fi
    fi
    rm -rf "$tmpdir"
    mkdir -p "$tmpdir"
    echo "  [받는 중] $folder/$lname ← $repo/$rfile @ ${rev:0:12}… ($size B)"
    if ! "$HF_BIN" download "$repo" "$rfile" --revision "$rev" --local-dir "$tmpdir"; then
      echo "  [실패] $folder/$lname — 다운로드 실패: $repo"
      rm -rf "$tmpdir"
      FAILED=$((FAILED+1))
      continue
    fi
    got="$tmpdir/$rfile"
    if [ ! -f "$got" ]; then
      echo "  [실패] $folder/$lname — 받은 파일이 없습니다: $rfile"
      rm -rf "$tmpdir"
      FAILED=$((FAILED+1))
      continue
    fi
    gsize="$(file_size "$got")"
    if [ "$gsize" != "$size" ]; then
      echo "  [실패] $folder/$lname — 크기 불일치: $gsize B (기대 $size B)"
      rm -rf "$tmpdir"
      FAILED=$((FAILED+1))
      continue
    fi
    gsha="$(sha256_file "$got")"
    if [ "$gsha" != "$sha" ]; then
      echo "  [실패] $folder/$lname — SHA-256 불일치: $gsha (기대 $sha)"
      rm -rf "$tmpdir"
      FAILED=$((FAILED+1))
      continue
    fi
    mv "$got" "$dest"
    rm -rf "$tmpdir"
    DONE=$((DONE+1))
    echo "  [완료] $folder/$lname — SHA-256 OK · $dest"
  done < <(loras_entries)
  rm -rf "$tmpdir"

  while IFS='|' read -r mname mnote; do
    [ -z "$mname" ] && continue
    echo "  [수동] $folder/$mname — $mnote"
  done < <(lora_manual_entries)
}

run_assemble() {
  local folder="$1"
  local target="$DEST/$folder"
  local rc=0
  if [ ! -f "$ASSEMBLE_HELPER" ]; then
    echo "  [실패] $folder — 조립 스크립트가 없습니다: $ASSEMBLE_HELPER"
    FAILED=$((FAILED+1))
    return 0
  fi
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "  [DRY-RUN] bash scripts/assemble_qwen_omni.sh --model-dir \"$DEST\" --yes"
    bash "$ASSEMBLE_HELPER" --model-dir "$DEST" --dry-run
    return 0
  fi
  echo "  [조립] $folder — scripts/assemble_qwen_omni.sh 실행"
  bash "$ASSEMBLE_HELPER" --model-dir "$DEST" --yes || rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "  [실패] $folder — assemble_qwen_omni.sh 종료 코드 $rc"
    FAILED=$((FAILED+1))
    return 0
  fi
  if [ -f "$target/transformer/model.safetensors.index.json" ]; then
    echo "  [확인] $folder — 완성본 있음: $target"
    DONE=$((DONE+1))
  else
    echo "  [안내] $folder — 아직 없습니다. 위 안내(도구 설치 등)를 확인한 뒤 다시 실행하세요."
    SKIPPED=$((SKIPPED+1))
  fi
}

for tier in $WANT_TIERS; do
  echo
  echo "== $tier =="
  while IFS='|' read -r kind folder a b c; do
    [ -z "$kind" ] && continue
    case "$kind" in
      hf) run_hf "$folder" "$a" "$b" ;;
      mflux) run_mflux "$folder" "$a" "$b" ;;
      loras) run_loras "$folder" ;;
      assemble) run_assemble "$folder" ;;
    esac
  done < <(entries_for_preset "$tier")
done

echo
if [[ "$DRY_RUN" -eq 0 ]]; then
  echo "완료 요약: 완료=$DONE · 건너뜀=$SKIPPED · 실패=$FAILED"
fi
echo "완료 후 검증:"
echo "  python3 scripts/check_models.py --preset $PRESET --model-dir \"$DEST\""
if [[ "$FAILED" -ne 0 ]]; then exit 1; fi
exit 0
