"""
title: Qwen-Image-2.1-Uncensored-Omni Local Image Editor
description: Edit an attached image locally using mflux Qwen-Image-2.1-Uncensored-Omni q8 (merged + Turbo 8-step LoRA + Civitai NSFW UNLOCKED LoRA 0.5) on Mac mini
"""

import asyncio
import base64
import fcntl
import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

MAX_SIDE = 1024
CHAT_MODEL_ID = "Swift-Qwen4-35B-A3B-Heretic-Multilingual-Fix-MLX-Splash-4bit"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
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

    # ---------- attached-image resolution ----------
    # Open WebUI 0.14.0 passes chat attachments to native tools as
    # __files__ (metadata["files"] from the client) and __messages__.
    # An image attachment may arrive as {type: file|image, id, name,
    # content_type}, as {type: image, url: /api/v1/files/<id>/content},
    # or as a data: URL in the message content. Handle all of those;
    # never fetch arbitrary external URLs.
    def _candidates(self, __files__, __metadata__, __messages__):
        items = []
        for source in (__files__, (__metadata__ or {}).get("files")):
            if isinstance(source, list):
                items.extend(reversed(source))
        if isinstance(__messages__, list):
            for message in reversed(__messages__):
                if not isinstance(message, dict) or message.get("role") != "user":
                    continue
                files = message.get("files")
                if isinstance(files, list):
                    items.extend(reversed(files))
                content = message.get("content")
                if isinstance(content, list):
                    for part in reversed(content):
                        if isinstance(part, dict) and part.get("type") in (
                            "image_url",
                            "input_image",
                        ):
                            url = part.get("image_url")
                            if isinstance(url, dict):
                                url = url.get("url")
                            if url:
                                items.append({"type": "image", "url": url})
                # Only the most recent user message counts as "the
                # attached image"; older ones are stale context.
                if items:
                    break
        return items

    def _path_for_file_id(self, file_id, home):
        db = home / ".open-webui" / "webui.db"
        if db.exists():
            try:
                con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
                try:
                    row = con.execute(
                        "SELECT path FROM file WHERE id = ?", (file_id,)
                    ).fetchone()
                finally:
                    con.close()
                if row and row[0] and Path(row[0]).exists():
                    return Path(row[0])
            except Exception:
                pass
        uploads = home / ".open-webui" / "uploads"
        if uploads.exists():
            for match in sorted(uploads.glob(f"{file_id}_*")):
                if match.suffix.lower() in IMAGE_EXTS:
                    return match
        return None

    def _resolve_ref(self, ref, home):
        if not isinstance(ref, str) or not ref:
            return None, "empty"
        if ref.startswith("data:image/"):
            try:
                header, b64 = ref.split(",", 1)
                ext = ".png" if "png" in header else ".jpg"
                in_dir = home / "images" / "edit-inputs"
                in_dir.mkdir(parents=True, exist_ok=True)
                out = in_dir / f"input-{time.strftime('%Y%m%d-%H%M%S')}{ext}"
                out.write_bytes(base64.b64decode(b64))
                return out, "data-url"
            except Exception:
                return None, "data-url-decode-failed"
        match = UUID_RE.search(ref)
        if match and ("/files/" in ref or UUID_RE.fullmatch(ref.strip())):
            path = self._path_for_file_id(match.group(0), home)
            return path, "file-id"
        clean = ref.split("?", 1)[0].split("#", 1)[0]
        if clean.startswith("/qwen-images/"):
            name = Path(clean).name
            candidate = home / "images" / name
            if name and candidate.exists() and candidate.suffix.lower() in IMAGE_EXTS:
                return candidate, "qwen-images-path"
            return None, "qwen-images-not-found"
        if ref.startswith(("http://", "https://")):
            # Only our own generated-image server maps back to a local file.
            if "{{IMAGE_BASE_URL}}/" not in ref:
                return None, "external-url-not-fetched"
            name = Path(clean).name
            candidate = home / "images" / name
            if name and candidate.exists() and candidate.suffix.lower() in IMAGE_EXTS:
                return candidate, "local-image-url"
            return None, "local-image-not-found"
        allowed = (
            home / ".open-webui" / "uploads",
            home / "images",
            home / "qwen-workspace",
            home / "Downloads",
        )
        if ref.startswith("~/"):
            path = home / ref[2:]
        elif "/" not in ref:
            # A bare generated filename, e.g. gen-20261221-032156.png.
            path = home / "images" / ref
        else:
            path = Path(ref)
            # Tolerate a guessed home prefix when the allowed folder
            # tail is right, e.g. <home>/images/<file>.
            if not path.exists():
                for root in allowed:
                    marker = f"/{root.name}/"
                    if marker in ref:
                        path = root / ref.split(marker, 1)[1]
                        break
        try:
            resolved = path.resolve()
        except Exception:
            return None, "bad-path"
        if resolved.exists() and any(
            str(resolved).startswith(str(root.resolve()) + "/")
            or resolved == root.resolve()
            for root in allowed
        ):
            return resolved, "local-path"
        return None, "path-outside-allowed-roots-or-not-found"

    def _resolve_attached_image(self, __files__, __metadata__, __messages__, home):
        seen = set()
        notes = []
        for item in self._candidates(__files__, __metadata__, __messages__):
            if not isinstance(item, dict):
                continue
            content_type = item.get("content_type") or ""
            if content_type and not str(content_type).startswith("image/"):
                continue
            for ref in (item.get("id"), item.get("url")):
                if not ref or ref in seen:
                    continue
                seen.add(ref)
                path, how = self._resolve_ref(ref, home)
                notes.append(f"{item.get('type')}:{how}")
                if path is not None and path.suffix.lower() in IMAGE_EXTS:
                    return path, how, notes
        return None, None, notes

    def _resolve_latest_chat_image(self, chat_id, message_id, home):
        """Latest image actually attached to a message in this chat.

        This deliberately reads chat_message.files instead of the
        tool-context image candidates: a Cua screenshot returned to
        the model is context, not a chat attachment, and must never
        become the edit target by accident.
        """
        if not chat_id:
            return None, None, ["no-chat-id"]
        db = home / ".open-webui" / "webui.db"
        if not db.exists():
            return None, None, ["no-db"]
        notes = []
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
            try:
                rows = con.execute(
                    """
                    SELECT role, files FROM chat_message
                    WHERE chat_id = ? AND id != ? AND files IS NOT NULL
                    ORDER BY created_at DESC, rowid DESC
                    LIMIT 50
                    """,
                    (chat_id, message_id or ""),
                ).fetchall()
            finally:
                con.close()
        except Exception as e:
            return None, None, [f"db-error:{type(e).__name__}"]
        for role, files_json in rows:
            try:
                files = json.loads(files_json or "[]")
            except Exception:
                continue
            if not isinstance(files, list):
                continue
            for item in reversed(files):
                if not isinstance(item, dict):
                    continue
                content_type = item.get("content_type") or ""
                if content_type and not str(content_type).startswith("image/"):
                    continue
                for ref in (item.get("url"), item.get("id"), item.get("name")):
                    if not ref:
                        continue
                    path, how = self._resolve_ref(ref, home)
                    notes.append(f"{role}:{how}")
                    if path is not None and path.suffix.lower() in IMAGE_EXTS:
                        return path, f"latest-chat-{role}:{how}", notes
        return None, None, notes

    def _prepare_input(self, src, home):
        from PIL import Image

        with Image.open(src) as im:
            im = im.convert("RGB")
            w, h = im.size
            # Turbo works best at 1024px or larger; cap the long side
            # at 1024 (never upscale) and align to multiples of 32,
            # which the Qwen-Image-2.1 edit pipeline requires (16 is
            # not enough: 720x1024 failed with rc=2). Round to the
            # nearest multiple to minimise aspect distortion.
            scale = min(1.0, MAX_SIDE / max(w, h))

            def align32(v):
                return max(64, int(v * scale / 32 + 0.5) * 32)

            new_size = (align32(w), align32(h))
            if new_size != (w, h):
                im = im.resize(new_size)
            in_dir = home / "images" / "edit-inputs"
            in_dir.mkdir(parents=True, exist_ok=True)
            out = in_dir / f"input-{time.strftime('%Y%m%d-%H%M%S')}.png"
            im.save(out)
            return out, im.size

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

    # ---------- overlap prevention (file-lock queue) ----------
    # Only one edit may run at a time: overlapping edits share the
    # GPU and just slow each other down. A second
    # request waits in line (flock) instead of being rejected, and the
    # chat model is unloaded only after the lock is held.
    async def _acquire_edit_lock(self, home, __event_emitter__, log,
                                 poll_seconds=5.0):
        lock_path = home / "images" / ".image-edit.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
        waited_from = None
        last_notice = 0.0
        try:
            while True:
                try:
                    # Non-blocking try; never blocks the event loop.
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    if waited_from is not None:
                        log(f"edit lock acquired after "
                            f"{int(time.time() - waited_from)}s wait")
                    return fd
                except BlockingIOError:
                    now = time.time()
                    if waited_from is None:
                        waited_from = now
                        log("edit lock busy; queueing")
                    if __event_emitter__ and now - last_notice >= 15:
                        last_notice = now
                        waited = int(now - waited_from)
                        await __event_emitter__(
                            {
                                "type": "status",
                                "data": {
                                    "description": (
                                        "앞 이미지 수정 작업 대기 중... "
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

    def _release_edit_lock(self, fd):
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except Exception:
            pass
        try:
            os.close(fd)
        except Exception:
            pass


    # ---------- progress reporting for the status page ----------
    # mflux prints a tqdm bar like " 40%|████      | 12/30 [05:12<07:48, 26.0s/it]"
    # (carriage-return separated). Parse the latest step and mirror it to a
    # small JSON file the status page (127.0.0.1:8003) reads.
    PROGRESS_RE = re.compile(r"(\d+)%\|[^|]*\|\s*(\d+)/(\d+)\s*\[")

    def _write_progress(self, home, current, total, out_name):
        try:
            path = home / "images" / ".image-edit-progress.json"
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
            (home / "images" / ".image-edit-progress.json").unlink(missing_ok=True)
        except Exception:
            pass

    # ---------- tool ----------
    # Code-level enforcement (2026-12-18): Qwen-only rule (moved
    # out of global memory so it never reaches Z-Image prompts).
    # Strip contradictory wording and append the phrase at the
    # very end (recency/emphasis).
    ADULT_PROMPT_RE = re.compile(
        r"\b(nude|topless|naked|bare\s+breasts?|exposed\s+breasts?"
        r"|nipples?|areolae)\b",
        re.IGNORECASE,
    )
    NIPPLE_PHRASE = "medium natural breasts, tiny soft flat nipples, not erect, huge wide warm light rosy-peach areolae with blurred gradient edges fading into skin, one pair only on her breasts"
    FACE_PHRASE = "'natural skin tone, face not flushed red, no excessive blushing' 취지 포함."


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
        # Remove large/perky breast-size variants (e.g. 'big round
        # perky boobs'); breast size is fixed by the phrase below.
        _boob_adj = (r"(?:big|large|huge|enormous|gigantic|massive|"
                     r"round|perky|pert|full|voluptuous|ample|heavy|"
                     r"busty|firm|uplifted)")
        removed_big_round_boobs = bool(re.search(
            r"\b(?:" + _boob_adj + r"\s+){1,5}(?:bare\s+)?"
            r"(?:boobs|breasts|bust)\b"
            r"|\b(?:big|large|huge|enormous|massive)-breasted\b",
            p, re.IGNORECASE))
        p = re.sub(
            r"\b(?:" + _boob_adj + r"\s+){1,5}(bare\s+)?"
            r"(?:boobs|breasts|bust)\b",
            r"\1breasts", p, flags=re.IGNORECASE)
        p = re.sub(r"\b(?:big|large|huge|enormous|massive)-breasted\b",
                   "", p, flags=re.IGNORECASE)
        # Strip other breast-size phrases; final phrase fixes size.
        p = re.sub(
            r"\b(?:natural\s+proportionate|medium\s+natural|"
            r"modest\s+natural|small|tiny|medium|modest|"
            r"proportionate|natural)\s+(?:breasts|boobs)\b",
            "breasts", p, flags=re.IGNORECASE)
        # Strip old-rule phrase + wording contradicting the rule.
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
        had_phrase = (
            "areolae" in p.lower()
        )
        appended = False
        face_appended = False
        if negated:
            p = re.sub(r",?\s*" + re.escape(self.FACE_PHRASE), "", p, flags=re.IGNORECASE)
        if adult:
            p = re.sub(r",?\s*" + re.escape(self.FACE_PHRASE), "", p, flags=re.IGNORECASE)
            if not p.rstrip().lower().endswith(self.NIPPLE_PHRASE.lower()):
                p = p.rstrip().rstrip(",") + ", " + self.NIPPLE_PHRASE
                appended = True
            p = p.rstrip().rstrip(",") + ", " + self.FACE_PHRASE
            face_appended = True
        p = re.sub(r"\s*,\s*,+", ", ", p)
        p = re.sub(r"\s{2,}", " ", p).strip().strip(",").strip()
        log(
            "prompt enforce adult=%s had_phrase=%s appended=%s "
            "removed_big_round_boobs=%s face_appended=%s"
            % (adult, had_phrase, appended, removed_big_round_boobs, face_appended)
        )
        return p



    def _sanitize_tail(self, text):
        """Keep fixed wording out of returns/status/logs (reverse inflow)."""
        out = text or ""
        for _v in (self.NIPPLE_PHRASE, self.FACE_PHRASE):
            out = re.sub(re.escape(_v), "[omitted]", out, flags=re.IGNORECASE)
        out = re.sub(r"[^,.;\n]*\b(?:areolae|nipples?)\b[^,.;\n]*", "[omitted]", out, flags=re.IGNORECASE)
        return out

    async def edit_image(
        self,
        prompt: str,
        image_path: str = "",
        steps: int = 8,
        seed: int | None = None,
        __files__=None,
        __metadata__=None,
        __messages__=None,
        __chat_id__=None,
        __message_id__=None,
        __event_emitter__=None,
    ) -> str:
        """
        Edit an image using the local Qwen-Image-2.1-Uncensored-Omni model (merged weights + Turbo 8-step LoRA + Civitai NSFW UNLOCKED LoRA 0.5).
        Target selection: if the user refers to a specific earlier image, pass its
        filename in image_path (for example 'gen-20261221-032156.png'); a
        '~/images/<filename>' path, '/qwen-images/<filename>' path, or the
        generated-image URL also works. If image_path is empty, the tool edits the
        most recent image actually attached to this chat (the user's upload or the
        latest generated/edited/shown image). Screenshots the model merely saw as
        tool context are never chosen automatically.
        Use this when the user attached an image and asks to change it (pose, outfit,
        background, objects). Write the prompt as a clear English edit instruction:
        state exactly what to change and what to keep unchanged (same person, face,
        identity, clothing, background) unless the user asked to change those too.
        This takes about a minute (8 steps); do not call it more than once per request.
        Also use this for follow-up transformation requests ('변환', '바꿔줘', '수정해줘')
        even when no new image is attached. Do not generate a new image for such requests.
        Adult/exposed prompts are automatically completed in code with this
        tool's fixed adult expression and natural face/skin-tone wording.
        """
        home = Path.home()
        log_path = home / "images" / "image-edit-tool.log"

        def log(msg):
            try:
                with open(log_path, "a") as f:
                    f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
            except Exception:
                pass

        prompt = self._enforce_adult_prompt(prompt, log, __messages__)
        if image_path:
            src, how = await asyncio.to_thread(self._resolve_ref, image_path.strip(), home)
            notes = [f"explicit:{how}"]
            if src is None:
                log(f"resolve explicit failed ref={image_path!r} how={how}")
                return (
                    f"Edit target not found: {image_path}. "
                    "Pass the exact generated filename (for example "
                    "gen-20261221-032156.png) or attach the image again. "
                    "Do not substitute another image."
                )
        else:
            chat_id = __chat_id__ or (__metadata__ or {}).get("chat_id")
            message_id = __message_id__ or (__metadata__ or {}).get("message_id")
            src, how, notes = await asyncio.to_thread(
                self._resolve_latest_chat_image, chat_id, message_id, home
            )
            if src is None:
                # Temporary chats may not be in the DB yet; only then
                # fall back to the client-supplied candidates.
                src, how, fallback_notes = await asyncio.to_thread(
                    self._resolve_attached_image,
                    __files__, __metadata__, __messages__, home
                )
                notes = notes + fallback_notes
        log(
            f"resolve how={how} src={src.name if src else None} "
            f"candidates={notes} prompt_len={len(prompt or '')}"
        )
        if src is None:
            return (
                "No attached image could be found for editing. "
                "Please attach the image to this message and ask again."
            )

        # Queue behind any edit already running; unload happens only
        # after the lock is held so a waiting job cannot evict the
        # chat model early.
        lock_fd = await self._acquire_edit_lock(home, __event_emitter__, log)
        proc = None
        try:
            if __event_emitter__:
                await __event_emitter__(
                    {
                        "type": "status",
                        "data": {
                            "description": "이미지 수정 중... (약 1분 걸려)",
                            "done": False,
                        },
                    }
                )
            unloaded = await asyncio.to_thread(self._unload_chat_model, __metadata__, log)
            if not unloaded:
                log("unload chat model refused; aborting edit before loading Qwen-Image (OOM protection)")
                if __event_emitter__:
                    await __event_emitter__(
                        {
                            "type": "message",
                            "data": {
                                "content": (
                                    "\n❌ 이미지 수정 실패: 채팅 모델을 내리지 못해 "
                                    "메모리 초과를 막기 위해 시작하지 않았어.\n"
                                )
                            },
                        }
                    )
                    await __event_emitter__(
                        {
                            "type": "status",
                            "data": {"description": "이미지 수정 실패 (채팅 모델 언로드 실패)", "done": True},
                        }
                    )
                return (
                    "Image edit aborted: failed to unload the chat model "
                    "(oMLX did not confirm the chat model was fully unloaded). "
                    "OOM protection: the edit was not started."
                )
            prepared, size = await asyncio.to_thread(self._prepare_input, src, home)
            out_dir = home / "images"
            out = out_dir / f"edit-{time.strftime('%Y%m%d-%H%M%S')}.png"
            total_steps = max(4, min(int(steps or 8), 16))
            progress = (0, total_steps)
            self._write_progress(home, 0, total_steps, out.name)
            cmd = [
                str(home / ".local/bin/mflux-generate-qwen-2.1-edit"),
                "--model", str(home / "models/qwen-omni-q8"),
                "--low-ram",
                "--image-paths", str(prepared),
                "--prompt", prompt,
                "--steps", str(total_steps),
                "--width", str(size[0]),
                "--height", str(size[1]),
                "--guidance", "1.0",
                "--lora", str(home / "models/loras/chatrlabs-omni-turbo-8step-fp32.safetensors"), "1.0",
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
                try:
                    chunk = await asyncio.wait_for(proc.stdout.read(4096), timeout=30)
                except asyncio.TimeoutError:
                    chunk = b""
                if chunk:
                    output += chunk
                    text = chunk.decode(errors="ignore")
                    matches = self.PROGRESS_RE.findall(text)
                    if matches:
                        _pct, cur, tot = matches[-1]
                        progress = (int(cur), int(tot))
                        self._write_progress(home, progress[0], progress[1], out.name)
                if proc.returncode is not None:
                    break
                elapsed = int(time.time() - started)
                if elapsed > 1800:
                    proc.kill()
                    await proc.wait()
                    log(f"timeout after {elapsed}s")
                    # Tell the user directly; the chat model was
                    # unloaded for the edit and its final answer may
                    # be delayed by reloading.
                    if __event_emitter__:
                        await __event_emitter__(
                            {
                                "type": "message",
                                "data": {
                                    "content": "\n❌ 이미지 수정 실패: 30분 시간 초과로 중단됐어.\n"
                                },
                            }
                        )
                        await __event_emitter__(
                            {
                                "type": "status",
                                "data": {
                                    "description": "이미지 수정 실패 (시간 초과)",
                                    "done": True,
                                },
                            }
                        )
                    return "Image edit timed out after 30 minutes and was stopped."
                if __event_emitter__:
                    await __event_emitter__(
                        {
                            "type": "status",
                            "data": {
                                "description": (
                                    f"이미지 수정 중... {progress[0]}/{progress[1]}스텝 "
                                    f"({round(100 * progress[0] / max(1, progress[1]))}%) · "
                                    f"{elapsed // 60}분 {elapsed % 60}초 경과"
                                ),
                                "done": False,
                            },
                        }
                    )
            elapsed = int(time.time() - started)
            log(f"done rc={proc.returncode} elapsed={elapsed}s size={size} out={out.name}")
            if proc.returncode != 0 or not out.exists():
                # Surface the actual mflux error, not just the code:
                # last non-empty lines of its output.
                lines = [
                    ln.strip()
                    for ln in output.decode(errors="ignore").replace("\r", "\n").splitlines()
                    if ln.strip()
                ]
                tail = self._sanitize_tail("\n".join(lines[-3:])[-400:]) or "(no error output)"
                log(f"edit failed rc={proc.returncode} tail={tail!r}")
                if __event_emitter__:
                    await __event_emitter__(
                        {
                            "type": "message",
                            "data": {
                                "content": (
                                    f"\n❌ 이미지 수정 실패 (코드 {proc.returncode}, "
                                    f"{elapsed // 60}분 {elapsed % 60}초 경과)\n"
                                    f"원인: {tail}\n"
                                )
                            },
                        }
                    )
                    await __event_emitter__(
                        {
                            "type": "status",
                            "data": {"description": "이미지 수정 실패", "done": True},
                        }
                    )
                return f"Image edit failed (code {proc.returncode}): {tail}"

            url = f"{{IMAGE_BASE_URL}}/{out.name}"
            if __event_emitter__:
                # Attach the image directly so display does not depend on
                # the model copying a Markdown link into its final answer.
                await __event_emitter__(
                    {
                        "type": "files",
                        "data": {"files": [{"type": "image", "url": f"/qwen-images/{out.name}", "name": out.name}]},
                    }
                )
                # Announce completion directly in chat so the user can
                # tell the edit finished even while the chat model is
                # still reloading for its final answer.
                await __event_emitter__(
                    {
                        "type": "message",
                        "data": {
                            "content": (
                                f"\n✅ 이미지 수정 완료 "
                                f"({elapsed // 60}분 {elapsed % 60}초)\n"
                            )
                        },
                    }
                )
                await __event_emitter__(
                    {
                        "type": "status",
                        "data": {
                            "description": (
                                f"이미지 수정 완료: {out.name} "
                                f"({elapsed // 60}분 {elapsed % 60}초)"
                            ),
                            "done": True,
                        },
                    }
                )
                return (
                    f"Image edited from {src.name} and displayed in chat as "
                    f"an attachment: {out.name}. "
                    "Do not include a Markdown image link; just respond naturally."
                )
            return f"![Edited Image]({url})"
        except asyncio.CancelledError:
            # Do not leave an orphaned mflux running after the lock is
            # released; that is how overlapping edits happened before.
            if proc is not None and proc.returncode is None:
                log("edit cancelled; stopping mflux subprocess")
                proc.kill()
                await asyncio.shield(proc.wait())
            raise
        finally:
            self._clear_progress(home)
            self._release_edit_lock(lock_fd)
