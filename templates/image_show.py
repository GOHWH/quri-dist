"""
title: Show Existing Image
description: Display an EXISTING image (web image URL, this Mac's generated-image URL, or local file) in the chat as an attachment. Use when the user asks to find/show an existing photo or image; never generate a substitute.
"""

import asyncio
import base64
import io
import http.client
import ipaddress
import os
import re
import secrets
import shutil
import socket
import ssl
import time
import urllib.parse
from pathlib import Path

MAX_BYTES = 20 * 1024 * 1024
ALLOWED_ROOTS = ("images", "qwen-workspace", "Downloads")
IMAGE_BASE_URL = os.environ.get("QURI_IMAGE_BASE_URL", "{{IMAGE_BASE_URL}}").rstrip("/")
_TAILNET_SUFFIX = "." + "ts" + ".net"


def _sniff_ext(data: bytes):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis"):
        return "avif"
    if data.startswith(b"BM"):
        return "bmp"
    return None


class Tools:
    def __init__(self):
        pass

    # ---------- local file ----------
    def _resolve_local(self, raw: str) -> Path:
        home = Path.home()
        p = (raw or "").strip()
        if not p:
            raise ValueError("local_path is empty")
        # Map a guessed home prefix (e.g. <home>/qwen-workspace/x.png)
        # onto the real home when the tail matches an allowed root.
        for root in ALLOWED_ROOTS:
            marker = f"/{root}/"
            if marker in p and not p.startswith(str(home) + "/"):
                p = str(home / root / p.split(marker, 1)[1])
                break
        cand = Path(os.path.expanduser(p))
        candidates = [cand] if cand.is_absolute() else [
            home / "qwen-workspace" / cand,
            home / cand,
        ]
        roots = [(home / r).resolve() for r in ALLOWED_ROOTS]
        for c in candidates:
            try:
                real = c.resolve(strict=True)
            except Exception:
                continue
            if not real.is_file():
                continue
            if any(real == r or r in real.parents for r in roots):
                return real
            raise ValueError(
                "local_path is outside the allowed folders "
                "(~/images, ~/qwen-workspace, ~/Downloads)")
        raise ValueError(f"local image file not found: {raw}")

    def _validate_image_file(self, path: Path) -> str:
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("image file is larger than 20MB")
        with open(path, "rb") as f:
            head = f.read(32)
        ext = _sniff_ext(head)
        if not ext:
            raise ValueError("file is not a recognized image (png/jpg/gif/webp/avif/bmp)")
        return ext

    def _copy_local(self, raw: str, dest_dir: Path) -> Path:
        src = self._resolve_local(raw)
        ext = self._validate_image_file(src)
        dest = dest_dir / self._dest_name(ext)
        if src.resolve() != dest.resolve():
            shutil.copyfile(src, dest)
        return dest

    def _own_image_path(self, url: str):
        """Map this Mac's generated-image URL back to ~/images/<name>.

        The image server URL is internal, so the generic web
        downloader must keep blocking it. But when Qwen passes back a URL
        that our own image tools produced, it is just a local file in
        ~/images and can be displayed without any network fetch.
        Returns None for non-own URLs so normal SSRF checks still apply.
        """
        parts = urllib.parse.urlsplit((url or "").strip())
        base = urllib.parse.urlsplit(IMAGE_BASE_URL)
        if (parts.scheme != base.scheme or parts.hostname != base.hostname
                or parts.port != base.port):
            return None
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("invalid generated-image URL")
        name = urllib.parse.unquote(parts.path.lstrip("/"))
        if (not name or "/" in name or "\\" in name
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name)):
            raise ValueError("invalid generated-image filename")
        images_dir = (Path.home() / "images").resolve()
        try:
            real = (images_dir / name).resolve(strict=True)
        except Exception:
            raise ValueError(f"local image file not found: {name}")
        if real.parent != images_dir or not real.is_file():
            raise ValueError("generated image is outside ~/images")
        self._validate_image_file(real)
        return real

    # ---------- web URL ----------
    def _validate_host(self, host: str):
        h = (host or "").strip().lower().rstrip(".")
        if not h or h == "localhost" or h.endswith((".local", ".internal", _TAILNET_SUFFIX)):
            raise ValueError(f"blocked internal host: {host}")
        try:
            infos = socket.getaddrinfo(h, None, proto=socket.IPPROTO_TCP)
        except Exception as e:
            raise ValueError(f"DNS lookup failed for {host}: {e}")
        addrs = []
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if (ip.is_private or ip.is_loopback or ip.is_link_local
                    or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
                raise ValueError(f"blocked non-public address for {host}")
            addrs.append(info[4][0])
        if not addrs:
            raise ValueError(f"no address for {host}")
        return addrs[0]

    def _fetch_once(self, url: str):
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("http", "https"):
            raise ValueError("only http/https image URLs are allowed")
        host = parts.hostname or ""
        port = parts.port or (443 if parts.scheme == "https" else 80)
        ip = self._validate_host(host)
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        headers = {
            "Host": host if port in (80, 443) else f"{host}:{port}",
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X) image_show/1.0",
            "Accept": "image/*",
        }
        if parts.scheme == "https":
            ctx = ssl.create_default_context()
            raw = socket.create_connection((ip, port), timeout=20)
            sock = ctx.wrap_socket(raw, server_hostname=host)
            conn = http.client.HTTPSConnection(host, port, timeout=20)
            conn.sock = sock
        else:
            conn = http.client.HTTPConnection(ip, port, timeout=20)
        try:
            conn.request("GET", path, headers=headers)
            resp = conn.getresponse()
            status = resp.status
            ctype = (resp.getheader("Content-Type") or "").split(";")[0].strip().lower()
            location = resp.getheader("Location")
            if status in (301, 302, 303, 307, 308) and location:
                resp.read()
                return ("redirect", urllib.parse.urljoin(url, location))
            if status != 200:
                resp.read()
                raise ValueError(f"download failed: HTTP {status}")
            if not ctype.startswith("image/"):
                resp.read()
                raise ValueError(f"URL is not an image (Content-Type: {ctype or 'unknown'})")
            chunks, total = [], 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_BYTES:
                    raise ValueError("image is larger than 20MB")
                chunks.append(chunk)
            return ("ok", b"".join(chunks))
        finally:
            conn.close()

    def _download(self, url: str, dest_dir: Path) -> Path:
        current = (url or "").strip()
        if not current:
            raise ValueError("image_url is empty")
        for _ in range(6):
            kind, payload = self._fetch_once(current)
            if kind == "redirect":
                current = payload  # re-validated on next loop
                continue
            ext = _sniff_ext(payload[:32])
            if not ext:
                raise ValueError("downloaded content is not a recognized image")
            dest = dest_dir / self._dest_name(ext)
            dest.write_bytes(payload)
            return dest
        raise ValueError("too many redirects")

    def _dest_name(self, ext: str) -> str:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        return f"show-{stamp}-{secrets.token_hex(3)}.{ext}"

    def _vision_data_uri(self, path: Path) -> str:
        """Return a bounded JPEG data URI so the model can inspect the image."""
        try:
            from PIL import Image
            with Image.open(path) as img:
                img.seek(0)
                rgb = img.convert("RGB")
                rgb.thumbnail((1280, 1280))
                buf = io.BytesIO()
                rgb.save(buf, format="JPEG", quality=82, optimize=True)
                data = buf.getvalue()
            return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
        except Exception:
            data = path.read_bytes()
            if len(data) > 2 * 1024 * 1024:
                raise
            mime = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp", "avif": "image/avif", "bmp": "image/bmp"}[self._validate_image_file(path)]
            return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")

    async def show_image(
        self,
        image_url: str = "",
        local_path: str = "",
        caption: str = "",
        __metadata__=None,
        __event_emitter__=None,
    ) -> list:
        """
        Display an EXISTING image in the chat as an attachment. Use this
        when the user asks to find, fetch, or show an existing photo/image
        (e.g. a web image found by browsing, a screenshot saved to
        ~/qwen-workspace, or a file in ~/images or ~/Downloads). Pass
        exactly one of image_url (direct http/https image address; this
        Mac's own generated-image URL on port 8444 is also accepted and
        mapped to the local file) or local_path (file path).
        NEVER use image generation as a substitute for an existing image
        the user asked to find. If this tool fails, report the failure
        reason instead of generating a replacement image.
        """
        home = Path.home()
        dest_dir = home / "images"
        dest_dir.mkdir(parents=True, exist_ok=True)
        log_path = dest_dir / "image-show-tool.log"

        def log(msg):
            try:
                with open(log_path, "a") as f:
                    f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
            except Exception:
                pass

        try:
            if bool(image_url) == bool(local_path):
                raise ValueError("pass exactly one of image_url or local_path")
            if local_path:
                dest = await asyncio.to_thread(self._copy_local, local_path, dest_dir)
                source = f"local:{local_path}"
            else:
                own = await asyncio.to_thread(self._own_image_path, image_url)
                if own is not None:
                    dest = own
                    source = f"own-url:{image_url}"
                else:
                    dest = await asyncio.to_thread(self._download, image_url, dest_dir)
                    source = f"url:{image_url}"
        except Exception as e:
            log(f"show failed: {type(e).__name__}: {e}")
            if __event_emitter__:
                await __event_emitter__({
                    "type": "message",
                    "data": {"content": f"\n❌ 이미지 표시 실패: {e}\n"},
                })
            return f"Image display failed: {e}. Do not generate a substitute image; report this failure to the user."

        url = f"{IMAGE_BASE_URL}/{dest.name}"
        log(f"show ok source={source} dest={dest.name}")
        if __event_emitter__:
            # A files event is stored on the message, so the image stays
            # visible even if the model forgets to copy a Markdown link
            # into its final answer.
            await __event_emitter__({
                "type": "files",
                "data": {"files": [{"type": "image", "url": f"/qwen-images/{dest.name}", "name": dest.name}]},
            })
            label = (caption or "").strip()
            if label:
                await __event_emitter__({
                    "type": "message",
                    "data": {"content": f"\n{label}\n"},
                })
            await __event_emitter__({
                "type": "status",
                "data": {"description": f"이미지 표시 완료: {dest.name}", "done": True},
            })
            vision_uri = await asyncio.to_thread(self._vision_data_uri, dest)
            return [
                (
                    f"Image displayed in chat as an attachment: {dest.name}. "
                    "The image is attached to this tool result for your vision inspection; "
                    "describe only what you can see. Do not include a Markdown image link."
                ),
                vision_uri,
            ]
        vision_uri = await asyncio.to_thread(self._vision_data_uri, dest)
        return [f"![Image]({url})", vision_uri]
