#!/usr/bin/env bash
# upscale_video.sh — 2x video upscale (RealESRGAN_x4plus 4x -> Lanczos 2x, Spandrel PyTorch MPS + ffmpeg rawvideo pipe)
#
#   usage: upscale_video.sh <input.mp4> [output.mp4]
#   default output: <input stem>_2x.mp4 next to the input
#
# 512x768 -> 2048x3072 (RealESRGAN_x4plus) -> Lanczos 2x 1024x1536 inside the encoder pipe.
# Streams frames through memory (no temp PNGs). Original audio is copied (-c:a copy).
# Output is bt709 tagged and written atomically; on failure the input is left untouched.
set -euo pipefail

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
  echo "usage: $0 <input.mp4> [output.mp4]" >&2
  exit 2
fi

IN="$1"
if [ ! -f "$IN" ]; then
  echo "upscale_video.sh: input not found: $IN" >&2
  exit 2
fi

if [ "$#" -eq 2 ]; then
  OUT="$2"
else
  IN_DIR="$(cd "$(dirname -- "$IN")" && pwd)"
  IN_BASE="$(basename -- "$IN")"
  IN_STEM="${IN_BASE%.*}"
  IN_EXT="${IN_BASE##*.}"
  if [ "$IN_STEM" = "$IN_BASE" ]; then IN_EXT="mp4"; fi
  OUT="$IN_DIR/${IN_STEM}_2x.${IN_EXT}"
fi

export PATH="$HOME/.local/bin:$PATH"
PY="$HOME/upscalers/spandrel-venv/bin/python"
SCRIPT="$HOME/upscalers/upscale_pipe.py"
MODEL="${UPSCALE_MODEL:-$HOME/upscalers/models/2xNomosUni_span_multijpg.pth}"
OUT_SCALE="${UPSCALE_OUT_SCALE:-2}"

if [ ! -x "$PY" ]; then echo "upscale_video.sh: venv python not found: $PY" >&2; exit 2; fi
if [ ! -f "$SCRIPT" ]; then echo "upscale_video.sh: script not found: $SCRIPT" >&2; exit 2; fi

exec "$PY" "$SCRIPT" --input "$IN" --output "$OUT" --model "$MODEL" --out-scale "$OUT_SCALE"
