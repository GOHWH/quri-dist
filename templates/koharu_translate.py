"""
title: 만화 번역 (Koharu + Glimmer)
description: Koharu 0.128.0으로 만화·이미지·PDF의 글자를 감지·OCR·인페인팅한 뒤 oMLX의 Glimmer 1.5 30B로 한국어 번역해 이미지로 내보냅니다. v1.0.2: 텍스트 블록이 0개면 번역된 이미지가 없으므로 PNG를 채팅에 첨부하지 않고, 해시 캐시로 같은 이미지(원본·1회차 출력 PNG) 재호출을 0초 차단합니다. v1.0.3: block_count가 없거나 int가 아니면 0으로 간주하지 않고 캐시에 기록하지 않으며(불명 응답으로 정상 이미지가 24h 차단되는 사고 방지), 해시 캐시는 단일 이미지 파일만 대상으로 하고 폴더·PDF·CBZ 등은 해시 대상에서 안전하게 건너뜁니다.
version: 1.0.3
"""

from __future__ import annotations

import asyncio
import base64
import glob
import hashlib
import json
import os
import pathlib
import re
import sqlite3
import sys
import time
import uuid

HOME = pathlib.Path.home()
JOB_SCRIPT = HOME / "qwen-workspace" / "koharu" / "koharu_job.py"
JOB_TIMEOUT = 1800
STATUS_STEP = 30
MAX_DISPLAY_IMAGES = 6

_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_MEDIA_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".jxl", ".pdf", ".cbz", ".zip", ".rar", ".cbr"}
_DOC_CONTENT_TYPES = {
    "application/pdf",
    "application/zip",
    "application/x-zip-compressed",
    "application/x-cbz",
    "application/vnd.comicbook+zip",
    "application/x-rar-compressed",
    "application/vnd.rar",
    "application/vnd.comicbook-rar",
}
BLOCK_ZERO_NOTICE = (
    "이 이미지에서 만화 말풍선/텍스트 영역을 0개 찾았습니다(컬러 표지나 장식 로고체는 기본 감지기가 놓칠 수 있음). "
    "이 응답을 받으면 즉시 재시도·`~/.open-webui/uploads` 탐색·`run_shell` 원인 조사를 하지 말고, "
    "'말풍선이 있는 내부 페이지로 다시 올려 달라'고 사용자에게 바로 보고하세요."
)
# v1.6.0 표준 반환 계약: 도구가 "더 이상 재시도해도 무의미"를 기계 판독 가능한 [TOOL-ENVELOPE] JSON으로 알린다.
# cua_image_window 하네스는 retryable:false 를 terminal_flag로 읽어 same turn 도구 재호출을 Hard Stop한다.
BLOCK_ZERO_ENVELOPE = (
    "[TOOL-ENVELOPE] "
    + json.dumps(
        {
            "status": "empty_result",
            "error_code": "NO_TEXT_BLOCKS",
            "retryable": False,
            "forbidden_actions": ["search_uploads_dir", "retry_same_image"],
            "next_hint": "STOP_AND_ASK_USER",
        },
        ensure_ascii=False,
    )
)


# v1.0.2: 0블록 확인 이미지 해시 캐시(같은 이미지·1회차 출력 PNG 재호출을 oMLX 언로드·Koharu 기동 없이 0초 차단)
NO_TEXT_CACHE_TTL_SEC = 24 * 3600
NO_TEXT_CACHE_MAX_ENTRIES = 200
NO_TEXT_CACHE_REPLY = "이미 같은 이미지에서 텍스트 블록 0개 확인됨 — 재시도 중단, 말풍선 있는 내부 페이지 요청"


def _no_text_cache_path(home: pathlib.Path) -> pathlib.Path:
    return home / "qwen-workspace" / "koharu" / "no_text_cache.json"


def _sha256_file(path: pathlib.Path) -> str | None:
    try:
        fp = pathlib.Path(path)
        if not fp.is_file():
            return None
        h = hashlib.sha256()
        with open(fp, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


# v1.0.3: 0블록 캐시 해시 대상은 단일 이미지 파일만. 폴더·PDF·CBZ 등 문서/묶음 입력은 안전하게 건너뛴다.
_NO_TEXT_CACHE_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".jxl"}


