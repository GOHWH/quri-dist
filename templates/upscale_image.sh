#!/usr/bin/env bash
# upscale_image.sh — 2x single-image upscale (Spandrel 2xNomosUni SPAN, PyTorch MPS + fp16 -> lossless PNG)
#
#   usage: upscale_image.sh <input.png|jpg|jpeg|webp|bmp> [output.png]
#   default output: ~/images/<input stem>_2x.png
#
# One inference pass; the PNG is written atomically (.partial -> rename) and
# the input is left untouched. Set UPSCALE_IMAGE_FP16=0 for fp32.
set -euo pipefail

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
  echo "usage: $0 <input image> [output.png]" >&2
  exit 2
fi

IN="$1"
if [ ! -f "$IN" ]; then
  echo "upscale_image.sh: input not found: $IN" >&2
  exit 2
fi

if [ "$#" -eq 2 ]; then
  OUT="$2"
else
  IN_BASE="$(basename -- "$IN")"
  IN_STEM="${IN_BASE%.*}"
  OUT="$HOME/images/${IN_STEM}_2x.png"
fi

PY="$HOME/upscalers/spandrel-venv/bin/python"
SCRIPT="$HOME/upscalers/upscale_image.py"
MODEL="${UPSCALE_IMAGE_MODEL:-$HOME/upscalers/models/2xNomosUni_span_multijpg.pth}"
FP16_ARG=""
if [ "${UPSCALE_IMAGE_FP16:-1}" = "0" ]; then FP16_ARG="--no-fp16"; fi

if [ ! -x "$PY" ]; then echo "upscale_image.sh: venv python not found: $PY" >&2; exit 2; fi
if [ ! -f "$SCRIPT" ]; then echo "upscale_image.sh: script not found: $SCRIPT" >&2; exit 2; fi
if [ ! -f "$MODEL" ]; then echo "upscale_image.sh: model not found: $MODEL" >&2; exit 2; fi

exec "$PY" "$SCRIPT" "$IN" "$OUT" --model "$MODEL" $FP16_ARG
