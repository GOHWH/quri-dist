#!/usr/bin/env bash
# run_ltx_25.sh — LTX 2.5 q8 (dgrauet/ltx-2.5-mlx-q8) 일반 영상용 래퍼
#   run_ltx_10eros.sh 와 같은 안전 패턴을 따르되, LTX 2.5 전용 규칙을 적용한다.
#   1) ~/images/.image-edit.lock 공유 락 확보 (이미지 생성·편집·10Eros와 동시 실행 방지)
#   2) oMLX API로 현재 채팅 모델만 언로드 (200/202/204/404=정상 처리, Open WebUI · Supertonic TTS · oMLX 서버는 유지)
#   3) LTX 2.5 q8 (--distilled --low-ram, 랜덤 시드) 1차 generate — 기본 512x768, 121f(24fps, 5.04초)
#      * --gemma 생략: 2.5 팩에 번들된 Gemma-4 12B int8 (text_encoder.safetensors + text_encoder_config.json)을
#        ltx-2-mlx 가 팩 증거로 자동 선택한다(select_text_encoder() == "gemma4"). 절대 gemma-3 경로를 넘기지 말 것!
#      * --enhance-prompt 금지 (enhance 는 Gemma-3 전용), --nag/--negative-prompt 미사용 (10Eros 인물용 네거티브는 일반 영상에 부적합)
#      * LTX2_COMPUTE_DTYPE=float16 기본 주입 (지원값: float32(기본)·float16·bfloat16, env 로 덮어쓰기 가능)
#   4) 기본으로 ltx-2-mlx extend --distilled --low-ram 으로 이어 붙이기 — LTX 2.5 도 10Eros 와 같은 5+4(9.04초) 기본
#      * LTX_EXT_FRAMES 기본 12 (= +12 latent = +96f = +4초 → 121+96 = 217f, 24fps = 9.04초).
#        LTX_EXT_FRAMES=0 이면 단발 121f(5초).
#      * 1차 실측(5초 단발 = 2분 27초, 스왑 1,427→1,403MB 여유)을 근거로 5+4 기본 전환.
#      * EXTEND_PROMPT 가 비어 있으면(공백만 포함) 1차 prompt 를 그대로 쓴다.
#   5) 완료 후 임시 1차 파일 정리; 큐리 모델은 다음 대화 때 oMLX가 자동 재로드
#   6) UPSCALE=1 이면 ltx-2-mlx 종료(Metal 메모리 해제) 뒤 upscale_video.sh 로 2배 업스케일(1024x1536) 후처리, 성공 시 원본 교체 (기본 1=켜짐)
#   7) 공유 락(.image-edit.lock)은 2배 업스케일까지 끝난 뒤 finally 에서 해제 (오류·중단 시에도 해제)
#   8) DRY_RUN=1 이면 락·언로드·생성 없이 실행 예정인 ltx-2-mlx 명령과 환경만 출력하고 종료 (ltx-2-mlx argparse 파싱 검증 포함)
set -euo pipefail

export PATH="$HOME/.local/bin:$PATH"

PROMPT="${1:-a cat walking on the beach at sunset}"
OUT="${2:-$HOME/ltx-test-25.mp4}"
WIDTH="${WIDTH:-512}"          # 가로로 쓰려면 WIDTH=768 HEIGHT=512
HEIGHT="${HEIGHT:-768}"
FRAMES="${FRAMES:-121}"        # 121f @ 24fps = 5.04초
FPS="${FPS:-24}"
EXTEND_FRAMES="${LTX_EXT_FRAMES:-12}"  # latent frames (1 = 8 pixel frames = 0.33초). 12 = 5+4 (217f = 9.04초, 기본). 0 = 단발 121f(5초)
EXTEND_PROMPT="${EXTEND_PROMPT:-$PROMPT}"
MODEL_DIR="${MODEL_DIR:-{{LTX25_MODEL_DIR}}}"
CHAT_MODEL_ID="${CHAT_MODEL_ID:-Swift-Qwen4-35B-A3B-Heretic-Multilingual-Fix-MLX-Splash-4bit}"
LOCK_FILE="$HOME/images/.image-edit.lock"
UPSCALE="${UPSCALE:-1}"        # 1 = ltx 종료 뒤 2x post-upscale (Spandrel 2xNomosUni) under the same lock
LTX2_COMPUTE_DTYPE="${LTX2_COMPUTE_DTYPE:-float16}"
DRY_RUN="${DRY_RUN:-0}"
LTX_LORA="${LTX_LORA:-}"          # anime 모드: LoRA 파일 경로 (AI_SSD). 비우면 순정
LTX_LORA_STRENGTH="${LTX_LORA_STRENGTH:-1.0}"
export LTX2_COMPUTE_DTYPE

