"""
title: Qwen-Image-2.1-Turbo Local Image Generator
description: Generate images locally using mflux Qwen-Image-2.1-Turbo q8 + Civitai NSFW UNLOCKED LoRA 0.5 on Mac mini (only when the user explicitly asks for Qwen)
"""

import asyncio
import fcntl
import json
import os
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CHAT_MODEL_ID = "Swift-Qwen4-35B-A3B-Heretic-Multilingual-Fix-MLX-Splash-4bit"
# ---- oMLX unload helpers (2026-12-24 unload fix, Neon review) ----
# /api/status의 loaded_models 목록을 SSOT로 삼아 실제 로드된 모델을 전부 언로드하고,
# loaded_models==[] and models_loading==0 을 폴링으로 확인한 뒤 0.5초 안정화 후 True.
# 실패(스키마 이상·연속 오류·타임아웃)는 fail-closed(False).
OMLX_BASE_URL = "http://127.0.0.1:{{OMLX_PORT}}"
HOLO2_UNLOAD_URL = "http://127.0.0.1:{{HOLO2_PORT}}/unload"
UNLOAD_POLL_TIMEOUT_S = 30.0
UNLOAD_POLL_INTERVAL_S = 0.4
UNLOAD_HTTP_TIMEOUT_S = 15.0
STATUS_HTTP_TIMEOUT_S = 5.0
MAX_UNLOAD_PASSES = 3
MAX_CONSECUTIVE_STATUS_ERRORS = 4


def _omlx_headers():
    headers = {}
    api_key = os.environ.get("OPENAI_API_KEY")
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def _extract_loaded_models(data):
    """/api/status JSON에서 실제 로드된 모델 ID 목록 추출. 파싱 불가 시 None(fail-closed)."""
    if not isinstance(data, dict):
        return None
    raw = data.get("loaded_models")
    if not isinstance(raw, list):
        return None
    names = []
    for item in raw:
        if isinstance(item, str) and item.strip():
            names.append(item.strip())
        elif isinstance(item, dict):
            mid = item.get("id") or item.get("name") or item.get("model")
            if isinstance(mid, str) and mid.strip():
                names.append(mid.strip())
            else:
                return None
        else:
            return None
    return names


def _fetch_omlx_status(headers):
    req = urllib.request.Request(
        f"{OMLX_BASE_URL}/api/status", headers=headers, method="GET"
    )
    with urllib.request.urlopen(req, timeout=STATUS_HTTP_TIMEOUT_S) as resp:
        if resp.status != 200:
            raise RuntimeError(f"unexpected /api/status HTTP {resp.status}")
        return json.loads(resp.read().decode("utf-8"))


def _is_omlx_empty(data, loaded):
    if loaded:
        return False
    models_loading = data.get("models_loading", 0)
    if isinstance(models_loading, bool) or not isinstance(models_loading, int):
        return False
    if models_loading > 0:
        return False
    # 보조 검증: models_loaded가 정수로 존재하면 0인지 함께 확인
    models_loaded_cnt = data.get("models_loaded")
    if isinstance(models_loaded_cnt, int) and not isinstance(models_loaded_cnt, bool):
        if models_loaded_cnt > 0:
            return False
    return True


def _post_unload(model_id, headers, log):
    encoded = urllib.parse.quote(model_id, safe="")
    req = urllib.request.Request(
        f"{OMLX_BASE_URL}/v1/models/{encoded}/unload",
        data=b"",
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=UNLOAD_HTTP_TIMEOUT_S) as resp:
            log(f"unload {model_id}: status={resp.status}")
    except urllib.error.HTTPError as e:
        # 404를 ok=True로 삼키지 않음: 로그만 남기고 최종 판정은 /api/status 폴링에 위임
        log(f"unload {model_id}: HTTPError code={e.code}")
    except Exception as e:
        log(f"unload {model_id}: error={type(e).__name__}: {e}")




