"""
glimmer_bridge.py — Quri ↔ Glimmer 모델 스왑, GPU 파일 락, 영속 가드 상태, 시크릿 마스킹 공유 모듈.
배치 경로: ~/owui_shared/glimmer_bridge.py
"""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import os
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any

import httpx

# --- 모델 및 oMLX 엔드포인트 ---
GLIMMER = "Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit"
QURI = "Swift-Qwen4-35B-A3B-Heretic-Multilingual-Fix-MLX-Splash-4bit"
BASE = os.environ.get("OMLX_BASE_URL", "http://127.0.0.1:{{OMLX_PORT}}").rstrip("/")

# --- 시크릿 파일(설치 시 생성, chmod 600: KEY=VALUE 형식) ---
KEY_FILE = os.environ.get("QURI_KEY_FILE", "{{KEY_FILE}}")


def load_key_file(path: str | None = None) -> dict[str, str]:
    """secrets.env(KEY=VALUE)를 읽어 딕셔너리로 반환한다. 없거나 읽기 실패 시 빈 딕셔너리."""
    p = os.path.expanduser(path or KEY_FILE)
    out: dict[str, str] = {}
    try:
        with open(p, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    except Exception:
        pass
    return out


def omlx_api_key() -> str:
    return os.environ.get("OMLX_API_KEY", "").strip() or load_key_file().get("OMLX_API_KEY", "")


def omlx_headers() -> dict[str, str]:
    key = omlx_api_key()
    return {"Authorization": "Bearer " + key} if key else {}


# --- Holo2-4B-4bit 로컬 워커 /unload 훅 (fail-safe best-effort) ---
HOLO2_BASE = os.environ.get("HOLO2_BASE_URL", "http://127.0.0.1:{{HOLO2_PORT}}").rstrip("/")
HOLO2_UNLOAD_TIMEOUT = float(os.environ.get("HOLO2_UNLOAD_TIMEOUT", "3.5"))

# --- 언로드 폴링 / 타임아웃 ---
UNLOAD_POLL_TIMEOUT = 15.0
UNLOAD_POLL_STEP = 0.5
UNLOAD_MIN_SETTLE = 1.0
UNLOAD_FALLBACK_SETTLE = 2.0

MODE_TIMEOUTS = {
    "code": 600.0,     # 8192 tok @ ~14 tok/s 대비 여유 확보
    "consult": 240.0,  # 1536 tok 자문용
}

# --- 공유 GPU 락 및 영속 가드 상태 파일 ---
_GPU_LOCK_PATH = Path.home() / "images" / ".image-edit.lock"
_GPU_LOCK_POLL = 0.5
_GPU_LOCK_TIMEOUT = 900.0

_STATE_DIR = Path.home() / "owui_shared"
_GUARD_STATE_PATH = _STATE_DIR / ".glimmer_guard_state.json"
_GUARD_LOCK_PATH = _STATE_DIR / ".glimmer_guard_state.lock"

# 동일 프로세스 내 코루틴 직렬화 락 (멀티워커/타 프로세스는 flock이 보호)
_MODEL_SWAP_LOCK = asyncio.Lock()

# --- 강화된 시크릿 마스킹 정규식 ---
SECRET_RE = re.compile(
    r"(?is)"
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----|"
    r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}|"
    r"(?:password|passwd|pwd|pin|api[_-]?key|token|secret|auth|비밀번호|패스워드|토큰|인증키)\s*[:=]\s*['\"]?[^\s'\",;]+['\"]?|"
    r"://[^/\s:@]+:[^/\s@]+@|"
    r"\bsk-[A-Za-z0-9_-]{16,}|"
    r"\bgh[pousr]_[A-Za-z0-9]{20,}|"
    r"\bssh-(?:rsa|ed25519|ecdsa)\s+[A-Za-z0-9+/=]{20,}"
)

