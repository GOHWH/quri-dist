"""
title: UI 좌표 찾기 (Holo2-4B)
description: 로컬 Holo2-4B-4bit 비전 워커(127.0.0.1:8766)로 현재 화면·스크린샷에서 클릭할 UI 요소의 논리 좌표를 찾는다
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import tempfile
import time
import urllib.error
import urllib.request

HOLO2_BASE = os.environ.get("HOLO2_BASE_URL", "http://127.0.0.1:{{HOLO2_PORT}}").rstrip("/")
OMLX_BASE = os.environ.get("OMLX_BASE_URL", "http://127.0.0.1:{{OMLX_PORT}}").rstrip("/")
CUA_BASE = os.environ.get("CUA_DRIVER_BASE_URL", "http://127.0.0.1:{{MCPO_PORT}}/cua-driver").rstrip("/")
CUA_KEY = os.environ.get("CUA_DRIVER_API_KEY", "")


def _key_from_secret_file() -> str:
    """~/.quri/secrets.env(KEY=VALUE, chmod 600)에서 mcpo 접근 키를 읽는다."""
    path = os.path.expanduser(os.environ.get("QURI_KEY_FILE", "{{KEY_FILE}}"))
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("CUA_DRIVER_API_KEY=") or line.startswith("MCPO_API_KEY="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        pass
    return ""


if not CUA_KEY:
    CUA_KEY = _key_from_secret_file()
LOCATE_TIMEOUT = 30.0
STATUS_TIMEOUT = 3.0
CAPTURE_TIMEOUT = 15.0
GLIMMER_BLOCK_MSG = "Glimmer가 올라가 있어 Holo2 호출 보류 — Quri 복귀 후 사용"


def _json_request(url, body=None, headers=None, timeout=10.0):
    """간단 JSON HTTP 요청 (urllib). 실패 시 예외 그대로 전파."""
    hdr = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdr["Content-Type"] = "application/json"
    req = urllib.request.Request(
        url, data=data, headers=hdr, method="POST" if body is not None else "GET"
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace")
    return json.loads(raw)


def _glimmer_loaded():
    """oMLX /api/status 의 loaded_models 에 Glimmer가 있으면 True, 없으면 False, 조회 실패 시 None."""
    try:
        st = _json_request(OMLX_BASE + "/api/status", timeout=STATUS_TIMEOUT)
    except Exception:
        return None
    if not isinstance(st, dict):
        return None
    raw = st.get("loaded_models")
    if raw is None:
        raw = st.get("models_loaded", st.get("models"))
    names = []
    if isinstance(raw, list):
        for it in raw:
            if isinstance(it, str):
                names.append(it)
            elif isinstance(it, dict):
                v = it.get("id") or it.get("model") or it.get("name")
                if isinstance(v, str):
                    names.append(v)
    return any("glimmer" in n.lower() for n in names)


def _capture_desktop(out_path: str) -> str:
    """cua-driver(get_desktop_state)로 현재 데스크톱 전체를 out_path PNG로 캡처한다."""
    res = _json_request(
        CUA_BASE + "/get_desktop_state",
        {"max_image_dimension": 0, "screenshot_out_file": out_path},
        headers={"Authorization": "Bearer " + CUA_KEY},
        timeout=CAPTURE_TIMEOUT,
    )
    # screenshot_out_file 을 무시하고 data URL 을 돌려준 경우 방어
    if not os.path.isfile(out_path) and isinstance(res, list):
        for item in res:
            if isinstance(item, str) and item.startswith("data:image") and "," in item:
                with open(out_path, "wb") as f:
                    f.write(base64.b64decode(item.split(",", 1)[1]))
                break
    if not os.path.isfile(out_path):
        raise RuntimeError("cua-driver get_desktop_state did not write a screenshot (%r)" % (res,))
    return str(res)[:200]


def _post_locate(payload: dict) -> dict:
    """Holo2 워커 /locate 호출 (콜드 로드 포함 최대 30초)."""
    return _json_request(HOLO2_BASE + "/locate", payload, timeout=LOCATE_TIMEOUT)


class Tools:
    async def find_ui_coord(
        self,
        target: str,
        image_path: str = "",
        logical_width: int = 0,
        logical_height: int = 0,
    ) -> str:
        """
        Find the clickable coordinate of ONE GUI element on the current screen or an existing screenshot using local Holo2-4B-4bit vision (~3-12s). Returns LOGICAL x/y in screen points. Use BEFORE clicking when the AX tree (get_window_state) lacks the element, or inside Chrome Remote Desktop <canvas> or custom-drawn surfaces. `target` = concrete English description (e.g. 'the red close button of the Chrome window'). Empty image_path captures the desktop now. Click ONCE at logical_x/logical_y and verify with a screenshot; do NOT multiply by Retina scale. Blocked while Glimmer 30B is loaded (retry after Quri returns).
        :param target: Concrete English description of the UI element to locate.
        :param image_path: Optional path to an existing screenshot PNG. Empty = capture the current desktop now.
        :param logical_width: Optional logical screen width in points. 0 = auto-detect.
        :param logical_height: Optional logical screen height in points. 0 = auto-detect.
        """
        target = (target or "").strip()
        if not target:
            return "find_ui_coord error: target is empty. Pass a concrete English description of the UI element."

        def _work() -> str:
            if _glimmer_loaded():
                return GLIMMER_BLOCK_MSG

            tmp_path = None
            img = (image_path or "").strip()
            try:
                if img:
                    img = os.path.expanduser(img)
                else:
                    tmp_path = os.path.join(
                        tempfile.gettempdir(),
                        "holo2_ui_%d_%d.png" % (os.getpid(), int(time.time() * 1000)),
                    )
                    _capture_desktop(tmp_path)
                    img = tmp_path

                payload = {"image_path": img, "target": target}
                if int(logical_width or 0) > 0:
                    payload["logical_width"] = int(logical_width)
                if int(logical_height or 0) > 0:
                    payload["logical_height"] = int(logical_height)

                res = _post_locate(payload)
                if not isinstance(res, dict):
                    return "find_ui_coord error: unexpected worker response: %s" % str(res)[:200]
                if res.get("error"):
                    return "find_ui_coord error: %s" % json.dumps(res, ensure_ascii=False)[:300]
                if "x" not in res or "y" not in res:
                    return "find_ui_coord error: worker returned no coordinate: %s" % json.dumps(res, ensure_ascii=False)[:300]

                lx, ly = int(res["x"]), int(res["y"])
                out = {
                    "logical_x": lx,
                    "logical_y": ly,
                    "scale": res.get("scale"),
                    "pass1_phys": res.get("pass1_phys"),
                    "pass2_phys": res.get("pass2_phys"),
                    "crop_box": res.get("crop_box"),
                    "used_fallback": res.get("used_fallback"),
                    "elapsed_ms": res.get("elapsed_ms"),
                    "cold_load": res.get("cold_load"),
                }
                caution = (
                    "Click ONCE at logical (x=%d, y=%d) — screen points, do NOT multiply by Retina scale — "
                    "then verify with a screenshot." % (lx, ly)
                )
                if res.get("used_fallback"):
                    caution += " (2nd-pass crop parse failed: 1st-pass fallback coordinate — verify carefully.)"
                return json.dumps(out, ensure_ascii=False) + "\n" + caution
            except urllib.error.HTTPError as e:
                return "find_ui_coord error: HTTP %s from Holo2 worker (%s)" % (e.code, str(e)[:200])
            except Exception as e:
                return "find_ui_coord error: %s: %s (check the Holo2 worker / health endpoint)" % (
                    type(e).__name__, str(e)[:200])
            finally:
                if tmp_path:
                    try:
                        os.unlink(tmp_path)
                    except Exception:
                        pass

        return await asyncio.to_thread(_work)