def _no_text_cache_digest(path) -> str | None:
    try:
        fp = pathlib.Path(str(path))
    except Exception:
        return None
    if not fp.is_file() or fp.suffix.lower() not in _NO_TEXT_CACHE_IMAGE_EXTS:
        return None
    return _sha256_file(fp)


def _load_no_text_cache(home: pathlib.Path) -> dict:
    path = _no_text_cache_path(home)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {}
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, dict):
        return {}
    now = time.time()
    live = {}
    for key, val in entries.items():
        ts = val.get("ts") if isinstance(val, dict) else None
        if isinstance(ts, (int, float)) and now - ts <= NO_TEXT_CACHE_TTL_SEC:
            live[str(key)] = val
    return live


def _save_no_text_cache(home: pathlib.Path, entries: dict) -> None:
    def _ts(item):
        val = item[1]
        return float(val.get("ts") or 0) if isinstance(val, dict) else 0.0

    kept = dict(sorted(entries.items(), key=_ts, reverse=True)[:NO_TEXT_CACHE_MAX_ENTRIES])
    path = _no_text_cache_path(home)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "entries": kept}, f, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        pass


def _no_text_cache_record(home: pathlib.Path, paths, extra_paths=None) -> int:
    entries = _load_no_text_cache(home)
    now = time.time()
    added = 0
    for p in list(paths or []) + list(extra_paths or []):
        fp = pathlib.Path(str(p))
        digest = _no_text_cache_digest(fp)
        if not digest:
            continue
        entries[digest] = {"ts": now, "name": fp.name}
        added += 1
    if added:
        _save_no_text_cache(home, entries)
    return added


def _no_text_cache_hits(home: pathlib.Path, paths) -> list[str]:
    entries = _load_no_text_cache(home)
    hits = []
    for p in paths or []:
        fp = pathlib.Path(str(p))
        digest = _no_text_cache_digest(fp)
        if digest and digest in entries:
            hits.append(str(fp))
    return hits

def _path_for_file_id(file_id: str, home: pathlib.Path):
    """Open WebUI file attachment id -> local upload path."""
    db = home / ".open-webui" / "webui.db"
    if db.exists():
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
            try:
                row = con.execute("SELECT path FROM file WHERE id = ?", (file_id,)).fetchone()
                if row and row[0] and pathlib.Path(row[0]).is_file():
                    return pathlib.Path(row[0])
            finally:
                con.close()
        except Exception:
            pass
    uploads = home / ".open-webui" / "uploads"
    if uploads.exists():
        for match in sorted(uploads.glob(f"{file_id}_*")):
            if match.suffix.lower() in _MEDIA_EXTS:
                return match
    return None


def _resolve_ref(ref: str, home: pathlib.Path):
    """Map a path / ~/ path / /qwen-images/ URL / file id / attachment URL to a local path."""
    if not isinstance(ref, str):
        return None
    s = ref.strip().strip('"').strip("'")
    if not s:
        return None
    if s.startswith("data:"):
        # Inline attachment sent inside the message content (data:image/...;base64,...).
        try:
            header, b64 = s.split(",", 1)
            if ";base64" not in header:
                return None
            ext = ".pdf" if "pdf" in header else (
                ".png" if "png" in header else (".webp" if "webp" in header else ".jpg")
            )
            in_dir = home / "images" / "koharu-inputs"
            in_dir.mkdir(parents=True, exist_ok=True)
            out = in_dir / ("input-%s-%s%s" % (time.strftime("%Y%m%d-%H%M%S"), uuid.uuid4().hex[:6], ext))
            out.write_bytes(base64.b64decode(b64))
            return out
        except Exception:
            return None
    if s.startswith("/qwen-images/"):
        cand = home / "images" / s[len("/qwen-images/"):]
        return cand if cand.exists() else None
    if s.startswith("file://"):
        try:
            cand = pathlib.Path(s[7:])
            return cand if cand.exists() else None
        except Exception:
            return None
    m = re.search(r"/api/v1/files/([0-9a-fA-F-]{36})(?:/content)?", s)
    if m:
        return _path_for_file_id(m.group(1), home)
    if _UUID_RE.fullmatch(s):
        return _path_for_file_id(s, home)
    expanded = pathlib.Path(os.path.expanduser(s))
    if expanded.is_absolute():
        return expanded if expanded.exists() else None
    for base in (home / ".open-webui" / "uploads", home / "images", home / "qwen-workspace"):
        cand = base / s
        if cand.exists():
            return cand
    hits = glob.glob(str(home / ".open-webui" / "uploads" / ("*_" + pathlib.Path(s).name)))
    if hits:
        return pathlib.Path(hits[0])
    return None