CONSULT_SUFFIX = (
    "\n\n---\n"
    "You are a text-only advisor for a vision/shell agent. You CANNOT see the screen.\n"
    "Rules: NEVER output pixel coordinates (x, y). ONLY reference tool names listed in [AVAILABLE_TOOLS] "
    "or ask the user. Reply ONLY in this exact format (max 250 words, NEXT_STEPS at most 3 steps):\n"
    "DIAGNOSIS: <1 line>\n"
    "NEXT_STEPS:\n"
    "1. [CLI|GUI|USER] <tool or user action> — <exact command or UI label> | Expect: <observable result>\n"
    "2. ...\n"
    "STOP_IF: <1 line escalation condition>\n"
    "UNKNOWN: <1 line assumption the agent must verify>"
)


def redact_secrets(text: str) -> str:
    """자격증명·개인키·Bearer 토큰 등을 마스킹한다."""
    return SECRET_RE.sub("[REDACTED]", text or "")


def preserve_head_tail(text: str, max_chars: int, head_ratio: float = 0.3) -> str:
    """상단 제약/[AVAILABLE_TOOLS]와 하단 최신 로그를 모두 보존하도록 앞뒤를 유지한다."""
    if not text or len(text) <= max_chars:
        return text or ""
    head_len = max(200, int(max_chars * head_ratio))
    tail_len = max(200, max_chars - head_len - 32)
    return f"{text[:head_len]}\n...[중략]...\n{text[-tail_len:]}"


def make_state_hash(question: str, context: str) -> str:
    return hashlib.sha1(f"{question}\n{context}".encode("utf-8", "ignore")).hexdigest()[:12]


# --- 영속 가드 상태 (Tools() 재생성·다중 워커 대응) ---
def _load_guard_state_unlocked() -> dict[str, Any]:
    if not _GUARD_STATE_PATH.exists():
        return {}
    try:
        data = json.loads(_GUARD_STATE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_guard_state_unlocked(data: dict[str, Any]) -> None:
    _STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _GUARD_STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, _GUARD_STATE_PATH)


def check_guard_quota(
    chat_id: str,
    bucket: str,
    state_hash: str,
    cooldown_sec: int,
    window_sec: int,
    max_per_window: int,
) -> str | None:
    """호출 전 쿼터·쿨다운·중복 해시 검사. 차단 시 사유 문자열 반환, 통과 시 None."""
    _STATE_DIR.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(_GUARD_LOCK_PATH), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        state = _load_guard_state_unlocked()
        key = f"{bucket}:{chat_id}"
        entry = state.get(key) or {"timestamps": [], "last_hash": ""}
        now = time.time()
        ts = [t for t in entry.get("timestamps", []) if now - t < window_sec]

        if ts and (now - ts[-1]) < cooldown_sec:
            wait = int(cooldown_sec - (now - ts[-1]))
            return (
                f"[CONSULT-GUARD] {bucket} 쿨다운 중({wait}초 남음). 연속 모델 스왑이 차단되었습니다. "
                "직전 제안을 검증하거나 사용자에게 확인을 요청하세요."
            )
        if len(ts) >= max_per_window:
            return (
                f"[CONSULT-GUARD] 최근 {window_sec // 60}분 내 {bucket} 상한({max_per_window}회)에 도달했습니다. "
                "더 이상 자동 우회를 시도하지 말고 현재 상태와 막힌 지점을 사용자에게 보고하세요."
            )
        if state_hash and state_hash == entry.get("last_hash", ""):
            return (
                "[CONSULT-GUARD] 직전과 동일한 상태로 중복 자문이 차단되었습니다. "
                "새로운 시도를 했거나 상태가 바뀐 뒤 호출하거나 사용자에게 넘기세요."
            )
        return None
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def record_guard_success(chat_id: str, bucket: str, state_hash: str, window_sec: int) -> None:
    """실제 글리머 호출이 성공한 뒤에만 타임스탬프와 해시를 기록한다."""
    _STATE_DIR.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(_GUARD_LOCK_PATH), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        state = _load_guard_state_unlocked()
        key = f"{bucket}:{chat_id}"
        now = time.time()
        entry = state.get(key) or {"timestamps": [], "last_hash": ""}
        ts = [t for t in entry.get("timestamps", []) if now - t < window_sec]
        ts.append(now)
        state[key] = {"timestamps": ts, "last_hash": state_hash}
        _save_guard_state_unlocked(state)
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


