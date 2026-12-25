"""
model_switcher.py — v3 Smart Router Pipe용 QURI ↔ Glimmer 모델 스위처 (2026-12-24).

- flock(~/images/.image-edit.lock) 기반 배타 전환: 이미지/영상 도구·glimmer_bridge와 동일 락을 공유.
- 멱등 전환: oMLX /api/status(loaded_models)를 SSOT로 보고, 대상이 이미 로드돼 있으면 스왑 0.
- 전환 순서는 항상 evict → load: 반대 모델 unload(+폴링 확인) → 대상 모델 /v1/models/{id}/load(완료까지 블록).
  동시 탑재(QURI 21.6GB + Glimmer 18.2GB = 39.8GB) OOM을 절대 허용하지 않는다.
- Glimmer sticky TTL 180초: 마지막 Glimmer 응답 완료 시점(touch_sticky_state) 기준.
  * 워치독(15초 주기): TTL 경과 시 Glimmer를 내리고 QURI를 미리 로드(조용한 복귀).
  * 일상/비전 요청이 오면 TTL을 기다리지 않고 즉시 unload Glimmer → load QURI.
- dry_run: V3_SWITCH_DRY_RUN=1 또는 호출 인자로 켜면 실제 HTTP 전환 없이 계획(ops)만 반환.

배치: ~/owui_shared/model_switcher.py
CLI:  ~/open-webui-venv/bin/python ~/owui_shared/model_switcher.py --status|--state|--watchdog-once|--reset-to-quri|--dry-run-status
"""

from __future__ import annotations

import asyncio
import fcntl
import json
import os
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Optional

import httpx

# --- 모델 및 oMLX 엔드포인트 ---
QURI_ID = "Swift-Qwen4-35B-A3B-Heretic-Multilingual-Fix-MLX-Splash-4bit"
GLIMMER_ID = "Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit"
OMLX_BASE = os.environ.get("OMLX_BASE_URL", "http://127.0.0.1:{{OMLX_PORT}}").rstrip("/")

# --- Holo2-4B-4bit 로컬 워커(127.0.0.1:8766) /unload 훅 (fail-safe best-effort) ---
HOLO2_BASE = os.environ.get("HOLO2_BASE_URL", "http://127.0.0.1:{{HOLO2_PORT}}").rstrip("/")
HOLO2_UNLOAD_TIMEOUT = float(os.environ.get("HOLO2_UNLOAD_TIMEOUT", "3.5"))

# --- 모델 디렉터리 (oMLX model_dir 기준, 설치 시 치환) ---
MODEL_ROOT = str(Path(os.path.expanduser(os.environ.get("QURI_MODEL_ROOT", "{{MODEL_ROOT}}"))))

STICKY_TTL_SEC = 180
WATCHDOG_INTERVAL_SEC = 15.0

_HOME = Path.home()
LOCK_PATH = _HOME / "images" / ".image-edit.lock"
SHARED_DIR = _HOME / "owui_shared"
STATE_PATH = SHARED_DIR / ".glimmer_sticky_state.json"
STATE_LOCK_PATH = SHARED_DIR / ".v3_model_switcher.lock"
LOG_PATH = SHARED_DIR / "v3_model_switcher.log"

UNLOAD_POLL_TIMEOUT = 30.0
UNLOAD_POLL_STEP = 0.3
LOAD_TIMEOUT = 300.0
LOAD_CONFIRM_TIMEOUT = 30.0
GPU_LOCK_TIMEOUT = 900.0
GPU_LOCK_POLL = 0.25

_DRY_RUN_ENV = os.environ.get("V3_SWITCH_DRY_RUN", "").strip().lower() in ("1", "true", "yes", "on")


class ModelSwitchError(RuntimeError):
    pass


class GpuLockTimeoutError(TimeoutError):
    pass


def is_dry_run() -> bool:
    return bool(_DRY_RUN_ENV) or os.environ.get("V3_SWITCH_DRY_RUN", "").strip().lower() in ("1", "true", "yes", "on")


def short_name(model_id: str) -> str:
    if model_id == QURI_ID:
        return "QURI"
    if model_id == GLIMMER_ID:
        return "GLIMMER"
    return str(model_id)[:40]


def log(msg: str) -> None:
    line = "%s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        SHARED_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        print(line, flush=True)
    except Exception:
        pass


