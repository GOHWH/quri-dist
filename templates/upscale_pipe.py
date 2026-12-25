#!/usr/bin/env python3
"""Video upscaler via Spandrel (PyTorch MPS) + ffmpeg rawvideo pipes.

Default model: 2xNomosUni_span_multijpg.pth (4x RRDBNet) -> Lanczos 2x downscale in
the encoder pipe (512x768 -> 2048x3072 -> 1024x1536). Zero temp PNG files —
every frame stays in memory:

    ffmpeg decode (stdout, rgb24, e.g. 512x768)
        -> one frame [1, 3, H, W] on MPS (--batch default 1: x4 tensors are 2048x3072)
        -> spandrel model in fp16 (--fp16 default on MPS; --no-fp16 = fp32)
        -> clamp [0, 1] -> uint8 rgb24 (e.g. 2048x3072)
        -> ffmpeg encode: -vf scale=<w*2>:<h*2>:flags=lanczos (bt709) -> libx264 yuv420p bt709 tagged
           + original audio copied (-c:a copy)

Output is written atomically (``<out>.partial.mp4`` -> rename) and removed on
any failure, so a broken run never leaves a half-written video behind.

Knobs (all reversible from the CLI / environment):
    --out-scale N        (env UPSCALE_OUT_SCALE)  default: 2 when model scale > 2, else model scale
                         (below the model scale -> Lanczos downscale inside the encoder pipe, no temp files)
    --fp16 / --no-fp16   (env UPSCALE_FP16=0)      default: on for MPS
    --batch N            (env UPSCALE_BATCH=1)     default: 1 (x4plus outputs 2048x3072 tensors per frame)

Usage:
    upscale_pipe.py --input in.mp4 --output out.mp4 [--model PATH] [--out-scale 2] [--crf 17]
                    [--batch 1] [--fp16 | --no-fp16]
"""
from __future__ import annotations

import argparse
import json
import os
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import torch
import spandrel

DEFAULT_MODEL = str(Path.home() / "upscalers/models/2xNomosUni_span_multijpg.pth")
DEFAULT_BATCH = 4
DEFAULT_OUT_SCALE = 2  # used when the model's native scale is larger (x4plus: 4x -> Lanczos 2x)


def _tool(name: str) -> str:
    env = os.environ.get(name.upper())
    if env:
        return env
    found = shutil.which(name)
    if found:
        return found
    cand = Path.home() / ".local/bin" / name
    if cand.exists():
        return str(cand)
    return name


FFMPEG = _tool("ffmpeg")
FFPROBE = _tool("ffprobe")


def _env_bool(name: str, default: bool) -> bool:
    val = os.environ.get(name)
    if val is None or val.strip() == "":
        return default
    return val.strip().lower() not in ("0", "false", "no", "off")


def _env_int(name: str, default: int) -> int:
    val = os.environ.get(name)
    if val is None or val.strip() == "":
        return default
    try:
        return int(val)
    except ValueError:
        return default


def _rational_fps(v: dict) -> str:
    for key in ("r_frame_rate", "avg_frame_rate"):
        val = (v.get(key) or "").strip()
        if val and not val.startswith("0/") and val != "0":
            return val
    return "24/1"


