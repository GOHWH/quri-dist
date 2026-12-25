#!/usr/bin/env python3
"""Holo2-4B-4bit 경량 로컬 UI 위치 찾기 워커 (2026-12-24).

- 위치: ~/owui_shared/holo2_worker.py (launchd 라벨 예: com.quri.holo2-worker)
- 바인딩: 127.0.0.1:{{HOLO2_PORT}} (환경변수 HOLO2_PORT 로 변경 가능)
- Lazy Load + Idle TTL 60초: 평소 0 GB -> 첫 /locate 시 로드, 마지막 요청 후 60초 유휴 시 언로드
- 단일 threading.Lock 으로 중복 로드 / Metal 동시 추론 충돌 방지
- 2-Pass Zoom-In (전체 -> 중심 800x800 물리 픽셀 크롭 -> 재추론), 물리 픽셀 역변환, Retina 보정
- 공식 Holo2 localization 프롬프트/파싱 규칙 (0~1000 스케일, thinking off, greedy, 32 new tokens)
  https://github.com/hcompai/hai-cookbook/tree/main/holo2  (holo_2_localization_huggingface.ipynb)
"""
import asyncio
import gc
import json
import os
import re
import threading
import time
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI
from pydantic import BaseModel, Field

MODEL_PATH = os.path.expanduser(os.environ.get("HOLO2_MODEL_PATH", "{{MODEL_ROOT}}/Holo2-4B-4bit"))
HOST = os.environ.get("HOLO2_HOST", "127.0.0.1")
PORT = int(os.environ.get("HOLO2_PORT", "{{HOLO2_PORT}}"))
IDLE_TTL_SEC = float(os.environ.get("HOLO2_IDLE_TTL_SEC", "60"))
CROP_SIZE = int(os.environ.get("HOLO2_CROP_SIZE", "800"))
MAX_NEW_TOKENS = int(os.environ.get("HOLO2_MAX_NEW_TOKENS", "32"))
LOG_PATH = os.environ.get("HOLO2_LOG", os.path.expanduser("~/owui_shared/holo2_worker.log"))


def log(msg: str) -> None:
    line = "%s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        print(line, flush=True)
    except Exception:
        pass


# ---------------------------------------------------------------- 공식 프롬프트 (Holo2 cookbook)
class ClickCoordinates(BaseModel):
    x: int = Field(ge=0, le=1000, description="The x coordinate, normalized between 0 and 1000.")
    y: int = Field(ge=0, le=1000, description="The y coordinate, normalized between 0 and 1000.")


def build_prompt(target: str) -> str:
    """공식 Holo2 localization 프롬프트 그대로."""
    return (
        "Localize an element on the GUI image according to the provided target and output a click position.\n"
        " * You must output a valid JSON following the format: %s\n"
        " Your target is:\n%s" % (ClickCoordinates.model_json_schema(), target)
    )


# ---------------------------------------------------------------- 공식 smart_resize (torch 없이 동일 구현)
def _round_by(v: float, f: int) -> int:
    return int(round(v / f)) * f


def _floor_by(v: float, f: int) -> int:
    import math
    return int(math.floor(v / f)) * f


def _ceil_by(v: float, f: int) -> int:
    import math
    return int(math.ceil(v / f)) * f


def smart_resize(height: int, width: int, factor: int = 32, min_pixels: int = 65536,
                 max_pixels: int = 16777216):
    """Hugging Face Qwen2-VL/Qwen3-VL smart_resize 와 동일 (official cookbook 값 그대로)."""
    import math
    if height < factor or width < factor:
        raise ValueError("height or width must be >= factor=%d" % factor)
    if max(height, width) / min(height, width) > 200:
        raise ValueError("aspect ratio too large")
    h_bar = max(factor, _round_by(height, factor))
    w_bar = max(factor, _round_by(width, factor))
    if h_bar * w_bar > max_pixels:
        beta = math.sqrt((height * width) / max_pixels)
        h_bar = max(factor, _floor_by(height / beta, factor))
        w_bar = max(factor, _floor_by(width / beta, factor))
    elif h_bar * w_bar < min_pixels:
        beta = math.sqrt(min_pixels / (height * width))
        h_bar = _ceil_by(height * beta, factor)
        w_bar = _ceil_by(width * beta, factor)
    return h_bar, w_bar


