#!/usr/bin/env bash
# run_ltx_10eros.sh — image_gen_qwen_tool.py와 동일한 방식으로
#   1) ~/images/.image-edit.lock 공유 락 확보 (이미지 생성·편집과 동시 실행 방지)
#   2) oMLX API로 현재 채팅 모델만 언로드 (Open WebUI · Supertonic TTS · oMLX 서버는 유지)
#   3) LTX 2.3 10Eros q8 (--distilled --low-ram, 랜덤 시드) 1차 생성 (기본 512x768, 97f ≈ 4.04초)
#   4) EXTEND_FRAMES > 0 이면 ltx-2-mlx extend --distilled --low-ram 으로 자동 이어 붙이기 (기본 12 = +96f ≈ +4.00초 → 총 193f ≈ 8.04초)
#   5) 완료 후 임시 1차 파일 정리; 큐리 모델은 다음 대화 때 oMLX가 자동 재로드
#   6) UPSCALE=1 이면 ltx-2-mlx 종료(Metal 메모리 해제) 뒤 2배 업스케일(1024x1536) 후처리, 성공 시 원본 교체 (기본 1=켜짐)
#   7) 공유 락(.image-edit.lock)은 2배 업스케일까지 끝난 뒤 finally에서 해제 (오류·중단 시에도 해제)
set -euo pipefail

export PATH="$HOME/.local/bin:$PATH"

PROMPT="${1:-a cat walking on the beach at sunset}"
OUT="${2:-$HOME/ltx-test-10eros.mp4}"
WIDTH="${WIDTH:-512}"
HEIGHT="${HEIGHT:-768}"
FRAMES="${FRAMES:-121}"
FPS="${FPS:-24}"
EXTEND_FRAMES="${EXTEND_FRAMES:-12}"
EXTEND_PROMPT="${EXTEND_PROMPT:-$PROMPT}"
MODEL_DIR="${MODEL_DIR:-{{LTX10EROS_MODEL_DIR}}}"
GEMMA_DIR="${GEMMA_DIR:-{{GEMMA3_DIR}}}"
CHAT_MODEL_ID="${CHAT_MODEL_ID:-Swift-Qwen4-35B-A3B-Heretic-Multilingual-Fix-MLX-Splash-4bit}"
LOCK_FILE="$HOME/images/.image-edit.lock"
UPSCALE="${UPSCALE:-1}"   # 1 = 2x post-upscale (Spandrel 2xNomosUni) after LTX finishes, under the same lock; default 1 (ON)

mkdir -p "$HOME/images"

python3 - "$LOCK_FILE" "$CHAT_MODEL_ID" "$PROMPT" "$EXTEND_PROMPT" "$OUT" "$HEIGHT" "$WIDTH" "$FRAMES" "$FPS" "$EXTEND_FRAMES" "$MODEL_DIR" "$GEMMA_DIR" "$UPSCALE" << 'PY'
import fcntl, os, shutil, subprocess, sys, time, urllib.request

lock_path, model_id, prompt, ext_prompt, out, h, w, frames, fps, ext_frames, model_dir, gemma_dir, upscale_flag = sys.argv[1:]
ext_frames_i = int(ext_frames)
ltx_bin = os.path.expanduser("~/ltx-2-mlx-venv/bin/ltx-2-mlx")

fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
print(f"[ltx] acquiring lock: {lock_path}", flush=True)
while True:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        break
    except BlockingIOError:
        time.sleep(2)

