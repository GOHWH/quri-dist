"""
title: Z-Image-Turbo Local Image Generator
description: Generate images locally using mflux Z-Image-Turbo 4-bit on Mac mini
"""

import asyncio
import base64
import json
import os
import re
import signal
import time
from pathlib import Path
from pydantic import BaseModel, Field

# Hard wall-clock cap for one Z-Image generation (seconds). mflux can stall
# without printing anything; without this the stdout read would wait forever.
GEN_TIMEOUT_S = 300.0

# NOTE: Z-Image-Turbo (4-bit, --mlx-cache-limit-gb 4, runtime LoRA, no chat
# model unload) is designed to COEXIST with the Quri chat model in memory, so
# it deliberately does not take the exclusive ~/images/.image-edit.lock
# (Tier-1 lock used by image_edit / image_gen_qwen / ask_glimmer / video_gen).


class Tools:
    def __init__(self):
        pass


    # mflux tqdm bar, e.g. " 50%|████      | 4/8 [00:12<00:12, 3.0s/it]".
    # Mirror the latest step to a JSON file for the status page.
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

    async def _kill_process_group(self, proc, grace=3.0):
        """SIGTERM the child's process group (start_new_session), then SIGKILL."""
        if proc.returncode is not None:
            return
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
        wait_task = asyncio.ensure_future(proc.wait())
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


    async def generate_image(
        self,
        prompt: str,
        width: int = 1200,
        height: int = 1200,
        seed: int | None = None,
        __event_emitter__=None,
        __messages__=None,
    ) -> str:
        """
        Generate an image from a text prompt using the local Z-Image-Turbo model.
        This is the DEFAULT image generator: use it whenever the user asks for
        a new image without naming a model. Only if the user explicitly asks
        for Qwen ("qwen으로 그려줘", "서브로 그려줘") use the
        generate_image_qwen tool instead. To change an attached photo, use
        edit_image instead.
        Always expand the user's request into a rich, detailed English prompt
        (80-150 words) before calling.
        """
        if __event_emitter__:
            await __event_emitter__(
                {
                    "type": "status",
                    "data": {"description": "Generating image with Z-Image-Turbo...", "done": False},
                }
            )

        home = Path.home()
        mflux = home / ".local/bin/mflux-generate-z-image-turbo"
        model = home / "models/z-image-turbo-4bit"
        out_dir = home / "images"
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"gen-{time.strftime('%Y%m%d-%H%M%S')}.png"

        w = max(256, min(int(width or 1200), 1200))
        h = max(256, min(int(height or 1200), 1200))

        cmd = [
            str(mflux),
            "--model", str(model),
            "--mlx-cache-limit-gb", "4",
            "--width", str(w),
            "--height", str(h),
            "--prompt", prompt,
            "--steps", "8",
            # NSFW UNLOCKED LoRA (Z_Image_V1), runtime adapter to keep
            # peak memory low enough to coexist with the chat model.
            "--lora", str(home / "models/loras/Z_Image_NSFW_Unlocked_V1.safetensors"), "0.8",
            "--no-bake-lora",
            "--output", str(out),
        ]
        if seed is not None:
            cmd.extend(["--seed", str(int(seed))])

        self._write_progress(home, 0, 8, out.name)
        proc = None
        timed_out = False
        started = time.time()
        deadline = started + GEN_TIMEOUT_S
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
            )
            output = b""
            while True:
                remaining = deadline - time.time()
                if remaining <= 0:
                    timed_out = True
                    break
                try:
                    chunk = await asyncio.wait_for(
                        proc.stdout.read(4096), timeout=min(remaining, 15.0)
                    )
                except asyncio.TimeoutError:
                    if time.time() >= deadline:
                        timed_out = True
                        break
                    continue
                if not chunk:
                    break
                output += chunk
                # Parse the accumulated tail so a tqdm bar split across
                # chunk boundaries is still recognised.
                matches = self.PROGRESS_RE.findall(output[-8192:].decode(errors="ignore"))
                if matches:
                    _pct, cur, tot = matches[-1]
                    self._write_progress(home, int(cur), int(tot), out.name)
            if timed_out:
                await self._kill_process_group(proc)
            else:
                await proc.wait()
            stderr = output
        except asyncio.CancelledError:
            # Do not leave an orphaned mflux running when the user
            # presses stop; same pattern as image_edit.
            if proc is not None and proc.returncode is None:
                await asyncio.shield(self._kill_process_group(proc))
            raise
        finally:
            self._clear_progress(home)

        if timed_out:
            if __event_emitter__:
                await __event_emitter__(
                    {
                        "type": "status",
                        "data": {"description": "Image generation timed out", "done": True},
                    }
                )
            return (
                f"Image generation timed out after {int(GEN_TIMEOUT_S)} seconds and was stopped: "
                f"{stderr.decode(errors='ignore')[-300:]}"
            )

        if proc.returncode != 0 or not out.exists():
            if __event_emitter__:
                await __event_emitter__(
                    {
                        "type": "status",
                        "data": {"description": "Image generation failed", "done": True},
                    }
                )
            return f"Image generation failed (code {proc.returncode}): {stderr.decode(errors='ignore')[-400:]}"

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
                    "type": "status",
                    "data": {"description": f"Image saved: {out.name}", "done": True},
                }
            )
            return (
                f"Image generated and displayed in chat as an attachment: {out.name}. "
                "Do not include a Markdown image link; just respond naturally."
            )

        return f"![Generated Image]({url})"


