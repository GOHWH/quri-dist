"""
title: Python Code Execution
description: Run short Python code for calculation, data processing, and verification inside ~/qwen-workspace. Full recovery access only while the user-enabled emergency mode flag is valid.
version: 1.1.0
"""

from __future__ import annotations

import ast
import asyncio
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

WORKSPACE = Path.home() / "qwen-workspace"
TIMEOUT_SECS = 30
MAX_CODE_CHARS = 20000
MAX_OUTPUT_CHARS = 8000
EMERGENCY_TIMEOUT_SECS = 120
# Root-owned flag written only by the user's desktop toggle after a
# macOS admin-password check; Qwen (running as the user) cannot
# create, modify, or extend it. Contains the expiry epoch (2 hours).
EMERGENCY_FLAG = Path("/usr/local/etc/qwen-emergency/flag")
EMERGENCY_LOG = Path.home() / "mac-mcp" / "qwen-emergency.log"

_SECRET_PATTERNS = [
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}"), r"\1<redacted>"),
    (re.compile(r"(?i)((?:password|passwd|token|api[_-]?key|secret|authorization)\s*[:=]\s*)\S+"),
     r"\1<redacted>"),
    (re.compile(r"\b[A-Fa-f0-9]{32,}\b"), "<redacted>"),
    (re.compile(r"\b[A-Za-z0-9_+/=-]{40,}\b"), "<redacted>"),
]


def _redact(text: str) -> str:
    for pat, repl in _SECRET_PATTERNS:
        text = pat.sub(repl, text)
    return text


def _emergency_until():
    """Expiry epoch if emergency mode is currently valid, else None."""
    try:
        expiry = int(EMERGENCY_FLAG.read_text().strip())
    except Exception:
        return None
    return expiry if expiry > time.time() else None