tmp_part1 = None
try:
    # Holo2-4B-4bit worker (127.0.0.1:8766) best-effort unload (ignore failure/timeout)
    try:
        holo2_req = urllib.request.Request("http://127.0.0.1:{{HOLO2_PORT}}/unload", data=b"", method="POST")
        with urllib.request.urlopen(holo2_req, timeout=3.5) as holo2_resp:
            print(f"[ltx] holo2 unload: HTTP {holo2_resp.status}", flush=True)
    except Exception as e:
        print(f"[ltx] holo2 unload skipped ({type(e).__name__}: {e})", flush=True)

    # 2026-12-24 unload fix (Neon review): 공통 헬퍼가 /api/status의 loaded_models 전체를 언로드하고
    # loaded_models==[] and models_loading==0 을 재조회로 검증한다. 실패 시 LTX를 시작하지 않는다(fail-closed).
    unload_helper = os.path.expanduser("~/images/unload_omlx_all.sh")
    unload_rc = subprocess.call(["/bin/bash", unload_helper])
    if unload_rc != 0:
        print(f"[ltx] ERROR: failed to unload oMLX models (helper rc={unload_rc}) — aborting before LTX", file=sys.stderr, flush=True)
        sys.exit(1)

    stage1_out = out if ext_frames_i <= 0 else f"{out}.part1.mp4"
    if ext_frames_i > 0:
        tmp_part1 = stage1_out
        if os.path.exists(stage1_out):
            os.remove(stage1_out)

    neg_prompt = os.environ.get("LTX_NEG_PROMPT", "").strip()
    if not neg_prompt:
        neg_prompt = subprocess.check_output(
            [os.path.expanduser("~/ltx-2-mlx-venv/bin/python"), "-c", "from ltx_pipelines_mlx.utils.constants import DEFAULT_NEGATIVE_PROMPT; print(DEFAULT_NEGATIVE_PROMPT, end='')"],
            text=True,
        ).strip() + ', ethnicity change, face morphing, identity drift, different person, westernized face, changing hairstyle, zoom out, pulling back, looking down, closed eyes, obscured face, face covered, duplicate clothing, extra sweater, double shirt, floating fabric, ghosting, semi-transparent cloth, futanari, hermaphrodite, intersex, penis on woman, female with penis, mixed genitalia, fused bodies, bad anatomy, deformed genitalia, extra limbs, extra hands, extra legs'
    # Stage 1: generate (random seed; no --seed flag)
    cmd1 = [
        ltx_bin, "generate",
        "--model", model_dir,
        "--distilled", "--low-ram", "--nag",
        "--negative-prompt", neg_prompt,
        "--gemma", gemma_dir,
        "-H", str(h), "-W", str(w), "-f", str(frames), "--frame-rate", str(fps),
        "--prompt", prompt,
    ] + (["--image", os.environ["LTX_IMAGE"]] if os.environ.get("LTX_IMAGE") else []) + [
        "-o", stage1_out,
    ]
    print(f"[ltx] stage1 ({w}x{h}, {frames}f, random seed, budget={os.environ.get('LTX2_VAE_DECODE_BUDGET_GB')}GB):", " ".join(cmd1), flush=True)
    t0 = time.time()
    rc = subprocess.call(cmd1)
    if rc != 0 or not os.path.exists(stage1_out):
        sys.exit(rc if rc != 0 else 1)
    print(f"[ltx] stage1 done in {time.time() - t0:.1f}s -> {stage1_out}", flush=True)

    # Stage 2: optional auto-extend (random seed; outputs single merged mp4)
    if ext_frames_i > 0:
        cmd2 = [
            ltx_bin, "extend",
            "--model", model_dir,
            "--gemma", gemma_dir,
            "--distilled", "--low-ram",
            "--video", stage1_out,
            "--extend-frames", str(ext_frames_i),
            "--direction", "after",
            "--prompt", ext_prompt,
            "-o", out,
        ]
        print(f"[ltx] stage2 extend (+{ext_frames_i} latent = +{ext_frames_i*8}f, random seed):", " ".join(cmd2), flush=True)
        t1 = time.time()
        rc = subprocess.call(cmd2)
        if rc != 0 or not os.path.exists(out):
            sys.exit(rc if rc != 0 else 1)
        print(f"[ltx] stage2 done in {time.time() - t1:.1f}s (total {time.time() - t0:.1f}s) -> {out}", flush=True)
        os.remove(stage1_out)
        tmp_part1 = None
    else:
        print(f"[ltx] done -> {out}", flush=True)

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