def _attachment_refs(item: dict):
    """File references of one attachment dict (flat or Open WebUI nested {type:file, file:{...}})."""
    nested = item.get("file") if isinstance(item.get("file"), dict) else {}
    for src in (item, nested):
        for key in ("path", "url", "id", "name", "filename"):
            ref = src.get(key)
            if isinstance(ref, str) and ref.strip():
                yield ref.strip()


def _attachment_content_type(item: dict) -> str:
    nested = item.get("file") if isinstance(item.get("file"), dict) else {}
    meta = nested.get("meta") if isinstance(nested.get("meta"), dict) else {}
    return str(
        item.get("content_type") or nested.get("content_type") or meta.get("content_type") or ""
    )


def _attachment_allowed(item: dict) -> bool:
    ctype = _attachment_content_type(item).split(";", 1)[0].strip().lower()
    if not ctype or ctype.startswith("image/"):
        return True
    return ctype in _DOC_CONTENT_TYPES


def _candidate_attachments(files, metadata, messages):
    """Attachment dicts from the client-supplied tool context (newest first).

    Handles Open WebUI's nested {"type": "file", "file": {...}} shape,
    metadata["files"] / metadata["attachments"], and the latest user message's
    files or image_url / input_image content parts. Only the most recent user
    message with an attachment counts; older ones are stale context.
    """
    items = []
    meta = metadata if isinstance(metadata, dict) else {}
    for source in (files, meta.get("files"), meta.get("attachments")):
        if isinstance(source, list):
            items.extend(reversed(source))
    if isinstance(messages, list):
        message_hits = []
        for message in reversed(messages):
            if not isinstance(message, dict) or message.get("role") != "user":
                continue
            mfiles = message.get("files")
            if isinstance(mfiles, list):
                message_hits.extend(reversed(mfiles))
            content = message.get("content")
            if isinstance(content, list):
                for part in reversed(content):
                    if not isinstance(part, dict):
                        continue
                    url = None
                    if part.get("type") in ("image_url", "input_image"):
                        url = part.get("image_url")
                        if isinstance(url, dict):
                            url = url.get("url")
                    elif part.get("type") == "file" and isinstance(part.get("file"), dict):
                        fobj = part["file"]
                        url = fobj.get("url") or fobj.get("id")
                    if isinstance(url, str) and url:
                        message_hits.append({"type": "image", "url": url})
            if message_hits:
                break
        items.extend(message_hits)
    return items


def _resolve_attached_attachment(files, metadata, messages, home: pathlib.Path):
    """Resolve the newest attachment supplied in the tool context (no directory listing)."""
    seen = set()
    for item in _candidate_attachments(files, metadata, messages):
        if not isinstance(item, dict) or not _attachment_allowed(item):
            continue
        for ref in _attachment_refs(item):
            if ref in seen:
                continue
            seen.add(ref)
            p = _resolve_ref(ref, home)
            if p is not None and p.suffix.lower() in _MEDIA_EXTS:
                return p
    return None


def _resolve_latest_chat_attachment(chat_id, message_id, home: pathlib.Path):
    """Latest file the user attached in this chat (Open WebUI DB, read-only).

    Mirrors image_edit's _resolve_latest_chat_image: the tool-context files
    passed to native tools can be empty, so fall back to chat_message.files.
    Only user messages count — files on assistant messages are Koharu's own
    exported PNGs, never an input to translate.
    """
    if not chat_id:
        return None
    db = home / ".open-webui" / "webui.db"
    if not db.exists():
        return None
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
        try:
            rows = con.execute(
                """
                SELECT files FROM chat_message
                WHERE chat_id = ? AND id != ? AND files IS NOT NULL AND role = 'user'
                ORDER BY created_at DESC, rowid DESC
                LIMIT 50
                """,
                (chat_id, message_id or ""),
            ).fetchall()
        finally:
            con.close()
    except Exception:
        return None
    for (files_json,) in rows:
        try:
            att_files = json.loads(files_json or "[]")
        except Exception:
            continue
        if not isinstance(att_files, list):
            continue
        for item in reversed(att_files):
            if not isinstance(item, dict) or not _attachment_allowed(item):
                continue
            for ref in _attachment_refs(item):
                p = _resolve_ref(ref, home)
                if p is not None and p.suffix.lower() in _MEDIA_EXTS:
                    return p
    return None