mkdir -p "$HOME/images"

python3 - "$LOCK_FILE" "$CHAT_MODEL_ID" "$PROMPT" "$EXTEND_PROMPT" "$OUT" "$HEIGHT" "$WIDTH" "$FRAMES" "$FPS" "$EXTEND_FRAMES" "$MODEL_DIR" "$UPSCALE" "$LTX2_COMPUTE_DTYPE" "$DRY_RUN" "$LTX_LORA" "$LTX_LORA_STRENGTH" << 'PY'
import fcntl, os, subprocess, sys, time, urllib.error, urllib.request

lock_path, model_id, prompt, ext_prompt, out, h, w, frames, fps, ext_frames, model_dir, upscale_flag, compute_dtype, dry_run, ltx_lora, ltx_lora_strength = sys.argv[1:]
ext_frames_i = int(ext_frames)
# Safety: an empty/whitespace EXTEND_PROMPT falls back to the stage-1 prompt.
ext_prompt = (ext_prompt or "").strip() or prompt
ltx_bin = os.path.expanduser("~/ltx-2-mlx-venv/bin/ltx-2-mlx")
venv_python = os.path.expanduser("~/ltx-2-mlx-venv/bin/python")
stage1_out = out if ext_frames_i <= 0 else f"{out}.part1.mp4"

# Stage 1: generate (random seed; no --seed flag)
#   --gemma is intentionally NOT passed: the 2.5 pack bundles Gemma-4 (text_encoder.safetensors)
#   and ltx-2-mlx selects it from the pack itself (select_text_encoder() == "gemma4").
#   --enhance-prompt / --nag / --negative-prompt are not used.
cmd1 = [
    ltx_bin, "generate",
    "--model", model_dir,
    "--distilled", "--low-ram",
    "-H", str(h), "-W", str(w), "-f", str(frames), "--frame-rate", str(fps),
    "--prompt", prompt,
] + (["--lora", ltx_lora, str(ltx_lora_strength)] if ltx_lora else []) + (["--image", os.environ["LTX_IMAGE"]] if os.environ.get("LTX_IMAGE") else []) + [
    "-o", stage1_out,
]

# Stage 2: optional auto-extend (random seed; outputs single merged mp4)
cmd2 = None
if ext_frames_i > 0:
    cmd2 = [
        ltx_bin, "extend",
        "--model", model_dir,
        "--distilled", "--low-ram",
        "--video", stage1_out,
        "--extend-frames", str(ext_frames_i),
        "--direction", "after",
        "--prompt", ext_prompt,
        "-o", out,
    ]

