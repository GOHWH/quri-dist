
import asyncio, base64, fcntl, glob, json, os, pathlib, re, shutil, signal, sqlite3, time

_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
_VIDEO_EXTS = (".mp4", ".mov", ".webm", ".mkv")
_MEDIA_EXTS = _IMAGE_EXTS + _VIDEO_EXTS
_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_UUID_PREFIX_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}_")

_ANIME_PROMPT_RE = re.compile(r"animsty|anime|2\s*-?\s*d\b|illustration|cartoon|일러스트|카툰|애니메이션|애니메", re.IGNORECASE)

# Strong photoreal adult-exposure signals only (weak styling words like
# swimsuit/dress/sexy alone must NOT reroute general scenes to 10Eros).
_NSFW_PROMPT_RE = re.compile(
    r"\b(?:nude|naked|topless|undress\w*|striptease|fully exposed|"
    r"bare breasts?|exposed breasts?|pussy|genital\w*)\b"
    r"|벗고|벗어|노출|전라|알몸|나체|탈의",
    re.IGNORECASE,
)
_NSFW_NEG_RE = re.compile(
    r"\b(?:no|not|never|without)\s+(?:nude|naked|topless|undress\w*)\b"
    r"|노출\s*(?:없이|없는|금지)",
    re.IGNORECASE,
)


def _has_strong_exposure_signal(prompt):
    text = _NSFW_NEG_RE.sub("", prompt or "")
    return bool(_NSFW_PROMPT_RE.search(text))


def _resolve_video_branch(model_type, prompt):
    mt_raw = (model_type or "").strip().lower()
    if any(k in mt_raw for k in ("anime", "2d", "illustration", "cartoon")):
        return "anime"
    if any(k in mt_raw for k in ("portrait", "nsfw", "10eros", "erotic")):
        return "portrait_nsfw"
    if _ANIME_PROMPT_RE.search(prompt or ""):
        return "anime"
    if mt_raw in ("", "general") and _has_strong_exposure_signal(prompt):
        return "portrait_nsfw"
    return "general"


def _default_video_prompt(extend_prompt="", model_type="", has_attachment=False, is_video=False):
    """Build a usable prompt when the caller omits prompt."""
    extend = (extend_prompt or "").strip()
    if extend:
        return extend
    mt = (model_type or "").strip().lower()
    if any(k in mt for k in ("anime", "2d", "illustration", "cartoon")):
        return ("ANIMSTY, 2D hand-drawn anime style, clean line art, flat cel shading. "
                "Animate the attached character while preserving the exact character design, outfit, hairstyle, colors, and proportions. "
                "The character begins in the starting pose, makes one clear natural movement with coherent arms, legs, hands, and facial expression, "
                "then settles into a stable ending pose. Keep the camera fixed, the full subject readable, the background consistent, and the motion smooth with natural ambient sound.")
    if any(k in mt for k in ("portrait", "nsfw", "10eros", "erotic")):
        return ("Photorealistic portrait video preserving the attached person's exact face, identity, hairstyle, skin tone, and appearance. "
                "The person remains in close framing with face visible and uncovered, head up, continuous eye contact with the locked static camera, "
                "and makes one clear natural movement before settling into a stable ending pose. Keep the same camera distance, consistent lighting, coherent anatomy, and natural ambient sound.")
    if is_video:
        return ("Continue naturally from the final frame of the attached video, preserving the same subject, setting, lighting, camera angle, and visual style. "
                "The main subject completes one clear, physically coherent movement and settles into a stable ending pose, with smooth motion and natural ambient sound.")
    if has_attachment:
        return ("Animate the attached image while preserving the exact subject, composition, colors, lighting, and visual style. "
                "The main subject makes one clear natural movement from the starting pose through a coherent middle action to a stable ending pose. "
                "Keep the camera mostly fixed, avoid identity or style drift, and include natural ambient sound.")
    return ("A cinematic scene with one clearly defined main subject in a coherent environment. The subject begins in a readable starting pose, "
            "performs one clear natural movement, and settles into a stable ending pose. Use smooth camera movement, consistent lighting, detailed textures, "
            "physically coherent motion, and natural ambient sound.")