def _split_paths(paths, metadata, files, home: pathlib.Path, messages=None, chat_id=None, message_id=None):
    items = []
    raw_items = []
    if isinstance(paths, (list, tuple)):
        raw_items.extend(paths)
    elif isinstance(paths, str):
        text = paths.strip()
        if text:
            if text.startswith("["):
                try:
                    parsed = json.loads(text)
                    if isinstance(parsed, list):
                        raw_items.extend(parsed)
                    else:
                        raw_items.append(text)
                except Exception:
                    raw_items.extend(re.split(r"[\n,]+", text))
            else:
                raw_items.extend(re.split(r"[\n,]+", text))
    for item in raw_items:
        if isinstance(item, str) and item.strip():
            items.append(item.strip())

    resolved = []
    for item in items:
        p = _resolve_ref(item, home)
        if p is not None:
            resolved.append(str(p))
        elif pathlib.Path(os.path.expanduser(item)).is_absolute():
            resolved.append(str(pathlib.Path(os.path.expanduser(item))))  # let wrapper report the missing path
        else:
            resolved.append(item)

    if not resolved:
        # paths was empty (or nothing explicit): use the latest file attached
        # to this chat. First the chat DB (reliable, read-only), then the
        # client-supplied tool context for temporary chats that are not saved.
        meta = metadata if isinstance(metadata, dict) else {}
        db_path = _resolve_latest_chat_attachment(
            chat_id or meta.get("chat_id"),
            message_id or meta.get("message_id"),
            home,
        )
        if db_path is not None:
            resolved.append(str(db_path))
        else:
            attached = _resolve_attached_attachment(files, metadata, messages, home)
            if attached is not None:
                resolved.append(str(attached))
    # de-duplicate while keeping order
    out = []
    for r in resolved:
        if r not in out:
            out.append(r)
    return out