def prep_official_image(img):
    """공식 cookbook: smart_resize 한 크기로 LANCZOS 리사이즈 후 모델에 입력."""
    from PIL import Image
    w, h = img.size
    rh, rw = smart_resize(h, w, factor=32, min_pixels=65536, max_pixels=16777216)
    if (rw, rh) != (w, h):
        img = img.resize((rw, rh), resample=Image.Resampling.LANCZOS)
    return img


# ---------------------------------------------------------------- 출력 JSON 파싱 (견고한 방어)
_NUM = r"-?\d+(?:\.\d+)?"
_JSON_OBJ = re.compile(r"\{[^{}]*\}")
_KV_X = re.compile(r"['\"]?x['\"]?\s*[:=]\s*(" + _NUM + r")")
_KV_Y = re.compile(r"['\"]?y['\"]?\s*[:=]\s*(" + _NUM + r")")
_PAIR = re.compile(r"[\(\[\{]\s*(" + _NUM + r")\s*,\s*(" + _NUM + r")\s*[\)\]\}]")


def _clamp_xy(x, y):
    try:
        xi = int(round(float(x)))
        yi = int(round(float(y)))
    except Exception:
        return None
    xi = max(0, min(1000, xi))
    yi = max(0, min(1000, yi))
    return xi, yi


def parse_xy(text: str):
    """모델 출력에서 0~1000 스케일의 (x, y)를 최대한 견고하게 뽑는다. 실패 시 None."""
    if text is None:
        return None
    s = str(text)
    # 1) 정상 JSON 오브젝트 {"x":..,"y":..} (앞뒤 자유 텍스트 허용)
    for m in _JSON_OBJ.finditer(s):
        chunk = m.group(0)
        if ("x" in chunk) and ("y" in chunk):
            try:
                d = json.loads(chunk)
                if isinstance(d, dict) and "x" in d and "y" in d:
                    xy = _clamp_xy(d["x"], d["y"])
                    if xy:
                        return xy
            except Exception:
                pass
    # 2) 작은따옴표 / 깨진 JSON 키-값
    mx = _KV_X.search(s)
    my = _KV_Y.search(s)
    if mx and my:
        return _clamp_xy(mx.group(1), my.group(1))
    # 3) (x, y) / [x, y] 형태
    m = _PAIR.search(s)
    if m:
        return _clamp_xy(m.group(1), m.group(2))
    return None