class Tools:
    # ---------- async subprocess runner (never blocks the event loop) ----------
    async def _kill_process_group(self, proc, wait_task, grace=3.0):
        """SIGTERM the whole child process group, then SIGKILL after grace."""
        if proc.returncode is not None:
            return
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
        try:
            await asyncio.wait_for(asyncio.shield(wait_task), timeout=grace)
            return
        except asyncio.TimeoutError:
            pass
        except asyncio.CancelledError:
            pass
        if proc.returncode is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                await asyncio.wait_for(asyncio.shield(wait_task), timeout=5.0)
            except Exception:
                pass

    async def _run_script(self, cmd, timeout, env=None, __event_emitter__=None,
                          base_status="", status_step=20):
        """Run a local script asynchronously (create_subprocess_exec, new session).

        Returns (returncode, stdout_text, stderr_text, timed_out).
        stdout/stderr are drained concurrently; an optional heartbeat emits a
        status event every status_step seconds. On timeout or cancel the whole
        process group (script + child model processes) is terminated.
        """
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
            start_new_session=True,
        )
        out_chunks, err_chunks = [], []
        started = time.time()
        last_line = {"text": ""}

        def _remember(chunk):
            text = chunk.decode(errors="ignore").replace("\r", "\n")
            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            if lines:
                last_line["text"] = lines[-1][-160:]

        async def _drain(stream, sink, remember):
            try:
                while True:
                    chunk = await stream.read(4096)
                    if not chunk:
                        break
                    sink.append(chunk)
                    if remember:
                        try:
                            _remember(chunk)
                        except Exception:
                            pass
            except asyncio.CancelledError:
                raise
            except Exception:
                pass

        async def _heartbeat():
            try:
                while True:
                    await asyncio.sleep(status_step)
                    if __event_emitter__:
                        elapsed = int(time.time() - started)
                        desc = f"{base_status + ' · ' if base_status else ''}{elapsed // 60}분 {elapsed % 60}초 경과"
                        if last_line["text"]:
                            desc += f" · {last_line['text']}"
                        await __event_emitter__({"type": "status", "data": {"description": desc, "done": False}})
            except asyncio.CancelledError:
                raise
            except Exception:
                pass

        drain_out = asyncio.create_task(_drain(proc.stdout, out_chunks, True))
        drain_err = asyncio.create_task(_drain(proc.stderr, err_chunks, False))
        wait_task = asyncio.ensure_future(proc.wait())
        beat_task = asyncio.create_task(_heartbeat()) if (__event_emitter__ and status_step) else None
        timed_out = False
        try:
            try:
                await asyncio.wait_for(asyncio.shield(wait_task), timeout=timeout)
            except asyncio.TimeoutError:
                timed_out = True
            except asyncio.CancelledError:
                if beat_task:
                    beat_task.cancel()
                await asyncio.shield(self._kill_process_group(proc, wait_task))
                for t in (drain_out, drain_err):
                    t.cancel()
                raise
            if beat_task:
                beat_task.cancel()
            if timed_out:
                await asyncio.shield(self._kill_process_group(proc, wait_task))
            try:
                await asyncio.wait_for(
                    asyncio.gather(drain_out, drain_err, return_exceptions=True), timeout=5
                )
            except Exception:
                for t in (drain_out, drain_err):
                    t.cancel()
            return (
                proc.returncode,
                b"".join(out_chunks).decode(errors="ignore"),
                b"".join(err_chunks).decode(errors="ignore"),
                timed_out,
            )
        finally:
            if beat_task and not beat_task.done():
                beat_task.cancel()
            for t in (drain_out, drain_err):
                if not t.done():
                    t.cancel()

    # ---------- shared GPU lock (same file as image_edit / image_gen_qwen) ----------
    async def _acquire_gpu_lock(self, home, __event_emitter__=None, label="업스케일",
                                poll_seconds=0.5, timeout=900.0):
        lock_path = home / "images" / ".image-edit.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
        waited_from = None
        last_notice = 0.0
        try:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    if waited_from is not None and __event_emitter__:
                        waited = int(time.time() - waited_from)
                        await __event_emitter__({"type": "status", "data": {"description": f"GPU 락 확보 ({waited}초 대기 후 {label} 시작)", "done": False}})
                    return fd
                except BlockingIOError:
                    now = time.time()
                    if waited_from is None:
                        waited_from = now
                    if now - waited_from > timeout:
                        raise TimeoutError(f"GPU lock wait timed out after {int(now - waited_from)}s")
                    if __event_emitter__ and now - last_notice >= 5:
                        last_notice = now
                        waited = int(now - waited_from)
                        await __event_emitter__({"type": "status", "data": {"description": f"다른 GPU 작업이 끝나길 기다리는 중... ({waited}초)", "done": False}})
                    await asyncio.sleep(poll_seconds)
        except BaseException:
            os.close(fd)
            raise

    def _release_gpu_lock(self, fd):
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except Exception:
            pass
        try:
            os.close(fd)
        except Exception:
            pass


    # ---------- uploaded-video continuation helpers ----------
    def _ffmpeg_bin(self, name="ffmpeg"):
        cand = pathlib.Path.home() / ".local/bin" / name
        return str(cand) if cand.is_file() else (shutil.which(name) or name)

    async def _probe_media(self, path):
        rc, out, err, timed_out = await self._run_script(
            [self._ffmpeg_bin("ffprobe"), "-v", "error", "-show_streams",
             "-show_entries", "format=duration", "-of", "json", str(path)],
            timeout=60)
        if rc != 0:
            return {}
        try:
            return json.loads(out)
        except Exception:
            return {}

    async def _extract_last_frame(self, src, home):
        """Last frame of an uploaded video -> PNG used as LTX_IMAGE input."""
        info = await self._probe_media(src)
        try:
            dur = float(info.get("format", {}).get("duration") or 0)
        except Exception:
            dur = 0.0
        d = home / "images" / "continue-inputs"
        d.mkdir(parents=True, exist_ok=True)
        frame = d / f"{self._clean_stem(src)}-lastframe-{time.strftime('%Y%m%d-%H%M%S')}.png"
        # Seek near the end (last frame may be a fade/black); fall back to -sseof.
        attempts = []
        if dur > 0.6:
            attempts.append(["-ss", f"{max(dur - 0.25, 0):.3f}", "-i", str(src)])
        attempts.append(["-sseof", "-0.25", "-i", str(src)])
        attempts.append(["-i", str(src)])
        for pre in attempts:
            rc, out, err, timed_out = await self._run_script(
                [self._ffmpeg_bin(), "-y", "-v", "error", *pre,
                 "-frames:v", "1", str(frame)], timeout=180)
            if rc == 0 and frame.is_file() and frame.stat().st_size > 0:
                return frame
        return None

    async def _concat_videos(self, src, continuation, final):
        """Normalize both clips to the continuation's size/fps and join them."""
        cinfo = await self._probe_media(continuation)
        sinfo = await self._probe_media(src)
        def vstream(info):
            for st in info.get("streams", []):
                if st.get("codec_type") == "video":
                    return st
            return {}
        def has_audio(info):
            return any(st.get("codec_type") == "audio" for st in info.get("streams", []))
        cv = vstream(cinfo)
        w, h = int(cv.get("width") or 512), int(cv.get("height") or 768)
        w -= w % 2; h -= h % 2
        norm = (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps=24,format=yuv420p,settb=AVTB")
        parts = [f"[0:v]{norm}[v0]", f"[1:v]{norm}[v1]"]
        # Audio: resample real tracks; synthesize silence where a clip has none.
        # anullsrc needs an explicit duration, so trim each silent track to its clip.
        def clip_dur(info):
            try:
                return max(float(info.get("format", {}).get("duration") or 0), 0.1)
            except Exception:
                return 0.1
        extra_inputs = []
        for idx, info in ((0, sinfo), (1, cinfo)):
            if has_audio(info):
                parts.append(f"[{idx}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a{idx}]")
            else:
                extra_inputs += ["-f", "lavfi", "-t", f"{clip_dur(info):.3f}",
                                 "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
                parts.append(f"[{1 + len(extra_inputs)//6}:a]aresample=48000[a{idx}]")
        parts.append("[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]")
        rc, out, err, timed_out = await self._run_script(
            [self._ffmpeg_bin(), "-y", "-v", "error", "-i", str(src), "-i", str(continuation),
             *extra_inputs, "-filter_complex", ";".join(parts),
             "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "medium",
             "-crf", "18", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
             str(final)], timeout=1800)
        if rc == 0 and final.is_file() and final.stat().st_size > 0:
            return True, ""
        return False, (err.strip() or out.strip())[-500:]

    async def generate_video(self, prompt: str = "", extend_prompt: str = "", image_path: str = "", upscale: bool = True, model_type: str = "general", __files__=None, __metadata__=None, __event_emitter__=None) -> str:
        """Generate and display a video with sound.
        PROMPT REQUIRED: always pass a detailed prompt; never call generate_video without prompt. If prompt is accidentally empty, the tool builds a context-based default prompt instead of failing.
        ATTACHMENTS: if the user attached an image or video in this chat, just call this tool — the attachment is resolved automatically (__files__). Do NOT list or explore ~/.open-webui/uploads with the shell, and do NOT ask the user for a file path. If you must name the input, put ONLY the bare original filename in image_path (e.g. "clip.mp4"); the tool finds the stored upload itself. Leave image_path empty to use the attached file.
        CONTINUING AN UPLOADED VIDEO ("이어지게/이어서/연장해줘"): call this tool with the attachment (image_path empty or bare filename). The tool extracts the video's last frame, generates the continuation from it, and returns ONE joined mp4 (original + continuation). Write prompt as what happens NEXT after the original ends.
        Pick model_type FIRST:
        MANDATORY FIRST CHECK — look at the attached/input image style before anything else: if it is 2D, anime, illustration, cartoon, or drawn artwork (NOT a photoreal photo), you MUST pick model_type="anime" — regardless of character close-up, adult, nude, NSFW, or erotic content. 2D adult artwork is still "anime", never "portrait_nsfw" and never "general". A photoreal adult/exposure request goes to "portrait_nsfw" even when it is not a close-up (full-body or event scenes included).
Automatic safety nets: if the prompt contains anime/2D/ANIMSTY/illustration/cartoon signals, the tool routes general or empty model_type to anime automatically (anime wins over exposure signals); if a photoreal prompt has strong adult-exposure signals, general or empty model_type routes to portrait_nsfw automatically; explicit portrait_nsfw/anime is preserved.
                - "general" (default): LTX 2.5 q8 — general scenes: animals, objects, landscapes, architecture, nature, food, vehicles, cinematic or everyday scenes, or any scene without photoreal adult exposure. 9 seconds total: 5s + 4s auto-extend (121f + 96f = 217f, 24fps, 512x768, sound; stage 2 extend has no negative prompt). Split the scene into two parts:
             - prompt (0-5s, stage 1): write a detailed 120-200 word English prompt with subject, motion, camera movement, lighting, mood and sound. Begin the main action immediately and complete it within 5 seconds (avoid stalling words like 'slowly' if the action must finish).
             - extend_prompt (5-9s, stage 2): describe ONLY the continuation/aftermath after stage 1 finishes (do NOT repeat stage 1's action); keep positive wording (avoid 'no ...' / 'don't ...'). If extend_prompt is left empty, the stage-1 prompt is reused for stage 2.
        - "anime": LTX 2.5 q8 + anime LoRA — 2D / anime / illustration style characters or scenes, including 2D adult-style artwork. Pick this whenever the input image or requested style is 2D anime/illustration (NOT photoreal). 9 seconds in ONE clip, NO auto-extend (217f, 24fps, 512x768, sound): write ONE detailed 130-220 word English prompt for the full 9 seconds, lead with "2D hand-drawn anime style, clean line art, flat cel shading, ANIMSTY" and keep the character design identical to the input image. Attached-character identity lock: if an image is attached, look at the character first and explicitly write into the prompt her exact hair color and hairstyle (length, bangs/parting, twin-tails/ponytail or other shape), eye color and eye shape, ribbons, hair ornaments and accessories with their colors and placement, distinctive facial features, and the outfit's colors, cut and signature details; keep that same character throughout the whole clip and never replace her with a generic character description. If clothing is removed or changed during the scene, only the clothing changes — hair, face, eyes, ribbons and accessories stay identical. extend_prompt is ignored in this mode. When breasts are exposed, describe them in the classic Tony Taka visual-novel art style: large, wide, pale light-pink areolae with soft smooth edges, clearly and fully visible on each breast, with a small, clearly defined nipple centered in each areola; the areolae and nipples must stay clearly drawn and visible throughout, never faint, blurred, half-drawn, cropped away or disappearing.
        - "portrait_nsfw": LTX 2.3 10Eros — for a PHOTOREAL adult/NSFW/exposure person video — close-up, portrait, or full-body/event scene alike; revealing, erotic or sexy styling, or any 10Eros-style person video (5s + 4s auto-extend = 9s). ALWAYS follow these rules in BOTH prompt and extend_prompt:
          1) Identity lock (repeat identically in BOTH stages): describe the person concretely matching the input photo instead of 'same woman' (e.g. ethnicity, eyes, skin, hair style/color, bangs, 'consistent face and identity throughout').
          2) Face visibility & gaze lock: keep the face visible and uncovered at all times (never hide the face for >0.5s), maintaining continuous eye contact with the camera, keeping her head up and facing forward.
          3) Camera & framing lock: locked static camera, no zoom out, same close framing and distance throughout, keeping her face close to the camera.
          4) Stage split (avoid stalling words like 'slowly' if an action must finish):
             - prompt (0-5s, stage 1): immediately begin and complete the main action within 5 seconds.
             - extend_prompt (5-9s, stage 2): describe ONLY the continuation/aftermath after stage 1 finishes (do NOT repeat stage 1's action); keep positive wording (avoid 'no ...' / 'don't ...' in stage 2 since extend has no negative prompt).
          5) Concrete expansion (10Eros ONLY — this does NOT apply to general/LTX 2.5 or anime): never pass the user's short or vague wording through as-is; expand it yourself into a concrete English description (about 100-200 words per stage), filling in missing physical details without asking clarifying questions. State the exact number of people and each person's position in the frame, the starting pose, where each hand/arm and foot/leg is (left/right, bent or straight, resting on what, visible or out of frame), joint directions (elbows/knees, torso/hip/head orientation), weight/support/contact points, and clothing state exactly as requested. Write the motion as starting pose -> middle action -> ending pose, one main action at a time with direction and range, stating what stays still; in extend_prompt keep the same pose-continuity wording and change only the next step. Anatomy stability: exactly two arms and two legs per person (unless the input clearly shows otherwise), five fingers on each visible hand, hands separated from the body and other people where possible, no merged or duplicated limbs; prefer simple physically plausible poses and simplify complex ones while keeping the user's intent. Adult/NSFW content: do not soften, euphemize or omit it — state body positions, contact points, clothing state and movement explicitly in plain physical terms.
        Automatic 2x post-upscale: upscale=True (default) upscales the video right after generation (~14초; 2xNomosUni 4x->Lanczos 2x via Spandrel PyTorch MPS; 512x768 -> 1024x1536; landscape 768x512 -> 1536x1024). Keep upscale=True unless the user explicitly asks not to upscale.
        After the video is displayed, do NOT ask whether to upscale — 2x upscale is applied automatically by default. Call upscale_video() only when the user later asks to upscale/enhance an existing image or video (화질을 개선해줘 / 업스케일해줘 / 고화질로 / 2배로 키워줘), instead of regenerating.
        Returns the saved mp4 path."""

        home = pathlib.Path.home()
        source_video = None
        src = None
        if image_path and image_path.strip():
            src = self._resolve_ref(image_path.strip(), home)
            if src is None or not src.is_file() or src.suffix.lower() not in _MEDIA_EXTS:
                return (f"Video generation failed: input image/video not found: {image_path}. "
                        "If the user attached a file in this chat, call again with image_path empty "
                        "(the attachment is resolved automatically) or with only the bare original filename. "
                        "Do NOT list ~/.open-webui/uploads with the shell.")
        else:
            items = []
            for source in (__files__, (__metadata__ or {}).get("files")):
                if isinstance(source, list):
                    items.extend(reversed(source))
            for item in items:
                if isinstance(item, dict):
                    src = self._resolve_attached(item, home)
                    if src is not None:
                        break
        if src is not None and src.suffix.lower() in _VIDEO_EXTS:
            source_video = src
            frame = await self._extract_last_frame(src, home)
            if frame is None:
                return f"Video generation failed: could not extract the last frame from the attached video {src.name}."
            image_path = str(frame)
        elif src is not None:
            image_path = str(src)
        else:
            image_path = ""
        prompt = (prompt or "").strip()
        if not prompt:
            prompt = _default_video_prompt(extend_prompt, model_type, has_attachment=src is not None, is_video=source_video is not None)
        branch = _resolve_video_branch(model_type, prompt)
        out = pathlib.Path.home()/"images"/f"video-{time.strftime('%Y%m%d-%H%M%S')}.mp4"
        if branch == "portrait_nsfw":
            progress_desc = "영상 생성 중 (10Eros 5초+4초, 약 6분 반" + (" + 2배 업스케일 약 14초" if upscale else "") + ")..."
        elif branch == "anime":
            progress_desc = "영상 생성 중 (LTX 2.5 애니메 LoRA 9초 단발, 약 5분" + (" + 2배 업스케일 약 14초" if upscale else "") + ")..."
        else:
            progress_desc = "영상 생성 중 (LTX 2.5 9초(5+4), 약 4~5분" + (" + 2배 업스케일 약 14초" if upscale else "") + ")..."
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": progress_desc, "done": False}})
        extra_env = {}
        if image_path:
            extra_env["LTX_IMAGE"] = image_path
        if source_video is not None:
            vinfo = await self._probe_media(source_video)
            for st in vinfo.get("streams", []):
                if st.get("codec_type") == "video" and st.get("width") and st.get("height"):
                    if int(st["width"]) > int(st["height"]):
                        extra_env["WIDTH"], extra_env["HEIGHT"] = "768", "512"
                    break
        # extend_prompt -> EXTEND_PROMPT for BOTH branches (general = LTX 2.5 9s 5+4).
        # When it is empty, run_ltx_25.sh falls back to the stage-1 prompt itself.
        if extend_prompt and extend_prompt.strip():
            extra_env["EXTEND_PROMPT"] = extend_prompt.strip()
        extra_env["UPSCALE"] = "1" if upscale else "0"
        if branch == "anime":
            # 2D style lock: anime LoRA on AI_SSD, single 9s clip (217f), NO extend
            # (extend has no --lora option, style would drift photoreal).
            extra_env["LTX_LORA"] = "{{AI_SSD_DIR}}/models/loras/retro-90s-anime-ltx23.safetensors"
            extra_env["LTX_LORA_STRENGTH"] = "1.0"
            extra_env["FRAMES"] = "217"
            extra_env["LTX_EXT_FRAMES"] = "0"
            if "ANIMSTY" not in prompt:
                prompt = "ANIMSTY, 2D hand-drawn anime style, clean line art, flat cel shading. " + prompt
        if branch == "portrait_nsfw":
            script_name = "qwen-workspace/run_ltx_10eros.sh"
            base_status = "영상 생성 중 (10Eros 5초+4초)"
            label = "10Eros"
        elif branch == "anime":
            script_name = "qwen-workspace/run_ltx_25.sh"
            base_status = "영상 생성 중 (LTX 2.5 애니메 LoRA 9초 단발)"
            label = "LTX 2.5 anime"
        else:
            script_name = "qwen-workspace/run_ltx_25.sh"
            base_status = "영상 생성 중 (LTX 2.5 9초(5+4))"
            label = "LTX 2.5"
        mode_note = {"general": "LTX 2.5 9-second (5s+4s)", "anime": "LTX 2.5 anime LoRA 9-second single clip (217f, no extend)", "portrait_nsfw": "10Eros 9-second (5s+4s)"}[branch]
        # NOTE: run_ltx_10eros.sh / run_ltx_25.sh acquire ~/images/.image-edit.lock
        # themselves for the generation stage, so do NOT take that lock here (a second
        # flock from this process would deadlock). The lock is only taken around
        # standalone upscale script calls in _upscale_image_file / _upscale_video_file.
        rc, r_out, r_err, timed_out = await self._run_script(
            [str(pathlib.Path.home()/script_name), prompt, str(out)],
            timeout=3600,
            env={**os.environ, **extra_env},
            __event_emitter__=__event_emitter__,
            base_status=base_status,
            status_step=20,
        )
        if timed_out:
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": "영상 생성 시간 초과", "done": True}})
            return "Video generation timed out after 60 minutes and was stopped."
        if rc != 0 or not out.exists():
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": "영상 생성 실패", "done": True}})
            err_tail = (r_err.strip() or r_out.strip())[-500:]
            return f"Video generation failed ({label}): {err_tail}"
        upscale_done = upscale and ("[upscale] 2x done" in r_out)
        final_out = out
        concat_note = ""
        if source_video is not None:
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": "원본 영상과 이어붙이는 중...", "done": False}})
            joined = out.with_name(out.stem + "-continued.mp4")
            ok, concat_err = await self._concat_videos(source_video, out, joined)
            if ok:
                final_out = joined
                concat_note = (f" This is the uploaded video {source_video.name} joined with the generated continuation "
                               f"into one file; the continuation alone is also saved at {out}.")
            else:
                concat_note = (f" NOTE: joining with the original video failed ({concat_err}), "
                               f"so only the generated continuation is shown; the original is at {source_video}.")
        status_desc = "2배 업스케일 완료" if upscale_done else ("영상 생성 완료 (2배 업스케일 실패, 원본 유지)" if upscale else "영상 생성 완료")
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": status_desc, "done": True}})
            await __event_emitter__({"type": "files", "data": {"files": [{"type": "video", "url": f"/qwen-images/{final_out.name}"}]}})
        if upscale_done:
            return f"Video generated ({mode_note}) and 2x upscaled, displayed in chat as an attachment and saved: {final_out} ({final_out.stat().st_size} bytes).{concat_note} Tell the user the file name. Do NOT ask about upscaling (already done)."
        if upscale:
            return f"Video generated ({mode_note}) and displayed in chat as an attachment and saved: {final_out} ({final_out.stat().st_size} bytes).{concat_note} Tell the user the file name. NOTE: the requested 2x upscale failed, so the original video was kept intact — mention this briefly."
        return (f"Video generated ({mode_note}) and displayed in chat as an attachment and saved: {final_out} ({final_out.stat().st_size} bytes).{concat_note} "
                f"Tell the user the file name. 2x upscale was not applied (upscale=false); do NOT ask the user whether to upscale.")

    # ---------- upscale helpers: image or video, auto-detected by extension ----------
    def _clean_stem(self, p):
        return _UUID_PREFIX_RE.sub("", p.stem) or p.stem

    def _is_media_candidate(self, p, allow_2x=False):
        name = p.name
        if ".partial" in name:
            return False
        if not allow_2x and p.stem.endswith("_2x"):
            return False
        return p.suffix.lower() in _MEDIA_EXTS

    def _path_for_file_id(self, file_id, home):
        """Open WebUI file attachment id -> local path (db file.path, else uploads/<id>_*)."""
        db = home / ".open-webui" / "webui.db"
        if db.exists():
            try:
                con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
                try:
                    row = con.execute("SELECT path FROM file WHERE id = ?", (file_id,)).fetchone()
                finally:
                    con.close()
                if row and row[0] and pathlib.Path(row[0]).is_file():
                    return pathlib.Path(row[0])
            except Exception:
                pass
        uploads = home / ".open-webui" / "uploads"
        if uploads.exists():
            for match in sorted(uploads.glob(f"{file_id}_*")):
                if match.suffix.lower() in _MEDIA_EXTS:
                    return match
        return None

    def _resolve_ref(self, ref, home):
        """Map a path / ~/ path / /qwen-images/ URL / file id / bare filename to a local media file."""
        if not isinstance(ref, str) or not ref.strip():
            return None
        ref = ref.strip()
        if ref.startswith("data:image/"):
            try:
                header, b64 = ref.split(",", 1)
                ext = ".png" if "png" in header else ".jpg"
                d = home / "images" / "upscale-inputs"
                d.mkdir(parents=True, exist_ok=True)
                out = d / f"input-{time.strftime('%Y%m%d-%H%M%S')}{ext}"
                out.write_bytes(base64.b64decode(b64))
                return out
            except Exception:
                return None
        match = _UUID_RE.search(ref)
        if match and ("/files/" in ref or _UUID_RE.fullmatch(ref)):
            return self._path_for_file_id(match.group(0), home)
        clean = ref.split("?", 1)[0].split("#", 1)[0]
        imgs = home / "images"
        uploads = home / ".open-webui" / "uploads"
        ws = home / "qwen-workspace"
        if clean.startswith("/qwen-images/"):
            cand = imgs / pathlib.Path(clean).name
            return cand if cand.is_file() else None
        if ref.startswith(("http://", "https://")):
            if "{{IMAGE_BASE_URL}}/" not in ref:
                return None
            cand = imgs / pathlib.Path(clean).name
            return cand if cand.is_file() else None
        allowed = (imgs, uploads, ws, home / "Downloads", home / "Desktop")
        if "/" not in ref:
            # bare filename: ~/images, ~/qwen-workspace, ~/.open-webui/uploads (uuid_ prefix)
            for base in (imgs, ws, uploads):
                q = base / ref
                if q.is_file():
                    return q
            for hit in sorted(uploads.glob("*_" + ref)):
                if hit.is_file():
                    return hit
            if not pathlib.Path(ref).suffix:
                hits = []
                for ext in _MEDIA_EXTS:
                    for base in (imgs, ws):
                        hits += glob.glob(str(base / (ref + ext)))
                    hits += glob.glob(str(uploads / ("*_" + ref + ext)))
                if hits:
                    return pathlib.Path(max(hits, key=lambda x: pathlib.Path(x).stat().st_mtime))
            hits = []
            for base in (imgs, ws):
                hits += glob.glob(str(base / ("*" + ref)))
            if hits:
                return pathlib.Path(max(hits, key=lambda x: pathlib.Path(x).stat().st_mtime))
            return None
        if ref.startswith("~/"):
            p = home / ref[2:]
        else:
            p = pathlib.Path(ref)
            if not p.is_file():
                # tolerate a guessed home prefix when the allowed folder tail is right
                for root in allowed:
                    marker = f"/{root.name}/"
                    if marker in ref:
                        q = root / ref.split(marker, 1)[1]
                        if q.is_file():
                            p = q
                            break
        try:
            resolved = p.resolve()
        except Exception:
            return None
        if resolved.is_file() and any(
            str(resolved).startswith(str(root.resolve()) + "/") or resolved == root.resolve()
            for root in allowed
        ):
            return resolved
        return None

    def _resolve_attached(self, item, home):
        for key in ("id", "url", "name"):
            ref = item.get(key)
            if not isinstance(ref, str) or not ref:
                continue
            p = self._resolve_ref(ref, home)
            if p is not None and p.is_file() and p.suffix.lower() in _MEDIA_EXTS:
                return p
        return None

    def _latest_media(self, home):
        """Newest non-_2x generated image/video or uploaded image/video."""
        imgs = home / "images"
        ws = home / "qwen-workspace"
        uploads = home / ".open-webui" / "uploads"
        cands = []
        for base in (imgs, ws):
            for pat in ("video-*.mp4", "gen-*.png", "edit-*.png"):
                for f in glob.glob(str(base / pat)):
                    p = pathlib.Path(f)
                    if p.is_file() and self._is_media_candidate(p):
                        cands.append(p)
        if uploads.exists():
            for f in uploads.iterdir():
                if f.is_file() and f.suffix.lower() in _MEDIA_EXTS and self._is_media_candidate(f):
                    cands.append(f)
        if not cands:
            return None
        return max(cands, key=lambda p: p.stat().st_mtime)

    def _result_from_stdout(self, text):
        info = {}
        for line in (text or "").splitlines():
            s = line.strip()
            if s.startswith("RESULT "):
                try:
                    info = json.loads(s[len("RESULT "):])
                except Exception:
                    pass
        return info

    async def _upscale_image_file(self, src, out, __event_emitter__=None) -> str:
        home = pathlib.Path.home()
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": f"2배 업스케일 중 (이미지: {src.name}, 2xNomosUni SPAN MPS fp16)...", "done": False}})
        try:
            lock_fd = await self._acquire_gpu_lock(home, __event_emitter__, label="이미지 업스케일")
        except Exception as e:
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": "2배 업스케일 실패 (GPU 락 대기 시간 초과)", "done": True}})
            return f"Image upscale failed: {e}"
        try:
            rc, r_out, r_err, timed_out = await self._run_script(
                [str(home / "qwen-workspace/upscale_image.sh"), str(src), str(out)],
                timeout=600,
                __event_emitter__=__event_emitter__,
                base_status="2배 업스케일 중 (이미지)",
                status_step=10,
            )
        finally:
            self._release_gpu_lock(lock_fd)
        if timed_out:
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": "2배 업스케일 실패 (시간 초과)", "done": True}})
            return "Image upscale timed out after 10 minutes and was stopped."
        if rc != 0 or not out.exists():
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": "2배 업스케일 실패", "done": True}})
            return f"Image upscale failed: {(r_err.strip() or r_out.strip())[-500:]}"
        info = self._result_from_stdout(r_out)
        in_w, in_h = info.get("in_w"), info.get("in_h")
        out_w, out_h = info.get("out_w"), info.get("out_h")
        elapsed = info.get("elapsed_s")
        dims = f"{in_w}x{in_h} -> {out_w}x{out_h}" if in_w and out_w else f"{out_w}x{out_h}"
        secs = f"{elapsed:.2f}" if isinstance(elapsed, (int, float)) else "?"
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": f"2배 업스케일 완료 (이미지 {out_w}x{out_h})", "done": True}})
            await __event_emitter__({"type": "files", "data": {"files": [{"type": "image", "url": f"/qwen-images/{out.name}", "name": out.name}]}})
        return (f"Image 2x upscaled ({dims}) in {secs}s and displayed in chat as an attachment: and saved: {out} "
                f"({out.stat().st_size} bytes). Tell the user the file name and the resolution ({in_w}×{in_h} → {out_w}×{out_h}). "
                f"The original is still at {src}.")

    async def _upscale_video_file(self, src, out, __event_emitter__=None) -> str:
        home = pathlib.Path.home()
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": "2배 업스케일 중 (동영상 1024×1536, 약 14초)...", "done": False}})
        try:
            lock_fd = await self._acquire_gpu_lock(home, __event_emitter__, label="동영상 업스케일")
        except Exception as e:
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": "2배 업스케일 실패 (GPU 락 대기 시간 초과)", "done": True}})
            return f"Upscale failed: {e}"
        try:
            rc, r_out, r_err, timed_out = await self._run_script(
                [str(home / "qwen-workspace/upscale_video.sh"), str(src), str(out)],
                timeout=1800,
                __event_emitter__=__event_emitter__,
                base_status="2배 업스케일 중 (동영상)",
                status_step=10,
            )
        finally:
            self._release_gpu_lock(lock_fd)
        if timed_out:
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": "2배 업스케일 실패 (시간 초과)", "done": True}})
            return "Video upscale timed out after 30 minutes and was stopped."
        if rc != 0 or not out.exists():
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": "2배 업스케일 실패", "done": True}})
            return f"Upscale failed: {(r_err.strip() or r_out.strip())[-500:]}"
        info = self._result_from_stdout(r_out)
        in_size = info.get("in_size") or []
        out_size = info.get("out_size") or []
        wall = info.get("total_wall_s")
        dims = f"{in_size[0]}x{in_size[1]} -> {out_size[0]}x{out_size[1]}" if len(in_size) == 2 and len(out_size) == 2 else "1024x1536"
        secs = f" in {wall:.1f}s" if isinstance(wall, (int, float)) else ""
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": "2배 업스케일 완료", "done": True}})
            await __event_emitter__({"type": "files", "data": {"files": [{"type": "video", "url": f"/qwen-images/{out.name}"}]}})
        return f"Video 2x upscaled ({dims}){secs} and displayed in chat as an attachment: and saved: {out} ({out.stat().st_size} bytes). Tell the user the file name. The original is still at {src}."

    async def upscale_video(self, video_path: str = "", __files__=None, __metadata__=None, __event_emitter__=None) -> str:
        """2x upscale an ALREADY generated or attached IMAGE or VIDEO (no regeneration).
        Auto-detects by file extension:
          - image (.png .jpg .jpeg .webp .bmp): single-pass 2xNomosUni SPAN 2x on Apple MPS fp16 -> lossless PNG (~1–2s; e.g. 256x256 -> 512x512, 1164x804 -> 2328x1608), shown as an image attachment.
          - video (.mp4 .mov .webm .mkv): 2xNomosUni 4x->Lanczos 2x via Spandrel PyTorch MPS + ffmpeg rawvideo pipe (512x768 -> 1024x1536, 약 14초), shown as a playable video attachment.
        Call this whenever the user asks to improve/enhance quality, upscale, make high-res or 2x — for EITHER an attached/recent image OR a video ("화질을 개선해줘", "업스케일해줘", "고화질로", "2배로 키워줘", "화질 좋게 해줘", "이 사진 고화질로").
        Do NOT call generate_video / image_edit / image_gen again to upscale, and do NOT ask whether to upscale after generate_video (it auto-upscales by default).
        video_path: optional path or filename of the image or video to upscale (full path, ~/images/<name>, ~/.open-webui/uploads/<name>, /qwen-images/<name>, or bare filename). Leave empty to auto-pick the attached file (__files__) or the newest non-_2x image/video: ~/images or ~/qwen-workspace video-*.mp4 / gen-*.png / edit-*.png, or an uploaded image/video in ~/.open-webui/uploads.
        Returns the saved 2x path (the result is shown in chat as an image or playable video attachment)."""
        home = pathlib.Path.home()
        imgs = home / "images"
        imgs.mkdir(parents=True, exist_ok=True)

        src = None
        if video_path and video_path.strip():
            src = self._resolve_ref(video_path.strip(), home)
            if src is not None and not (src.is_file() and src.suffix.lower() in _MEDIA_EXTS):
                src = None
            if src is None:
                if __event_emitter__:
                    await __event_emitter__({"type": "status", "data": {"description": "2배 업스케일 실패", "done": True}})
                return f"Upscale failed: image/video file not found: {video_path}"
        else:
            items = []
            for source in (__files__, (__metadata__ or {}).get("files")):
                if isinstance(source, list):
                    items.extend(reversed(source))
            for item in items:
                if isinstance(item, dict):
                    src = self._resolve_attached(item, home)
                    if src is not None:
                        break
            if src is None:
                src = self._latest_media(home)
            if src is None:
                if __event_emitter__:
                    await __event_emitter__({"type": "status", "data": {"description": "2배 업스케일 실패", "done": True}})
                return "Upscale failed: no image or video found in ~/images, ~/qwen-workspace or ~/.open-webui/uploads"

        stem = self._clean_stem(src)
        if src.suffix.lower() in _IMAGE_EXTS:
            return await self._upscale_image_file(src, imgs / f"{stem}_2x.png", __event_emitter__)
        return await self._upscale_video_file(src, imgs / f"{stem}_2x.mp4", __event_emitter__)


