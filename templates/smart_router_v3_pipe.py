"""
title: {{AI_NAME}} v3
description: Smart Router Pipe v3 — 일상·비전·번역·도구/원격 작업은 큐리(QURI), 코딩·알고리즘·복잡한 로직·디버깅은 글리머(Glimmer 1.5)가 직접 최종 응답. 글리머 sticky TTL 180초(재질문 재스왑 0회), 제목·태그 등 백그라운드 생성 요청은 스왑 금지, 과거 턴 이미지 sanitize, 오류 시 QURI 폴백. [USER-INTENT-LOCK] tail 은 라우터 점수화 전에 제거(코딩 다음 턴 오라우팅 방지), 대형 비GUI 프롬프트·compaction 요약 전에는 Holo2 선제 /unload. QURI 경로에서는 기존 도구 14개와 시스템 프롬프트를 그대로 사용한다. v3.1.3: 백그라운드 __task__(제목·태그)는 공유 GPU 락(.image-edit.lock) 점유 중이거나 로드된 모델이 없으면 스킵해 mflux 도중 QURI 자동 재로드를 막는다.
version: 3.1.3
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Any, AsyncGenerator, Optional

import fcntl
import httpx
from pydantic import BaseModel, Field

_SHARED_DIR = str(Path.home() / "owui_shared")
if _SHARED_DIR not in sys.path:
    sys.path.insert(0, _SHARED_DIR)

import model_switcher as ms  # noqa: E402

QURI_ID = ms.QURI_ID
GLIMMER_ID = ms.GLIMMER_ID
OMLX_BASE = ms.OMLX_BASE

# ---- v2 확정값 유지: 글리머 code 모드 (temp 0.25, reasoning_effort low, max_tokens 12288) ----
GLIMMER_TEMPERATURE = 0.25
GLIMMER_MAX_TOKENS = 12288
GLIMMER_REASONING_EFFORT = "low"
QURI_FALLBACK_TEMPERATURE = 0.4
QURI_FALLBACK_MAX_TOKENS = 6144

IMAGE_PLACEHOLDER = "[이전 이미지 생략됨]"
ROUTING_TAG = "[ROUTING DIRECTIVE - MANDATORY]"
ROUTING_DIRECTIVE_RE = re.compile(r"\n*\s*\[ROUTING DIRECTIVE - MANDATORY\].*$", re.DOTALL)

GLIMMER_SYSTEM_PROMPT = (
    "You are an expert software engineer and competitive programmer. "
    "Solve the user's request accurately and completely and reply in the user's language. "
    "Give directly usable code and clear reasoning. When code is requested, output the complete "
    "final code in a single fenced code block without truncation."
)

# ---- 백그라운드 작업(제목·태그·후속질문·검색쿼리 등) → 모델 스왑 절대 금지 ----
TASK_NAMES = frozenset({
    "title_generation",
    "tags_generation",
    "follow_up_generation",
    "query_generation",
    "emoji_generation",
    "image_prompt_generation",
    "autocomplete_generation",
    "moa_response_generation",
})


# ---- v3.1.3: 백그라운드 __task__(제목·태그) 스왑 폭탄 차단 ----
# mflux·영상·모델 전환이 공유 락(~/images/.image-edit.lock)을 잡고 있는 동안 __task__가
# oMLX를 호출하면 로드된 모델이 없어 QURI(22.41GB)가 자동 재로드될 수 있다.
# 진입부에서 non-blocking flock으로 확인해 잠겨 있으면 즉시 스킵하고, 로드된 모델이 없을 때도 스킵한다.
TASK_GPU_LOCK_PATH = os.path.expanduser("~/images/.image-edit.lock")


def _try_acquire_task_gpu_lock():
    """non-blocking flock(LOCK_EX|LOCK_NB). 잠겨 있으면 None을 즉시 반환."""
    try:
        os.makedirs(os.path.dirname(TASK_GPU_LOCK_PATH), exist_ok=True)
        fd = os.open(TASK_GPU_LOCK_PATH, os.O_CREAT | os.O_RDWR, 0o644)
    except Exception as e:
        ms.log("[router] task gpu lock open error: %r" % (e,))
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except BlockingIOError:
        try:
            os.close(fd)
        except Exception:
            pass
        return None
    except Exception as e:
        ms.log("[router] task gpu lock error: %r" % (e,))
        try:
            os.close(fd)
        except Exception:
            pass
        return None


def _release_task_gpu_lock(fd):
    if fd is None:
        return
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except Exception:
        pass
    try:
        os.close(fd)
    except Exception:
        pass

TASK_PROMPT_RE = re.compile(
    r"("
    r"###\s*Task:\s*Generate|"
    r"Generate a concise title summarizing|"
    r"Generate 1-3 broad tags|"
    r"Generate 3-5 useful messages|"
    r"Predict 3-5 useful messages|"
    r"Determine the necessity of generating search queries|"
    r"You are an autocompletion system|"
    r"Generate a detailed prompt for an? image generation task"
    r")",
    re.IGNORECASE | re.DOTALL,
)


# ---- v3.1 (2026-12-24): 스왑 방지 — [USER-INTENT-LOCK] 점수 제외 + Holo2 선제 /unload ----
# cua_image_window Filter(v1.5.4)가 마지막 메시지 tail 에 붙이는 블록(예:
#   "\n[USER-INTENT-LOCK] 최근 사용자 원문(요약·변형 금지, 이 문장을 기준으로 판단):\n- \"...\"\n- \"...\""
# 뒤에 [READ-ONLY-GUARD]/[NO-SEND-GUARD] 등 가드가 이어 붙는다). 라우터 점수화·GUI 판정 전에
# 이 tail 블록을 잘라낸다. 필터의 주입 자체는 건드리지 않는다.
INTENT_LOCK_TAG = "[USER-INTENT-LOCK]"
INTENT_LOCK_STRIP_RE = re.compile(r"\n*\[USER-INTENT-LOCK\][\s\S]*\Z")

# Holo2-4B-4bit 워커(127.0.0.1:8766) 선제 /unload 훅 — model_switcher.unload_holo2_best_effort 와 동일 패턴.
HOLO2_PREEMPT_TIMEOUT = float(os.environ.get("HOLO2_PREEMPT_TIMEOUT", "2.0"))
HOLO2_PREEMPT_TOKEN_THRESHOLD = int(os.environ.get("HOLO2_PREEMPT_TOKEN_THRESHOLD", "22000"))
# Open WebUI 0.14.0 context_compaction 요약 호출: metadata.task == "context_compaction" 이고
# 마지막 user 프롬프트는 utils/context_compaction.py DEFAULT_CONTEXT_COMPACTION_PROMPT 머리말로 시작한다.
COMPACTION_TASK_NAME = "context_compaction"
COMPACTION_PROMPT_RE = re.compile(
    r"###\s*Task:\s*\n\s*Summarize the conversation history that will be compacted out of the active chat context",
    re.IGNORECASE,
)

# GUI 턴 판정(마지막 user 발화 기준): GUI 턴에서는 find_ui_coord 연속 호출 속도를 지키기 위해
# 22K 초과여도 Holo2 를 선제 언로드하지 않는다.
GUI_TURN_RE = re.compile(
    r"(?i)("
    r"\bgui\b|\bui\b|\bcua\b|"
    r"화면|스크린샷|스샷|캡처|클릭|좌표|마우스|커서|키보드|타이핑|입력창|버튼|아이콘|"
    r"윈도우|원격\s*(데스크톱|제어|접속)|크롬\s*원격|\bcrd\b|"
    r"find_ui_coord|get_window_state|get_desktop_state|list_windows|list_apps|get_screen_size|"
    r"type_text|press_key|hotkey|"
    r"창\s*(목록|상태|제목|닫|열|전환|이동|최대|최소|클릭|찾|크기)|앱\s*창|"
    r"(?<![가-힣])창(?![가-힣])|"
    r"\bdock\b|독\s*(아이콘|바)|작업\s*표시줄|시작\s*메뉴|트레이|탐색기"
    r")"
)


def strip_intent_lock(text: str) -> str:
    """cua_image_window 필터가 tail 에 붙인 [USER-INTENT-LOCK] 블록을 제거한 사용자 원문."""
    if not text or INTENT_LOCK_TAG not in text:
        return text or ""
    return INTENT_LOCK_STRIP_RE.sub("", text).strip()


def is_gui_turn(text: str) -> bool:
    return bool(GUI_TURN_RE.search(text or ""))


def is_compaction_summary_prompt(text: str) -> bool:
    return bool(COMPACTION_PROMPT_RE.search(text or ""))


# Open WebUI 0.14.0 은 툴 결과에 스크린샷이 있으면 합성 user 메시지
# ('Here are the images from the tool results above...' + image_url) 를 messages 끝에 붙인다.
# 그 합성 메시지를 '사람의 마지막 발화'로 오인하면 GUI 턴인데도 비GUI 로 판정돼 Holo2 를 잘못 언로드한다.
TOOL_IMAGE_USER_RE = re.compile(r"^\s*Here are the images from the tool results above", re.IGNORECASE)


def human_user_text(messages: Any) -> str:
    """사람이 실제로 친 마지막 user 발화 텍스트([USER-INTENT-LOCK] 제거).
    툴 결과 이미지 flatten 합성 user 메시지는 건너뛴다."""
    if not isinstance(messages, list):
        return ""
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if not isinstance(m, dict) or m.get("role") != "user":
            continue
        t = strip_intent_lock(extract_text(m).strip())
        if not t:
            continue
        if TOOL_IMAGE_USER_RE.match(t) and has_image(m):
            continue
        return t
    return ""


def estimate_prompt_tokens(body: dict) -> int:
    """oMLX 프롬프트 토큰 추정치(문자 기반 휴리스틱, 실측 캘리브레이션 2026-12-24).
    - 메시지 텍스트(한국어·혼합 문서): 0.53 tok/char
      (시스템 9,472자≈4,754tok, Step2 파일 31.5K자≈16.5Ktok 실측 기준)
    - 도구 스펙 JSON(영문): 0.27 tok/char
    - 이미지 파트: 1장 1,000 tok
    """
    msgs = body.get("messages") if isinstance(body, dict) else None
    text_chars = 0
    images = 0
    for m in msgs or []:
        if not isinstance(m, dict):
            continue
        c = m.get("content")
        if isinstance(c, str):
            text_chars += len(c)
        elif isinstance(c, list):
            for part in c:
                if isinstance(part, str):
                    text_chars += len(part)
                elif isinstance(part, dict):
                    if part.get("type") in ("image_url", "image", "input_image") or part.get("image_url"):
                        images += 1
                    else:
                        t = part.get("text")
                        if isinstance(t, str):
                            text_chars += len(t)
        elif c is not None:
            text_chars += len(str(c))
        for tc in (m.get("tool_calls") or []):
            if isinstance(tc, dict):
                fn = tc.get("function") or {}
                text_chars += len(str(fn.get("name") or "")) + len(str(fn.get("arguments") or ""))
    tools = body.get("tools") if isinstance(body, dict) else None
    tools_chars = len(json.dumps(tools, ensure_ascii=False)) if tools else 0
    return int(text_chars * 0.53 + tools_chars * 0.27 + images * 1000)


def holo2_preempt_reason(
    body: dict,
    *,
    last_user_text: str = "",
    task_name: Optional[str] = None,
) -> Optional[str]:
    """Holo2 선제 /unload 판정. 해당 없으면 None.
    ① Open WebUI context_compaction 요약 내부 태스크 (metadata.task 또는 요약 프롬프트 패턴)
    ② 추정 프롬프트 토큰 > 22,000 AND 비GUI 턴 (GUI 턴은 find_ui_coord 연속 호출 속도 보호)
    """
    est = estimate_prompt_tokens(body)
    if (task_name and str(task_name) == COMPACTION_TASK_NAME) or is_compaction_summary_prompt(last_user_text):
        return "preempt:compaction:est%d" % est
    if est > HOLO2_PREEMPT_TOKEN_THRESHOLD and not is_gui_turn(last_user_text):
        return "preempt:highctx:est%d:nongui" % est
    return None

# ---- 도구/실행/원격·GUI 의도 → 큐리(+기존 도구 14개)로 라우팅 ----
ACTION_TOOL_RE = re.compile(
    r"("
    r"실행해|실행해줘|돌려줘|저장해|저장해줘|적용해|적용해줘|반영해|"
    r"파일\s*(열어|읽어|만들어|지워|삭제|저장|보여)|"
    r"터미널|셸\s*(명령|코드|실행)|run_shell|launchctl|"
    r"스크린샷|화면\s*(봐|보여|클릭|캡처|읽어)|클릭해|입력해|열어줘|꺼줘|틀어줘|"
    r"이미지\s*(생성|그려|만들|편집|수정)|사진\s*(그려|만들|편집|수정)|그려줘|영상\s*(만들|생성)|"
    r"기억해|메모해|일정\s*(잡|추가|등록)|리마인드|알람\s*(맞춰|설정|켜)|"
    r"메일\s*(보내|읽어|확인)|슬랙|노션|드라이브|캘린더|"
    r"원격\s*(데스크톱|접속|제어)|크롬\s*원격|윈도우\s*(원격|화면|MCP|마우스|키보드)|"
    r"powershell|GUI\s*(조작|제어)|"
    r"날씨|환율|미세먼지|"
    r"번역해|요약해|검색해"
    r")",
    re.IGNORECASE,
)

# ---- glimmer_router 필터와 동일한 휴리스틱 (일상/짧은 제어는 빠른 통과) ----
FAST_PASS_PATTERNS = [
    re.compile(
        r"^(안녕|고마워|잘\s*자|날씨|몇\s*시|번역해|요약해|열어줘|꺼줘|틀어줘|볼륨|밝기|스크린샷|"
        r"사진\s*보여줘|계산해\s*줘|검색해\s*줘|찾아줘|알람|타이머)",
        re.IGNORECASE,
    ),
]

STRONG_SIGNALS = [
    re.compile(r"(?i)\b(stdin|stdout)\b"),
    re.compile(r"(?i)\bclass\s+Solution\b|\bdef\s+[A-Za-z_]\w*\s*\(|#include\s*<|public\s+class\s+\w+"),
    re.compile(r"(10\^[4-9]|[1-9]e[4-9]|10\s*\*\*\s*[4-9]|998244353|1000000007)"),
    re.compile(r"(?i)(Constraints|Input\s+Format|Output\s+Format|Sample\s+Input|Example\s+1\s*:)"),
    re.compile(r"(Traceback\s+\(most\s+recent\s+call\s+last\)|AssertionError|Segmentation\s+fault)"),
    re.compile(
        r"(시간\s*복잡도|공간\s*복잡도|동적\s*계획법|세그먼트\s*트리|이분\s*탐색|비트마스크|최단\s*경로|"
        r"알고리즘\s*문제|분할\s*정복|백트래킹|우선순위\s*큐|유니온\s*파인드|최소\s*신장\s*트리|"
        r"위상\s*정렬|투\s*포인터|슬라이딩\s*윈도우)"
    ),
    re.compile(
        r"(?i)\b(백준|boj|프로그래머스|programmers|leetcode|리트코드|코드포스|codeforces|atcoder|앳코더|livecodebench)\b"
    ),
    re.compile(
        r"(?i)(코드|코딩|프로그램|스크립트|함수|알고리즘)\s*(를|을|로|이|가)?\s*"
        r"(작성|짜|짜줘|짜\s*줘|구현|풀어|풀어줘|고쳐|고쳐줘|수정|수정해|리팩터|리팩토링|만들어)"
    ),
    re.compile(
        r"(?i)\b(write|create|implement|fix|debug|refactor|optimi[sz]e|solve)\b.{0,40}"
        r"\b(code|function|program|script|algorithm|solution|bug)\b"
    ),
]

MEDIUM_SIGNALS = [
    re.compile(r"```[\w]*\n", re.IGNORECASE),
    re.compile(
        r"(?i)\b(algorithm|dynamic\s+programming|dp|graph|tree|bfs|dfs|dijkstra|segment\s+tree|fenwick|"
        r"union[\s-]find|dsu|greedy|binary\s+search|modulo|permutation|subarray|subsequence|combinatorics|"
        r"asyncio|deadlock|race\s+condition|refactor)\b"
    ),
    re.compile(
        r"(최솟값|최댓값|경우의\s*수|부분\s*배열|부분\s*수열|그래프|트리|버그\s*수정|에러\s*해결|오류\s*해결|"
        r"리팩터링|코드\s*작성|파이썬\s*코드|파이썬\s*스크립트|알고리즘|코딩\s*테스트)"
    ),
    re.compile(
        r"(?i)(write\s+a\s+(complete\s+)?(python|c\+\+|js|ts|rust|go|java)\s+(solution|program|script)|"
        r"fix\s+this\s+(bug|code|error))"
    ),
    re.compile(r"(버그|에러|오류|예외).{0,10}(수정|고쳐|해결|잡아|원인)"),
]

QURI_PASSTHROUGH_KEYS = (
    "tools",
    "tool_choice",
    "temperature",
    "max_tokens",
    "top_p",
    "top_k",
    "min_p",
    "repetition_penalty",
    "repetition_context_size",
    "presence_penalty",
    "frequency_penalty",
    "no_repeat_ngram_size",
    "stop",
    "seed",
    "response_format",
    "logit_bias",
    "stream_options",
    "chat_template_kwargs",
    "enable_thinking",
    "thinking_budget",
    "reasoning_effort",
)


# ---------------------------------------------------------------- 메시지 유틸
def has_image(msg: Any) -> bool:
    if not isinstance(msg, dict):
        return False
    content = msg.get("content")
    if isinstance(content, list):
        for part in content:
            if isinstance(part, dict) and part.get("type") in ("image_url", "image", "input_image"):
                return True
            if isinstance(part, dict) and part.get("image_url"):
                return True
    return False


def extract_text(msg: Any) -> str:
    if not isinstance(msg, dict):
        return ""
    content = msg.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for part in content:
            if isinstance(part, str):
                out.append(part)
            elif isinstance(part, dict) and part.get("type") == "text":
                out.append(str(part.get("text") or ""))
        return "\n".join(out)
    return "" if content is None else str(content)


def score_prompt(text: str) -> int:
    stripped = (text or "").strip()
    if not stripped:
        return 0
    if len(stripped) < 40 and any(p.search(stripped) for p in FAST_PASS_PATTERNS):
        return 0
    score = 0
    for pat in STRONG_SIGNALS:
        if pat.search(stripped):
            score += 2
    for pat in MEDIUM_SIGNALS:
        if pat.search(stripped):
            score += 1
    if len(stripped) >= 600 and (
        "def " in stripped or "input" in stripped.lower() or "return" in stripped.lower()
    ):
        score += 1
    return score


def is_task_prompt(task_name: Optional[str], text: str) -> bool:
    if task_name and str(task_name) in TASK_NAMES:
        return True
    return bool(TASK_PROMPT_RE.search(text or ""))


# ---- Open WebUI 0.14가 매 요청에 끼워 넣는 '숨은 도구'(첨부 지식/스킬/기억 매니페스트) 구분 ----
# session_id가 있는 실제 UI 요청에서는 process_chat_payload가 숨은 function_call(hidden=True) + tool 결과를
# messages 끝에 덧붙인다. 이걸 실제 도구 연속 턴(tool role)으로 오인해 QURI로 고정되면 안 된다.
HIDDEN_MANIFEST_PREFIXES = (
    "<attached_knowledge>",
    "<available_skills>",
    "<available_memories>",
    "<memories",
    "<memory",
    "<skill",
)


def hidden_call_ids_from_metadata(metadata: Any) -> set:
    ids: set = set()
    if isinstance(metadata, dict):
        for it in metadata.get("initial_output") or []:
            if isinstance(it, dict) and it.get("hidden") is True:
                cid = it.get("call_id") or it.get("id")
                if cid:
                    ids.add(str(cid))
    return ids


def _looks_hidden_manifest(text: str) -> bool:
    t = (text or "").strip().lower()
    return any(t.startswith(p) for p in HIDDEN_MANIFEST_PREFIXES)


def last_user_index(messages: Any) -> Optional[int]:
    if not isinstance(messages, list):
        return None
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if isinstance(m, dict) and m.get("role") == "user":
            return i
    return None


def is_real_tool_continuation(messages: Any, hidden_call_ids: Optional[set] = None) -> bool:
    """마지막 user 메시지 뒤에 '숨은 매니페스트'가 아닌 실제 도구 호출/결과가 있으면 True."""
    hidden = {str(x) for x in (hidden_call_ids or set())}
    idx = last_user_index(messages)
    if idx is None:
        return False
    tail = [m for m in messages[idx + 1:] if isinstance(m, dict)]
    tool_by_id: dict = {}
    for m in tail:
        if m.get("role") == "tool":
            tool_by_id[str(m.get("tool_call_id") or "")] = extract_text(m)

    def _hidden_call(tc: dict) -> bool:
        cid = str(tc.get("id") or "")
        if cid and cid in hidden:
            return True
        content = tool_by_id.get(cid)
        if content is not None and _looks_hidden_manifest(content):
            return True
        return False

    for m in tail:
        role = m.get("role")
        if role == "tool":
            tcid = str(m.get("tool_call_id") or "")
            if tcid and tcid in hidden:
                continue
            if _looks_hidden_manifest(extract_text(m)):
                continue
            return True
        if role == "assistant":
            tcs = m.get("tool_calls") or []
            if tcs:
                if all(_hidden_call(tc) for tc in tcs):
                    continue
                return True
    return False


def select_target_safe(
    messages: Any,
    *,
    loaded_models: Optional[list[str]] = None,
    is_task: bool = False,
    task_name: Optional[str] = None,
    threshold: int = 2,
    hidden_call_ids: Optional[set] = None,
) -> dict:
    """결정론적 라우팅 (0.1ms). 반환: {'target','reason','score'}"""
    loaded = list(loaded_models or [])
    loaded_chat = [m for m in loaded if m in (QURI_ID, GLIMMER_ID)]
    if is_task:
        if loaded_chat:
            return {"target": loaded_chat[0], "reason": "task_no_swap_loaded", "score": 0, "task": task_name}
        return {"target": QURI_ID, "reason": "task_no_swap_default_quri", "score": 0, "task": task_name}
    if not isinstance(messages, list) or not messages:
        return {"target": QURI_ID, "reason": "empty", "score": 0}
    uidx = last_user_index(messages)
    if uidx is None:
        last = messages[-1] if isinstance(messages[-1], dict) else {}
        role = last.get("role")
        if role == "tool":
            return {"target": QURI_ID, "reason": "tool_continuation", "score": 0}
        return {"target": QURI_ID, "reason": "non_user_role:%s" % role, "score": 0}
    if is_real_tool_continuation(messages, hidden_call_ids):
        # 실제 도구 결과 연속 턴: 도구를 낸 모델(QURI)의 턴을 이어간다
        return {"target": QURI_ID, "reason": "tool_continuation", "score": 0}
    last = messages[uidx]
    # v3.1: 필터가 tail 에 붙인 [USER-INTENT-LOCK](직전 user 원문 인용 포함)은 점수화 전에 제거
    text = strip_intent_lock(extract_text(last).strip())
    low = text.lower()
    if low.startswith("/glimmer"):
        return {"target": GLIMMER_ID, "reason": "override", "score": 0}
    if low.startswith("/quri"):
        return {"target": QURI_ID, "reason": "override", "score": 0}
    if has_image(last):
        # 글리머는 text-only(비전 없음) — 현재 턴 이미지는 무조건 QURI
        return {"target": QURI_ID, "reason": "vision_current_turn", "score": 0}
    if (task_name and str(task_name) == COMPACTION_TASK_NAME) or is_compaction_summary_prompt(text):
        # v3.1: Open WebUI context_compaction 요약 호출은 항상 QURI.
        # 기본 요약 프롬프트의 '... constraints.' 가 STRONG_SIGNALS('Constraints')에 걸려
        # GLIMMER 로 오라우팅되는 것과, [USER-INTENT-LOCK] 인용문에 있던 action 키워드가
        # 제거되며 라우팅이 흔들리는 것을 함께 막는다.
        return {"target": QURI_ID, "reason": "compaction_summary", "score": 0}
    if ACTION_TOOL_RE.search(text):
        return {"target": QURI_ID, "reason": "action_intent", "score": 0}
    score = score_prompt(text)
    if score >= int(threshold):
        return {"target": GLIMMER_ID, "reason": "coding_heuristic", "score": score}
    return {"target": QURI_ID, "reason": "default", "score": score}


# ---------------------------------------------------------------- Glimmer용 메시지 sanitize
def sanitize_messages_for_glimmer(messages: Any, *, include_system: bool = True,
                                   hidden_call_ids: Optional[set] = None) -> list[dict]:
    """과거 턴 이미지/base64를 텍스트 placeholder로 완전 제거하고,
    QURI 전용 시스템 프롬프트·glimmer_router 지시문·도구 호출 흔적을 정리해 text-only 글리머가 크래시하지 않게 한다.
    """
    hidden = {str(x) for x in (hidden_call_ids or set())}
    cleaned: list[dict] = []
    if include_system:
        cleaned.append({"role": "system", "content": GLIMMER_SYSTEM_PROMPT})
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        role = m.get("role") or "user"
        if role == "system":
            continue  # 큐리 전용 시스템 프롬프트 교체
        if role == "tool":
            continue  # 글리머 경로에는 도구 루프가 없다
        if role == "assistant" and m.get("tool_calls"):
            tcs = m.get("tool_calls") or []
            if hidden and all(str(tc.get("id")) in hidden for tc in tcs):
                continue  # Open WebUI 숨은 매니페스트 쌍은 통째로 제거
        content = m.get("content")
        if isinstance(content, list):
            parts = []
            for p in content:
                if isinstance(p, str):
                    parts.append(p)
                elif isinstance(p, dict):
                    t = p.get("type")
                    if t == "text":
                        parts.append(str(p.get("text") or ""))
                    elif t in ("image_url", "image", "input_image") or p.get("image_url"):
                        parts.append(IMAGE_PLACEHOLDER)
                    elif isinstance(p.get("text"), str):
                        parts.append(p["text"])
            text = "\n".join(x for x in parts if x)
        elif isinstance(content, str):
            text = content
        else:
            text = "" if content is None else str(content)
        text = ROUTING_DIRECTIVE_RE.sub("", text).strip()
        if role == "user" and text.lower().startswith("/glimmer"):
            text = text[len("/glimmer"):].lstrip(" :\n")
        if role == "assistant":
            if not text:
                if m.get("tool_calls"):
                    text = "[이전 도구 호출 생략됨]"
                else:
                    continue
            role = "assistant"
        elif role != "user":
            role = "user"
        cleaned.append({"role": role, "content": text})
    if not any(x["role"] == "user" for x in cleaned):
        cleaned.append({"role": "user", "content": ""})
    return cleaned


def sanitize_messages_for_task(messages: Any, *, glimmer: bool = False,
                               hidden_call_ids: Optional[set] = None) -> list[dict]:
    """제목·태그 생성 등 백그라운드 작업용: 시스템 프롬프트를 걷어낸 순수 대화 텍스트만."""
    if glimmer:
        base = sanitize_messages_for_glimmer(messages, include_system=True, hidden_call_ids=hidden_call_ids)
        return base
    out: list[dict] = []
    for m in messages or []:
        if not isinstance(m, dict) or m.get("role") == "system":
            continue
        text = extract_text(m)
        if not text.strip():
            continue
        role = m.get("role") if m.get("role") in ("user", "assistant") else "user"
        out.append({"role": role, "content": text})
    if not out:
        out = [{"role": "user", "content": ""}]
    return out


# ---------------------------------------------------------------- oMLX 요청 페이로드
def build_glimmer_payload(messages: Any, *, stream: bool = True, hidden_call_ids: Optional[set] = None) -> dict:
    return {
        "model": GLIMMER_ID,
        "messages": sanitize_messages_for_glimmer(messages, hidden_call_ids=hidden_call_ids),
        "temperature": GLIMMER_TEMPERATURE,
        "max_tokens": GLIMMER_MAX_TOKENS,
        "reasoning_effort": GLIMMER_REASONING_EFFORT,
        "stream": bool(stream),
    }


def _strip_quri_override(messages: list) -> list:
    msgs = []
    for m in messages or []:
        msgs.append(m)
    if msgs and isinstance(msgs[-1], dict) and msgs[-1].get("role") == "user":
        c = msgs[-1].get("content")
        if isinstance(c, str) and c.strip().lower().startswith("/quri"):
            nm = dict(msgs[-1])
            nm["content"] = c.strip()[len("/quri"):].lstrip(" :\n")
            msgs[-1] = nm
    return msgs


def build_quri_payload(body: dict, *, stream: bool = True) -> dict:
    """QURI 경로: 시스템 프롬프트·도구 14개·파라미터를 그대로 oMLX로 패스스루."""
    messages = _strip_quri_override(body.get("messages") or [])
    payload: dict = {"model": QURI_ID, "messages": messages, "stream": bool(stream)}
    for k in QURI_PASSTHROUGH_KEYS:
        v = body.get(k)
        if v is not None:
            payload[k] = v
    if payload.get("tools") in ([], None):
        payload.pop("tools", None)
        if payload.get("tool_choice") == "none":
            payload.pop("tool_choice", None)
    if not stream:
        payload.pop("stream_options", None)
    if payload.get("max_tokens") is None:
        payload["max_tokens"] = QURI_FALLBACK_MAX_TOKENS
    if payload.get("temperature") is None:
        payload["temperature"] = QURI_FALLBACK_TEMPERATURE
    return payload


def build_task_payload(messages: Any, target: str, body: dict, *, stream: bool = False,
                       hidden_call_ids: Optional[set] = None) -> dict:
    payload: dict = {
        "model": target,
        "messages": sanitize_messages_for_task(messages, glimmer=(target == GLIMMER_ID), hidden_call_ids=hidden_call_ids),
        "stream": bool(stream),
        "temperature": body.get("temperature") if body.get("temperature") is not None else (
            QURI_FALLBACK_TEMPERATURE if target == QURI_ID else GLIMMER_TEMPERATURE),
        "max_tokens": body.get("max_tokens") if body.get("max_tokens") is not None else 1000,
    }
    return payload


# ---------------------------------------------------------------- oMLX 호출 (단위 테스트에서 monkeypatch 가능)
async def omlx_stream(payload: dict, *, read_timeout: float = 600.0) -> AsyncGenerator[dict, None]:
    timeout = httpx.Timeout(connect=10.0, read=read_timeout, write=60.0, pool=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("POST", "%s/v1/chat/completions" % OMLX_BASE, json=payload) as resp:
            if resp.status_code >= 400:
                body = (await resp.aread()).decode("utf-8", "replace")[:400]
                raise RuntimeError("oMLX HTTP %s: %s" % (resp.status_code, body))
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data_s = line[5:].strip()
                if not data_s:
                    continue
                if data_s == "[DONE]":
                    break
                try:
                    obj = json.loads(data_s)
                except Exception:
                    continue
                if isinstance(obj, dict):
                    yield obj


async def omlx_complete(payload: dict, *, read_timeout: float = 600.0) -> dict:
    timeout = httpx.Timeout(connect=10.0, read=read_timeout, write=60.0, pool=10.0)
    payload = {**payload, "stream": False}
    async with httpx.AsyncClient(timeout=timeout) as client:
        r = await client.post("%s/v1/chat/completions" % OMLX_BASE, json=payload)
        if r.status_code >= 400:
            raise RuntimeError("oMLX HTTP %s: %s" % (r.status_code, r.text[:400]))
        data = r.json()
        return data if isinstance(data, dict) else {}


def content_from_completion(data: dict) -> str:
    try:
        msg = (data["choices"][0].get("message") or {})
        content = (msg.get("content") or "").strip()
        if content:
            return content
        return (msg.get("reasoning_content") or "").strip()
    except Exception:
        return ""


def _chunk(model_label: str, delta: Optional[dict] = None, *, finish_reason: Optional[str] = None,
           chunk_id: Optional[str] = None, created: Optional[int] = None) -> dict:
    return {
        "id": chunk_id or ("chatcmpl-" + uuid.uuid4().hex[:24]),
        "object": "chat.completion.chunk",
        "created": created if created is not None else int(time.time()),
        "model": model_label,
        "choices": [{"index": 0, "delta": delta or {}, "finish_reason": finish_reason}],
    }


class Pipe:
    class Valves(BaseModel):
        enabled: bool = Field(default=True, description="v3 라우터 활성화")
        dry_run: bool = Field(default=False, description="True면 스왑·추론 없이 라우팅 결정만 반환")
        sticky_ttl_sec: int = Field(default=180, ge=30, le=1800, description="Glimmer sticky 유휴 TTL(초)")
        score_threshold: int = Field(default=2, ge=1, le=20, description="코딩 휴리스틱 점수 임계치")
        debug_status: bool = Field(default=False, description="상태 메시지 상세 출력")

    def __init__(self):
        self.valves = self.Valves()

    # ---- 공통
    async def _emit(self, emitter, description: str, done: bool = False) -> None:
        if not emitter:
            return
        try:
            await emitter({"type": "status", "data": {"description": description, "done": done}})
        except Exception:
            pass

    async def pipe(
        self,
        body: dict,
        __task__: Optional[str] = None,
        __event_emitter__=None,
        __metadata__: Optional[dict] = None,
        __user__: Optional[dict] = None,
        __request__=None,
        __chat_id__: Optional[str] = None,
    ):
        if not isinstance(body, dict):
            return ""
        messages = body.get("messages") or []
        hidden_call_ids = hidden_call_ids_from_metadata(__metadata__)
        uidx = last_user_index(messages)
        last = messages[uidx] if uidx is not None else (messages[-1] if messages else {})
        raw_text = extract_text(last).strip() if isinstance(last, dict) else ""
        text = strip_intent_lock(raw_text)
        human_text = human_user_text(messages)  # 툴 이미지 flatten user 메시지를 건너뛴 사람 발화(Holo2 선제 판정용)
        task_name = str(__task__) if __task__ else None
        is_task = is_task_prompt(task_name, text)
        stream = bool(body.get("stream", True))
        model_label = body.get("model") or "smart_router_v3"
        dry = bool(getattr(self.valves, "dry_run", False)) or ms.is_dry_run()

        try:
            ms.ensure_watchdog_started()
        except Exception:
            pass

        loaded = await ms.get_loaded_safe()
        decision = select_target_safe(
            messages,
            loaded_models=loaded,
            is_task=is_task,
            task_name=task_name,
            threshold=int(getattr(self.valves, "score_threshold", 2) or 2),
            hidden_call_ids=hidden_call_ids,
        )
        target = decision["target"]
        reason = decision["reason"]
        score = decision.get("score", 0)

        if dry:
            loaded_tags = [ms.short_name(m) for m in loaded]
            tgt_tag = ms.short_name(target)
            out = (
                "[v3 DRY-RUN] target=%s reason=%s score=%s task=%s hidden=%d loaded=%s"
                % (tgt_tag, reason, score, task_name, len(hidden_call_ids), loaded_tags)
            )
            ms.log("[router] DRY-RUN %s" % out)
            if stream:
                cid = "chatcmpl-" + uuid.uuid4().hex[:24]
                created = int(time.time())

                async def _dry_gen():
                    yield _chunk(model_label, {"content": out}, chunk_id=cid, created=created)
                return _dry_gen()
            return out

        if not getattr(self.valves, "enabled", True):
            ms.log("[router] disabled->QURI passthrough")
            if stream:
                return self._quri_stream(body, model_label, __event_emitter__, "disabled")
            return await self._quri_once(body, model_label, __event_emitter__, "disabled")

        if is_task:
            ms.log("[router] task target=%s task=%s reason=%s (no swap)" % (ms.short_name(target), task_name, reason))
            return await self._run_task(body, messages, target, stream, model_label, __event_emitter__, task_name, hidden_call_ids)

        # v3.1: Holo2 선제 /unload 훅 — oMLX 호출 직전, best-effort(2.0s)로 1회.
        #   ① Open WebUI context_compaction 요약 요청  ② 추정 프롬프트 > 22,000 & 비GUI 턴
        preempt_reason = None
        try:
            preempt_reason = holo2_preempt_reason(body, last_user_text=human_text, task_name=task_name)
        except Exception as e:
            ms.log("[router] holo2 preempt check error: %r" % (e,))
        if preempt_reason:
            ok = False
            try:
                ok = await ms.unload_holo2_best_effort(timeout=HOLO2_PREEMPT_TIMEOUT, reason=preempt_reason)
            except Exception as e:
                ms.log("[router] holo2 preempt error: %r" % (e,))
            ms.log("[router] holo2 preempt unload=%s reason=%s est=%d" % (
                bool(ok), preempt_reason, estimate_prompt_tokens(body)))

        if target == GLIMMER_ID:
            ms.log("[router] target=GLIMMER reason=%s score=%s stream=%s hidden=%d" % (reason, score, stream, len(hidden_call_ids)))
            if stream:
                return self._glimmer_stream(body, messages, model_label, __event_emitter__, reason, hidden_call_ids)
            return await self._glimmer_once(body, messages, model_label, __event_emitter__, reason, hidden_call_ids)

        ms.log("[router] target=QURI reason=%s score=%s stream=%s hidden=%d" % (reason, score, stream, len(hidden_call_ids)))
        if stream:
            return self._quri_stream(body, model_label, __event_emitter__, reason)
        return await self._quri_once(body, model_label, __event_emitter__, reason)

    # ---- Glimmer 직접 최종 응답 (sticky TTL 180초)
    async def _glimmer_stream(self, body, messages, model_label, emitter, reason, hidden_call_ids=None) -> AsyncGenerator[dict, None]:
        t0 = time.time()
        handle = None
        emitted = False
        cid = "chatcmpl-" + uuid.uuid4().hex[:24]
        created = int(time.time())
        try:
            handle = await ms.acquire_and_ensure(
                GLIMMER_ID, emitter=emitter, ttl_sec=int(self.valves.sticky_ttl_sec), source="router:glimmer")
            payload = build_glimmer_payload(messages, stream=True, hidden_call_ids=hidden_call_ids)
            async for obj in omlx_stream(payload, read_timeout=600.0):
                ch = (obj.get("choices") or [{}])[0] if isinstance(obj, dict) else {}
                delta = ch.get("delta") or {}
                out_delta = {}
                if delta.get("reasoning_content"):
                    out_delta["reasoning_content"] = delta["reasoning_content"]
                if delta.get("content"):
                    out_delta["content"] = delta["content"]
                if out_delta:
                    emitted = True
                    yield _chunk(model_label, out_delta, chunk_id=cid, created=created)
            ms.touch_sticky_state(GLIMMER_ID)
            ms.log("[router] glimmer done swap=%s reason=%s total=%.1fs" % (
                bool(handle.get("swapped")), reason, time.time() - t0))
            await self._emit(emitter, "Glimmer 응답 완료 (sticky %d초)" % int(self.valves.sticky_ttl_sec), done=True)
        except Exception as e:
            ms.log("[router] glimmer error: %r" % (e,))
            if handle is not None:
                ms.release_switch(handle)
                handle = None
            if not emitted:
                ms.log("[router] fallback -> QURI (reason=glimmer_error)")
                await self._emit(emitter, "Glimmer 오류 — Quri로 폴백합니다.")
                async for ch in self._quri_stream_core(body, model_label, emitter, "glimmer_fallback"):
                    yield ch
            else:
                yield _chunk(model_label, {"content": "\n\n[오류: %s]" % e}, finish_reason="stop",
                             chunk_id=cid, created=created)
        finally:
            if handle is not None:
                ms.release_switch(handle)

    async def _glimmer_once(self, body, messages, model_label, emitter, reason, hidden_call_ids=None) -> str:
        handle = None
        try:
            handle = await ms.acquire_and_ensure(
                GLIMMER_ID, emitter=emitter, ttl_sec=int(self.valves.sticky_ttl_sec), source="router:glimmer")
            payload = build_glimmer_payload(messages, stream=False, hidden_call_ids=hidden_call_ids)
            data = await omlx_complete(payload, read_timeout=600.0)
            ms.touch_sticky_state(GLIMMER_ID)
            ms.log("[router] glimmer once swap=%s reason=%s" % (bool(handle.get("swapped")), reason))
            return content_from_completion(data)
        except Exception as e:
            ms.log("[router] glimmer once error: %r" % (e,))
            if handle is not None:
                ms.release_switch(handle)
                handle = None
            ms.log("[router] fallback -> QURI once (glimmer_error)")
            return await self._quri_once(body, model_label, emitter, "glimmer_fallback")
        finally:
            if handle is not None:
                ms.release_switch(handle)

    # ---- QURI 경로 (기존 큐리 모델·도구 14개 그대로)
    def _quri_stream(self, body, model_label, emitter, reason) -> AsyncGenerator[dict, None]:
        return self._quri_stream_core(body, model_label, emitter, reason)

    async def _quri_stream_core(self, body, model_label, emitter, reason) -> AsyncGenerator[dict, None]:
        t0 = time.time()
        handle = None
        try:
            await self._emit(emitter, "Quri 준비 중...")
            handle = await ms.acquire_and_ensure(
                QURI_ID, emitter=emitter, ttl_sec=int(self.valves.sticky_ttl_sec), source="router:quri")
            payload = build_quri_payload(body, stream=True)
            async for obj in omlx_stream(payload, read_timeout=600.0):
                obj["model"] = model_label
                yield obj
            ms.touch_sticky_state(QURI_ID)
            ms.log("[router] quri done swap=%s reason=%s total=%.1fs" % (
                bool(handle.get("swapped")), reason, time.time() - t0))
            await self._emit(emitter, "Quri 응답 완료", done=True)
        except Exception as e:
            ms.log("[router] quri error: %r" % (e,))
            yield _chunk(model_label, {"content": "Quri 호출 오류: %s" % e}, finish_reason="stop")
        finally:
            if handle is not None:
                ms.release_switch(handle)

    async def _quri_once(self, body, model_label, emitter, reason) -> str:
        handle = None
        try:
            handle = await ms.acquire_and_ensure(
                QURI_ID, emitter=emitter, ttl_sec=int(self.valves.sticky_ttl_sec), source="router:quri")
            payload = build_quri_payload(body, stream=False)
            data = await omlx_complete(payload, read_timeout=600.0)
            ms.touch_sticky_state(QURI_ID)
            ms.log("[router] quri once swap=%s reason=%s" % (bool(handle.get("swapped")), reason))
            return content_from_completion(data)
        except Exception as e:
            ms.log("[router] quri once error: %r" % (e,))
            return "Quri 호출 오류: %s" % e
        finally:
            if handle is not None:
                ms.release_switch(handle)

    # ---- 백그라운드 작업 (제목·태그 등): 스왑 절대 금지
    async def _run_task(self, body, messages, target, stream, model_label, emitter, task_name, hidden_call_ids=None) -> Any:
        if target not in (QURI_ID, GLIMMER_ID):
            target = QURI_ID

        # v3.1.3: mflux·영상·모델 전환이 공유 락을 잡고 있으면 즉시 스킵(스왑 폭탄 차단)
        task_lock_fd = _try_acquire_task_gpu_lock()
        if task_lock_fd is None:
            ms.log("[router] task skipped: image-edit gpu lock busy (task=%s)" % task_name)
            if stream:
                cid = "chatcmpl-" + uuid.uuid4().hex[:24]
                created = int(time.time())

                async def _skip_gen_lock():
                    yield _chunk(model_label, {"content": ""}, finish_reason="stop",
                                 chunk_id=cid, created=created)

                return _skip_gen_lock()
            return ""

        # v3.1.3: 로드된 모델이 없으면 oMLX가 QURI를 자동 재로드하므로 스킵
        try:
            loaded_now = await ms.get_loaded_safe()
        except Exception:
            loaded_now = []
        if not loaded_now:
            _release_task_gpu_lock(task_lock_fd)
            ms.log("[router] task skipped: no loaded model (task=%s)" % task_name)
            if stream:
                cid = "chatcmpl-" + uuid.uuid4().hex[:24]
                created = int(time.time())

                async def _skip_gen_empty():
                    yield _chunk(model_label, {"content": ""}, finish_reason="stop",
                                 chunk_id=cid, created=created)

                return _skip_gen_empty()
            return ""

        payload = build_task_payload(messages, target, body, stream=stream, hidden_call_ids=hidden_call_ids)
        if stream:
            cid = "chatcmpl-" + uuid.uuid4().hex[:24]
            created = int(time.time())

            async def _task_gen():
                try:
                    async for obj in omlx_stream(payload, read_timeout=300.0):
                        obj["model"] = model_label
                        yield obj
                except Exception as e:
                    ms.log("[router] task stream error: %r" % (e,))
                    yield _chunk(model_label, {"content": ""}, finish_reason="stop", chunk_id=cid, created=created)
                finally:
                    _release_task_gpu_lock(task_lock_fd)
            return _task_gen()
        try:
            data = await omlx_complete(payload, read_timeout=300.0)
            return content_from_completion(data)
        except Exception as e:
            ms.log("[router] task error: %r" % (e,))
            return ""
        finally:
            _release_task_gpu_lock(task_lock_fd)