# ---------------------------------------------------------------- 디스플레이 논리 해상도 (Quartz)
def main_display_logical_size():
    try:
        from Quartz import CGMainDisplayID, CGDisplayBounds
        b = CGDisplayBounds(CGMainDisplayID())
        w, h = float(b.size.width), float(b.size.height)
        if w > 0 and h > 0:
            return int(round(w)), int(round(h))
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- 엔진 (lazy load + idle TTL)
class Holo2Engine:
    def __init__(self):
        self._lock = threading.Lock()
        self._model = None
        self._processor = None
        self._config = None
        self.loaded_at: Optional[float] = None
        self.last_call_ts: Optional[float] = None
        self.cold_loads = 0
        self.unloads = 0
        self.last_load_sec: Optional[float] = None

    @property
    def loaded(self) -> bool:
        return self._model is not None

    # --- 로드/언로드 (반드시 self._lock 보유 상태에서 호출)
    def _load_locked(self):
        if self._model is not None:
            return
        from mlx_vlm import load
        from mlx_vlm.utils import load_config
        t0 = time.time()
        model, processor = load(MODEL_PATH)
        config = load_config(MODEL_PATH)
        self._model, self._processor, self._config = model, processor, config
        self.loaded_at = time.time()
        self.last_load_sec = round(self.loaded_at - t0, 2)
        self.cold_loads += 1
        log("[holo2] loaded model=%s cold_load=%.2fs (#%d)" % (MODEL_PATH, self.last_load_sec, self.cold_loads))

    def _unload_locked(self):
        if self._model is None:
            return False
        import mlx.core as mx
        was = time.time() - (self.loaded_at or time.time())
        self._model = None
        self._processor = None
        self._config = None
        self.loaded_at = None
        gc.collect()
        mx.clear_cache()
        self.unloads += 1
        log("[holo2] unloaded (was loaded %.1fs, unloads #%d)" % (was, self.unloads))
        return True

    def unload(self) -> dict:
        with self._lock:
            did = self._unload_locked()
        return {"status": "unloaded", "was_loaded": bool(did)}

    def try_idle_unload(self) -> bool:
        """유휴 TTL 경과 시 언로드. 추론 중이면 락을 못 잡으므로 건너뛴다."""
        if self._model is None:
            return False
        if self._lock.acquire(blocking=False):
            try:
                if self._model is not None and self.last_call_ts is not None:
                    idle = time.time() - max(self.last_call_ts, self.loaded_at or 0.0)
                    if idle >= IDLE_TTL_SEC:
                        self._unload_locked()
                        return True
            finally:
                self._lock.release()
        return False

    def health(self) -> dict:
        now = time.time()
        loaded = self._model is not None
        ttl_rem = 0.0
        if loaded:
            ref = max(self.last_call_ts or 0.0, self.loaded_at or 0.0)
            ttl_rem = max(0.0, IDLE_TTL_SEC - (now - ref))
        out = {
            "loaded": loaded,
            "last_call_ts": self.last_call_ts,
            "ttl_remaining_sec": round(ttl_rem, 1),
            "model_path": MODEL_PATH,
            "idle_ttl_sec": IDLE_TTL_SEC,
            "cold_loads": self.cold_loads,
            "unloads": self.unloads,
            "last_load_sec": self.last_load_sec,
            "port": PORT,
        }
        try:
            import psutil
            me = psutil.Process(os.getpid())
            out["rss_mb"] = round(me.memory_info().rss / (1024 * 1024), 1)
        except Exception:
            pass
        return out

    # --- 단일 이미지 추론 (self._lock 보유 상태에서 호출)
    def _infer_locked(self, img, target: str) -> str:
        from mlx_vlm import generate
        from mlx_vlm.prompt_utils import apply_chat_template
        prompt = apply_chat_template(
            self._processor, self._config, build_prompt(target),
            num_images=1, thinking=False)
        out = generate(
            self._model, self._processor, prompt, image=img,
            max_tokens=MAX_NEW_TOKENS, temperature=0.0, verbose=False)
        text = getattr(out, "text", None)
        if text is None:
            try:
                text = out[0] if isinstance(out, (list, tuple)) else str(out)
            except Exception:
                text = str(out)
        return str(text)

    def locate(self, image_path: str, target: str, logical_width: Optional[int] = None,
               logical_height: Optional[int] = None) -> dict:
        from PIL import Image

        if not image_path or not os.path.isfile(image_path):
            raise FileNotFoundError("image_path not found: %r" % (image_path,))
        target = (target or "").strip()
        if not target:
            raise ValueError("target is empty")

        t0 = time.time()
        with self._lock:
            cold = self._model is None
            if cold:
                self._load_locked()
            img = Image.open(image_path)
            img.load()
            img = img.convert("RGB")
            W, H = img.size

            # logical size (미전달 시 macOS Quartz 메인 디스플레이 논리 해상도 동적 조회)
            lw, lh = logical_width, logical_height
            if not lw or not lh:
                q = main_display_logical_size()
                if q:
                    lw = lw or q[0]
                    lh = lh or q[1]
            if not lw:
                lw = W
            if not lh:
                lh = H

            # ---- Pass 1: 전체 화면 (공식 smart_resize 입력)
            img1 = prep_official_image(img)
            raw1 = self._infer_locked(img1, target)
            p1 = parse_xy(raw1)
            pass1_fallback = p1 is None
            if p1 is None:
                x1n, y1n = 500, 500
            else:
                x1n, y1n = p1
            cx = int(round(x1n / 1000.0 * W))
            cy = int(round(y1n / 1000.0 * H))
            cx = max(0, min(W - 1, cx))
            cy = max(0, min(H - 1, cy))

            # ---- 2차 크롭: (cx, cy) 중심 물리 800x800px, 경계 클램핑
            cw = min(CROP_SIZE, W)
            ch = min(CROP_SIZE, H)
            crop_x1 = int(round(cx - cw / 2.0))
            crop_y1 = int(round(cy - ch / 2.0))
            crop_x1 = max(0, min(W - cw, crop_x1))
            crop_y1 = max(0, min(H - ch, crop_y1))
            crop = img.crop((crop_x1, crop_y1, crop_x1 + cw, crop_y1 + ch))

            # ---- Pass 2: 크롭 이미지 재추론
            crop1 = prep_official_image(crop)
            raw2 = self._infer_locked(crop1, target)
            p2 = parse_xy(raw2)
            used_fallback = p2 is None
            if p2 is None:
                x_phys, y_phys = float(cx), float(cy)
            else:
                x_phys = crop_x1 + (p2[0] / 1000.0) * cw
                y_phys = crop_y1 + (p2[1] / 1000.0) * ch

            # ---- Retina 보정 + 물리→논리 역변환
            scale = float(W) / float(lw) if lw else 1.0
            x_logical = int(round(x_phys / scale))
            y_logical = int(round(y_phys / scale))
            x_logical = max(0, min(int(lw) - 1, x_logical))
            y_logical = max(0, min(int(lh) - 1, y_logical))

            self.last_call_ts = time.time()
            elapsed_ms = int(round((time.time() - t0) * 1000))
            log("[holo2] locate target=%r p1=%s->(%d,%d) p2=%s->phys(%.1f,%.1f) logical(%d,%d) scale=%.2f %dms%s%s" % (
                target[:40], (x1n, y1n), cx, cy, p2, x_phys, y_phys, x_logical, y_logical, scale,
                elapsed_ms, " COLD" if cold else "", " FALLBACK" if used_fallback else ""))

            return {
                "x": x_logical,
                "y": y_logical,
                "scale": round(scale, 4),
                "pass1_phys": [int(cx), int(cy)],
                "pass2_phys": [int(round(x_phys)), int(round(y_phys))],
                "crop_box": [int(crop_x1), int(crop_y1), int(cw), int(ch)],
                "elapsed_ms": elapsed_ms,
                "cold_load": bool(cold),
                "used_fallback": bool(used_fallback),
                # 참고용 부가 정보
                "logical_size": [int(lw), int(lh)],
                "physical_size": [int(W), int(H)],
                "raw_pass1": raw1[:200],
                "raw_pass2": raw2[:200],
            }