def probe(path: Path) -> dict:
    cmd = [
        FFPROBE, "-v", "error",
        "-show_entries",
        "stream=index,codec_type,codec_name,width,height,r_frame_rate,avg_frame_rate,nb_frames,pix_fmt,sample_rate,channels"
        ":format=duration,size",
        "-of", "json", str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed (rc={res.returncode}): {res.stderr.strip()[:400]}")
    info = json.loads(res.stdout or "{}")
    streams = info.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    if v is None:
        raise RuntimeError(f"no video stream in {path}")
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    width, height = int(v["width"]), int(v["height"])
    if width <= 0 or height <= 0:
        raise RuntimeError(f"bad video size: {width}x{height}")
    nb = v.get("nb_frames")
    try:
        nb_frames = int(nb) if nb else None
    except ValueError:
        nb_frames = None
    fmt = info.get("format") or {}
    return {
        "width": width,
        "height": height,
        "fps": _rational_fps(v),
        "nb_frames": nb_frames,
        "duration": float(fmt.get("duration") or 0.0) or None,
        "size": int(fmt.get("size") or 0) or None,
        "video_codec": v.get("codec_name"),
        "pix_fmt": v.get("pix_fmt"),
        "has_audio": a is not None,
        "audio_codec": (a or {}).get("codec_name"),
        "audio_rate": (a or {}).get("sample_rate"),
        "audio_channels": (a or {}).get("channels"),
    }


def _peak_rss_mb() -> float:
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # macOS reports bytes, Linux reports KiB.
    return rss / (1024.0 * 1024.0) if sys.platform == "darwin" else rss / 1024.0


def _tail(fobj, limit: int = 1500) -> str:
    try:
        fobj.flush()
        fobj.seek(0)
        data = fobj.read()
        if isinstance(data, bytes):
            data = data.decode("utf-8", "replace")
        return data.strip()[-limit:]
    except Exception:
        return ""


def _close_quiet(pipe) -> None:
    try:
        if pipe is not None and not pipe.closed:
            pipe.close()
    except Exception:
        pass


def _stop_proc(proc) -> None:
    if proc is None:
        return
    try:
        if proc.stdin is not None:
            _close_quiet(proc.stdin)
        if proc.stdout is not None:
            _close_quiet(proc.stdout)
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        else:
            proc.wait(timeout=5)
    except Exception:
        pass


def _read_exact(stream, nbytes: int) -> bytes:
    """Read exactly nbytes from a pipe (or fewer only at EOF)."""
    first = stream.read(nbytes)
    if not first or len(first) == nbytes:
        return first or b""
    parts = [first]
    got = len(first)
    while got < nbytes:
        chunk = stream.read(nbytes - got)
        if not chunk:
            break
        parts.append(chunk)
        got += len(chunk)
    return b"".join(parts)


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="2x video upscale via Spandrel MPS model + ffmpeg rawvideo pipes (no temp PNGs).")
    ap.add_argument("--input", "-i", required=True, help="input video (mp4 etc.)")
    ap.add_argument("--output", "-o", required=True, help="output video path")
    ap.add_argument("--model", default=os.environ.get("UPSCALE_MODEL") or DEFAULT_MODEL)
    ap.add_argument("--device", default=os.environ.get("UPSCALE_DEVICE", "mps"))
    ap.add_argument("--crf", type=int, default=int(os.environ.get("UPSCALE_CRF", "17")))
    ap.add_argument("--preset", default=os.environ.get("UPSCALE_PRESET", "medium"))
    ap.add_argument("--out-scale", type=int, default=(_env_int("UPSCALE_OUT_SCALE", 0) or None),
                    help="final output scale relative to the input (default: 2 when the model scale > 2, "
                         "else the model scale). Below the model scale, the frame is Lanczos-downscaled "
                         "inside the encoder pipe via -vf scale=W:H:flags=lanczos (no temp files).")
    ap.add_argument("--batch", type=int, default=_env_int("UPSCALE_BATCH", DEFAULT_BATCH),
                    help=f"frames per forward pass (default {DEFAULT_BATCH}; 1 = one frame per forward)")
    ap.add_argument("--fp16", action=argparse.BooleanOptionalAction,
                    default=_env_bool("UPSCALE_FP16", True),
                    help="cast model + input to float16 on MPS (default on; --no-fp16 = fp32)")
    ap.add_argument("--no-warmup", action="store_true")
    ap.add_argument("--json", default="", help="optional path to write the run summary as JSON")
    args = ap.parse_args(argv)
    if args.batch < 1:
        ap.error("--batch must be >= 1")
    if args.out_scale is not None and args.out_scale < 1:
        ap.error("--out-scale must be >= 1")
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    t_proc0 = time.perf_counter()

    inp = Path(args.input).expanduser().resolve()
    out = Path(args.output).expanduser().resolve()
    model_path = Path(args.model).expanduser()

    if not inp.is_file():
        print(f"[upscale_pipe] ERROR: input not found: {inp}", file=sys.stderr, flush=True)
        return 2
    if not model_path.is_file():
        print(f"[upscale_pipe] ERROR: model not found: {model_path}", file=sys.stderr, flush=True)
        return 2
    if inp == out:
        print("[upscale_pipe] ERROR: output must differ from input", file=sys.stderr, flush=True)
        return 2

    try:
        info = probe(inp)
    except Exception as e:
        print(f"[upscale_pipe] ERROR: {e}", file=sys.stderr, flush=True)
        return 2

    w, h, fps = info["width"], info["height"], info["fps"]
    total_hint = info["nb_frames"]
    audio_desc = (f"{info['audio_codec']} {info['audio_rate']}Hz {info['audio_channels']}ch"
                  if info["has_audio"] else "none")
    print(f"[upscale_pipe] input : {inp} ({w}x{h} @ {fps} fps, frames={total_hint}, audio={audio_desc})", flush=True)

    device = torch.device(args.device)
    if device.type == "mps" and not torch.backends.mps.is_available():
        print("[upscale_pipe] WARNING: MPS unavailable, falling back to CPU", flush=True)
        device = torch.device("cpu")

    batch = max(1, int(args.batch))
    use_fp16 = bool(args.fp16) and device.type == "mps"
    if args.fp16 and device.type != "mps":
        print(f"[upscale_pipe] note: fp16 is only used on MPS (device={device}), running fp32", flush=True)
    dtype = torch.float16 if use_fp16 else torch.float32

    t0 = time.perf_counter()
    desc = spandrel.ModelLoader().load_from_file(str(model_path))
    desc.to(device=device)
    desc.eval()
    if use_fp16:
        try:
            # Cast inside inference_mode so the half params stay inference tensors
            # (every forward below runs inside torch.inference_mode() as well).
            with torch.inference_mode():
                desc.half()
        except Exception as e:
            print(f"[upscale_pipe] WARNING: fp16 cast failed ({type(e).__name__}: {e}); "
                  f"reloading model in fp32", flush=True)
            desc = spandrel.ModelLoader().load_from_file(str(model_path))
            desc.to(device=device)
            desc.eval()
            use_fp16 = False
            dtype = torch.float32
    scale = int(desc.scale)
    model_w, model_h = w * scale, h * scale
    if args.out_scale is None:
        out_scale = DEFAULT_OUT_SCALE if scale > DEFAULT_OUT_SCALE else scale
    else:
        out_scale = int(args.out_scale)
    if out_scale > scale:
        print(f"[upscale_pipe] ERROR: --out-scale {out_scale} exceeds the model scale {scale}",
              file=sys.stderr, flush=True)
        return 2
    out_w, out_h = w * out_scale, h * out_scale
    if out_scale != scale:
        # Lanczos downscale inside the encoder pipe (rgb24 -> yuv420p, bt709 matrix).
        downscale_vf = (f"scale={out_w}:{out_h}:flags=lanczos:out_color_matrix=bt709:out_range=tv,unsharp=5:5:0.4:5:5:0.0,noise=alls=3:allf=t+u,format=yuv420p")
    else:
        downscale_vf = "scale=out_color_matrix=bt709:out_range=tv,unsharp=5:5:0.4:5:5:0.0,noise=alls=3:allf=t+u,format=yuv420p"
    load_s = time.perf_counter() - t0
    print(f"[upscale_pipe] model : {model_path.name} arch={desc.architecture.name} scale={scale} "
          f"device={device} dtype={dtype} batch={batch} out_scale={out_scale} "
          f"({out_w}x{out_h}{' via Lanczos' if downscale_vf else ''}) ({load_s:.2f}s)", flush=True)

    # Warmup: run the graph once (same batch shape + dtype) so the timed loop reflects steady state.
    warm_s = 0.0
    if not args.no_warmup:
        tw = time.perf_counter()
        with torch.inference_mode():
            xw = torch.zeros((batch, 3, h, w), dtype=dtype, device=device)
            yw = desc(xw)
            if device.type == "mps":
                torch.mps.synchronize()
            if tuple(yw.shape[-2:]) != (model_h, model_w):
                print(f"[upscale_pipe] WARNING: model output {tuple(yw.shape)} does not match expected "
                      f"{model_w}x{model_h} (scale={scale})", flush=True)
            del xw, yw
        warm_s = time.perf_counter() - tw
        print(f"[upscale_pipe] warmup: {warm_s:.2f}s (batch={batch}, dtype={dtype})", flush=True)

    out.parent.mkdir(parents=True, exist_ok=True)
    suffix = out.suffix or ".mp4"
    tmp_out = out.with_name(out.stem + ".partial" + suffix)
    if tmp_out == out:
        tmp_out = out.with_name(out.name + ".partial.mp4")
    if tmp_out.exists():
        tmp_out.unlink()

    dec_cmd = [
        FFMPEG, "-v", "error", "-i", str(inp), "-map", "0:v:0",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    enc_cmd = [
        FFMPEG, "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{model_w}x{model_h}", "-r", fps, "-i", "-",
    ]
    if info["has_audio"]:
        enc_cmd += ["-i", str(inp), "-map", "0:v:0", "-map", "1:a:0", "-c:a", "copy"]
    else:
        enc_cmd += ["-map", "0:v:0"]
    if downscale_vf:
        enc_cmd += ["-vf", downscale_vf]
    enc_cmd += [
        "-c:v", "libx264", "-preset", args.preset, "-crf", str(args.crf),
        "-pix_fmt", "yuv420p",
        # bt709 tags: -colorspace also switches swscale's rgb24->yuv420p matrix to bt709;
        # the x264 params make sure primaries/transfer actually land in the H.264 VUI
        # (ffmpeg 9.1's libx264 wrapper only forwards colorspace + range on its own).
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-movflags", "+faststart", str(tmp_out),
    ]

    frame_bytes = w * h * 3
    batch_bytes = frame_bytes * batch
    written = 0
    infer_ms: list[float] = []   # per-frame inference ms (batch time / n)
    frame_ms: list[float] = []   # per-frame end-to-end ms (decode + infer + write) / n
    batch_ms: list[float] = []   # wall ms per forward batch
    dec_err = tempfile.TemporaryFile()
    enc_err = tempfile.TemporaryFile()
    dec = enc = None
    ok = False
    err = None
    t_pipe0 = time.perf_counter()

    try:
        dec = subprocess.Popen(dec_cmd, stdout=subprocess.PIPE, stderr=dec_err, stdin=subprocess.DEVNULL)
        enc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=enc_err)

        while True:
            t_b0 = time.perf_counter()
            buf = _read_exact(dec.stdout, batch_bytes)
            if not buf:
                break
            if len(buf) % frame_bytes != 0:
                raise RuntimeError(f"decode produced a short frame ({len(buf) % frame_bytes} of {frame_bytes} bytes)")
            n = len(buf) // frame_bytes  # == batch, or smaller for the final partial batch
            prev_written = written
            written += n

            with torch.inference_mode():
                x = (torch.frombuffer(bytearray(buf), dtype=torch.uint8)
                     .reshape(n, h, w, 3).permute(0, 3, 1, 2).contiguous()
                     .to(device=device, dtype=torch.float32))
                x.div_(255.0)
                if use_fp16:
                    x = x.half()
                t_i0 = time.perf_counter()
                y = desc(x)
                if device.type == "mps":
                    torch.mps.synchronize()
                t_i1 = time.perf_counter()
                y = y.clamp_(0.0, 1.0).mul_(255.0).round_().clamp_(0.0, 255.0).to(torch.uint8)
                out_np = y.permute(0, 2, 3, 1).contiguous().to("cpu").numpy()
            if out_np.shape != (n, model_h, model_w, 3):
                raise RuntimeError(f"unexpected output shape {out_np.shape}, expected {(n, model_h, model_w, 3)}")
            for k in range(n):
                enc.stdin.write(out_np[k].tobytes())
            del x, y, out_np
            t_b1 = time.perf_counter()

            infer_ms.append((t_i1 - t_i0) * 1000.0 / n)
            frame_ms.append((t_b1 - t_b0) * 1000.0 / n)
            batch_ms.append((t_b1 - t_b0) * 1000.0)
            if written // 24 > prev_written // 24 or (total_hint and written == total_hint):
                el = time.perf_counter() - t_pipe0
                print(f"[upscale_pipe] frame {written}/{total_hint or '?'} elapsed {el:.1f}s "
                      f"({el / written * 1000:.0f} ms/frame end-to-end)", flush=True)

        enc.stdin.flush()
        enc.stdin.close()
        _close_quiet(dec.stdout)
        dec_rc = dec.wait()
        enc_rc = enc.wait()

        if dec_rc != 0:
            raise RuntimeError(f"decode ffmpeg failed (rc={dec_rc})")
        if enc_rc != 0:
            raise RuntimeError(f"encode ffmpeg failed (rc={enc_rc})")
        if written == 0:
            raise RuntimeError("no frames were decoded")
        if not tmp_out.exists() or tmp_out.stat().st_size == 0:
            raise RuntimeError("encoder produced no output file")
        os.replace(tmp_out, out)
        ok = True
    except BaseException as e:  # KeyboardInterrupt included
        err = "interrupted" if isinstance(e, KeyboardInterrupt) else f"{type(e).__name__}: {e}"
    finally:
        if not ok:
            _stop_proc(enc)
            _stop_proc(dec)
            try:
                if tmp_out.exists():
                    tmp_out.unlink()
            except OSError:
                pass

    if not ok:
        for tag, fobj in (("decode", dec_err), ("encode", enc_err)):
            tail = _tail(fobj)
            if tail:
                print(f"[upscale_pipe] {tag} ffmpeg stderr:\n{tail}", file=sys.stderr, flush=True)
        _close_quiet(dec_err)
        _close_quiet(enc_err)
        print(f"[upscale_pipe] FAILED after {written} frames ({err}) — partial output removed, original untouched",
              file=sys.stderr, flush=True)
        return 130 if err == "interrupted" else 1

    _close_quiet(dec_err)
    _close_quiet(enc_err)

    t_pipe = time.perf_counter() - t_pipe0
    t_all = time.perf_counter() - t_proc0
    size = out.stat().st_size

    def _st(vals: list[float]) -> str:
        if not vals:
            return "n/a"
        return (f"mean={statistics.mean(vals):.1f} median={statistics.median(vals):.1f} "
                f"min={min(vals):.1f} max={max(vals):.1f}")

    result = {
        "input": str(inp),
        "output": str(out),
        "model": str(model_path),
        "arch": desc.architecture.name,
        "scale": scale,
        "out_scale": out_scale,
        "model_out_size": [model_w, model_h],
        "downscale_vf": downscale_vf or None,
        "device": str(device),
        "dtype": str(dtype).replace("torch.", ""),
        "fp16": use_fp16,
        "batch": batch,
        "in_size": [w, h],
        "out_size": [out_w, out_h],
        "fps": fps,
        "frames": written,
        "batches": len(batch_ms),
        "has_audio": info["has_audio"],
        "audio_codec": info["audio_codec"],
        "pipe_wall_s": round(t_pipe, 3),
        "total_wall_s": round(t_all, 3),
        "model_load_s": round(load_s, 3),
        "warmup_s": round(warm_s, 3),
        "frame_ms_mean": round(statistics.mean(frame_ms), 1) if frame_ms else None,
        "frame_ms_median": round(statistics.median(frame_ms), 1) if frame_ms else None,
        "frame_ms_min": round(min(frame_ms), 1) if frame_ms else None,
        "frame_ms_max": round(max(frame_ms), 1) if frame_ms else None,
        "infer_ms_mean": round(statistics.mean(infer_ms), 1) if infer_ms else None,
        "infer_ms_median": round(statistics.median(infer_ms), 1) if infer_ms else None,
        "infer_ms_min": round(min(infer_ms), 1) if infer_ms else None,
        "infer_ms_max": round(max(infer_ms), 1) if infer_ms else None,
        "batch_ms_mean": round(statistics.mean(batch_ms), 1) if batch_ms else None,
        "batch_ms_median": round(statistics.median(batch_ms), 1) if batch_ms else None,
        "peak_rss_mib": round(_peak_rss_mb(), 1),
        "output_bytes": size,
        "crf": args.crf,
        "preset": args.preset,
        "colorspace": "bt709",
    }

    print(f"[upscale_pipe] DONE : {written} frames -> {out_w}x{out_h} in {t_pipe:.2f}s end-to-end "
          f"({t_pipe / written:.3f} s/frame, {written / t_pipe:.2f} fps) "
          f"[dtype={result['dtype']} batch={batch}]", flush=True)
    print(f"[upscale_pipe] stats: frame {_st(frame_ms)} ms | infer {_st(infer_ms)} ms | "
          f"batch {_st(batch_ms)} ms | load {load_s:.2f}s | warmup {warm_s:.2f}s | "
          f"total wall {t_all:.2f}s | peak RSS {_peak_rss_mb():.0f} MiB", flush=True)
    print(f"[upscale_pipe] output: {out} ({size} bytes, {size / 1024 / 1024:.2f} MiB)", flush=True)
    print("[upscale_pipe] RESULT " + json.dumps(result, ensure_ascii=False), flush=True)

    if args.json:
        Path(args.json).expanduser().write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
