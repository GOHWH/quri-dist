"""
title: Mac Status
description: Read-only Mac mini status: disk, memory, swap, oMLX model, image jobs, uptime, panic records.
version: 1.0.0
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
import urllib.request
from datetime import datetime
from pathlib import Path

STATUS_URL = os.environ.get("QURI_STATUS_URL", "http://127.0.0.1:{{STATUS_PORT}}/api/status")
PANIC_DIR = Path("/Library/Logs/DiagnosticReports")
# Same root-owned flag path read by the python_exec tool (expiry epoch).
EMERGENCY_FLAG = Path("/usr/local/etc/qwen-emergency/flag")


def _status_api() -> dict:
    try:
        with urllib.request.urlopen(STATUS_URL, timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return {}


def _boot_time() -> str:
    try:
        out = subprocess.run(
            ["sysctl", "-n", "kern.boottime"],
            capture_output=True, text=True, timeout=5,
        ).stdout
        # "{ sec = 1797..., usec = ... } Sun Dec 20 ..."
        sec = int(out.split("sec =")[1].split(",")[0])
        boot = datetime.fromtimestamp(sec)
        up = datetime.now() - boot
        days, rem = divmod(int(up.total_seconds()), 86400)
        hours, rem = divmod(rem, 3600)
        mins = rem // 60
        span = (f"{days}일 " if days else "") + f"{hours}시간 {mins}분"
        return f"마지막 재시작 {boot:%Y-%m-%d %H:%M}, 업타임 {span}"
    except Exception:
        return "업타임 확인 불가"


def _panics() -> str:
    try:
        files = sorted(PANIC_DIR.glob("*.panic"),
                       key=lambda p: p.stat().st_mtime)
    except Exception:
        return "패닉 기록 확인 불가"
    if not files:
        return "패닉 기록 없음"
    latest = datetime.fromtimestamp(files[-1].stat().st_mtime)
    return f"패닉 기록 {len(files)}건, 최근 {latest:%Y-%m-%d %H:%M}"




def _disabled_tools() -> str:
    try:
        import sqlite3 as _sq
        uri = f"file:{Path.home()}/.open-webui/webui.db?mode=ro"
        with _sq.connect(uri, uri=True, timeout=2.0) as _c:
            rows = _c.execute("SELECT id, is_active FROM tool ORDER BY id").fetchall()
        off = [tid for tid, act in rows if act != 1]
        if not off:
            return f"도구 상태: 전체 {len(rows)}개 활성"
        return f"도구 상태: 꺼진 도구 {len(off)}개 ({', '.join(off)}) — ~/qwen-workspace/recover_tools.sh 실행 필요"
    except Exception:
        return "도구 상태: 확인 불가"


def _emergency_mode() -> str:
    """Read-only: whether python_exec's user-enabled emergency mode flag is valid."""
    try:
        expiry = int(EMERGENCY_FLAG.read_text().strip())
    except FileNotFoundError:
        return "python_exec 비상 모드: OFF"
    except Exception:
        return "python_exec 비상 모드: 확인 불가"
    return "python_exec 비상 모드: ON" if expiry > time.time() else "python_exec 비상 모드: OFF"


def _collect() -> str:
    d = _status_api()
    lines = []
    if d:
        s = d.get("system") or {}
        o = d.get("omlx") or {}
        jobs = d.get("jobs") or {}
        lines.append(
            f"디스크 여유 {s.get('disk_free_gb')}GB / {s.get('disk_total_gb')}GB")
        lines.append(f"메모리 사용 약 {s.get('mem_used_gb')}GB / 32GB")
        lines.append(f"스왑: {s.get('swap')}")
        if o.get("server_up"):
            lines.append(
                "oMLX 서버 동작 중, 채팅 모델 "
                + ("로드됨" if o.get("loaded") else "내려가 있음")
                + f" (RSS {o.get('rss_gb')}GB)")
        else:
            lines.append("oMLX 서버 응답 없음")
        running = []
        for kind, label in (("edit", "이미지 수정"), ("generate", "이미지 생성")):
            for j in jobs.get(kind) or []:
                running.append(f"{label} 진행 중")
        lines.append("이미지 작업: " + (", ".join(running) if running else "없음"))
    else:
        lines.append("상태 페이지 API 응답 없음 (디스크·메모리·모델 상태 확인 불가)")
    lines.append(_boot_time())
    lines.append(_panics())
    lines.append(_disabled_tools())
    lines.append(_emergency_mode())
    return "\n".join(lines)


class Tools:
    async def get_mac_status(self) -> str:
        """
        Read-only Mac mini status: free disk, memory use, swap,
        whether the oMLX chat model is loaded, whether an image
        job is running, uptime/last restart, and panic record
        count with the latest date. Use this when the user asks
        about the Mac's state, or to check resources before heavy
        work. It changes nothing.
        """
        return await asyncio.to_thread(_collect)