if dry_run == "1":
    print("[ltx25] DRY_RUN=1 — no lock, no unload, no generation", flush=True)
    print(f"[ltx25] env: LTX2_COMPUTE_DTYPE={compute_dtype} WIDTH={w} HEIGHT={h} FRAMES={frames} FPS={fps} LTX_EXT_FRAMES={ext_frames_i} UPSCALE={upscale_flag}", flush=True)
    try:
        total_frames = int(frames) + (ext_frames_i * 8 if ext_frames_i > 0 else 0)
        print(f"[ltx25] expected clip: {total_frames}f @ {fps}fps = {total_frames / float(fps):.2f}s (prompt={prompt!r} / extend_prompt={ext_prompt!r})", flush=True)
    except Exception:
        pass
    print(f"[ltx25] model_dir: {model_dir} (exists={os.path.isdir(model_dir)}, bundled_text_encoder={os.path.isfile(os.path.join(model_dir, 'text_encoder.safetensors'))})", flush=True)
    all_args = (cmd1 or []) + (cmd2 or [])
    print(f"[ltx25] forbidden flags passed: --gemma={'--gemma' in all_args} --enhance-prompt={'--enhance-prompt' in all_args} (both must be False — bundled Gemma-4 is auto-selected, enhance-prompt is Gemma-3 only)", flush=True)
    print("[ltx25] stage1:", " ".join(cmd1), flush=True)
    print("[ltx25] stage2:", " ".join(cmd2) if cmd2 else "skipped (LTX_EXT_FRAMES=0 -> single clip)", flush=True)
    up_script = os.path.expanduser("~/qwen-workspace/upscale_video.sh")
    up_out = f"{out}.2x.mp4"
    if upscale_flag == "1":
        print(f"[ltx25] stage3: {up_script} {out} {up_out} -> replace {out}", flush=True)
    else:
        print("[ltx25] stage3: skipped (UPSCALE=0)", flush=True)
    # Validate the ltx-2-mlx command lines against the actual argparse parser (no model load).
    checker = (
        "import json, sys\n"
        "from ltx_pipelines_mlx.cli import _build_parser\n"
        "parser = _build_parser()\n"
        "for argv in json.loads(sys.argv[1]):\n"
        "    ns = parser.parse_args(argv)\n"
        "    print('ARGV OK:', argv[0], 'distilled=', getattr(ns, 'distilled', None), 'low_ram=', getattr(ns, 'low_ram', None), 'gemma=', getattr(ns, 'gemma', None), 'enhance_prompt=', getattr(ns, 'enhance_prompt', None))\n"
    )
    argvs = [cmd1[1:]] + ([cmd2[1:]] if cmd2 else [])
    chk = subprocess.run([venv_python, "-c", checker, __import__("json").dumps(argvs)], capture_output=True, text=True)
    print(chk.stdout.strip(), flush=True)
    if chk.returncode != 0:
        print(chk.stderr.strip()[-1000:], file=sys.stderr, flush=True)
        sys.exit(1)
    if upscale_flag == "1":
        # Stage 3: upscale_video.sh takes exactly 2 args (<input> <output>), runs
        # upscale_pipe.py from the spandrel venv with the 2xNomosUni model. Validate the
        # script is present/executable and that its inner argv parses (no model load).
        up_model = os.environ.get("UPSCALE_MODEL") or os.path.expanduser("~/upscalers/models/2xNomosUni_span_multijpg.pth")
        up_out_scale = os.environ.get("UPSCALE_OUT_SCALE") or "2"
        up_argv = ["--input", out, "--output", up_out, "--model", up_model, "--out-scale", up_out_scale]
        checker3 = (
            "import sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import upscale_pipe\n"
            "ns = upscale_pipe.parse_args(sys.argv[2:])\n"
            "print('ARGV OK: upscale_video.sh', ns.input, '->', ns.output, 'model=', ns.model.split('/')[-1], 'out_scale=', ns.out_scale, 'model_exists=', __import__('os').path.isfile(ns.model))\n"
        )
        chk3 = subprocess.run([os.path.expanduser("~/upscalers/spandrel-venv/bin/python"), "-c", checker3, os.path.expanduser("~/upscalers")] + up_argv, capture_output=True, text=True)
        print(chk3.stdout.strip(), flush=True)
        script_ok = os.path.isfile(up_script) and os.access(up_script, os.X_OK)
        print(f"[ltx25] stage3 script: {up_script} exists={os.path.isfile(up_script)} executable={os.access(up_script, os.X_OK)}", flush=True)
        if chk3.returncode != 0 or not script_ok:
            print(chk3.stderr.strip()[-1000:], file=sys.stderr, flush=True)
            sys.exit(1)
    print("[ltx25] DRY_RUN OK", flush=True)
    sys.exit(0)

fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
print(f"[ltx25] acquiring lock: {lock_path}", flush=True)
while True:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        break
    except BlockingIOError:
        time.sleep(2)

