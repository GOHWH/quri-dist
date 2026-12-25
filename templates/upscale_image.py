#!/usr/bin/env python3
"""Single-image 2x upscaler via Spandrel (PyTorch MPS, fp16 by default).

Default model: ~/upscalers/models/2xNomosUni_span_multijpg.pth (SPAN, scale 2)

    image (Pillow: EXIF-transpose -> RGB)
        -> [1, 3, H, W] float tensor on MPS (fp16; --no-fp16 = fp32)
        -> spandrel model in torch.inference_mode() (single pass)
        -> clamp [0, 1] -> uint8 RGB -> lossless PNG (atomic .partial -> rename)

Usage:
    upscale_image.py <input> [output.png] [--model PATH] [--no-fp16] [--device mps]
Default output: <input stem>_2x.png next to the input.
Prints input/output size, exact elapsed seconds, and a RESULT {json} line.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import spandrel
import torch
from PIL import Image, ImageOps

DEFAULT_MODEL = str(Path.home() / "upscalers/models/2xNomosUni_span_multijpg.pth")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("output", nargs="?", default="")
    ap.add_argument("--model", default=os.environ.get("UPSCALE_IMAGE_MODEL", DEFAULT_MODEL))
    ap.add_argument("--device", default="mps")
    ap.add_argument("--no-fp16", action="store_true", help="use fp32 instead of fp16 on MPS")
    args = ap.parse_args()

    inp = Path(args.input).expanduser()
    if not inp.is_file():
        print(f"upscale_image.py: input not found: {inp}", file=sys.stderr)
        sys.exit(2)
    out = Path(args.output).expanduser() if args.output else inp.with_name(inp.stem + "_2x.png")
    if out.resolve() == inp.resolve():
        print("upscale_image.py: output must differ from input", file=sys.stderr)
        sys.exit(2)
    out.parent.mkdir(parents=True, exist_ok=True)

    model_path = Path(args.model).expanduser()
    if not model_path.is_file():
        print(f"upscale_image.py: model not found: {model_path}", file=sys.stderr)
        sys.exit(2)

    device = torch.device(args.device if (args.device != "mps" or torch.backends.mps.is_available()) else "cpu")
    use_fp16 = device.type == "mps" and not args.no_fp16
    dtype = torch.float16 if use_fp16 else torch.float32

    t_all = time.perf_counter()

    # --- load & prepare image ---
    with Image.open(inp) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        w, h = im.size
        arr = np.asarray(im, dtype=np.float32) / 255.0
    x = torch.from_numpy(arr).permute(2, 0, 1).unsqueeze(0).contiguous().to(device=device, dtype=dtype)

    # --- model ---
    desc = spandrel.ModelLoader().load_from_file(str(model_path))
    desc = desc.to(device=device, dtype=dtype)
    desc.eval()
    scale = int(desc.scale)

    if device.type == "mps":
        torch.mps.synchronize()
    t0 = time.perf_counter()
    with torch.inference_mode():
        y = desc(x)
    if device.type == "mps":
        torch.mps.synchronize()
    infer_s = time.perf_counter() - t0

    out_arr = y.detach().squeeze(0).clamp(0.0, 1.0).float().cpu().numpy()
    out_arr = np.transpose(out_arr, (1, 2, 0))
    out_arr = np.clip(np.rint(out_arr * 255.0), 0, 255).astype(np.uint8)
    out_h, out_w = int(out_arr.shape[0]), int(out_arr.shape[1])
    img_out = Image.fromarray(out_arr)

    tmp = out.with_name(out.name + ".partial")
    try:
        img_out.save(tmp, format="PNG", compress_level=6)
        os.replace(tmp, out)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise

    elapsed = time.perf_counter() - t_all
    size = out.stat().st_size
    result = {
        "input": str(inp),
        "output": str(out),
        "in_w": w,
        "in_h": h,
        "out_w": out_w,
        "out_h": out_h,
        "scale": scale,
        "model": model_path.name,
        "arch": desc.architecture.name,
        "device": str(device),
        "dtype": str(dtype),
        "infer_s": round(infer_s, 3),
        "elapsed_s": round(elapsed, 3),
        "in_bytes": inp.stat().st_size,
        "out_bytes": size,
    }
    print(f"[upscale_image] {inp.name} ({w}x{h}) -> {out.name} ({out_w}x{out_h}) "
          f"model={model_path.name} device={device} dtype={dtype}", flush=True)
    print(f"[upscale_image] elapsed: {elapsed:.2f}s (infer {infer_s:.2f}s), "
          f"input {inp.stat().st_size} bytes -> output {size} bytes", flush=True)
    print("RESULT " + json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