def _mid(model_id: str) -> str:
    return urllib.parse.quote(model_id, safe="")


# ---------------------------------------------------------------- 순수 계획 함수 (단위 테스트 대상)
def plan_switch(target: str, loaded: list[str]) -> list[str]:
    """target에 도달하기 위한 ops 목록. 멱등: 이미 target만 로드돼 있으면 []."""
    loaded = [m for m in (loaded or []) if isinstance(m, str)]
    target_tag = short_name(target)
    ops: list[str] = []
    for m, tag in ((QURI_ID, "QURI"), (GLIMMER_ID, "GLIMMER")):
        if m != target and m in loaded:
            ops.append("unload:" + tag)
    if target not in loaded:
        ops.append("load:" + target_tag)
    return ops


def should_idle_evict(state: Any, now: Optional[float] = None, ttl_sec: float = STICKY_TTL_SEC) -> bool:
    """sticky 상태가 Glimmer이고 마지막 사용 후 TTL(180초) 이상 지났으면 True."""
    if not isinstance(state, dict):
        return False
    if state.get("active_model") != GLIMMER_ID:
        return False
    try:
        last = float(state.get("last_used") or 0)
    except (TypeError, ValueError):
        return False
    if last <= 0:
        return False
    now = time.time() if now is None else float(now)
    return (now - last) >= float(ttl_sec)


# ---------------------------------------------------------------- 상태 파일 (flock 보호 JSON)
def _state_lock():
    SHARED_DIR.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(STATE_LOCK_PATH), os.O_CREAT | os.O_RDWR, 0o644)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def _state_unlock(fd: int) -> None:
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def read_state() -> dict:
    try:
        if not STATE_PATH.exists():
            return {}
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def write_state(state: dict) -> None:
    tmp = STATE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, STATE_PATH)


def mark_active(model_id: str) -> None:
    """현재 활성 모델을 기록하고 last_used를 지금으로 리셋."""
    fd = _state_lock()
    try:
        now = time.time()
        write_state({"active_model": model_id, "last_used": now, "updated": now})
    finally:
        _state_unlock(fd)


def touch_sticky_state(model_id: str, last_used: Optional[float] = None) -> None:
    """응답 완료 시점 기준으로 TTL 타이머를 리셋."""
    fd = _state_lock()
    try:
        now = time.time()
        write_state({
            "active_model": model_id,
            "last_used": float(last_used) if last_used is not None else now,
            "updated": now,
        })
    finally:
        _state_unlock(fd)


# ---------------------------------------------------------------- GPU 파일 락 (전환·추론 구간에만 점유)
async def acquire_gpu_lock(timeout: float = GPU_LOCK_TIMEOUT, emitter=None) -> int:
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(LOCK_PATH), os.O_CREAT | os.O_RDWR, 0o644)
    t0 = time.time()
    last_notice = 0.0
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except BlockingIOError:
                waited = time.time() - t0
                if waited > timeout:
                    raise GpuLockTimeoutError("GPU lock wait timed out after %.0fs" % waited)
                if emitter and time.time() - last_notice >= 5.0:
                    last_notice = time.time()
                    try:
                        await emitter({
                            "type": "status",
                            "data": {"description": "다른 GPU 작업 완료 대기 중... (%d초)" % int(waited), "done": False},
                        })
                    except Exception:
                        pass
                await asyncio.sleep(GPU_LOCK_POLL)
    except BaseException:
        try:
            os.close(fd)
        except Exception:
            pass
        raise


def release_gpu_lock(fd: Optional[int]) -> None:
    if not fd:
        return
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except Exception:
        pass
    try:
        os.close(fd)
    except Exception:
        pass


# ---------------------------------------------------------------- oMLX HTTP
def _names_from_status(data: Any) -> Optional[list[str]]:
    if not isinstance(data, dict):
        return None
    raw = data.get("loaded_models")
    if raw is None:
        raw = data.get("models_loaded")
    if not isinstance(raw, list):
        return None
    names: list[str] = []
    for item in raw:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict):
            v = item.get("id") or item.get("model") or item.get("name")
            if isinstance(v, str):
                names.append(v)
    return names


async def get_status(client: httpx.AsyncClient) -> dict:
    r = await client.get("%s/api/status" % OMLX_BASE, timeout=10.0)
    r.raise_for_status()
    data = r.json()
    return data if isinstance(data, dict) else {}