class Tools:
    async def koharu_translate(
        self,
        paths: str = "",
        target: str = "ko",
        export_png: bool = True,
        text_only: bool = False,
        __metadata__: dict | None = None,
        __files__=None,
        __messages__=None,
        __chat_id__: str | None = None,
        __message_id__: str | None = None,
        __event_emitter__=None,
    ) -> str:
        """
        Translate manga / comic images (PNG, JPG, WebP, AVIF, JXL, PDF, CBZ/ZIP) into Korean with local Koharu + Glimmer, returning the page-by-page text (source → translation) and translated PNG files.

        USE FOR: "이 만화 번역해줘", "일본어 만화를 한국어로", uploaded manga page / comic chapter / scanned PDF translation requests.

        HOW IT RUNS: on the this Mac the tool briefly unloads the oMLX chat model (Quri), opens the Koharu app, runs detect + OCR (hayai-ocr) + inpainting (LaMa) on Koharu's local models, unloads them, then translates with oMLX's Muse-Glimmer 1.5 30B via the OpenAI-compatible API (http://127.0.0.1:{{OMLX_PORT}}/v1), exports PNG pages, quits Koharu, and reloads Quri. A job usually takes about 1–4 minutes per page; the very first run also downloads ~977 MB of vision models (one time).

        ARGS:
        - paths: absolute path(s) of images / PDF / CBZ / folders, separated by newlines or commas (a JSON array string also works). For a chat attachment leave this EMPTY: the newest file the user attached to this chat is resolved automatically from the chat DB and message attachments — never list ~/.open-webui/uploads or guess a file. You may also pass e.g. "~/.open-webui/uploads/<id>_<name>" or "/qwen-images/<name>". Up to 400 pages per call.
        - target: target language code, default "ko" (Korean).
        - export_png: True (default) exports translated pages as PNG into ~/images/koharu/<job_id>/out and AUTO-ATTACHES them to the chat (already displayed — never re-show with show_image); False exports nothing (use text_only=True instead).
        - text_only: True = text translation only, no image export.

        ATTACHMENT & STOP RULE: call with paths="" to use the chat attachment; if the result reports 0 text blocks (블록 0개), do not retry, do not browse ~/.open-webui/uploads, and do not call run_shell to investigate — stop and tell the user to upload an inner manga page with speech bubbles (a colour cover's logo lettering may not be detected). Zero-block results attach no PNG to the chat, and the image hash is remembered for 24h: calling again with the same image returns the same NO_TEXT_BLOCKS envelope immediately (no Koharu run).

        DISPLAY RULE: with export_png=True the translated PNGs are attached to the chat automatically by this tool. NEVER call show_image / image_show on the returned saved paths and never add Markdown image links — that attaches the same image a second time. Only call image_show if the user says the image is not visible.

        RETURNS: Korean result text with page/block counts, per-block "원문 → 번역" (capped at 6,000 chars) and saved PNG paths (reference only — the PNGs are already attached to the chat, do not re-show them). If another Koharu job is already running it returns a busy notice — tell the user to retry shortly. If 0 text blocks were found it ends with the block-zero notice: stop immediately and ask for an inner page, no retry or investigation.
        """
        paths = paths or ""
        text_only = bool(text_only)
        export_png = bool(export_png)
        target = (target or "ko").strip() or "ko"

        resolved = _split_paths(
            paths,
            __metadata__,
            __files__,
            HOME,
            messages=__messages__,
            chat_id=__chat_id__,
            message_id=__message_id__,
        )
        if not resolved:
            return (
                "번역할 파일을 찾지 못했습니다. 이미지·PDF·CBZ 파일을 채팅에 첨부하거나 "
                "절대경로(예: ~/images/foo.png 또는 ~/.open-webui/uploads/<id>_<name>)를 넘겨 주세요."
            )

        # v1.0.2: 이미 0블록으로 확인된 이미지(원본 표지·1회차 출력 PNG 포함)는 재실행 없이 0초 차단
        existing = [p for p in resolved if pathlib.Path(p).is_file()]
        if existing and len(existing) == len(resolved) and len(_no_text_cache_hits(HOME, existing)) == len(existing):
            return "\n".join([
                "만화 번역 건너뜀: 이미 같은 이미지에서 텍스트 블록 0개를 확인했습니다(NO_TEXT_BLOCKS 캐시).",
                NO_TEXT_CACHE_REPLY,
                BLOCK_ZERO_NOTICE,
                BLOCK_ZERO_ENVELOPE,
            ])

        export_mode = "none" if text_only else ("png" if export_png else "none")
        cmd = [
            sys.executable,
            str(JOB_SCRIPT),
            *resolved,
            "--target",
            target,
            "--export",
            export_mode,
            "--timeout",
            str(JOB_TIMEOUT),
            "--json",
        ]

        if __event_emitter__:
            await __event_emitter__(
                {
                    "type": "status",
                    "data": {
                        "description": "만화 번역 시작: Koharu 감지·OCR·인페인팅 → Glimmer 번역 → PNG 내보내기…",
                        "done": False,
                    },
                }
            )

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
        except Exception as e:  # noqa: BLE001
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": "만화 번역 실행 실패", "done": True}})
            return f"만화 번역을 시작하지 못했습니다: {e}"

        started = asyncio.get_running_loop().time()
        timed_out = False
        stdout = stderr = b""
        try:
            while True:
                try:
                    stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=STATUS_STEP)
                    break
                except asyncio.TimeoutError:
                    elapsed = int(asyncio.get_running_loop().time() - started)
                    if elapsed >= JOB_TIMEOUT + 60:
                        timed_out = True
                        try:
                            proc.kill()
                        except Exception:
                            pass
                        break
                    if __event_emitter__:
                        await __event_emitter__(
                            {
                                "type": "status",
                                "data": {
                                    "description": f"만화 번역 진행 중… ({elapsed}초 경과, 페이지당 1~4분)",
                                    "done": False,
                                },
                            }
                        )
        except Exception as e:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:
                pass
            return f"만화 번역 실행 오류: {e}"

        out_text = (stdout or b"").decode("utf-8", "replace").strip()
        err_text = (stderr or b"").decode("utf-8", "replace").strip()
        result = None
        for line in reversed(out_text.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    result = json.loads(line)
                    break
                except Exception:
                    continue

        if timed_out or result is None:
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": "만화 번역 실패", "done": True}})
            tail = (err_text or out_text)[-500:]
            return f"만화 번역 실패 (결과 JSON 없음): {tail}"

        rc = result.get("exit_code")
        if not result.get("ok"):
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": "만화 번역 실패", "done": True}})
            reason = result.get("error") or "알 수 없는 오류"
            hint = ""
            if rc == 7:
                hint = " (다른 Koharu 작업이 끝난 뒤 다시 시도해 주세요)"
            elif rc == 3:
                hint = " (oMLX 전체 언로드가 실패해 안전하게 중단했습니다)"
            elif rc == 2:
                hint = " (파일 경로와 형식을 확인해 주세요)"
            elif rc == 6:
                hint = " (시간 초과 — 페이지 수를 줄이거나 나눠서 시도해 주세요)"
            return f"만화 번역 실패 [코드 {rc}]: {reason}{hint}"

        export = result.get("export") or {}
        files = export.get("files") or []
        shown_count = 0
        # v1.0.3: block_count가 없거나 int가 아니면 0으로 간주하지 않는다(실패/불명 응답으로 정상 이미지가 24h 캐시에 오염되는 사고 방지).
        raw_block_count = result.get("block_count")
        has_block_count = isinstance(raw_block_count, int) and not isinstance(raw_block_count, bool)
        zero_blocks = has_block_count and raw_block_count == 0

        if __event_emitter__:
            shown = []
            # v1.0.2: 블록 0개면 번역된 페이지가 없으므로 미번역 PNG를 채팅에 첨부(files 이벤트)하지 않는다
            if not zero_blocks:
                for f in files[:MAX_DISPLAY_IMAGES]:
                    name = pathlib.Path(f).name
                    if pathlib.Path(f).parent == HOME / "images" / "koharu" / str(result.get("job_id")) / "out":
                        url = f"/qwen-images/koharu/{result.get('job_id')}/out/{name}"
                    else:
                        url = f"/qwen-images/koharu/{result.get('job_id')}/out/{name}"
                    shown.append({"type": "image", "url": url, "name": name})
            if shown:
                await __event_emitter__({"type": "files", "data": {"files": shown}})
                shown_count = len(shown)
            await __event_emitter__(
                {
                    "type": "status",
                    "data": {
                        "description": "만화 번역 완료" if not zero_blocks else "만화 번역: 텍스트 블록 0개(이미지 첨부 생략)",
                        "done": True,
                    },
                }
            )

        lines = [result.get("summary") or "만화 번역 완료"]
        lines.append(
            "(작업 %s · %d페이지 · 블록 %s · 번역 %d · %.0f초)"
            % (
                result.get("job_id"),
                result.get("page_count") or 0,
                raw_block_count if has_block_count else "?",
                result.get("translated_count") or 0,
                result.get("duration_sec") or 0,
            )
        )
        if files:
            if shown_count:
                lines.append(
                    "번역 이미지 %d장이 이 채팅에 자동으로 첨부되었습니다 — show_image(이미지 표시)를 다시 호출하거나 "
                    "Markdown 이미지 링크를 넣지 마세요(같은 이미지가 두 번 표시됨). 사용자가 이미지가 안 보인다고 할 때만 image_show를 쓰세요."
                    % shown_count
                )
                lines.append("저장 파일 경로(참고용 — 다시 표시용으로 쓰지 말 것):")
            else:
                lines.append("번역 이미지 저장 경로:")
            for f in files:
                lines.append(f"- {f}")
            if len(files) > MAX_DISPLAY_IMAGES:
                lines.append("(채팅에는 앞 %d장만 표시)" % MAX_DISPLAY_IMAGES)
        if result.get("warnings"):
            lines.append("주의: " + "; ".join(result["warnings"]))
        if zero_blocks:
            if files:
                lines.append("번역된 페이지가 없어 채팅에 이미지를 첨부하지 않았습니다(아래 저장 경로는 참고용).")
            lines.append(BLOCK_ZERO_NOTICE)
            lines.append(BLOCK_ZERO_ENVELOPE)
            # v1.0.2: 같은 이미지(원본·1회차 출력 PNG) 재호출을 0초 차단하도록 해시 캐시에 기록
            try:
                _no_text_cache_record(HOME, resolved, files)
            except Exception:
                pass
        if result.get("page_failures"):
            lines.append("페이지별 실패 %d건 (일부 페이지는 번역이 비었을 수 있음)" % len(result["page_failures"]))
        return "\n".join(lines)
