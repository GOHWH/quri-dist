#!/usr/bin/env bash
# unload_omlx_all.sh — oMLX에 실제로 로드된 모든 모델을 언로드하고 빈 상태를 확인하는 공통 헬퍼
# 2026-12-24 unload fix (Neon review): run_ltx_25.sh · run_ltx_10eros.sh 가 flock 획득 직후 호출한다.
#   - GET /api/status 의 loaded_models 전체를 POST /v1/models/{id}/unload (jq 없이 python3만 사용)
#   - 최대 3패스(로드 중이던 모델이 새로 올라오면 추가 언로드) + 재조회 검증
#   - loaded_models == [] and models_loading == 0 확인 후 0.5초 안정화 → exit 0
#   - 실패(스키마 이상·초기 조회 실패·연속 4회 오류·타임아웃) 시 exit 1 (호출부가 LTX를 중단)
set -uo pipefail

python3 - <<'PY'
import json, os, sys, time, urllib.error, urllib.parse, urllib.request

BASE = "http://127.0.0.1:{{OMLX_PORT}}"
HEADERS = {}
if os.environ.get("OPENAI_API_KEY"):
    HEADERS["Authorization"] = f"Bearer {os.environ['OPENAI_API_KEY']}"

def get_status():
    req = urllib.request.Request(f"{BASE}/api/status", headers=HEADERS, method="GET")
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))

def parse_loaded(d):
    raw = d.get("loaded_models")
    if not isinstance(raw, list):
        return None
    out = []
    for x in raw:
        if isinstance(x, str) and x.strip():
            out.append(x.strip())
        elif isinstance(x, dict) and isinstance(x.get("id") or x.get("name"), str):
            out.append((x.get("id") or x.get("name")).strip())
        else:
            return None
    return out

def is_empty(d, loaded):
    return (
        len(loaded) == 0
        and isinstance(d.get("models_loading", 0), int)
        and d.get("models_loading", 0) == 0
        and (not isinstance(d.get("models_loaded"), int) or d.get("models_loaded") == 0)
    )

def unload_one(mid):
    enc = urllib.parse.quote(mid, safe="")
    req = urllib.request.Request(f"{BASE}/v1/models/{enc}/unload", data=b"", headers=HEADERS, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            print(f"[omlx] unload {mid}: HTTP {r.status}", file=sys.stderr)
    except urllib.error.HTTPError as e:
        print(f"[omlx] unload {mid}: HTTPError {e.code}", file=sys.stderr)
    except Exception as e:
        print(f"[omlx] unload {mid}: error {e}", file=sys.stderr)

try:
    st = get_status()
    loaded = parse_loaded(st)
    if loaded is None:
        print("[omlx] ERROR: invalid /api/status schema", file=sys.stderr)
        sys.exit(1)
    if is_empty(st, loaded):
        print("[omlx] already empty", file=sys.stderr)
        sys.exit(0)
except Exception as e:
    print(f"[omlx] ERROR: initial status failed: {e}", file=sys.stderr)
    sys.exit(1)

passes = 0
if loaded:
    passes += 1
    for m in loaded:
        unload_one(m)

deadline = time.monotonic() + 30.0
errs = 0
while time.monotonic() < deadline:
    time.sleep(0.4)
    try:
        st = get_status()
        errs = 0
    except Exception as e:
        errs += 1
        if errs >= 4:
            print(f"[omlx] ERROR: status poll failed: {e}", file=sys.stderr)
            sys.exit(1)
        continue
    loaded = parse_loaded(st)
    if loaded is None:
        sys.exit(1)
    if is_empty(st, loaded):
        time.sleep(0.5)
        print("[omlx] confirmed empty", file=sys.stderr)
        sys.exit(0)
    if loaded and st.get("models_loading", 0) == 0 and passes < 3:
        passes += 1
        for m in loaded:
            unload_one(m)

print("[omlx] ERROR: timeout waiting for models to unload", file=sys.stderr)
sys.exit(1)
PY