async def _get_loaded_or_raise(client: httpx.AsyncClient) -> list[str]:
    st = await get_status(client)
    names = _names_from_status(st)
    if names is None:
        raise ModelSwitchError("oMLX /api/status 응답에서 loaded_models를 읽지 못했습니다")
    return names


async def get_loaded_safe() -> list[str]:
    """현재 로드된 모델 목록. oMLX 오류 시 빈 목록(라우팅 기본값 QURI로 흐르게)."""
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(connect=3.0, read=6.0, write=6.0, pool=3.0)) as client:
            return await _get_loaded_or_raise(client)
    except Exception:
        return []


async def unload_holo2_best_effort(
    client: Optional[httpx.AsyncClient] = None,
    *,
    timeout: Optional[float] = None,
    reason: str = "",
) -> bool:
    """Holo2-4B-4bit 워커(127.0.0.1:8766)/unload 를 best-effort 로 호출한다.
    실패·타임아웃·워커 다운 모두 예외 없이 False 반환 — 모델 전환을 절대 막지 않는다."""
    url = "%s/unload" % HOLO2_BASE
    t = HOLO2_UNLOAD_TIMEOUT if timeout is None else float(timeout)
    try:
        if client is not None:
            r = await client.post(url, timeout=t)
        else:
            async with httpx.AsyncClient(timeout=t) as c:
                r = await c.post(url)
        if 200 <= r.status_code < 300:
            was = None
            try:
                was = r.json().get("was_loaded")
            except Exception:
                pass
            log("[holo2-hook] unload ok was_loaded=%s reason=%s" % (was, reason or "-"))
            return True
        log("[holo2-hook] unload http %s reason=%s" % (r.status_code, reason or "-"))
    except Exception as e:
        log("[holo2-hook] unload skipped (%s: %s) reason=%s" % (type(e).__name__, str(e)[:100], reason or "-"))
    return False


async def unload_model(client: httpx.AsyncClient, model_id: str, timeout: float = UNLOAD_POLL_TIMEOUT) -> float:
    t0 = time.time()
    r = await client.post("%s/v1/models/%s/unload" % (OMLX_BASE, _mid(model_id)), timeout=30.0)
    if r.status_code not in (200, 202, 204, 404):
        raise ModelSwitchError("unload %s HTTP %s: %s" % (short_name(model_id), r.status_code, r.text[:200]))
    deadline = time.time() + timeout
    while time.time() < deadline:
        await asyncio.sleep(UNLOAD_POLL_STEP)
        st = await get_status(client)
        loaded = _names_from_status(st) or []
        loading = bool(st.get("models_loading"))
        if model_id not in loaded and not loading:
            return time.time() - t0
    raise ModelSwitchError("unload %s 확인 타임아웃(%ss)" % (short_name(model_id), timeout))


async def load_model(client: httpx.AsyncClient, model_id: str, timeout: float = LOAD_TIMEOUT) -> float:
    t0 = time.time()
    r = await client.post("%s/v1/models/%s/load" % (OMLX_BASE, _mid(model_id)), timeout=timeout)
    if r.status_code not in (200, 201, 202, 204):
        raise ModelSwitchError("load %s HTTP %s: %s" % (short_name(model_id), r.status_code, r.text[:200]))
    deadline = time.time() + LOAD_CONFIRM_TIMEOUT
    while time.time() < deadline:
        st = await get_status(client)
        loaded = _names_from_status(st) or []
        if model_id in loaded and not bool(st.get("models_loading")):
            return time.time() - t0
        await asyncio.sleep(0.5)
    raise ModelSwitchError("load %s /api/status 확인 실패" % short_name(model_id))


async def _emit(emitter, description: str) -> None:
    if not emitter:
        return
    try:
        await emitter({"type": "status", "data": {"description": description, "done": False}})
    except Exception:
        pass