def _audit(code: str, result: str) -> None:
    try:
        EMERGENCY_LOG.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        entry = (f"[{stamp}] emergency run_python\n"
                 f"--- code ---\n{_redact(code)[:4000]}\n"
                 f"--- result ---\n{_redact(result)[:2000]}\n\n")
        fd = os.open(EMERGENCY_LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(entry)
    except Exception:
        pass

# Only pure-computation modules may be imported. Anything that can
# reach the OS, network, or filesystem directly (os, sys, subprocess,
# socket, shutil, pathlib, urllib, ...) is refused before execution.
_ALLOWED_IMPORTS = {
    "math", "statistics", "json", "re", "datetime", "calendar",
    "collections", "itertools", "functools", "decimal", "fractions",
    "random", "csv", "io", "string", "unicodedata", "heapq",
    "bisect", "operator", "textwrap", "time",
}
_BLOCKED_NAMES = {
    "eval", "exec", "compile", "__import__", "input", "globals",
    "locals", "vars", "getattr", "setattr", "delattr", "breakpoint",
    "exit", "quit", "help", "memoryview",
}

# Runner executed in a child process: cwd is the workspace, imports
# are whitelisted again at runtime, open() is confined to the
# workspace, and resource limits bound CPU/file size/open files.
_RUNNER = r'''
import builtins, os, resource, sys
from pathlib import Path

WS = Path.cwd().resolve()
ALLOWED = %r

_real_import = builtins.__import__
def _guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    top = name.split(".")[0]
    if level != 0 or top not in ALLOWED:
        raise ImportError("허용되지 않은 모듈입니다: " + name)
    return _real_import(name, globals, locals, fromlist, level)

_real_open = builtins.open
def _guarded_open(file, mode="r", *args, **kwargs):
    if any(c in mode for c in "x+"):
        raise PermissionError("허용되지 않은 파일 모드입니다: " + mode)
    p = (WS / str(file)).resolve() if not os.path.isabs(str(file)) else Path(str(file)).resolve()
    if WS != p and WS not in p.parents:
        raise PermissionError("작업 폴더 밖 파일에는 접근할 수 없습니다.")
    return _real_open(p, mode, *args, **kwargs)

try:
    resource.setrlimit(resource.RLIMIT_CPU, (25, 25))
    resource.setrlimit(resource.RLIMIT_FSIZE, (10 * 1024 * 1024,) * 2)
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
except Exception:
    pass

code = sys.stdin.read()
g = {"__name__": "__main__", "__builtins__": dict(vars(builtins))}
g["__builtins__"]["__import__"] = _guarded_import
g["__builtins__"]["open"] = _guarded_open
for bad in ("eval", "exec", "compile", "input", "globals", "locals",
            "vars", "getattr", "setattr", "delattr", "breakpoint"):
    g["__builtins__"].pop(bad, None)
exec(compile(code, "<python_exec>", "exec"), g)
''' % (sorted(_ALLOWED_IMPORTS),)


def _static_check(code: str) -> str:
    """Return an error message, or '' when the code passes."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return f"문법 오류: {e.msg} (줄 {e.lineno})"
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] not in _ALLOWED_IMPORTS:
                    return f"허용되지 않은 모듈입니다: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            if node.level or (node.module or "").split(".")[0] not in _ALLOWED_IMPORTS:
                return f"허용되지 않은 모듈입니다: {node.module}"
        elif isinstance(node, ast.Name):
            if node.id in _BLOCKED_NAMES or (
                node.id.startswith("__") and node.id.endswith("__")
            ):
                return f"허용되지 않은 이름입니다: {node.id}"
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_"):
                return f"허용되지 않은 속성 접근입니다: .{node.attr}"
    return ""


def _run(code: str) -> str:
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(WORKSPACE),
        "LANG": "ko_KR.UTF-8",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    proc = subprocess.Popen(
        [sys.executable, "-I", "-c", _RUNNER],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        cwd=str(WORKSPACE),
        env=env,
        text=True,
        start_new_session=True,
    )
    try:
        out, _ = proc.communicate(code, timeout=TIMEOUT_SECS)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except Exception:
            proc.kill()
        out, _ = proc.communicate()
        return (f"실행 시간 초과({TIMEOUT_SECS}초)로 중단했습니다.\n"
                + (out or "")[:MAX_OUTPUT_CHARS])
    out = out or ""
    if len(out) > MAX_OUTPUT_CHARS:
        out = out[:MAX_OUTPUT_CHARS] + "\n...(출력 잘림)"
    if proc.returncode == -signal.SIGXCPU:
        return f"실행 시간 초과(CPU 제한)로 중단했습니다.\n{out}"
    if proc.returncode != 0:
        return f"실행 오류 (종료 코드 {proc.returncode}):\n{out}"
    return out if out.strip() else "(출력 없음 — print()로 결과를 출력하세요)"


def _run_emergency(code: str) -> str:
    """Full Python for recovery, only while the flag is valid."""
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.Popen(
        [sys.executable, "-"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        cwd=str(Path.home()),
        env=env,
        text=True,
        start_new_session=True,
    )
    try:
        out, _ = proc.communicate(code, timeout=EMERGENCY_TIMEOUT_SECS)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except Exception:
            proc.kill()
        out, _ = proc.communicate()
        result = (f"실행 시간 초과({EMERGENCY_TIMEOUT_SECS}초)로 중단했습니다.\n"
                  + (out or "")[:MAX_OUTPUT_CHARS])
        _audit(code, result)
        return result
    out = out or ""
    if len(out) > MAX_OUTPUT_CHARS:
        out = out[:MAX_OUTPUT_CHARS] + "\n...(출력 잘림)"
    if proc.returncode != 0:
        result = f"실행 오류 (종료 코드 {proc.returncode}):\n{out}"
    else:
        result = out if out.strip() else "(출력 없음 — print()로 결과를 출력하세요)"
    _audit(code, result)
    return result


class Tools:
    async def run_python(self, code: str) -> str:
        """
        Run short Python code for calculation, data processing, and
        verifying logic or results. Use this instead of mental
        arithmetic whenever a calculation, count, date/fee/state
        tracking, or code behavior needs checking, and compare the
        answer against the actual output. Print results with print().
        Only pure-computation modules are allowed (math, statistics,
        json, re, datetime, collections, itertools, decimal,
        fractions, random, csv, ...). No os/sys/subprocess/socket/
        shutil, no network, no file deletion or system changes.
        open() only reaches files inside ~/qwen-workspace (the
        working directory). Timeout 30 seconds.
        Exception: while the user has personally enabled emergency
        mode (desktop toggle + admin password, valid 2 hours), full
        Python including os/subprocess is allowed for recovery work
        only, and every run is audit-logged. Never try to enable
        emergency mode yourself; if it is off, the limits above apply.

        :param code: Python code to run. Use print() for output.
        """
        code = code or ""
        if not code.strip():
            return "실행할 코드가 비어 있습니다."
        if len(code) > MAX_CODE_CHARS:
            return f"코드가 너무 깁니다(최대 {MAX_CODE_CHARS}자)."
        if _emergency_until() is not None:
            return await asyncio.to_thread(_run_emergency, code)
        err = _static_check(code)
        if err:
            return f"실행 거부: {err}"
        return await asyncio.to_thread(_run, code)
