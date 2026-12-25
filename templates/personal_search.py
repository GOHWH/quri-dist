"""
title: 개인 파일·메모 통합 검색
description: 맥 안 개인 문서·메모(~/qwen-workspace, ~/Documents, ~/Desktop, ~/Downloads)를 파일명과 내용으로 한 번에 검색합니다. 자격증명·토큰·브라우저 데이터·.open-webui 등 차단 경로는 제외합니다. 접근 권한(TCC)이 없어 막히는 폴더는 루트별 서브프로세스 타임아웃으로 건너뛰고 그 사실을 결과에 표시합니다.
version: 1.1.0
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOTS = ["qwen-workspace", "Documents", "Desktop", "Downloads"]
# 루트별 서브프로세스 타임아웃(초). TCC 권한이 없는 폴더는 open/scandir에서
# 무기한 블록되므로, 같은 프로세스 안의 시간 체크로는 끊을 수 없다.
# 루트마다 자식 프로세스로 격리해 부모가 강제 종료한다.
ROOT_TIMEOUTS = {
    "qwen-workspace": 15.0,
    "Downloads": 10.0,
    "Documents": 3.0,
    "Desktop": 3.0,
}
BLOCK_DIRS = {
    ".open-webui", ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".git",
    "node_modules", "__pycache__", ".venv", "venv", "site-packages",
    "Library", "Applications", ".Trash", ".cache",
}
BLOCK_FILE_HINTS = (
    "token", "credential", "secret", "password", "passwd", ".env",
    "id_rsa", "id_ed25519", ".pem", ".key", ".p12", "keychain",
    "cookie", "login data", "webui.db",
)
TEXT_EXTS = {
    ".md", ".txt", ".py", ".sh", ".json", ".yaml", ".yml", ".toml",
    ".csv", ".log", ".html", ".xml", ".ini", ".cfg", ".command",
}
MAX_FILE_BYTES = 2_000_000
MAX_WALK = 30000


def _blocked(path: Path) -> bool:
    parts = {p.lower() for p in path.parts}
    if parts & {d.lower() for d in BLOCK_DIRS}:
        return True
    name = path.name.lower()
    return any(h in name for h in BLOCK_FILE_HINTS)


def _search_root(root_name: str, terms: list[str]) -> dict:
    """한 루트만 검색한다. 자식 프로세스 안에서 실행되는 것을 전제로 한다.

    TCC로 블록될 수 있는 모든 파일시스템 접근은 이 함수 안에만 둔다.
    """
    home = Path.home()
    root = home / root_name
    walked = 0
    hits: list[dict] = []
    if not root.is_dir():
        return {"root": root_name, "walked": 0, "hits": []}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in dirnames
            if d.lower() not in {b.lower() for b in BLOCK_DIRS}
            and not d.startswith(".")
        ]
        for fn in filenames:
            walked += 1
            if walked > MAX_WALK:
                return {"root": root_name, "walked": walked, "hits": hits}
            p = Path(dirpath) / fn
            if _blocked(p):
                continue
            low_name = fn.lower()
            name_score = sum(10 for t in terms if t in low_name)
            snippet = ""
            content_score = 0
            if p.suffix.lower() in TEXT_EXTS:
                try:
                    if p.stat().st_size <= MAX_FILE_BYTES:
                        text = p.read_text(encoding="utf-8", errors="ignore")
                        low = text.lower()
                        for t in terms:
                            if t in low:
                                content_score += 3
                                if not snippet:
                                    for line in text.splitlines():
                                        if t in line.lower():
                                            snippet = re.sub(
                                                r"[A-Za-z0-9_\-]{32,}",
                                                "[마스킹]",
                                                line.strip(),
                                            )[:160]
                                            break
                except OSError:
                    pass
            score = name_score + content_score
            if score > 0:
                try:
                    mtime = p.stat().st_mtime
                except OSError:
                    mtime = 0.0
                hits.append(
                    {
                        "score": score,
                        "mtime": mtime,
                        "path": str(p),
                        "snippet": snippet,
                    }
                )
    return {"root": root_name, "walked": walked, "hits": hits}


def _worker_main() -> None:
    """자식 프로세스 진입점: argv = [root_name, query], stdout에 JSON 한 줄."""
    root_name = sys.argv[1]
    query = sys.argv[2] if len(sys.argv) > 2 else ""
    terms = [t.lower() for t in query.split() if t.strip()]
    result = _search_root(root_name, terms)
    sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _run_root(root_name: str, query: str) -> tuple[dict | None, bool]:
    """루트 하나를 자식 프로세스로 실행한다. (결과, 타임아웃 여부) 반환."""
    # Open WebUI는 도구 코드를 임시 파일로 로드해 __file__이 /tmp를 가리킨다.
    # 자식 프로세스가 이 모듈을 다시 import할 수 있게 실제 위치로 폴백한다.
    here_path = Path(__file__).resolve().parent
    if not (here_path / "personal_search.py").exists():
        here_path = Path.home() / "owui_shared"
    here = str(here_path)
    env = dict(os.environ)
    env["PYTHONPATH"] = here + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "from personal_search import _worker_main; _worker_main()",
            root_name,
            query,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        env=env,
        start_new_session=True,
    )
    try:
        out, _ = proc.communicate(timeout=ROOT_TIMEOUTS.get(root_name, 5.0))
    except subprocess.TimeoutExpired:
        # TCC 블록은 SIGTERM으로 안 풀릴 수 있어 프로세스 그룹째 SIGKILL.
        try:
            os.killpg(proc.pid, 9)
        except (ProcessLookupError, PermissionError):
            proc.kill()
        try:
            proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        return None, True
    try:
        return json.loads(out.strip().splitlines()[-1]), False
    except (ValueError, IndexError):
        return None, True


def _search(query: str, max_results: int) -> str:
    terms = [t.lower() for t in query.split() if t.strip()]
    if not terms:
        return "검색어가 비어 있습니다."
    home = Path.home()

    # 루트들을 병렬로 띄워 전체 대기 시간을 가장 긴 타임아웃 수준으로 묶는다.
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=len(ROOTS)) as pool:
        futures = {r: pool.submit(_run_root, r, query) for r in ROOTS}
        results = {r: f.result() for r, f in futures.items()}

    walked = 0
    hits: list[dict] = []
    skipped: list[str] = []
    for root_name in ROOTS:
        result, timed_out = results[root_name]
        if timed_out or result is None:
            skipped.append(root_name)
            continue
        walked += result.get("walked", 0)
        hits.extend(result.get("hits", []))

    skip_note = ""
    if skipped:
        skip_note = (
            "\n⚠ "
            + ", ".join("~/" + r for r in skipped)
            + " 폴더는 macOS 접근 권한 대기로 건너뛰었습니다. "
            "맥 화면에 권한 팝업이 떠 있으면 허용해달라고 사용자에게 "
            "반드시 알려라. 허용 후에는 같은 검색을 다시 하면 그 폴더도 "
            "검색된다."
        )

    if not hits:
        return (
            f"'{query}' 검색 결과 없음 (파일 {walked}개 확인, "
            f"대상: {', '.join('~/' + r for r in ROOTS)})" + skip_note
        )
    hits.sort(key=lambda h: (h["score"], h["mtime"]), reverse=True)
    lines = [
        f"'{query}' 검색 결과 {len(hits)}건 중 상위 {min(max_results, len(hits))}건:"
    ]
    for h in hits[:max_results]:
        mtime = h["mtime"]
        when = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d") if mtime else "?"
        try:
            rel = "~/" + str(Path(h["path"]).relative_to(home))
        except ValueError:
            rel = h["path"]
        line = f"- {rel} (수정 {when})"
        if h.get("snippet"):
            line += f"\n  └ {h['snippet']}"
        lines.append(line)
    return "\n".join(lines) + skip_note


class Tools:
    async def search_personal_files(
        self,
        query: str,
        max_results: int = 15,
        __event_emitter__=None,
    ) -> str:
        """
        Search the user's personal documents and memos on this Mac (~/qwen-workspace, ~/Documents, ~/Desktop, ~/Downloads, including shared-memo.md) by file name and text content in one call.
        USE FOR: '그때 그 파일 어디 있지', '공유 메모에서 ~ 찾아줘', '내 문서에서 ~ 검색해줘', finding a memo, note, script, or document the user saved on the Mac.
        Returns matching paths with modification dates and a one-line snippet. Credential/token/browser/.open-webui paths are always excluded. Folders blocked by macOS privacy permissions are skipped with a note in the result instead of hanging. Use this FIRST for personal file/memo lookup instead of shell find/grep or GUI browsing.
        :param query: Search keywords (space-separated terms are matched individually).
        :param max_results: Maximum number of results to return (default 15).
        """
        return await asyncio.to_thread(
            _search, query, max(1, min(int(max_results), 50))
        )