tmp_part1 = None
try:
    # Holo2-4B-4bit worker (127.0.0.1:{{HOLO2_PORT}}) best-effort unload (ignore failure/timeout)
    try:
        holo2_req = urllib.request.Request("http://127.0.0.1:{{HOLO2_PORT}}/unload", data=b"", method="POST")
        with urllib.request.urlopen(holo2_req, timeout=3.5) as holo2_resp:
            print(f"[ltx25] holo2 unload: HTTP {holo2_resp.status}", flush=True)
    except Exception as e:
        print(f"[ltx25] holo2 unload skipped ({type(e).__name__}: {e})", flush=True)

    # 2026-12-24 unload fix (Neon review): 공통 헬퍼가 /api/status의 loaded_models 전체를 언로드하고
    # loaded_models==[] and models_loading==0 을 재조회로 검증한다. 실패 시 LTX를 시작하지 않는다(fail-closed).
    unload_helper = os.path.expanduser("~/images/unload_omlx_all.sh")
    unload_rc = subprocess.call(["/bin/bash", unload_helper])
    if unload_rc != 0:
        print(f"[ltx25] ERROR: failed to unload oMLX models (helper rc={unload_rc}) — aborting before LTX", file=sys.stderr, flush=True)
        sys.exit(1)

    if ext_frames_i > 0:
        tmp_part1 = stage1_out
        if os.path.exists(stage1_out):
            os.remove(stage1_out)

    print(f"[ltx25] stage1 ({w}x{h}, {frames}f, random seed, compute_dtype={compute_dtype}, budget={os.environ.get('LTX2_VAE_DECODE_BUDGET_GB')}GB):", " ".join(cmd1), flush=True)
    t0 = time.time()
    rc = subprocess.call(cmd1)
    if rc != 0 or not os.path.exists(stage1_out):
        sys.exit(rc if rc != 0 else 1)
    print(f"[ltx25] stage1 done in {time.time() - t0:.1f}s -> {stage1_out}", flush=True)

    # Stage 2: optional auto-extend (random seed; outputs single merged mp4)
    if cmd2:
        print(f"[ltx25] stage2 extend (+{ext_frames_i} latent = +{ext_frames_i*8}f, random seed):", " ".join(cmd2), flush=True)
        t1 = time.time()
        rc = subprocess.call(cmd2)
        if rc != 0 or not os.path.exists(out):
            sys.exit(rc if rc != 0 else 1)
        print(f"[ltx25] stage2 done in {time.time() - t1:.1f}s (total {time.time() - t0:.1f}s) -> {out}", flush=True)
        os.remove(stage1_out)
        tmp_part1 = None
    else:
        print(f"[ltx25] done -> {out}", flush=True)

    # Stage 3: optional 2x post-upscale while the shared lock is still held
    # (ltx-2-mlx has already exited and freed its Metal memory). On success the
    # 2x file replaces `out`; on failure the original `out` is kept intact and a
    # warning is logged. The lock is released in `finally` on every path.
    if upscale_flag == "1":
        upscale_out = f"{out}.2x.mp4"
        upscale_script = os.path.expanduser("~/qwen-workspace/upscale_video.sh")
        print(f"[upscale] UPSCALE=1 -> 2x post-upscale (Spandrel 2xNomosUni, 1024x1536): {out}", flush=True)
        t2 = time.time()
        try:
            up_rc = subprocess.call([upscale_script, out, upscale_out])
        except Exception as e:
            print(f"[upscale] WARNING: upscale start failed ({type(e).__name__}: {e}) — original video kept intact: {out}", file=sys.stderr, flush=True)
            up_rc = 1
        if up_rc == 0 and os.path.exists(upscale_out):
            os.replace(upscale_out, out)
            print(f"[upscale] 2x done in {time.time() - t2:.1f}s -> {out}", flush=True)
        else:
            try:
                if os.path.exists(upscale_out):
                    os.remove(upscale_out)
            except OSError:
                pass
            print(f"[upscale] WARNING: 2x upscale failed (rc={up_rc}) — original video kept intact: {out}", file=sys.stderr, flush=True)
finally:
    if tmp_part1 and os.path.exists(tmp_part1):
        try:
            os.remove(tmp_part1)
        except OSError:
            pass
    fcntl.flock(fd, fcntl.LOCK_UN)
    os.close(fd)
PY
