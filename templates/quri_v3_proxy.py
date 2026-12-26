#!/usr/bin/env python3
"""quri_v3_proxy.py — 큐리 v3 Smart Router의 독립 OpenAI 호환 프록시 (벤치·외부 도구용).

Open WebUI Pipe(smart_router_v3_pipe.py)의 라우팅 로직을 import해 재사용한다.
채팅 경로는 기존 Pipe 그대로 두고, 이 프록시는 oMLX 내장 벤치의
"외부 OpenAI 호환 엔드포인트"나 TruthBenchmark 같은 외부 도구에서
모델명 quri-v3 하나로 라우팅 포함 전체 시스템을 측정하기 위한 진입점이다.

- GET  /v1/models              → quri-v3 하나만 노출
- POST /v1/chat/completions    → 일상·비전·도구는 Swift-Qwen(QURI),
                                  코딩·깊은 추론은 Glimmer로 라우팅
- GET  /health

시스템 프롬프트는 기본 주입하지 않는다(라우터+베이스 측정).
QURI_PROXY_INJECT_SYSTEM=1 이고 QURI_PROXY_SYSTEM_FILE 이 지정된 경우에만
QURI 경로에 한해 파일 내용을 system 메시지로 앞에 붙인다.

인증: 127.0.0.1 바인딩 전용이라 API 키를 요구하지 않는다.
Authorization 헤더가 와도 무시한다(oMLX 벤치 api_key 칸은 비워도 됨).

환경변수:
  QURI_PROXY_HOST   기본 127.0.0.1
  QURI_PROXY_PORT   기본 8010
  QURI_PROXY_INJECT_SYSTEM  기본 0
  QURI_PROXY_SYSTEM_FILE    주입할 시스템 프롬프트 파일 경로
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import sys
import time
import uuid
from contextlib import aclosing
from pathlib import Path
from typing import Any, AsyncGenerator

_SHARED_DIR = str(Path.home() / "owui_shared")
if _SHARED_DIR not in sys.path:
    sys.path.insert(0, _SHARED_DIR)

import model_switcher as ms  # noqa: E402
import smart_router_v3_pipe as sr  # noqa: E402

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.responses import JSONResponse, StreamingResponse  # noqa: E402

MODEL_ID = "quri-v3"
MODEL_ALIASES = {MODEL_ID, "smart_router_v3"}
HOST = os.environ.get("QURI_PROXY_HOST", "127.0.0.1")
PORT = int(os.environ.get("QURI_PROXY_PORT", "8010"))
INJECT_SYSTEM = os.environ.get("QURI_PROXY_INJECT_SYSTEM", "0").strip().lower() in ("1", "true", "yes", "on")
SYSTEM_FILE = os.environ.get("QURI_PROXY_SYSTEM_FILE", "").strip()
STICKY_TTL_SEC = 180
SCORE_THRESHOLD = 2

app = FastAPI(title="quri-v3 proxy", version="1.0.0")
_pipe = sr.Pipe()
_serialize_lock = asyncio.Lock()


def _log(msg: str) -> None:
    try:
        ms.log("[proxy] %s" % msg)
    except Exception:
        pass
    print("[proxy] %s" % msg, flush=True)


def _error(status: int, message: str, err_type: str = "invalid_request_error",
           code: str | None = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={
        "error": {"message": message, "type": err_type, "param": None, "code": code}})


def _model_obj() -> dict:
    return {"id": MODEL_ID, "object": "model", "created": 1766707200,
            "owned_by": "quri", "max_model_len": 32768}


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "model": MODEL_ID, "inject_system": INJECT_SYSTEM}


@app.get("/v1/models")
async def models() -> dict:
    return {"object": "list", "data": [_model_obj()]}


@app.get("/v1/models/{model_id}")
async def model_detail(model_id: str):
    if model_id not in MODEL_ALIASES:
        return _error(404, "model '%s' not found" % model_id, code="model_not_found")
    return _model_obj()


def _maybe_inject_system(body: dict) -> dict:
    """옵션(기본 꺼짐): QURI 경로용 시스템 프롬프트 주입."""
    if not INJECT_SYSTEM or not SYSTEM_FILE:
        return body
    try:
        text = Path(SYSTEM_FILE).expanduser().read_text(encoding="utf-8").strip()
    except Exception as e:
        _log("system inject skipped: %r" % (e,))
        return body
    if not text:
        return body
    messages = list(body.get("messages") or [])
    if messages and isinstance(messages[0], dict) and messages[0].get("role") == "system":
        return body  # 호출자가 준 시스템 프롬프트가 있으면 건드리지 않는다
    return dict(body, messages=[{"role": "system", "content": text}] + messages)


async def _holo2_preempt(body: dict, messages: list) -> None:
    """Pipe와 동일: 대형 비GUI 프롬프트·compaction 전에 Holo2 선제 /unload (best-effort)."""
    try:
        reason = sr.holo2_preempt_reason(
            body, last_user_text=sr.human_user_text(messages), task_name=None)
    except Exception as e:
        _log("holo2 preempt check error: %r" % (e,))
        return
    if reason:
        try:
            ok = await ms.unload_holo2_best_effort(
                timeout=sr.HOLO2_PREEMPT_TIMEOUT, reason=reason)
        except Exception as e:
            ok = False
            _log("holo2 preempt error: %r" % (e,))
        _log("holo2 preempt unload=%s reason=%s est=%d"
             % (bool(ok), reason, sr.estimate_prompt_tokens(body)))


async def _quri_once_full(body: dict) -> dict:
    """QURI 비스트리밍: Pipe._quri_once는 str만 돌려줘 tool_calls/usage가 사라지므로
    같은 페이로드 빌더로 oMLX 응답 전체를 그대로 반환한다."""
    handle = None
    t0 = time.time()
    try:
        handle = await ms.acquire_and_ensure(
            sr.QURI_ID, emitter=None, ttl_sec=STICKY_TTL_SEC, source="proxy:quri")
        payload = sr.build_quri_payload(body, stream=False)
        data = await sr.omlx_complete(payload, read_timeout=600.0)
        ms.touch_sticky_state(sr.QURI_ID)
        data["model"] = MODEL_ID
        _log("quri once swap=%s total=%.1fs" % (bool(handle.get("swapped")), time.time() - t0))
        return data
    finally:
        if handle is not None:
            ms.release_switch(handle)


async def _sse(gen: AsyncGenerator[dict, None]) -> AsyncGenerator[str, None]:
    try:
        async with aclosing(gen) as upstream:
            async for item in upstream:
                if isinstance(item, str):
                    if not item:
                        continue
                    item = sr._chunk(MODEL_ID, {"content": item})
                yield "data: %s\n\n" % json.dumps(item, ensure_ascii=False)
        yield "data: [DONE]\n\n"
    finally:
        await gen.aclose()


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    try:
        body: Any = await request.json()
    except Exception:
        return _error(400, "invalid JSON body")
    if not isinstance(body, dict):
        return _error(400, "body must be a JSON object")
    model = str(body.get("model") or MODEL_ID)
    if model not in MODEL_ALIASES:
        return _error(404, "model '%s' not found; this proxy serves '%s'" % (model, MODEL_ID),
                      code="model_not_found")
    messages = body.get("messages") or []
    if not isinstance(messages, list) or not messages:
        return _error(400, "messages must be a non-empty list")
    stream = bool(body.get("stream", False))

    async with _serialize_lock:
        try:
            ms.ensure_watchdog_started()
        except Exception:
            pass
        loaded = await ms.get_loaded_safe()
        select_kwargs: dict[str, Any] = dict(
            loaded_models=loaded, is_task=False, task_name=None,
            threshold=SCORE_THRESHOLD, hidden_call_ids=None)
        # math_routing은 라우터 v3.2.0부터 있다. 배포팩의 구버전 라우터와도 호환.
        if "math_routing" in inspect.signature(sr.select_target_safe).parameters:
            select_kwargs["math_routing"] = True
        if "max_tokens" in inspect.signature(sr.select_target_safe).parameters:
            select_kwargs["max_tokens"] = (body.get("max_tokens")
                                           if body.get("max_tokens") is not None
                                           else body.get("max_completion_tokens"))
            select_kwargs["has_tools"] = bool(body.get("tools"))
        decision = sr.select_target_safe(messages, **select_kwargs)
        target = decision["target"]
        reason = decision["reason"]
        score = decision.get("score", 0)
        _log("target=%s reason=%s score=%s stream=%s"
             % (ms.short_name(target), reason, score, stream))
        await _holo2_preempt(body, messages)

        if target == sr.GLIMMER_ID:
            if stream:
                gen = _pipe._glimmer_stream(body, messages, MODEL_ID, None, reason, None)
                return StreamingResponse(_locked_sse(gen), media_type="text/event-stream")
            data = await _pipe._glimmer_once(body, messages, MODEL_ID, None, reason, None)
            if isinstance(data, str):  # 폴백 경로가 str을 돌려주는 경우 방어
                data = _wrap_text(data)
            data["model"] = MODEL_ID
            return JSONResponse(data)

        qbody = _maybe_inject_system(body)
        if stream:
            gen = _pipe._quri_stream_core(qbody, MODEL_ID, None, reason)
            return StreamingResponse(_locked_sse(gen), media_type="text/event-stream")
        try:
            data = await _quri_once_full(qbody)
        except Exception as e:
            _log("quri once error: %r" % (e,))
            return _error(502, "Quri 호출 오류: %s" % e, err_type="upstream_error")
        return JSONResponse(data)


def _wrap_text(text: str) -> dict:
    return {
        "id": "chatcmpl-" + uuid.uuid4().hex[:24],
        "object": "chat.completion",
        "created": int(time.time()),
        "model": MODEL_ID,
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": text}}],
        "usage": {},
    }


async def _locked_sse(gen: AsyncGenerator[dict, None]) -> AsyncGenerator[str, None]:
    """스트리밍 동안 직렬화 락을 유지한다. 핸들러의 락은 응답 반환 시 풀리므로
    여기서 다시 잡아 스트림 종료까지 보유한다(핸들러 락과 겹치는 구간은 없다)."""
    async with _serialize_lock:
        async for line in _sse(gen):
            yield line


if __name__ == "__main__":
    import uvicorn
    _log("starting host=%s port=%d inject_system=%s" % (HOST, PORT, INJECT_SYSTEM))
    uvicorn.run(app, host=HOST, port=PORT, log_level="info")