ENGINE = Holo2Engine()


# ---------------------------------------------------------------- FastAPI
class LocateRequest(BaseModel):
    image_path: str
    target: str
    logical_width: Optional[int] = None
    logical_height: Optional[int] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    async def _watchdog():
        while True:
            await asyncio.sleep(1.0)
            try:
                ENGINE.try_idle_unload()
            except Exception as e:
                log("[holo2] watchdog error: %r" % (e,))
    task = asyncio.create_task(_watchdog())
    log("[holo2] worker started on %s:%d (lazy load, idle TTL %ss, crop %dpx)" % (HOST, PORT, IDLE_TTL_SEC, CROP_SIZE))
    yield
    task.cancel()


app = FastAPI(title="Holo2-4B-4bit local UI locator worker", lifespan=lifespan)


@app.get("/health")
def health():
    return ENGINE.health()


@app.post("/locate")
async def locate(req: LocateRequest):
    try:
        return await asyncio.to_thread(
            ENGINE.locate, req.image_path, req.target, req.logical_width, req.logical_height)
    except FileNotFoundError as e:
        return {"error": "not_found", "detail": str(e)}
    except ValueError as e:
        return {"error": "bad_request", "detail": str(e)}


@app.post("/unload")
async def unload():
    return await asyncio.to_thread(ENGINE.unload)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=HOST, port=PORT, log_level="info", access_log=True)