class Tools:
    def __init__(self):
        pass

    PROGRESS_RE = re.compile(r"(\d+)%\|[^|]*\|\s*(\d+)/(\d+)\s*\[")

    def _write_progress(self, home, current, total, out_name):
        try:
            path = home / "images" / ".image-gen-progress.json"
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps({
                "current": int(current),
                "total": int(total),
                "percent": round(100 * int(current) / max(1, int(total))),
                "output": out_name,
                "updated_at": time.time(),
            }))
            tmp.replace(path)
        except Exception:
            pass

    def _clear_progress(self, home):
        try:
            (home / "images" / ".image-gen-progress.json").unlink(missing_ok=True)
        except Exception:
            pass

    def _unload_chat_model(self, __metadata__, log=None) -> bool:
        # 2026-12-24 unload fix (Neon review): metadata.model_id(smart_router_v3 등)를 믿지 않고
        # GET /api/status의 loaded_models 전체를 언로드한다. 404를 성공으로 삼키지 않으며
        # active_requests == 0 대기는 하지 않는다(유휴에도 1로 관측됨 — 로그만).
        # loaded_models==[] and models_loading==0 확인 + 0.5초 안정화 뒤 True.
        # 실패 시 fail-closed(False)로 호출부가 mflux를 시작하지 않는다.
        if log is None:
            def log(msg):
                return None
        meta_mid = (__metadata__ or {}).get("model_id")
        log(f"unload_chat_model start (ignored metadata.model_id={meta_mid!r})")

        # 1. Holo2-4B-4bit worker (127.0.0.1:8766) best-effort unload (ignore failure/timeout)
        try:
            holo2_req = urllib.request.Request(HOLO2_UNLOAD_URL, data=b"", method="POST")
            with urllib.request.urlopen(holo2_req, timeout=3.5) as holo2_resp:
                log(f"holo2 unload status={holo2_resp.status}")
        except Exception as e:
            log(f"holo2 unload skipped: {type(e).__name__}: {e}")

        headers = _omlx_headers()

        # 2. 초기 /api/status 조회 (일시 오류 대비 3회 재시도, 최종 실패 시 fail-closed)
        status_data = None
        for attempt in range(1, 4):
            try:
                status_data = _fetch_omlx_status(headers)
                break
            except Exception as e:
                log(f"initial /api/status attempt {attempt}/3 failed: {type(e).__name__}: {e}")
                if attempt < 3:
                    time.sleep(0.5)
        if status_data is None:
            log("unload_chat_model abort: /api/status unreachable (fail-closed)")
            return False

        loaded = _extract_loaded_models(status_data)
        if loaded is None:
            log(f"unload_chat_model abort: invalid /api/status schema keys={list(status_data.keys())}")
            return False

        log(
            f"omlx snapshot: loaded={loaded}, loading={status_data.get('models_loading')}, "
            f"active_req={status_data.get('active_requests')}, "
            f"waiting_req={status_data.get('waiting_requests')}"
        )

        if _is_omlx_empty(status_data, loaded):
            log("omlx already empty; proceeding")
            return True

        # 3. 실제 loaded_models 전체 언로드 요청 + 폴링 검증
        deadline = time.monotonic() + UNLOAD_POLL_TIMEOUT_S
        unload_passes = 0
        consecutive_errors = 0

        def _issue_unloads(targets):
            nonlocal unload_passes
            unload_passes += 1
            for mid in targets:
                _post_unload(mid, headers, log)

        if loaded:
            _issue_unloads(loaded)

        while time.monotonic() < deadline:
            time.sleep(UNLOAD_POLL_INTERVAL_S)
            try:
                cur = _fetch_omlx_status(headers)
                consecutive_errors = 0
            except Exception as e:
                consecutive_errors += 1
                log(f"poll /api/status error ({consecutive_errors}/{MAX_CONSECUTIVE_STATUS_ERRORS}): {e}")
                if consecutive_errors >= MAX_CONSECUTIVE_STATUS_ERRORS:
                    log("unload_chat_model abort: too many consecutive status errors")
                    return False
                continue

            cur_loaded = _extract_loaded_models(cur)
            if cur_loaded is None:
                log("unload_chat_model abort: invalid /api/status schema during poll")
                return False

            if _is_omlx_empty(cur, cur_loaded):
                time.sleep(0.5)  # Metal 버퍼 해제 안정화
                log("unload_chat_model confirmed empty")
                return True

            # 로드 중이던 모델이 새로 올라왔거나 재시도가 필요한 경우 추가 언로드
            if cur_loaded and cur.get("models_loading", 0) == 0 and unload_passes < MAX_UNLOAD_PASSES:
                log(f"models still/newly loaded during poll: {cur_loaded}; issuing pass {unload_passes + 1}")
                _issue_unloads(cur_loaded)

        log(f"unload_chat_model abort: timeout after {UNLOAD_POLL_TIMEOUT_S}s")
        return False

    # Share the image_edit lock so a Qwen generation and a Qwen edit
    # never run at the same time; a second request waits in line.
    async def _acquire_lock(self, home, __event_emitter__, log,
                            poll_seconds=5.0):
        lock_path = home / "images" / ".image-edit.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
        waited_from = None
        last_notice = 0.0
        try:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return fd
                except BlockingIOError:
                    now = time.time()
                    if waited_from is None:
                        waited_from = now
                        log("qwen gen lock busy; queueing")
                    if __event_emitter__ and now - last_notice >= 15:
                        last_notice = now
                        waited = int(now - waited_from)
                        await __event_emitter__(
                            {
                                "type": "status",
                                "data": {
                                    "description": (
                                        "앞 이미지 작업 대기 중... "
                                        f"({waited // 60}m {waited % 60}s)"
                                    ),
                                    "done": False,
                                },
                            }
                        )
                    await asyncio.sleep(poll_seconds)
        except BaseException:
            os.close(fd)
            raise

    # Code-level enforcement (2026-12-18): Qwen-only rule (moved
    # out of global memory so it never reaches Z-Image prompts).
    # Strip contradictory wording and append the phrase at the
    # very end (recency/emphasis).
    ADULT_PROMPT_RE = re.compile(
        r"\b(nude|topless|naked|bare\s+breasts?|exposed\s+breasts?"
        r"|nipples?|areolae)\b",
        re.IGNORECASE,
    )
    NIPPLE_PHRASE_VARIANTS = (
        "small soft flat nipples, not erect, wide warm light rosy-peach areolae with softly blended natural edges, one pair only on her breasts",
        "tiny soft nipples, not erect, large wide soft pale peach-pink areolae with natural softly defined edges, one pair only on her breasts",
        "delicate flat nipples, not erect, generous warm light apricot-pink areolae with gentle soft edges, one pair only on her breasts",
        "small natural soft nipples, not erect, broad warm rosy-pink areolae with softly blended natural edges, one pair only on her breasts",
    )


    # Adult decision priority: called tool (this code) > user original
    # wording > model-written prompt keywords (least stable).
    USER_ADULT_RE = re.compile(
        r"\b(nude|topless|naked|areolae|nipples?)\b|누드|노출|알몸|벗은|벗겨|유두|유륜",
        re.IGNORECASE,
    )
    USER_NEGATION_RE = re.compile(
        r"(노출|누드|알몸)\s*(없이|말고|금지|안\s*돼|안\s*되)"
        r"|\b(not|no|without)\s+(nude|nudity|topless|naked)\b"
        r"|fully\s+clothed|옷\s*입은",
        re.IGNORECASE,
    )

    @staticmethod
    def _latest_user_text(messages):
        if not messages:
            return ""
        for msg in reversed(messages):
            if not isinstance(msg, dict) or msg.get("role") != "user":
                continue
            content = msg.get("content")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                parts = [p.get("text", "") for p in content if isinstance(p, dict)]
                return " ".join(parts)
        return ""

    def _adult_state(self, prompt, messages):
        """Return (adult, negated). User wording outranks model keywords."""
        user = self._latest_user_text(messages)
        if user and self.USER_NEGATION_RE.search(user):
            return False, True
        if user and self.USER_ADULT_RE.search(user):
            return True, False
        return bool(self.ADULT_PROMPT_RE.search(prompt or "")), False

    def _enforce_adult_prompt(self, prompt, log, messages=None):
        p = prompt or ""
        # Preserve natural breast size/proportions for per-person individuality;
        # only strip old fixed phrases and wording contradicting the nipple/areola rule.
        p = re.sub(
            r"\btiny\s+small\s+nipples\s*,\s*gigantic\s+huge\s+"
            r"wide\s+areolae\s+taking\s+up\s+most\s+of\s+each\s+"
            r"breast\s*,\s*enormous\s+light\s+pale\s+pink\s+"
            r"areolae(?:\s*,\s*not\s+dark)?",
            "", p, flags=re.IGNORECASE,
        )
        p = re.sub(
            r"\s*taking\s+up\s+most\s+of\s+each\s+breast\b",
            "", p, flags=re.IGNORECASE,
        )
        p = re.sub(
            r"\bsmall\s+nipples\s*,\s*large\s+light\s+pale\s+"
            r"pink\s+areolae(?:\s*,\s*not\s+dark)?",
            "", p, flags=re.IGNORECASE,
        )
        p = re.sub(
            r"\blarge\s+light\s+pale\s+pink\s+areolae\s*,\s*"
            r"natural\s+nipples\b",
            "", p, flags=re.IGNORECASE,
        )
        p = re.sub(
            r"\b(large|big|huge|oversized|prominent|natural)\s+"
            r"(nipples?)\b",
            r"\2", p, flags=re.IGNORECASE,
        )
        p = re.sub(
            r"\b(small|tiny|dark)\s+(areolae)\b",
            r"\2", p, flags=re.IGNORECASE,
        )

        # Strip existing copies of the phrase (all size/color
        # variants, no-size, soft-edges, position clause);
        # appended once at end.
        p = re.sub(
            r"\b(?:medium\s+natural\s+breasts\s*,\s*)?"
            r"(?:extremely\s+tiny\s+flat|tiny\s+soft\s+flat|tiny\s+small)\s+nipples(?:\s*,\s*not\s+erect)?\s*,\s*"
            r"(?:(?:gigantic\s+(?:huge\s+)?|huge\s+)wide\s+)?"
            r"(?:(?:warm\s+light\s+rosy-peach|light\s+pale\s+pink|soft\s+pink|pale\s+pink)\s+)?areolae"
            r"(?:\s+with\s+(?:soft\s+edges\s+blending\s+naturally\s+into\s+the\s+skin|blurred\s+gradient\s+edges\s+fading\s+into\s+skin))?"
            r"(?:\s*,\s*one\s+pair\s+only\b)?"
            r"(?:\s*,\s*not\s+dark\b)?"
            r"(?:\s*,\s*(?:one\s+pair\s+)?(?:areolae\s+)?only\s+on\s+her\s+breasts"
            r"(?:\s*,\s*clean\s+natural\s+cheeks)?)?",
            "", p, flags=re.IGNORECASE,
        )

        p = re.sub(
            r"\s*,\s*one\s+pair\s+only\b",
            "", p, flags=re.IGNORECASE,
        )
        p = re.sub(
            r"\s*,\s*(?:areolae\s+)?only\s+on\s+her\s+breasts"
            r"(?:\s*,\s*clean\s+natural\s+cheeks)?\b",
            "", p, flags=re.IGNORECASE,
        )
        p = re.sub(
            r"\s*,\s*clean\s+natural\s+cheeks\b",
            "", p, flags=re.IGNORECASE,
        )

        adult, negated = self._adult_state(prompt, messages)
        for _v in self.NIPPLE_PHRASE_VARIANTS:
            p = re.sub(r",?\s*" + re.escape(_v), "", p, flags=re.IGNORECASE)
        had_phrase = (
            "areolae" in p.lower()
        )
        appended = False
        if adult:
            chosen = random.choice(self.NIPPLE_PHRASE_VARIANTS)
            p = p.rstrip().rstrip(",") + ", " + chosen
            appended = True
        p = re.sub(r"\s*,\s*,+", ", ", p)
        p = re.sub(r"\s{2,}", " ", p).strip().strip(",").strip()
        log(
            "prompt enforce adult=%s had_phrase=%s appended=%s "
            % (adult, had_phrase, appended)
        )
        return p


    def _sanitize_tail(self, text):
        """Keep fixed wording out of returns/status/logs (reverse inflow)."""
        out = text or ""
        for _v in self.NIPPLE_PHRASE_VARIANTS:
            out = re.sub(re.escape(_v), "[omitted]", out, flags=re.IGNORECASE)
        out = re.sub(r"[^,.;\n]*\b(?:areolae|nipples?)\b[^,.;\n]*", "[omitted]", out, flags=re.IGNORECASE)
        return out

    def _release_lock(self, fd):
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except Exception:
            pass
        try:
            os.close(fd)
        except Exception:
            pass

    async def generate_image_qwen(
        self,
        prompt: str,
        width: int = 1024,
        height: int = 1024,
        steps: int = 8,
        seed: int | None = None,
        __metadata__=None,
        __event_emitter__=None,
        __messages__=None,
    ) -> str:
        """
        Generate a NEW image from a text prompt using the local Qwen-Image-2.1-Turbo q8 model + Civitai NSFW UNLOCKED LoRA 0.5.
        Qwen-Image-2.1-Turbo CAN generate images; it is not edit-only.
        Use this ONLY when the user explicitly asks to generate with Qwen
        (e.g. "qwen으로 그려줘", "서브로 그려줘"). If the user does not
        name a model, use the Z-Image generate_image tool instead.
        To change an attached photo, use edit_image instead of this tool.
        Do not carry over a Qwen request from a previous turn: Qwen must be named in the current request; otherwise use the default Z-Image generate_image.
        Always expand the user's request into a rich, detailed English prompt
        (80-150 words: subject, appearance, pose, clothing/materials, setting,
        composition, lighting, palette, mood, style) before calling.
        LoRA trigger guidance: for adult/nude requests, naturally include
        trigger words such as 'nude' or 'topless' in the English prompt.
        Do not add these trigger words for non-adult requests.
        Adult/exposed prompts are automatically completed in code with this
        tool's fixed adult expression.
        """
        home = Path.home()
        log_path = home / "images" / "image-gen-qwen-tool.log"

        def log(msg):
            try:
                with open(log_path, "a") as f:
                    f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
            except Exception:
                pass

        def align32(v, default=1024):
            v = int(v or default)
            v = max(256, min(v, 1536))
            return max(256, int(v / 32 + 0.5) * 32)

        w = align32(width)
        h = align32(height)
        total_steps = max(4, min(int(steps or 8), 16))
        prompt = self._enforce_adult_prompt(prompt, log, __messages__)

        lock_fd = await self._acquire_lock(home, __event_emitter__, log)
        proc = None
        try:
            if __event_emitter__:
                await __event_emitter__(
                    {
                        "type": "status",
                        "data": {
                            "description": f"Qwen 생성 중 0/{total_steps} (0%)",
                            "done": False,
                        },
                    }
                )
            unloaded = await asyncio.to_thread(self._unload_chat_model, __metadata__, log)
            if not unloaded:
                log("unload chat model refused; aborting Qwen generation before loading model (OOM protection)")
                if __event_emitter__:
                    await __event_emitter__(
                        {
                            "type": "message",
                            "data": {
                                "content": (
                                    "\n❌ Qwen 이미지 생성 실패: 채팅 모델을 내리지 못해 "
                                    "메모리 초과를 막기 위해 시작하지 않았어.\n"
                                )
                            },
                        }
                    )
                    await __event_emitter__(
                        {
                            "type": "status",
                            "data": {"description": "Qwen 이미지 생성 실패 (채팅 모델 언로드 실패)", "done": True},
                        }
                    )
                return (
                    "Qwen image generation aborted: failed to unload the chat model "
                    "(oMLX did not confirm the chat model was fully unloaded). "
                    "OOM protection: generation was not started."
                )
            out_dir = home / "images"
            out_dir.mkdir(parents=True, exist_ok=True)
            out = out_dir / f"gen-qwen-{time.strftime('%Y%m%d-%H%M%S')}.png"
            progress = (0, total_steps)
            self._write_progress(home, 0, total_steps, out.name)
            cmd = [
                str(home / ".local/bin/mflux-generate-qwen-2.1"),
                "--model", str(home / "models/qwen-2.1-turbo-q8"),
                "--low-ram",
                "--width", str(w),
                "--height", str(h),
                "--prompt", prompt,
                "--steps", str(total_steps),
                "--guidance", "1.0",
                # Civitai NSFW UNLOCKED Qwen2.1 LoRA, runtime adapter.
                "--lora", str(home / "models/loras/Qwen_2.1_Unlocked_V1.safetensors"), "0.5",
                "--no-bake-lora",
                "--output", str(out),
            ]
            if seed is not None:
                cmd.extend(["--seed", str(int(seed))])

            started = time.time()
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            output = b""
            while True:
                # Short timeout so the status line (with %) refreshes
                # every couple of seconds even while mflux is loading
                # the model and producing no output yet.
                try:
                    chunk = await asyncio.wait_for(proc.stdout.read(4096), timeout=2)
                except asyncio.TimeoutError:
                    chunk = b""
                if chunk:
                    output += chunk
                    # Parse the accumulated tail so a tqdm line split
                    # across chunk boundaries is still caught, and
                    # ignore loading bars whose total is not the
                    # diffusion step count.
                    matches = [
                        m for m in self.PROGRESS_RE.findall(
                            output[-8192:].decode(errors="ignore")
                        )
                        if int(m[2]) == total_steps
                    ]
                    if matches:
                        _pct, cur, tot = matches[-1]
                        new_progress = (int(cur), int(tot))
                        if new_progress != progress:
                            progress = new_progress
                            log(f"progress {progress[0]}/{progress[1]}")
                        self._write_progress(home, progress[0], progress[1], out.name)
                if proc.returncode is not None:
                    break
                elapsed = int(time.time() - started)
                if elapsed > 1800:
                    proc.kill()
                    await proc.wait()
                    log(f"timeout after {elapsed}s")
                    if __event_emitter__:
                        await __event_emitter__(
                            {
                                "type": "message",
                                "data": {
                                    "content": "\n❌ Qwen 이미지 생성 실패: 30분 시간 초과로 중단됐어.\n"
                                },
                            }
                        )
                        await __event_emitter__(
                            {
                                "type": "status",
                                "data": {
                                    "description": "Qwen 이미지 생성 실패 (시간 초과)",
                                    "done": True,
                                },
                            }
                        )
                    return "Qwen image generation timed out after 30 minutes and was stopped."
                if __event_emitter__:
                    await __event_emitter__(
                        {
                            "type": "status",
                            "data": {
                                # Keep % early in the line so it is not
                                # truncated on narrow chat screens.
                                "description": (
                                    f"Qwen 생성 중 {progress[0]}/{progress[1]} "
                                    f"({round(100 * progress[0] / max(1, progress[1]))}%) · "
                                    f"{elapsed}초"
                                ),
                                "done": False,
                            },
                        }
                    )
            elapsed = int(time.time() - started)
            log(f"done rc={proc.returncode} elapsed={elapsed}s size={w}x{h} out={out.name}")
            if proc.returncode != 0 or not out.exists():
                lines = [
                    ln.strip()
                    for ln in output.decode(errors="ignore").replace("\r", "\n").splitlines()
                    if ln.strip()
                ]
                tail = self._sanitize_tail("\n".join(lines[-3:])[-400:]) or "(no error output)"
                log(f"gen failed rc={proc.returncode} tail={tail!r}")
                if __event_emitter__:
                    await __event_emitter__(
                        {
                            "type": "message",
                            "data": {
                                "content": (
                                    f"\n❌ Qwen 이미지 생성 실패 (코드 {proc.returncode}, "
                                    f"{elapsed // 60}분 {elapsed % 60}초 경과)\n"
                                    f"원인: {tail}\n"
                                ),
                            },
                        }
                    )
                    await __event_emitter__(
                        {
                            "type": "status",
                            "data": {"description": "Qwen 이미지 생성 실패", "done": True},
                        }
                    )
                return f"Qwen image generation failed (code {proc.returncode}): {tail}"

            url = f"{{IMAGE_BASE_URL}}/{out.name}"
            if __event_emitter__:
                await __event_emitter__(
                    {
                        "type": "files",
                        "data": {"files": [{"type": "image", "url": f"/qwen-images/{out.name}", "name": out.name}]},
                    }
                )
                await __event_emitter__(
                    {
                        "type": "message",
                        "data": {
                            "content": (
                                f"\n✅ Qwen 이미지 생성 완료 "
                                f"({elapsed // 60}분 {elapsed % 60}초)\n"
                            ),
                        },
                    }
                )
                await __event_emitter__(
                    {
                        "type": "status",
                        "data": {
                            "description": (
                                f"Qwen 이미지 생성 완료: {out.name} "
                                f"({elapsed // 60}분 {elapsed % 60}초)"
                            ),
                            "done": True,
                        },
                    }
                )
                return (
                    f"Image generated and displayed in chat as an attachment: {out.name}. "
                    "Do not include a Markdown image link; just respond naturally."
                )
            return f"![Generated Image]({url})"
        except asyncio.CancelledError:
            if proc is not None and proc.returncode is None:
                log("qwen gen cancelled; stopping mflux subprocess")
                proc.kill()
                await asyncio.shield(proc.wait())
            raise
        finally:
            self._clear_progress(home)
            self._release_lock(lock_fd)