# --- 공유 GPU 파일 락 ---
async def acquire_gpu_flock(__event_emitter__=None) -> int:
    _GPU_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(_GPU_LOCK_PATH), os.O_CREAT | os.O_RDWR, 0o644)
    waited_from: float | None = None
    last_notice = 0.0
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if waited_from is not None and __event_emitter__:
                    waited = int(time.time() - waited_from)
                    await __event_emitter__({
                        "type": "status",
                        "data": {"description": f"GPU 락 확보 ({waited}초 대기 후 글리머 호출)", "done": False},
                    })
                return fd
            except BlockingIOError:
                now = time.time()
                if waited_from is None:
                    waited_from = now
                if now - waited_from > _GPU_LOCK_TIMEOUT:
                    raise TimeoutError(f"GPU lock wait timed out after {int(now - waited_from)}s")
                if __event_emitter__ and now - last_notice >= 5:
                    last_notice = now
                    waited = int(now - waited_from)
                    await __event_emitter__({
                        "type": "status",
                        "data": {
                            "description": f"다른 GPU 작업(이미지·영상)이 끝나길 기다리는 중... ({waited}초)",
                            "done": False,
                        },
                    })
                await asyncio.sleep(_GPU_LOCK_POLL)
    except BaseException:
        os.close(fd)
        raise


def release_gpu_flock(fd: int) -> None:
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except Exception:
        pass
    try:
        os.close(fd)
    except Exception:
        pass


# --- Holo2-4B-4bit 워커(127.0.0.1:8766) /unload best-effort 훅 ---
async def unload_holo2_best_effort(client: httpx.AsyncClient | None = None, timeout: float = HOLO2_UNLOAD_TIMEOUT) -> bool:
    """Holo2-4B-4bit 워커 /unload best-effort (실패·타임아웃·다운 모두 무시, 예외 없음)."""
    url = f"{HOLO2_BASE}/unload"
    try:
        if client is not None:
            r = await client.post(url, timeout=timeout)
        else:
            async with httpx.AsyncClient(timeout=timeout) as c:
                r = await c.post(url)
        return 200 <= r.status_code < 300
    except Exception:
        return False


# --- oMLX 모델 언로드/검증/호출/재로드 ---
async def unload_model(client: httpx.AsyncClient, model: str) -> bool:
    mid = urllib.parse.quote(model, safe="")
    try:
        r = await client.post(f"{BASE}/v1/models/{mid}/unload", timeout=25.0)
        return r.status_code in (200, 202, 204, 404)
    except Exception:
        return False


async def quri_unload(client: httpx.AsyncClient) -> bool:
    return await unload_model(client, QURI)


def _extract_loaded_model_names(data: Any) -> list[str] | None:
    """oMLX /api/status의 다양한 스키마(str 리스트, dict 리스트)를 안전하게 파싱한다."""
    if not isinstance(data, dict):
        return None
    raw = data.get("loaded_models")
    if raw is None:
        raw = data.get("models")
    if not isinstance(raw, list):
        return None
    names: list[str] = []
    for item in raw:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict):
            val = item.get("id") or item.get("model") or item.get("name")
            if isinstance(val, str):
                names.append(val)
    return names


async def wait_until_unloaded(
    client: httpx.AsyncClient,
    model: str,
    timeout: float = UNLOAD_POLL_TIMEOUT,
) -> bool:
    """모델이 실제로 언로드될 때까지 /api/status를 폴링한다.
    확실히 언로드되면 True, 타임아웃까지 남아 있으면 False(OOM 방지용 중단 신호)를 반환한다.
    """
    waited = 0.0
    confirmed = False
    while waited < timeout:
        await asyncio.sleep(UNLOAD_POLL_STEP)
        waited += UNLOAD_POLL_STEP
        try:
            r = await client.get(f"{BASE}/api/status", timeout=2.0)
            data = r.json() if r.status_code == 200 else None
        except Exception:
            data = None

        loaded = _extract_loaded_model_names(data)
        if loaded is None:
            # /api/status 미지원·일시 오류 시 보수적 고정 대기 후 통과
            if waited < UNLOAD_FALLBACK_SETTLE:
                await asyncio.sleep(UNLOAD_FALLBACK_SETTLE - waited)
                waited = UNLOAD_FALLBACK_SETTLE
            confirmed = True
            break

        is_loading = bool(data.get("models_loading")) if isinstance(data, dict) else False
        if model not in loaded and not is_loading:
            confirmed = True
            break

    if confirmed and waited < UNLOAD_MIN_SETTLE:
        await asyncio.sleep(UNLOAD_MIN_SETTLE - waited)
    return confirmed