# ---------------------------------------------------------------- 전환 핵심 (락은 호출자가 보유)
async def _switch_locked(lock_fd: int, target: str, *, emitter=None, source: str = "router") -> dict:
    t0 = time.time()
    unload_sec = 0.0
    load_sec = 0.0
    timeout = httpx.Timeout(connect=5.0, read=LOAD_TIMEOUT + 30.0, write=30.0, pool=5.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        loaded = await _get_loaded_or_raise(client)
        ops = plan_switch(target, loaded)
        if not ops:
            mark_active(target)
            log("[%s] no-swap target=%s loaded=%s" % (source, short_name(target), [short_name(m) for m in loaded]))
            return {"target": target, "swapped": False, "ops": [], "unload_sec": 0.0, "load_sec": 0.0}

        await _emit(emitter, "모델 전환 중... (%s → %s)" % (
            ",".join(short_name(m) for m in loaded) or "없음", short_name(target)))
        holo2_unloaded = False
        for op in ops:
            if op.startswith("unload:"):
                mid = GLIMMER_ID if op.endswith("GLIMMER") else QURI_ID
                await _emit(emitter, "%s 언로드 중..." % short_name(mid))
                unload_sec += await unload_model(client, mid)
            elif op.startswith("load:"):
                mid = GLIMMER_ID if op.endswith("GLIMMER") else QURI_ID
                if not holo2_unloaded:
                    # Holo2-4B 워커 메모리 회수 (특히 Glimmer 30B 로드 전 보호, fail-safe best-effort)
                    await unload_holo2_best_effort(client, reason="load:" + short_name(mid))
                    holo2_unloaded = True
                await _emit(emitter, "%s 로드 중... (수십 초)" % short_name(mid))
                load_sec += await load_model(client, mid)

        loaded_after = await _get_loaded_or_raise(client)
        if target not in loaded_after:
            raise ModelSwitchError("전환 후 %s가 loaded_models에 없습니다: %s" % (short_name(target), loaded_after))
        mark_active(target)
        log("[%s] swap target=%s ops=%s unload=%.1fs load=%.1fs total=%.1fs" % (
            source, short_name(target), ops, unload_sec, load_sec, time.time() - t0))
        return {
            "target": target,
            "swapped": True,
            "ops": ops,
            "unload_sec": round(unload_sec, 1),
            "load_sec": round(load_sec, 1),
        }


async def acquire_and_ensure(
    target: str,
    *,
    emitter=None,
    ttl_sec: int = STICKY_TTL_SEC,
    dry_run: Optional[bool] = None,
    source: str = "router",
    lock_timeout: float = GPU_LOCK_TIMEOUT,
) -> dict:
    """GPU flock을 잡고 target 모델을 준비한 뒤, **락을 잡은 채로** 핸들을 반환한다.
    호출자는 반드시 release_switch(handle)로 풀어야 한다.
    """
    del ttl_sec  # TTL은 상태/워치독에서만 사용 (시그니처 호환용)
    t0 = time.time()
    dry = is_dry_run() if dry_run is None else bool(dry_run)
    if dry:
        loaded = await get_loaded_safe()
        ops = plan_switch(target, loaded)
        log("[%s] DRY-RUN target=%s loaded=%s ops=%s" % (
            source, short_name(target), [short_name(m) for m in loaded], ops))
        return {"lock_fd": None, "target": target, "swapped": False, "ops": ops, "dry_run": True,
                "unload_sec": 0.0, "load_sec": 0.0, "total_sec": round(time.time() - t0, 2)}

    lock_fd = await acquire_gpu_lock(timeout=lock_timeout, emitter=emitter)
    try:
        res = await _switch_locked(lock_fd, target, emitter=emitter, source=source)
    except BaseException:
        release_gpu_lock(lock_fd)
        raise
    res["lock_fd"] = lock_fd
    res["dry_run"] = False
    res["total_sec"] = round(time.time() - t0, 2)
    return res


def release_switch(handle: Optional[dict]) -> None:
    if isinstance(handle, dict):
        fd = handle.get("lock_fd")
        handle["lock_fd"] = None
        release_gpu_lock(fd)


async def ensure_ready_only(target: str, *, emitter=None, source: str = "manual", dry_run: Optional[bool] = None) -> dict:
    """전환만 하고 락은 바로 해제."""
    handle = await acquire_and_ensure(target, emitter=emitter, dry_run=dry_run, source=source)
    try:
        return handle
    finally:
        release_switch(handle)


# ---------------------------------------------------------------- 유휴 워치독 (TTL 180초 → QURI 자동 복귀)
async def watchdog_tick(*, ttl_sec: int = STICKY_TTL_SEC, dry_run: Optional[bool] = None) -> dict:
    now = time.time()
    st = read_state()
    if not should_idle_evict(st, now, ttl_sec):
        return {"action": "skip", "reason": "not_due"}
    dry = is_dry_run() if dry_run is None else bool(dry_run)
    if dry:
        return {"action": "dry_run", "ops": ["unload:GLIMMER", "load:QURI"]}

    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(LOCK_PATH), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"action": "busy"}
        st2 = read_state()
        if not should_idle_evict(st2, time.time(), ttl_sec):
            return {"action": "skip", "reason": "refreshed"}
        t0 = time.time()
        idle = time.time() - float(st2.get("last_used") or 0)
        timeout = httpx.Timeout(connect=5.0, read=LOAD_TIMEOUT + 30.0, write=30.0, pool=5.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            loaded = await _get_loaded_or_raise(client)
            ops = plan_switch(QURI_ID, loaded)
            unload_sec = 0.0
            load_sec = 0.0
            if ops:
                await unload_holo2_best_effort(client, reason="watchdog")
            for op in ops:
                if op.startswith("unload:"):
                    unload_sec += await unload_model(client, GLIMMER_ID)
                elif op.startswith("load:"):
                    load_sec += await load_model(client, QURI_ID)
            mark_active(QURI_ID)
        log("[watchdog] idle-evict TTL=%ss idle=%.1fs ops=%s unload=%.1fs load=%.1fs total=%.1fs" % (
            ttl_sec, idle, ops, unload_sec, load_sec, time.time() - t0))
        return {"action": "evicted", "ops": ops, "total_sec": round(time.time() - t0, 1)}
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


async def reset_to_quri_now(reason: str = "manual") -> dict:
    """Glimmer sticky를 즉시 해제하고 QURI로 복귀 (수동/롤백용)."""
    return await ensure_ready_only(QURI_ID, source="reset:%s" % reason)


_WATCHDOG_TASK: Optional[asyncio.Task] = None


async def _watchdog_loop() -> None:
    log("[watchdog] started (interval=%.0fs, TTL=%ss)" % (WATCHDOG_INTERVAL_SEC, STICKY_TTL_SEC))
    while True:
        await asyncio.sleep(WATCHDOG_INTERVAL_SEC)
        try:
            res = await watchdog_tick()
            if res.get("action") in ("evicted", "dry_run"):
                pass  # watchdog_tick가 로그 기록
        except Exception as e:
            log("[watchdog] error: %r" % (e,))


def ensure_watchdog_started() -> bool:
    """현재 이벤트 루프에 워치독 태스크가 없으면 시작 (멱등)."""
    global _WATCHDOG_TASK
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    if _WATCHDOG_TASK is not None and not _WATCHDOG_TASK.done():
        return True
    _WATCHDOG_TASK = loop.create_task(_watchdog_loop())
    return True


# ---------------------------------------------------------------- CLI
async def _cli_status() -> None:
    loaded = await get_loaded_safe()
    print("loaded_models:", [short_name(m) for m in loaded], "(raw:", loaded, ")")
    print("state:", read_state())
    print("dry_run:", is_dry_run())
    print("model_root:", MODEL_ROOT)


def main(argv: list[str]) -> int:
    args = [a for a in argv[1:] if not a.startswith("--")]
    flags = [a for a in argv[1:] if a.startswith("--")]
    if "--status" in flags:
        asyncio.run(_cli_status())
        return 0
    if "--state" in flags:
        print(json.dumps(read_state(), ensure_ascii=False, indent=1))
        return 0
    if "--dry-run-status" in flags:
        os.environ["V3_SWITCH_DRY_RUN"] = "1"
        asyncio.run(_cli_status())
        return 0
    if "--plan" in flags and args:
        print(plan_switch(args[0], args[1:]))
        return 0
    if "--watchdog-once" in flags:
        res = asyncio.run(watchdog_tick())
        print(json.dumps(res, ensure_ascii=False))
        return 0
    if "--reset-to-quri" in flags:
        res = asyncio.run(reset_to_quri_now("cli"))
        print(json.dumps(res, ensure_ascii=False))
        return 0
    print("usage: model_switcher.py --status|--state|--watchdog-once|--reset-to-quri|--dry-run-status")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
