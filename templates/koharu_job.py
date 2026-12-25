#!/usr/bin/env python3
"""koharu_job.py — atomic wrapper for Koharu 0.128.0 (this Mac).

One job:
  1. flock ~/owui_shared/.koharu.lock (busy -> exit 7 immediately)
  2. pre-checks: AI_SSD store readable, Koharu not running, app version 0.128.0
  3. record oMLX loaded_before -> Holo2 /unload (best effort)
     -> ~/images/unload_omlx_all.sh (non-zero -> exit 3, fail closed)
  4. ensure ~/.koharu/config.toml (detector/recognizer/inpainter local GGUF,
     translator = openai-compatible/Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit
     at http://127.0.0.1:{{OMLX_PORT}}/v1, target=ko)
  5. stage inputs into jobs/<jobid>/in/ with unique stems (no .khr project reuse)
  6. open -a /Applications/Koharu.app <files> -> wait 127.0.0.1:7878 LISTEN (<=30s)
  7. MCP initialize / tools/list (11 tools, server version checked)
  8. wait get_project pages>0 (<=60s)
  9. run(detect, recognize, inpaint) -> wait ...  [Koharu local vision models, ~1 GB]
     -> MCP unload (free the vision models before Glimmer loads)
 10. run(translate) -> wait ...                  [oMLX loads Glimmer on demand]
 11. get_project + get_page -> text summary (source -> translation)
 12. export images (png / pdf / cbz) into ~/images/koharu/<jobid>/out
 13. MCP unload -> quit app -> verify process gone + port closed
 14. oMLX: unload models not in loaded_before (Glimmer) -> reload loaded_before
     (Qwen4) with POST /v1/models/<id>/load, verify via /api/status
 15. finally: always quit Koharu, release lock, write jobs/<jobid>/result.json

Standard library only. Exit codes:
  0 ok · 2 input · 3 oMLX unload failure · 4 app/precheck failure
  5 pipeline failure · 6 timeout · 7 busy (another Koharu job is running)
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from koharu_mcp import (  # noqa: E402
    EXPECTED_SERVER_VERSION,
    EXPECTED_TOOLS,
    KoharuMCP,
    MCPError,
    wait_port_closed,
    wait_port_open,
)

# --------------------------------------------------------------------------
# Defaults (tests override these module globals / set_home())
# --------------------------------------------------------------------------
EXPECTED_VERSION = "0.128.0"
APP = Path("/Applications/Koharu.app")
KOHARU_BIN = APP / "Contents/MacOS/koharu"
MCP_URL = "http://127.0.0.1:7878/mcp"
OMLX_BASE = "http://127.0.0.1:{{OMLX_PORT}}"
HOLO2_BASE = "http://127.0.0.1:{{HOLO2_PORT}}"
TRANSLATOR_MODEL_ID = "Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit"
TRANSLATOR_REF = "openai-compatible/" + TRANSLATOR_MODEL_ID
PROVIDER_BASE_URL = "http://127.0.0.1:{{OMLX_PORT}}/v1"
CONTEXT_WINDOW = 32768
DEFAULT_TARGET = "ko"
PRESET_TOML = HERE / "config.preset.toml"
AI_SSD_STORE = Path("{{AI_SSD_DIR}}/koharu-cache/store")

HOME = Path.home()
LOCK_PATH = HOME / "owui_shared" / ".koharu.lock"
JOBS_DIR = HOME / "qwen-workspace" / "koharu" / "jobs"
LOG_PATH = HOME / "qwen-workspace" / "koharu" / "koharu_job.log"
CONFIG_PATH = HOME / ".koharu" / "config.toml"
UNLOAD_SCRIPT = HOME / "images" / "unload_omlx_all.sh"
EXPORT_IMAGES_DIR = HOME / "images" / "koharu"
KOHARU_PROJECTS_DIR = HOME / "Library" / "Application Support" / "Koharu" / "projects"

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".jxl"}
ARCHIVE_EXTS = {".zip", ".cbz", ".rar", ".cbr"}
DOC_EXTS = {".pdf"}
SUPPORTED_EXTS = IMAGE_EXTS | ARCHIVE_EXTS | DOC_EXTS

STAGES_VISION = ["detect", "recognize", "inpaint"]
STAGES_TRANSLATE = ["translate"]

# Relaunch timing (2026-12-25): `open -a` fired 2 s after the previous job quit
# once failed to bring Koharu up within the 30 s port wait (exit 4).
LAUNCH_SETTLE_SEC = 3.0   # pause after any previous Koharu instance is gone
RESTART_SETTLE_SEC = 3.0  # pause before the one automatic relaunch
PORT_WAIT_SEC = 30.0      # MCP port open timeout per launch attempt

EXIT_OK = 0
EXIT_INPUT = 2
EXIT_OMLX_UNLOAD = 3
EXIT_APP = 4
EXIT_PIPELINE = 5
EXIT_TIMEOUT = 6
EXIT_BUSY = 7


def set_home(home) -> None:
    """Recompute path globals for a different HOME (used by tests)."""
    global HOME, LOCK_PATH, JOBS_DIR, LOG_PATH, CONFIG_PATH, UNLOAD_SCRIPT
    global EXPORT_IMAGES_DIR, KOHARU_PROJECTS_DIR
    HOME = Path(home)
    LOCK_PATH = HOME / "owui_shared" / ".koharu.lock"
    JOBS_DIR = HOME / "qwen-workspace" / "koharu" / "jobs"
    LOG_PATH = HOME / "qwen-workspace" / "koharu" / "koharu_job.log"
    CONFIG_PATH = HOME / ".koharu" / "config.toml"
    UNLOAD_SCRIPT = HOME / "images" / "unload_omlx_all.sh"
    EXPORT_IMAGES_DIR = HOME / "images" / "koharu"
    KOHARU_PROJECTS_DIR = HOME / "Library" / "Application Support" / "Koharu" / "projects"


class JobError(Exception):
    def __init__(self, code: int, message: str, kind: str = "error", **details):
        super().__init__(message)
        self.code = code
        self.message = message
        self.kind = kind
        self.details = details


# --------------------------------------------------------------------------
# Logging / tiny HTTP helpers
# --------------------------------------------------------------------------
def log(msg: str) -> None:
    line = "%s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        print(line, file=sys.stderr)
    except Exception:
        pass


def http_json(url: str, method: str = "GET", body=None, timeout: float = 10.0):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif method == "POST":
        data = b""
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
    if not raw.strip():
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def _loaded_names(status) -> list[str] | None:
    if not isinstance(status, dict):
        return None
    raw = status.get("loaded_models")
    if raw is None:
        raw = status.get("models")
    if not isinstance(raw, list):
        return None
    names = []
    for item in raw:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict):
            val = item.get("id") or item.get("model") or item.get("name")
            if isinstance(val, str):
                names.append(val)
    return names


def omlx_loaded() -> list[str] | None:
    try:
        st = http_json(OMLX_BASE + "/api/status", timeout=5.0)
    except Exception:
        return None
    return _loaded_names(st)


def omlx_unload_model(model_id: str, timeout: float = 25.0) -> bool:
    enc = urllib.parse.quote(model_id, safe="")
    try:
        http_json("%s/v1/models/%s/unload" % (OMLX_BASE, enc), method="POST", timeout=timeout)
        return True
    except Exception as e:
        log("omlx unload %s failed: %s" % (model_id, e))
        return False


def omlx_wait_unloaded(model_id: str, timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        loaded = omlx_loaded()
        if loaded is not None and model_id not in loaded:
            return True
        time.sleep(0.5)
    return False


def omlx_load_model(model_id: str, timeout: float = 240.0, verify_timeout: float = 120.0) -> bool:
    enc = urllib.parse.quote(model_id, safe="")
    try:
        http_json("%s/v1/models/%s/load" % (OMLX_BASE, enc), method="POST", timeout=timeout)
    except Exception as e:
        log("omlx load %s failed: %s" % (model_id, e))
        return False
    deadline = time.monotonic() + verify_timeout
    while time.monotonic() < deadline:
        loaded = omlx_loaded()
        if loaded is not None and model_id in loaded:
            return True
        time.sleep(0.5)
    return False


def holo2_unload() -> bool:
    try:
        req = urllib.request.Request(HOLO2_BASE + "/unload", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=3.0):
            return True
    except Exception:
        return False


def run_unload_script():
    try:
        r = subprocess.run(
            ["/bin/bash", str(UNLOAD_SCRIPT)], capture_output=True, text=True, timeout=180
        )
        tail = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()[-600:]
        return r.returncode, tail
    except Exception as e:
        return 1, "unload script error: %s" % (e,)


# --------------------------------------------------------------------------
# Pre-checks
# --------------------------------------------------------------------------
def check_store() -> bool:
    try:
        return AI_SSD_STORE.is_dir() and os.access(AI_SSD_STORE, os.R_OK | os.X_OK)
    except Exception:
        return False


def pgrep_koharu() -> str:
    try:
        r = subprocess.run(
            ["pgrep", "-f", "Contents/MacOS/koharu"], capture_output=True, text=True, timeout=10
        )
        return (r.stdout or "").strip()
    except Exception:
        return ""


def koharu_running() -> bool:
    return bool(pgrep_koharu())


def wait_koharu_exit(timeout: float = 8.0) -> bool:
    """Wait until no Koharu process remains (before launch / relaunch)."""
    deadline = time.monotonic() + timeout
    while True:
        if not koharu_running():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.4)


def app_version() -> str:
    r = subprocess.run(
        [str(KOHARU_BIN), "--version"], capture_output=True, text=True, timeout=20
    )
    out = ((r.stdout or "") + " " + (r.stderr or "")).strip()
    m = re.search(r"(\d+\.\d+\.\d+)", out)
    return m.group(1) if m else ("unknown: " + out[:120])


def launch_app(files: list) -> None:
    subprocess.run(["open", "-a", str(APP)] + [str(f) for f in files], check=True, timeout=60)


def quit_koharu() -> None:
    try:
        subprocess.run(
            ["osascript", "-e", 'quit app "Koharu"'], capture_output=True, text=True, timeout=20
        )
    except Exception:
        pass
    try:
        subprocess.run(["pkill", "-f", "Contents/MacOS/koharu"], capture_output=True, timeout=10)
    except Exception:
        pass


# --------------------------------------------------------------------------
# ~/.koharu/config.toml
# --------------------------------------------------------------------------
def _section_values(text: str, section: str) -> dict:
    """Very small TOML reader: raw string/int values of one [section]."""
    out = {}
    current = None
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("[") and s.endswith("]"):
            current = s[1:-1].strip()
            continue
        if current != section:
            continue
        if "=" in s:
            k, v = s.split("=", 1)
            v = v.split("#", 1)[0].strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            out[k.strip()] = v
    return out


def expected_config(target: str) -> dict:
    return {
        "pipeline.detector": {"model": "koharu-layout-highres"},
        "pipeline.recognizer": {"model": "hayai-ocr"},
        "pipeline.inpainter": {"model": "lama"},
        "pipeline.translator": {
            "model": TRANSLATOR_REF,
            "target": target,
            "reasoning": "low",
        },
        "providers.openai-compatible": {
            "base_url": PROVIDER_BASE_URL,
            "context_window": str(CONTEXT_WINDOW),
        },
    }


def config_matches(text: str, target: str) -> list:
    """Return a list of mismatching 'section.key (want X, got Y)' strings."""
    problems = []
    for section, wanted in expected_config(target).items():
        have = _section_values(text, section)
        for k, v in wanted.items():
            if have.get(k) != v:
                problems.append("%s.%s=%r (want %r)" % (section, k, have.get(k), v))
    return problems


def build_config_text(target: str) -> str:
    if target == DEFAULT_TARGET and PRESET_TOML.exists():
        return PRESET_TOML.read_text(encoding="utf-8")
    text = PRESET_TOML.read_text(encoding="utf-8") if PRESET_TOML.exists() else ""
    if not text:
        text = (
            "[pipeline.detector]\nmodel = \"koharu-layout-highres\"\n\n"
            "[pipeline.recognizer]\nmodel = \"hayai-ocr\"\n\n"
            "[pipeline.inpainter]\nmodel = \"lama\"\n\n"
            "[pipeline.translator]\nmodel = \"%s\"\ntarget = \"%s\"\nreasoning = \"low\"\n\n"
            "[providers.openai-compatible]\nbase_url = \"%s\"\ncontext_window = %d\n"
            % (TRANSLATOR_REF, target, PROVIDER_BASE_URL, CONTEXT_WINDOW)
        )
    return re.sub(r'(?m)^target\s*=\s*"[^"]*"', 'target = "%s"' % target, text, count=1)


def ensure_config(target: str) -> dict:
    existing = CONFIG_PATH.read_text(encoding="utf-8") if CONFIG_PATH.exists() else ""
    problems = config_matches(existing, target)
    info = {"path": str(CONFIG_PATH), "action": "unchanged", "problems": problems, "backup": None}
    if existing and not problems:
        info["target"] = target
        return info
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if existing:
        bak = CONFIG_PATH.with_name(CONFIG_PATH.name + ".bak-" + time.strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(CONFIG_PATH, bak)
        info["backup"] = str(bak)
    text = build_config_text(target)
    tmp = CONFIG_PATH.with_name(CONFIG_PATH.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, CONFIG_PATH)
    info["action"] = "written"
    info["problems"] = problems
    info["target"] = target
    info["sha_text"] = text
    return info


# --------------------------------------------------------------------------
# Input staging
# --------------------------------------------------------------------------
def _safe_stem(stem: str) -> str:
    s = re.sub(r"[^\w\-]+", "_", stem, flags=re.UNICODE).strip("_")
    return (s or "page")[:40]


def stage_inputs(paths: list, in_dir: Path, jobid: str) -> list:
    files = []
    for raw in paths:
        p = Path(os.path.expanduser(str(raw)))
        if not p.is_absolute():
            raise JobError(EXIT_INPUT, "절대경로가 아닙니다: %s" % raw, "input")
        try:
            p = p.resolve()
        except Exception:
            raise JobError(EXIT_INPUT, "경로 확인 실패: %s" % raw, "input")
        if not p.exists():
            raise JobError(EXIT_INPUT, "파일이 없습니다: %s" % raw, "input")
        if p.is_dir():
            found = sorted(
                f for f in p.iterdir() if f.is_file() and f.suffix.lower() in SUPPORTED_EXTS
            )
            if not found:
                raise JobError(EXIT_INPUT, "폴더에 지원 파일이 없습니다: %s" % raw, "input")
            files.extend(found)
        elif p.is_file():
            if p.suffix.lower() not in SUPPORTED_EXTS:
                raise JobError(EXIT_INPUT, "지원하지 않는 형식: %s" % p.name, "input")
            files.append(p)
        else:
            raise JobError(EXIT_INPUT, "파일도 폴더도 아닙니다: %s" % raw, "input")
    if not files:
        raise JobError(EXIT_INPUT, "입력 파일이 없습니다", "input")
    if len(files) > 400:
        raise JobError(EXIT_INPUT, "한 번에 400페이지를 넘습니다: %d" % len(files), "input")

    in_dir.mkdir(parents=True, exist_ok=True)
    staged = []
    for i, f in enumerate(files):
        name = "k%s_p%03d_%s%s" % (jobid, i + 1, _safe_stem(f.stem), f.suffix.lower())
        dst = in_dir / name
        shutil.copy2(f, dst)
        staged.append(dst)
    return staged


# --------------------------------------------------------------------------
# MCP run helpers
# --------------------------------------------------------------------------
def start_run(mcp: KoharuMCP, stages: list) -> int:
    is_err, text, parsed = mcp.call_tool(
        "run", {"target": "project", "stages": stages}, timeout=30.0
    )
    if is_err:
        raise JobError(EXIT_PIPELINE, "run 실패: %s" % text[:300], "pipeline")
    if isinstance(parsed, int):
        return parsed
    try:
        return int(str(parsed if parsed is not None else text).strip())
    except Exception:
        raise JobError(EXIT_PIPELINE, "run id를 해석하지 못했습니다: %r" % (text[:200],), "pipeline")


def wait_run(mcp: KoharuMCP, run_id: int, budget: float, poll_timeout: float = 45.0):
    """Poll `wait` until the run ends. Returns (outcome_kind, outcome, events)."""
    started = time.monotonic()
    last_events = []
    while True:
        remaining = budget - (time.monotonic() - started)
        if remaining <= 0:
            try:
                mcp.call_tool("stop", {}, timeout=15.0)
            except Exception:
                pass
            raise JobError(EXIT_TIMEOUT, "파이프라인 대기 시간 초과 (%ds)" % int(budget), "timeout")
        is_err, text, parsed = mcp.call_tool(
            "wait", {"run": run_id}, timeout=min(poll_timeout, remaining + 15.0)
        )
        if is_err:
            raise JobError(EXIT_PIPELINE, "wait 실패: %s" % text[:300], "pipeline")
        events = parsed if isinstance(parsed, list) else []
        last_events = events
        ended = None
        for ev in events:
            if isinstance(ev, dict) and ev.get("kind") == "ended":
                ended = ev
        if ended is not None:
            outcome = ended.get("outcome") or {}
            kind = outcome.get("kind") if isinstance(outcome, dict) else str(outcome)
            return kind, outcome, last_events
        time.sleep(0.2)


def run_stage(mcp: KoharuMCP, stages: list, budget: float, label: str) -> dict:
    log("run %s stages=%s" % (label, stages))
    run_id = start_run(mcp, stages)
    kind, outcome, events = wait_run(mcp, run_id, budget)
    page_failures = []
    for ev in events:
        if isinstance(ev, dict) and ev.get("kind") == "failed":
            page_failures.append(ev)
    info = {
        "label": label,
        "run_id": run_id,
        "outcome": kind,
        "page_failures": page_failures,
        "steps": None,
    }
    for ev in events:
        if isinstance(ev, dict) and ev.get("kind") == "queued":
            info["steps"] = ev.get("steps")
    if kind != "done":
        reason = ""
        if isinstance(outcome, dict):
            reason = outcome.get("reason") or ""
            if not reason:
                reason = "stage=%s" % outcome.get("stage")
        raise JobError(
            EXIT_PIPELINE,
            "%s 단계 실패 (%s): %s" % (label, kind, reason or "unknown"),
            "pipeline",
            stage_outcome=outcome,
            page_failures=page_failures,
        )
    return info


def get_project(mcp: KoharuMCP, timeout: float = 60.0, require_pages: bool = True):
    deadline = time.monotonic() + timeout
    last = None
    while True:
        try:
            is_err, text, parsed = mcp.call_tool("get_project", {}, timeout=20.0)
        except MCPError as e:
            is_err, text, parsed = True, str(e), None
        if not is_err and isinstance(parsed, dict) and isinstance(parsed.get("pages"), list):
            last = parsed
            if (not require_pages) or parsed["pages"]:
                return parsed
        if time.monotonic() >= deadline:
            raise JobError(
                EXIT_TIMEOUT,
                "프로젝트 페이지를 %ds 안에 불러오지 못했습니다%s"
                % (int(timeout), (": " + text[:200]) if text else ""),
                "timeout",
            )
        time.sleep(0.5)


def _rich_text(rich) -> str:
    if isinstance(rich, str):
        return rich
    if isinstance(rich, list):
        parts = []
        for span in rich:
            if isinstance(span, dict):
                parts.append(str(span.get("insert", "")))
            elif isinstance(span, str):
                parts.append(span)
        return "".join(parts)
    if isinstance(rich, dict):
        if "insert" in rich:
            return str(rich.get("insert", ""))
        if "content" in rich:
            return _rich_text(rich["content"])
    return ""


def extract_blocks(node, out: list) -> None:
    if isinstance(node, dict):
        if node.get("kind") == "block" or (
            isinstance(node.get("source"), dict) and ("translation" in node or "role" in node)
        ):
            src_obj = node.get("source")
            src = _rich_text(src_obj.get("content", "")) if isinstance(src_obj, dict) else _rich_text(src_obj)
            tr = node.get("translation")
            if isinstance(tr, dict):
                tr_txt = _rich_text(tr.get("content", ""))
            else:
                tr_txt = _rich_text(tr)
            out.append(
                {
                    "role": node.get("role", "text"),
                    "source": src,
                    "translation": tr_txt,
                }
            )
            return
        for v in node.values():
            extract_blocks(v, out)
    elif isinstance(node, list):
        for v in node:
            extract_blocks(v, out)


def collect_pages(mcp: KoharuMCP, project: dict) -> list:
    pages = []
    for idx, summary in enumerate(project.get("pages") or []):
        pid = summary.get("id") if isinstance(summary, dict) else None
        page = {
            "index": idx,
            "id": pid,
            "texts": summary.get("texts") if isinstance(summary, dict) else None,
            "translated": summary.get("translated") if isinstance(summary, dict) else None,
            "blocks": [],
        }
        if pid:
            try:
                is_err, text, parsed = mcp.call_tool("get_page", {"page": pid}, timeout=30.0)
            except MCPError as e:
                is_err, text, parsed = True, str(e), None
            if not is_err:
                blocks = []
                extract_blocks(parsed if parsed is not None else text, blocks)
                page["blocks"] = blocks
        pages.append(page)
    return pages


def build_summary(pages: list, max_chars: int = 6000) -> tuple[str, bool]:
    total_blocks = sum(len(p.get("blocks") or []) for p in pages)
    translated = sum(
        1
        for p in pages
        for b in (p.get("blocks") or [])
        if str(b.get("translation", "")).strip()
    )
    lines = ["만화 번역 완료: %d페이지, 블록 %d개, 번역 %d개" % (len(pages), total_blocks, translated)]
    used = 0
    truncated = False
    for p in pages:
        if truncated:
            break
        head = "[%d페이지]" % (p["index"] + 1)
        lines.append(head)
        for b in p.get("blocks") or []:
            src = str(b.get("source", "")).strip().replace("\n", " ")
            tr = str(b.get("translation", "")).strip().replace("\n", " ")
            if not src and not tr:
                continue
            line = "- %s → %s" % (src or "(원문 없음)", tr or "(번역 없음)")
            if used + len(line) > max_chars:
                truncated = True
                lines.append("…(요약 %d자 상한으로 생략)" % max_chars)
                break
            lines.append(line)
            used += len(line)
    return "\n".join(lines), truncated


def do_export(mcp: KoharuMCP, export_format: str, jobid: str, out_dir: Path) -> dict:
    export_format = (export_format or "png").lower()
    if export_format == "none":
        return {"format": "none", "destination": None, "files": []}
    dest_dir = EXPORT_IMAGES_DIR / jobid / "out"
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    if export_format == "pdf":
        dest = dest_dir / "translated.pdf"
        fmt = "pdf"
    elif export_format == "cbz":
        dest = dest_dir / "translated.cbz"
        fmt = {"cbz": "png"}
    else:
        dest = dest_dir
        fmt = {"images": "png"}
    is_err, text, parsed = mcp.call_tool(
        "export", {"destination": str(dest), "format": fmt}, timeout=300.0
    )
    if is_err:
        raise JobError(EXIT_PIPELINE, "export 실패: %s" % text[:300], "pipeline")
    files = []
    if dest.is_dir():
        files = [str(p) for p in sorted(dest.iterdir()) if p.is_file()]
    elif dest.is_file():
        files = [str(dest)]
    return {
        "format": export_format,
        "destination": str(dest),
        "files": files,
        "raw": text[:800],
    }


# --------------------------------------------------------------------------
# Main job
# --------------------------------------------------------------------------
def run_job(
    paths: list,
    target: str = DEFAULT_TARGET,
    export_format: str = "png",
    text_only: bool = False,
    timeout: float = 1800.0,
    jobid: str | None = None,
) -> dict:
    started = time.time()
    jobid = jobid or (time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4])
    job_dir = JOBS_DIR / jobid
    result = {
        "ok": False,
        "job_id": jobid,
        "job_dir": str(job_dir),
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(started)),
        "exit_code": None,
        "error": None,
        "error_kind": None,
        "target": target,
        "translator": TRANSLATOR_REF,
        "loaded_before": None,
        "loaded_after": None,
        "koharu_version": None,
        "config": None,
        "stages": [],
        "warnings": [],
        "page_failures": [],
        "pages": [],
        "summary": "",
        "summary_truncated": False,
        "export": None,
        "cleanup": {},
        "koharu_restarts": 0,
    }

    # ---- lock ------------------------------------------------------------
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    lock_fd = os.open(str(LOCK_PATH), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(lock_fd)
        result.update(
            exit_code=EXIT_BUSY,
            error="다른 Koharu 작업이 진행 중입니다. 끝난 뒤 다시 시도해 주세요.",
            error_kind="busy",
        )
        return result

    mcp = None
    app_launched = False
    cleanup = result["cleanup"]
    try:
        log("job %s start (paths=%d target=%s export=%s)" % (jobid, len(paths), target, export_format))

        # ---- pre-checks --------------------------------------------------
        if not check_store():
            raise JobError(EXIT_APP, "AI_SSD Koharu 캐시(%s)에 접근할 수 없습니다" % AI_SSD_STORE, "precheck")
        if koharu_running():
            raise JobError(EXIT_APP, "Koharu 앱이 이미 실행 중입니다 (pgrep: %s)" % pgrep_koharu(), "precheck")
        ver = app_version()
        result["koharu_version"] = ver
        if ver != EXPECTED_VERSION:
            raise JobError(EXIT_APP, "Koharu 버전이 0.128.0이 아닙니다: %s" % ver, "precheck")

        # ---- oMLX state -> unload everything -------------------------------
        loaded_before = omlx_loaded()
        result["loaded_before"] = loaded_before
        log("oMLX loaded_before=%s" % (loaded_before,))
        holo2_unload()
        rc, tail = run_unload_script()
        if rc != 0:
            raise JobError(
                EXIT_OMLX_UNLOAD,
                "oMLX 전체 언로드 실패 (exit %d): %s" % (rc, tail[-300:]),
                "omlx_unload",
                unload_tail=tail,
            )
        log("oMLX unloaded (all empty)")

        # ---- config --------------------------------------------------------
        cfg = ensure_config(target)
        cfg.pop("sha_text", None)
        result["config"] = cfg
        log("config %s -> %s" % (cfg.get("action"), CONFIG_PATH))

        # ---- stage inputs --------------------------------------------------
        in_dir = job_dir / "in"
        out_dir = job_dir / "out"
        staged = stage_inputs(paths, in_dir, jobid)
        result["staged_inputs"] = [str(p) for p in staged]
        result["project_stem"] = staged[0].stem
        result["project_file"] = str(KOHARU_PROJECTS_DIR / (staged[0].stem + ".khr"))

        # ---- launch app ----------------------------------------------------
        deadline_all = time.monotonic() + timeout
        host, port = _mcp_host_port()
        # Make sure the previous Koharu instance has fully exited, then let
        # LaunchServices settle before `open -a` (relaunching right after a
        # quit can silently open nothing).
        wait_koharu_exit(timeout=8.0)
        if LAUNCH_SETTLE_SEC > 0:
            time.sleep(LAUNCH_SETTLE_SEC)
        launch_app(staged)
        app_launched = True
        if not wait_port_open(host, port, timeout=PORT_WAIT_SEC):
            # First port poll failed: clean up the app, settle, relaunch ONCE.
            log(
                "Koharu MCP port %s:%d did not open in %ds - relaunching once"
                % (host, port, int(PORT_WAIT_SEC))
            )
            result["koharu_restarts"] = int(result.get("koharu_restarts") or 0) + 1
            result["warnings"].append(
                "첫 기동에서 MCP 포트가 %d초 안에 열리지 않아 1회 자동 재기동했습니다" % int(PORT_WAIT_SEC)
            )
            quit_koharu()
            wait_koharu_exit(timeout=12.0)
            wait_port_closed(host, port, timeout=10.0)
            if RESTART_SETTLE_SEC > 0:
                time.sleep(RESTART_SETTLE_SEC)
            launch_app(staged)
            if not wait_port_open(host, port, timeout=PORT_WAIT_SEC):
                raise JobError(
                    EXIT_APP,
                    "Koharu MCP 포트(%s:%d)가 %d초 안에 열리지 않았습니다 (자동 재기동 1회 포함)"
                    % (host, port, int(PORT_WAIT_SEC)),
                    "app_start",
                )

        mcp = KoharuMCP(MCP_URL)
        info = mcp.initialize(timeout=20.0)
        server_version = (info or {}).get("version")
        result["mcp_server"] = info
        if server_version != EXPECTED_SERVER_VERSION:
            raise JobError(
                EXIT_APP,
                "Koharu MCP 서버 버전이 %s가 아닙니다: %s" % (EXPECTED_SERVER_VERSION, server_version),
                "app_start",
            )
        tools = mcp.list_tools(timeout=20.0)
        tool_names = sorted(t.get("name") for t in tools if isinstance(t, dict))
        missing = [t for t in EXPECTED_TOOLS if t not in tool_names]
        result["mcp_tools"] = tool_names
        if missing:
            raise JobError(EXIT_APP, "MCP 도구 누락: %s" % ", ".join(missing), "app_start")
        log("MCP ready (koharu %s, %d tools)" % (server_version, len(tool_names)))

        # ---- wait for the imported project ----------------------------------
        project = get_project(mcp, timeout=60.0)
        log("project opened: pages=%d" % len(project.get("pages") or []))

        # ---- stage A: detect + recognize + inpaint (local Koharu models) ----
        budget_a = max(60.0, min(900.0, deadline_all - time.monotonic()))
        info_a = run_stage(mcp, STAGES_VISION, budget_a, "vision")
        result["stages"].append(info_a)
        for ev in info_a.get("page_failures") or []:
            result["page_failures"].append(ev)

        # free Koharu's local vision models before oMLX loads Glimmer
        try:
            mcp.call_tool("unload", {}, timeout=30.0)
            log("Koharu local vision models unloaded")
        except Exception as e:
            result["warnings"].append("vision unload after stage A failed: %s" % e)

        # ---- stage B: translate via oMLX (Glimmer loads on demand) ----------
        budget_b = max(60.0, deadline_all - time.monotonic())
        info_b = run_stage(mcp, STAGES_TRANSLATE, budget_b, "translate")
        result["stages"].append(info_b)
        for ev in info_b.get("page_failures") or []:
            result["page_failures"].append(ev)

        # ---- collect text ----------------------------------------------------
        project = get_project(mcp, timeout=30.0, require_pages=False)
        pages = collect_pages(mcp, project)
        result["pages"] = pages
        summary, truncated = build_summary(pages, max_chars=6000)
        result["summary"] = summary
        result["summary_truncated"] = truncated
        result["page_count"] = len(pages)
        result["block_count"] = sum(len(p.get("blocks") or []) for p in pages)
        result["translated_count"] = sum(
            1
            for p in pages
            for b in (p.get("blocks") or [])
            if str(b.get("translation", "")).strip()
        )
        if result["block_count"] == 0:
            result["warnings"].append("인식된 텍스트 블록이 0개입니다 (빈 페이지이거나 OCR 실패)")
        if result["block_count"] and result["translated_count"] == 0:
            result["warnings"].append("번역된 블록이 0개입니다 (번역 모델 응답 확인 필요)")

        # ---- export ------------------------------------------------------------
        if text_only:
            result["export"] = {"format": "none", "destination": None, "files": []}
        else:
            result["export"] = do_export(mcp, export_format, jobid, out_dir)
        log("export: %s" % json.dumps(result.get("export"), ensure_ascii=False)[:400])

        result["ok"] = True
        result["exit_code"] = EXIT_OK
    except JobError as e:
        result["exit_code"] = e.code
        result["error"] = e.message
        result["error_kind"] = e.kind
        if e.details:
            result["error_details"] = e.details
        log("job %s failed: [%d] %s" % (jobid, e.code, e.message))
    except Exception as e:  # noqa: BLE001
        result["exit_code"] = EXIT_PIPELINE
        result["error"] = "%s: %s" % (type(e).__name__, e)
        result["error_kind"] = "exception"
        result["traceback"] = traceback.format_exc()[-2000:]
        log("job %s crashed: %s" % (jobid, result["traceback"]))
    finally:
        # ---- cleanup: quit Koharu -------------------------------------------
        try:
            if mcp is not None:
                try:
                    mcp.call_tool("unload", {}, timeout=20.0)
                except Exception:
                    pass
            # Only close a Koharu instance this job launched/connected to; never
            # touch an app that was already open before the job (pre-check fails).
            if app_launched or mcp is not None:
                quit_koharu()
                app_gone = False
                deadline = time.monotonic() + 12.0
                while time.monotonic() < deadline:
                    if not koharu_running():
                        app_gone = True
                        break
                    time.sleep(0.4)
                cleanup["app_quit"] = app_gone
                host, port = _mcp_host_port()
                cleanup["port_closed"] = wait_port_closed(host, port, timeout=10.0)
            else:
                cleanup["app_quit"] = None
                cleanup["port_closed"] = None
        except Exception as e:
            cleanup["quit_error"] = str(e)

        # ---- cleanup: oMLX state restore --------------------------------------
        try:
            before = result.get("loaded_before")
            if before is None:
                # pre-check failed before oMLX was inspected: leave oMLX untouched
                cleanup["omlx_status"] = "not_checked"
                result["loaded_after"] = omlx_loaded()
            else:
                current = omlx_loaded()
                if current is not None:
                    keep = set(before)
                    unloaded = []
                    for mid in current:
                        if mid not in keep:
                            if omlx_unload_model(mid):
                                omlx_wait_unloaded(mid, timeout=30.0)
                            unloaded.append(mid)
                    cleanup["omlx_unloaded"] = unloaded
                    restored = []
                    failed_restore = []
                    for mid in before:
                        loaded_now = omlx_loaded() or []
                        if mid not in loaded_now:
                            if omlx_load_model(mid):
                                restored.append(mid)
                            else:
                                failed_restore.append(mid)
                    cleanup["omlx_restored"] = restored
                    if failed_restore:
                        cleanup["omlx_restore_failed"] = failed_restore
                        result["warnings"].append("oMLX 모델 재로드 실패: %s" % ", ".join(failed_restore))
                    result["loaded_after"] = omlx_loaded()
                else:
                    cleanup["omlx_status"] = "unreachable"
        except Exception as e:
            cleanup["omlx_error"] = str(e)
            log("oMLX cleanup error: %s" % e)

        # ---- result.json + release lock ----------------------------------------
        result["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        result["duration_sec"] = round(time.time() - started, 1)
        try:
            job_dir.mkdir(parents=True, exist_ok=True)
            (job_dir / "result.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
            )
        except Exception as e:
            log("result.json write failed: %s" % e)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        except Exception:
            pass
        os.close(lock_fd)
        log("job %s end exit=%s duration=%.1fs" % (jobid, result.get("exit_code"), result.get("duration_sec", 0)))

    return result


def _mcp_host_port():
    m = re.match(r"^https?://([^/:]+)(?::(\d+))?", MCP_URL)
    if not m:
        return "127.0.0.1", 7878
    return m.group(1), int(m.group(2) or 7878)


def parse_args(argv):
    ap = argparse.ArgumentParser(description="Koharu manga translation job wrapper")
    ap.add_argument("paths", nargs="*", help="absolute paths of images / pdf / cbz / folders")
    ap.add_argument("--target", default=DEFAULT_TARGET, help="target language (default ko)")
    ap.add_argument("--export", default="png", choices=["png", "pdf", "cbz", "none"])
    ap.add_argument("--text-only", action="store_true", help="skip export")
    ap.add_argument("--timeout", type=float, default=1800.0, help="total budget seconds")
    ap.add_argument("--json", action="store_true", help="print the full result JSON")
    ap.add_argument("--job-id", default=None)
    return ap.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    export_format = "none" if args.text_only else args.export
    if not args.paths:
        print("입력 파일 경로가 필요합니다", file=sys.stderr)
        return EXIT_INPUT
    result = run_job(
        args.paths,
        target=args.target,
        export_format=export_format,
        text_only=args.text_only,
        timeout=args.timeout,
        jobid=args.job_id,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        if result.get("ok"):
            print(result.get("summary") or "완료")
            files = (result.get("export") or {}).get("files") or []
            for f in files:
                print("저장:", f)
        else:
            print("실패:", result.get("error"))
    return int(result.get("exit_code") or 0)


if __name__ == "__main__":
    sys.exit(main())
