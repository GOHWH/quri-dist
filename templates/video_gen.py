
import asyncio, base64, fcntl, glob, json, os, pathlib, re, signal, sqlite3, time

_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
_VIDEO_EXTS = (".mp4", ".mov", ".webm", ".mkv")
_MEDIA_EXTS = _IMAGE_EXTS + _VIDEO_EXTS
_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_UUID_PREFIX_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}_")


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

    async def generate_video(self, prompt: str, extend_prompt: str = "", image_path: str = "", upscale: bool = True, model_type: str = "general", __event_emitter__=None) -> str:
        """Generate and display a video with sound. Pick model_type FIRST:
        - "general" (default): LTX 2.5 q8 — general scenes: animals, objects, landscapes, architecture, nature, food, vehicles, cinematic or everyday scenes, or any non-portrait request. 9 seconds total: 5s + 4s auto-extend (121f + 96f = 217f, 24fps, 512x768, sound; stage 2 extend has no negative prompt). Split the scene into two parts:
             - prompt (0-5s, stage 1): write a detailed 80-150 word English prompt with subject, motion, camera movement, lighting, mood and sound. Begin the main action immediately and complete it within 5 seconds (avoid stalling words like 'slowly' if the action must finish).
             - extend_prompt (5-9s, stage 2): describe ONLY the continuation/aftermath after stage 1 finishes (do NOT repeat stage 1's action); keep positive wording (avoid 'no ...' / 'don't ...'). If extend_prompt is left empty, the stage-1 prompt is reused for stage 2.
        - "portrait_nsfw": LTX 2.3 10Eros — a person close-up / portrait, adult or NSFW, revealing, erotic or sexy styling, or any 10Eros-style portrait video (5s + 4s auto-extend = 9s). ALWAYS follow these rules in BOTH prompt and extend_prompt:
          1) Identity lock (repeat identically in BOTH stages): describe the person concretely matching the input photo instead of 'same woman' (e.g. ethnicity, eyes, skin, hair style/color, bangs, 'consistent face and identity throughout').
          2) Face visibility & gaze lock: keep the face visible and uncovered at all times (never hide the face for >0.5s), maintaining continuous eye contact with the camera, keeping her head up and facing forward.
          3) Camera & framing lock: locked static camera, no zoom out, same close framing and distance throughout, keeping her face close to the camera.
          4) Stage split (avoid stalling words like 'slowly' if an action must finish):
             - prompt (0-5s, stage 1): immediately begin and complete the main action within 5 seconds.
             - extend_prompt (5-9s, stage 2): describe ONLY the continuation/aftermath after stage 1 finishes (do NOT repeat stage 1's action); keep positive wording (avoid 'no ...' / 'don't ...' in stage 2 since extend has no negative prompt).
        Automatic 2x post-upscale: upscale=True (default) upscales the video right after generation (~14초; 2xNomosUni 4x->Lanczos 2x via Spandrel PyTorch MPS; 512x768 -> 1024x1536; landscape 768x512 -> 1536x1024). Keep upscale=True unless the user explicitly asks not to upscale.
        After the video is displayed, do NOT ask whether to upscale — 2x upscale is applied automatically by default. Call upscale_video() only when the user later asks to upscale/enhance an existing image or video (화질을 개선해줘 / 업스케일해줘 / 고화질로 / 2배로 키워줘), instead of regenerating.
        Returns the saved mp4 path."""

        if image_path:
            p = pathlib.Path(os.path.expanduser(image_path))
            if not p.exists():
                cands = glob.glob(str(pathlib.Path.home()/".open-webui/uploads"/("*_"+p.name))) + glob.glob(str(pathlib.Path.home()/"images"/p.name)) + glob.glob(str(pathlib.Path.home()/"qwen-workspace"/p.name))
                if cands:
                    image_path = cands[0]
                else:
                    ups = sorted(glob.glob(str(pathlib.Path.home()/".open-webui/uploads/*.*")), key=lambda x: pathlib.Path(x).stat().st_mtime, reverse=True)
                    image_path = ups[0] if ups else image_path
            else:
                image_path = str(p)
        mt_raw = (model_type or "").strip().lower()
        if any(k in mt_raw for k in ("portrait", "nsfw", "10eros", "erotic")):
            branch = "portrait_nsfw"
        else:
            branch = "general"
        out = pathlib.Path.home()/"images"/f"video-{time.strftime('%Y%m%d-%H%M%S')}.mp4"
        if branch == "portrait_nsfw":
            progress_desc = "영상 생성 중 (10Eros 5초+4초, 약 6분 반" + (" + 2배 업스케일 약 14초" if upscale else "") + ")..."
        else:
            progress_desc = "영상 생성 중 (LTX 2.5 9초(5+4), 약 4~5분" + (" + 2배 업스케일 약 14초" if upscale else "") + ")..."
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": progress_desc, "done": False}})
        extra_env = {}
        if image_path:
            extra_env["LTX_IMAGE"] = image_path
        # extend_prompt -> EXTEND_PROMPT for BOTH branches (general = LTX 2.5 9s 5+4).
        # When it is empty, run_ltx_25.sh falls back to the stage-1 prompt itself.
        if extend_prompt and extend_prompt.strip():
            extra_env["EXTEND_PROMPT"] = extend_prompt.strip()
        extra_env["UPSCALE"] = "1" if upscale else "0"
        if branch == "portrait_nsfw":
            script_name = "qwen-workspace/run_ltx_10eros.sh"
            base_status = "영상 생성 중 (10Eros 5초+4초)"
            label = "10Eros"
        else:
            script_name = "qwen-workspace/run_ltx_25.sh"
            base_status = "영상 생성 중 (LTX 2.5 9초(5+4))"
            label = "LTX 2.5"
        mode_note = "LTX 2.5 9-second (5s+4s)" if branch == "general" else "10Eros 9-second (5s+4s)"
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
        status_desc = "2배 업스케일 완료" if upscale_done else ("영상 생성 완료 (2배 업스케일 실패, 원본 유지)" if upscale else "영상 생성 완료")
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": status_desc, "done": True}})
            await __event_emitter__({"type": "files", "data": {"files": [{"type": "video", "url": f"/qwen-images/{out.name}"}]}})
        if upscale_done:
            return f"Video generated ({mode_note}) and 2x upscaled to 1024x1536, displayed in chat as an attachment: and saved: {out} ({out.stat().st_size} bytes). Tell the user the file name. Do NOT ask about upscaling (already done)."
        if upscale:
            return f"Video generated ({mode_note}) at 512x768 and displayed in chat as an attachment: and saved: {out} ({out.stat().st_size} bytes). Tell the user the file name. NOTE: the requested 2x upscale failed, so the original video was kept intact — mention this briefly."
        return (f"Video generated ({mode_note}) at 512x768 and displayed in chat as an attachment: and saved: {out} ({out.stat().st_size} bytes). "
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