async def glimmer_chat(
    client: httpx.AsyncClient,
    prompt: str,
    mode: str = "code",
    max_tokens: int = 8192,
    temperature: float = 0.7,
    reasoning_effort: str = "low",
) -> str:
    timeout = MODE_TIMEOUTS.get(mode, 300.0)
    payload = {
        "model": GLIMMER,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "reasoning_effort": reasoning_effort,
    }
    r = await client.post(f"{BASE}/v1/chat/completions", json=payload, timeout=timeout)
    r.raise_for_status()
    choice = r.json()["choices"][0]
    msg = choice.get("message") or {}
    content = (msg.get("content") or "").strip()
    if content:
        return content
    reasoning = (msg.get("reasoning_content") or "").strip()
    if reasoning:
        return f"[주의: 본문 미생성, 추론 요약 반환]\n{reasoning}"
    return ""


async def reload_quri(client: httpx.AsyncClient, warmup: bool = False) -> bool:
    """글리머 언로드 직후 큐리 재로드를 보조한다.
    warmup=False면 /api/status 확인만, warmup=True면 1토큰 핑으로 즉시 선로드한다.
    """
    if not warmup:
        return True
    try:
        payload = {
            "model": QURI,
            "messages": [{"role": "user", "content": "ok"}],
            "max_tokens": 1,
            "temperature": 0.0,
        }
        r = await client.post(f"{BASE}/v1/chat/completions", json=payload, timeout=90.0)
        return r.status_code == 200
    except Exception:
        return False


async def invoke_glimmer(
    question: str,
    context: str = "",
    mode: str = "code",
    max_tokens: int = 8192,
    temperature: float = 0.7,
    reasoning_effort: str = "low",
    warmup_quri: bool = False,
    __event_emitter__=None,
) -> tuple[bool, str]:
    """공통 모델 스왑 오케스트레이터. (성공여부, 응답텍스트) 반환."""
    prompt = question if not context else f"{context}\n\n{question}"
    async with _MODEL_SWAP_LOCK:
        try:
            lock_fd = await acquire_gpu_flock(__event_emitter__)
        except Exception as e:
            return False, f"Glimmer call aborted: GPU busy with another job ({e})."
        try:
            async with httpx.AsyncClient(headers=omlx_headers()) as client:
                try:
                    # Glimmer(30B) 로드 전 Holo2-4B 워커 메모리 회수 (fail-safe best-effort)
                    await unload_holo2_best_effort(client)
                    if not await quri_unload(client):
                        return False, "Glimmer call aborted: failed to unload QURI (OOM protection)."
                    if not await wait_until_unloaded(client, QURI):
                        return False, "Glimmer call aborted: QURI unload verification timed out (OOM protection)."
                    reply = await glimmer_chat(
                        client,
                        prompt=prompt,
                        mode=mode,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        reasoning_effort=reasoning_effort,
                    )
                    if not reply:
                        return False, "Glimmer call failed: empty response from Glimmer."
                    return True, reply
                except Exception as e:
                    return False, f"Glimmer call failed: {e}"
                finally:
                    # 글리머 언로드 완료까지 검증해 직후 큐리 로드와 메모리 충돌(40GB) 방지
                    await unload_model(client, GLIMMER)
                    await wait_until_unloaded(client, GLIMMER)
                    if warmup_quri:
                        await reload_quri(client, warmup=True)
        finally:
            release_gpu_flock(lock_fd)