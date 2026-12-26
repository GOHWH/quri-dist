"""
title: {{AI_NAME}}
description: Smart Router Pipe v3 — 일상·비전·번역·도구/원격 작업은 큐리(QURI), 코딩·알고리즘·복잡한 로직·디버깅은 글리머(Glimmer 1.5)가 직접 최종 응답. 글리머 sticky TTL 180초(재질문 재스왑 0회), 제목·태그 등 백그라운드 생성 요청은 스왑 금지, 과거 턴 이미지 sanitize, 오류 시 QURI 폴백. [USER-INTENT-LOCK] tail 은 라우터 점수화 전에 제거(코딩 다음 턴 오라우팅 방지), 대형 비GUI 프롬프트·compaction 요약 전에는 Holo2 선제 /unload. QURI 경로에서는 기존 도구 14개와 시스템 프롬프트를 그대로 사용한다. v3.1.3: 백그라운드 __task__(제목·태그)는 공유 GPU 락(.image-edit.lock) 점유 중이거나 로드된 모델이 없으면 스킵해 mflux 도중 QURI 자동 재로드를 막는다. v3.1.4: Open WebUI <attached_files> 메타데이터(UUID 포함)를 라우팅 점수화 전에 제거하고, 영상 첨부·"영상이 이어지게 만들어줘" 같은 영상 작업은 QURI로 보낸다. v3.2.0: 수학·논리 퍼즐·과학/통계·계약 충돌 분석·시스템 설계/트러블슈팅·다중 제약 최적화(score_deep_reasoning, math_routing 기본 True)도 Glimmer로 보낸다. Glimmer 응답은 thinking_budget(추론 상한)을 싣고, SSE 래퍼로 finish_reason(length 포함)을 그대로 전달하며, content가 없으면 300초 중단/폴백 또는 EMPTY_NOTICE로 안내한다. Glimmer temperature 1.0, max_tokens 상한 6144(thinking 4096 + 답변 2048). v3.2.1: QURI 경로도 max_tokens에 맞춰 thinking_budget을 동적으로 줄이고 답변 몫을 예약한다. v3.2.2: 영문 수학 문장제 신호(probability·percent·ratio 등, 강한 질문/숫자 2개 이상과 결합 시)도 Glimmer로 보낸다. v3.2.3: 3차 벤치(370/480, 잘림 58) 후 QURI thinking만 v3.2.1 규칙으로 롤백(reserve=min(max(max_tokens//4,128),1024), budget=min(4096,max_tokens-reserve), budget<384이면 OFF, 답 먼저 지시 제거), 영문 수학 신호는 유지. max_tokens 자체는 늘리지 않는다. v3.2.4: Glimmer 답변 예약 축소(reserve=max(32,max_tokens//4), budget=min(4096,max_tokens-reserve), 128=생각96+답32·512=생각384, 큰 상한은 기존 4096 유지)로 작은 max_tokens 수학 문항의 thinking 몫을 늘린다. QURI 경로·영문 수학 신호 무변경. v3.2.5: Glimmer 작은 구간(max_tokens<=128) 답변 예약 16으로 축소(128=생각112+답16), 그 외 구간은 기존 reserve=max(32,max_tokens//4) 유지(512=생각384). QURI 경로·영문 수학 신호 무변경. v3.2.6: Glimmer 작은 구간 답변 예약 24로 조정(128=생각104+답24), 그 외 구간 기존 공식 유지. v3.2.7: Glimmer 작은 구간 답변 예약 20으로 조정(128=생각108+답20), 그 외 구간 기존 공식 유지. v3.2.8: Glimmer 작은 구간 답변 예약 32로 복원(128=생각96+답32), 그 외 구간 기존 공식 유지. v3.2.10: v3.2.9 한중일 객관식 Glimmer 라우팅(cjk_mc_heuristic) 롤백 — 한중일 객관식도 기존 경로(QURI) 유지. 프록시의 max_tokens/has_tools 전달은 유지.
version: 3.2.10
"""

from __future__ import annotations

from contextlib import aclosing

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
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

_SHARED_DIR = str(Path.home() / "owui_shared")
if _SHARED_DIR not in sys.path:
    sys.path.insert(0, _SHARED_DIR)

import model_switcher as ms  # noqa: E402

QURI_ID = ms.QURI_ID
GLIMMER_ID = ms.GLIMMER_ID
OMLX_BASE = ms.OMLX_BASE

# ---- v3.2: 글리머 code/추론 모드 (temp 1.0 — 사용자 지시, reasoning_effort low, max_tokens 6144) ----
GLIMMER_TEMPERATURE = 1.0                   # 이번에는 유지, 별도 A/B
GLIMMER_REASONING_EFFORT = "low"
GLIMMER_MAX_TOKENS_CAP = 6144                # 사용자 확정(2026-12-26): Q84/Q85 실측 최대 5,719 tok → 6144
GLIMMER_DEFAULT_MAX_TOKENS = 6144            # 요청에 max_tokens가 없을 때
GLIMMER_THINKING_BUDGET = 4096               # 약 214초 지점에서 thinking 종료 강제
GLIMMER_ANSWER_RESERVE_MIN = 32              # v3.2.8: 작은 구간(max_tokens<=128) 답변 예약 (128=생각96+답32)
GLIMMER_ANSWER_RESERVE_SMALL_MAX = 128       # v3.2.8: 이 이하만 reserve=32, 초과 구간은 기존 max(32, max_tokens//4)
GLIMMER_NO_CONTENT_DEADLINE = 300.0          # 이 시간까지 content 0이면 중단 후 폴백
GLIMMER_FALLBACK_LATEST = 360.0              # 이보다 늦으면 폴백하지 않고 안내만
FALLBACK_MAX_TOKENS = 4096
FALLBACK_THINKING_BUDGET = 1024
# 숫자를 넣지 않습니다(채점기가 답으로 오인하지 않게).
EMPTY_NOTICE = "추론이 길어져 최종 답변을 만들지 못했습니다. 질문을 나누어 다시 요청해 주세요."
QURI_FALLBACK_TEMPERATURE = 0.4
QURI_FALLBACK_MAX_TOKENS = 6144
# v3.2.3: QURI thinking은 v3.2.1 규칙으로 롤백(2차 벤치 379/480·잘림 20이 3차 분할 방식보다 나았음).
# reserve=min(max(max_tokens//4,128),1024), budget=min(4096,max_tokens-reserve), budget<384이면 OFF.
QURI_THINKING_BUDGET_CAP = 4096
QURI_THINKING_MIN_BUDGET = 384

IMAGE_PLACEHOLDER = "[이전 이미지 생략됨]"
ROUTING_TAG = "[ROUTING DIRECTIVE - MANDATORY]"
ROUTING_DIRECTIVE_RE = re.compile(r"\n*\s*\[ROUTING DIRECTIVE - MANDATORY\].*$", re.DOTALL)

GLIMMER_SYSTEM_PROMPT = (
    "You are an expert software engineer and competitive programmer. "
    "Solve the user's request accurately and completely and reply in the user's language. "
    "Give directly usable code and clear reasoning. When code is requested, output the complete "
    "final code in a single fenced code block without truncation."
)

# v3.2: 코딩이 아닌 깊은 추론(수학·논리·과학·통계·계약 분석·시스템 설계·다중 제약 최적화)용 시스템 프롬프트.
# 기존 GLIMMER_MATH_PROMPT 자리를 넓힌 범용 추론 프롬프트로 대체한다(코딩은 위 GLIMMER_SYSTEM_PROMPT 그대로).
GLIMMER_REASONING_PROMPT = (
    "You are a careful solver of mathematics, logic puzzles, science, statistics, contracts and analytical questions, "
    "system design and troubleshooting, and constrained planning/optimization problems. Reply in the user's language. "
    "Keep your reasoning focused: list the given conditions and constraints, check each one, and once you reach a result, "
    "verify it once and stop. For constraint or optimization problems, compare the candidates explicitly before choosing. "
    "Always finish with a visible answer outside your reasoning: a brief justification, "
    "then the final result on its own last line. Follow any output format the user requests."
)
GLIMMER_MATH_PROMPT = GLIMMER_REASONING_PROMPT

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

# Open WebUI가 첨부 파일 메타데이터를 사용자 메시지 앞에 붙인다. 파일 UUID의 일부
# (예: ...-7e47-...)가 과학적 표기법으로 오인되지 않도록, 라우팅 판정용 텍스트에서는
# 이 블록 전체를 제거한다. 실제 QURI 페이로드의 첨부 정보는 건드리지 않는다.
ATTACHED_FILES_RE = re.compile(
    r"<attached_files\b[^>]*>.*?</attached_files\s*>|<attached_files\b[^>]*/>",
    re.IGNORECASE | re.DOTALL,
)
VIDEO_ATTACHMENT_RE = re.compile(
    r"content_type\s*=\s*[\"']video/|\.(?:mp4|mov|m4v|webm|mkv|avi)(?:[\"']|\?|#|$)",
    re.IGNORECASE,
)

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


def strip_attached_files(text: str) -> str:
    """라우팅 판정용으로 Open WebUI <attached_files> 메타데이터 블록만 제거한다."""
    if not text or "<attached_files" not in text.lower():
        return text or ""
    return ATTACHED_FILES_RE.sub("", text).strip()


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
        t = strip_attached_files(strip_intent_lock(extract_text(m).strip()))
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
    r"이미지\s*(생성|그려|만들|편집|수정)|사진\s*(그려|만들|편집|수정)|그려줘|"
    r"영상\s*(만들|생성|편집|수정|연장)|영상(?:이|을|를)?\s*(이어지게|이어서)|이\s*영상\s*(이어지게|이어서|연장)|"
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
    re.compile(r"(?<![A-Za-z0-9_-])(?:10\^[4-9]|[1-9]e[4-9]|10\s*\*\*\s*[4-9]|998244353|1000000007)(?![A-Za-z0-9_-])"),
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


def has_video(msg: Any) -> bool:
    """현재 턴에 영상 첨부가 있는지 본다. 본문에 mp4라고 쓴 것만으로는 True가 아니다."""
    if not isinstance(msg, dict):
        return False
    raw_text = extract_text(msg)
    for block in ATTACHED_FILES_RE.findall(raw_text):
        if VIDEO_ATTACHMENT_RE.search(block):
            return True

    def _metadata_has_video(value: Any) -> bool:
        if isinstance(value, dict):
            content_type = str(value.get("content_type") or value.get("mime_type") or "")
            if content_type.lower().startswith("video/"):
                return True
            if str(value.get("type") or "").lower() in ("video", "video_url", "input_video"):
                return True
            for key in ("name", "filename", "url", "path"):
                candidate = value.get(key)
                if isinstance(candidate, str) and VIDEO_ATTACHMENT_RE.search(candidate):
                    return True
            return any(_metadata_has_video(v) for v in value.values())
        if isinstance(value, list):
            return any(_metadata_has_video(v) for v in value)
        return False

    if _metadata_has_video(msg.get("files")):
        return True
    content = msg.get("content")
    if isinstance(content, list):
        return any(
            isinstance(part, dict)
            and (
                str(part.get("type") or "").lower() in ("video", "video_url", "input_video")
                or bool(part.get("video_url"))
                or _metadata_has_video(part.get("file"))
            )
            for part in content
        )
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
    stripped = strip_attached_files((text or "").strip())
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


# ---------------------------------------------------------------- v3.2: 깊은 추론 감지
# 코딩(coding_heuristic)은 기존 그대로 두고, 그 아래 score_deep_reasoning 이 2점 이상이면
# reason="math_heuristic" 으로 Glimmer 에 넘긴다. 일상·날씨·뉴스·단순 추천·요약/번역/교정·
# 메일 작성은 DEEP_VETO 로 즉시 0점(ACTION_TOOL_RE 는 그보다 먼저 QURI 로 보낸다).
DEEP_VETO = [
    re.compile(r"(요약|번역|교정|첨삭|윤문|다듬어)\s*(해|좀|해\s*줘|해\s*주|해라)|(요약|번역|교정)\s*좀"),
    re.compile(r"(?i)\b(summari[sz]e|proofread|rewrite|paraphrase)\b|"
               r"\btranslate\s+(this|the\s+following|into|to\s+(korean|english))\b"),
    re.compile(r"(날씨|기온|강수|우산|미세먼지|초미세먼지|황사|"
               r"비\s*(가\s*)?올|눈\s*(이\s*)?올|"
               r"뉴스|속보|헤드라인|"
               r"주가|주식|코인|비트코인|환율|시세|배당|펀드|적금|예금|"
               r"맛집|식당|메뉴\s*(?:추천|뭐|골라)|뭐\s*먹|뭐\s*먹을까|"
               r"이메일|메일\s*(써|작성|보내))", re.IGNORECASE),
]
MATH_ASK_STRONG = re.compile(
    r"(?i)(구하(시오|여라|라|세요|기)|(?<!연)구해|얼마(인가|일까|야|예요|인지)?|"
    r"몇\s*(개|가지|번|명|쌍)|"
    r"계산(하|해)|값(?:은|을|이)?\s*(?:구하|구해|알려|얼마|뭐)|풀어\s*(줘|봐|보|라)|"
    r"(?:나올|뽑을|뽑힐|고를|이길|질|터질|걸릴)\s*확률|확률(?:을|은|이)?\s*(?:구하|계산)|"
    r"\b(find|compute|calculate|determine|evaluate|solve|how\s+many|what\s+is)\b)"
)
MATH_ASK_WEAK = re.compile(r"(은|는|인가)\s*\?\s*$")
MATH_OBJECT_HARD = re.compile(
    r"(?i)(경우의\s*수|기댓값|분산|표준\s*편차|\b정수(?!기)\b|자연수|약수|배수|소인수|"
    r"(?:나눈|나누었을\s*때|으로\s*나눈)\s*나머지|나머지\s*정리|합동식|수열|급수|"
    r"다항식|방정식|부등식|미분|적분|극한|행렬|벡터|내접|외접|순열|조합|확률\s*분포|조건부\s*확률|확률변수|"
    r"최대공약수|최소공배수|삼각함수|도함수|정적분|부정적분|피타고라스|연립\s*방정식|"
    r"\b(probability\s+distribution|integers?|primes?|divisors?|remainder|sequence|series|polynomial|equation|"
    r"inequality|integral|derivative|matrix|expected\s+value|permutations?|combinations?|modulo)\b)"
)
MATH_OBJECT_SOFT = re.compile(
    r"(?i)(확률|넓이|부피|삼각형|사각형|원의|평균\s*(?:점수|값|속도|수명|시간)|"
    r"\b(triangle|circle|area|volume)\b)"
)
# v3.2.2: 영문 수학 문장제(MathQA류) 신호. 단어 하나만으로는 점수를 주지 않고,
# 강한 질문(solve/calculate 등)이나 숫자 2개 이상과 함께일 때만 core에 1점을 더한다.
MATH_OBJECT_EN = re.compile(
    r"(?i)\b(math(?:ematics)?\s+problem|probability|probabilities|percent|percentage|ratio|ratios|fraction|fractions|"
    r"average|averages|speed|distance|integers?|equations?|discount|profit|loss|interest|"
    r"mixture|sum|difference|product|quotient|perimeter|circumference|radius|diameter|"
    r"angle|angles|parallel|perpendicular|median|mode|variance|deviation|"
    r"divisible|logarithm|consecutive|rate|how\s+far|how\s+long|how\s+much|train|trains|balls?|coins?|dice|die)\b"
)
MATH_ASK_EN_STRONG = re.compile(
    r"(?i)\b(solve|calculate|compute|find|determine|evaluate|how\s+many|how\s+much|how\s+far)\b"
)
MATH_NOTATION = re.compile(
    r"(\\(frac|sum|int|sqrt|binom|prod|lim|leq|geq|equiv|pmod)\b|[∑∫√≤≥≠∏∠△≡]|"
    r"\$[^$\n]{1,200}[=^_<>+][^$\n]{0,200}\$|\b[a-zA-Z]\s*\^\s*\{?\d|\bf\s*\(\s*[a-z0-9]\s*\)|"
    r"\b\d+\s*!|\b[a-z]\s*[+\-*/]\s*[a-z0-9]+\s*=|\b\d+[a-zA-Z]\s*[+\-*/]\s*\d|\d+\s*[*×÷]\s*\d+|\d+\s*\^\s*\{?\d)"
)
PROOF = re.compile(r"(?i)(증명(하시오|하여라|해\s*(줘|보|라)?)|\bprove\s+that\b|\bshow\s+that\b.{0,80}[=<>≤≥])")
LOGIC_CUES = [
    re.compile(p) for p in (
        r"(?i)(참말|진실만|\btruth[- ]?teller|\bknights?\b)",
        r"(?i)(거짓말|거짓만|\bliars?\b|\bknaves?\b)",
        r"(?i)(진술|명제|\bstatements?\b)",
        r"(?i)(모순|필요충분|반드시\s*참|\bmust\s+be\s+true\b)",
        r"(?i)(하나만\s*(?:참|거짓)|(?:참|거짓)(?:이다|이라고)|정확히\s*(?:하나|한\s*명)|적어도\s*(?:하나|한\s*명))",
    )
]
# 1) 논리 퍼즐·제약 조건(자리 배치·순서·스케줄)
LOGIC_PUZZLE_STRONG = re.compile(
    r"(?i)(논리\s*(?:퍼즐|문제|추리)|퍼즐|스도쿠|복면산|제약\s*조건|조건(?:을|이)?\s*(?:모두\s*)?(?:만족|충족)|"
    r"(?:가능한|모든)\s*(?:경우|순서|배치|배열|조합|스케줄|배정)|(?:자리|좌석|원탁|테이블)\s*(?:배치|배정)|"
    r"줄\s*세우|순서(?:를|로|대로)\s*(?:정하|나열|배열|매기|정렬|세우)|"
    r"\b(logic\s+puzzle|seating\s+arrangement|scheduling\s+problem)\b)"
)
ORDER_WORDS = [re.compile(p) for p in (
    r"먼저", r"앞서", r"뒤에", r"옆(?:에|이|은|을|의)\s*(?:앉|서|아니|아님|않)", r"나란히", r"인접",
    r"떨어져\s*(?:앉|서)", r"첫째|첫\s*번째|맨\s*앞", r"마지막|맨\s*뒤", r"바로\s*(?:앞|뒤|옆)",
    r"(?:보다|가)\s*(?:나이|키|몸무게|점수|시간|거리)?\s*(?:가|이|은|는)?\s*(?:많|적|크|작|높|낮|빠르|느리|어리|늦|길|짧|무겁|가볍)",
    r"앞(?:에|에서)|뒤(?:에|에서)", r"맨\s*(?:어리|어린|많|큰)",
)]
LOGIC_FRAME = re.compile(r"(?:가능한|모두|어떤|어떻게|누가|경우|순서|배치|배정|정할|나열|세우|겹치지|조건|제약|앉)")
# 2) 과학·물리·화학·통계 계산/분석
SCI_OBJECT = re.compile(
    r"(?i)(물리학?\s*(?:문제|법칙|량|계산)|물리\s*문제|속력|가속도|자유\s*낙하|운동량|마찰력|중력\s*가속도|"
    r"포물선\s*운동|단진자|진자|파장|진동수|열용량|비열|몰\s*농도|몰농도|산화\s*환원|산화수|반응\s*속도|"
    r"화학\s*평형|평형\s*상수|원자량|분자량|화학\s*반응식|화학양론|용해도|중화\s*(?:반응|적정|하|시키)|"
    r"염산|수산화|황산|질산|암모니아|물체|질량|"
    r"표준\s*편차|표본\s*분산|신뢰\s*구간|유의\s*확률|유의\s*수준|유의\s*차이|유의(?:한지|한가|하게|미)|"
    r"p-?\s*값|p-?value|귀무\s*가설|대립\s*가설|회귀\s*(?:분석|직선|계수|방정식)|상관\s*계수|"
    r"정규\s*분포|이항\s*분포|포아송\s*분포|t\s*검정|카이제곱|가설\s*검증|확률\s*분포|화씨|섭씨|"
    r"단위\s*(?:변환|환산)|실험\s*(?:수치|데이터|값|결과)|측정\s*값|공기\s*저항|"
    r"\b(p-?value|standard\s+deviation|confidence\s+interval|regression|correlation|hypothesis\s+test|"
    r"null\s+hypothesis|normal\s+distribution|binomial\s+distribution|statistically\s+significant)\b)"
)
SCI_UNIT = re.compile(r"(?i)\d+(?:\.\d+)?\s*(?:km/h|m/s|m/s²|kg·?m/s|N·m|kJ|kcal|kPa|MPa|atm|gal|mL|ml|L|kg|mg|lb|oz|℃|°C|°F|mol|ppm|Hz|rpm)(?![A-Za-z])")
SCI_FRAME = re.compile(
    r"(?i)(계산|구하|구해|얼마|몇|비교|검증|분석|해석|평가|타당|차이|결론|판단|기각|채택|"
    r"어느\s*(?:쪽|것)이|맞는지|틀린지|증명|유도|환산|변환|바꾸|떨어뜨리면|던지면|가열하면|녹이면|섞으면)"
)
# 3) 계약서·약관·긴 글 모순/충돌 분석
DOC_OBJECT = re.compile(
    r"(?i)(계약서|약관|계약\s*조항|조항|정관|협약서|\bNDA\b|이용\s*약관|개인정보\s*처리\s*방침|"
    r"임대차\s*계약|근로\s*계약|위약금|손해\s*배상|면책\s*조항|해지\s*조항|독소\s*조항|계약\s*조건|표준\s*약관)"
)
DOC_CONFLICT = re.compile(
    r"(?i)(모순|충돌|상반|상치|어긋|배치되는|서로\s*다르|앞뒤가\s*안\s*맞|정면\s*반대|위배|저촉|"
    r"\bconflict(?:s|ing)?\b|\bcontradict(?:s|ion|ory)?\b)"
)
DOC_REVIEW = re.compile(
    r"(?i)(리스크|위험|불리|유리한|유리한지|문제점|비교|따져|검토|분석|최적안|어느\s*조항|어떤\s*조항|"
    r"어느\s*쪽이\s*(?:더\s*)?(?:유리|불리|안전)|법적|불법|위법|소송|우선\s*적용|효력)"
)
# 4) 코드 없는 시스템 설계·트러블슈팅 원인 분석
SYS_TERM = re.compile(
    r"(?i)(아키텍처|시스템\s*(?:설계|구조|아키텍처|전체\s*구조)|서비스\s*(?:설계|구조|아키텍처)|"
    r"소프트웨어\s*(?:설계|구조)|인프라|마이크로서비스|로드\s*밸런서|병목|트러블\s*슈팅|트러블슈팅|"
    r"장애\s*(?:대응|원인|분석|복구|가설)|근본\s*원인|데이터베이스\s*(?:설계|구조|샤딩)|스키마|"
    r"캐시\s*(?:전략|정책|레이어|구조)|메시지\s*큐|커넥션\s*풀|데드락|동시성\s*(?:제어|문제|이슈)|"
    r"타임아웃\s*(?:설정|전략|원인)|확장성|가용성|\bSLO\b|\bSLA\b|API\s*설계|"
    r"네트워크\s*(?:설계|구조|토폴로지)|배포\s*(?:전략|파이프라인|구조)|모니터링\s*(?:체계|설계|구성)|"
    r"오토\s*스케일링|부하\s*분산|스레드\s*풀|마이그레이션\s*(?:전략|계획)|서버\s*(?:구조|설계|증설|구성|아키텍처)|"
    r"프로세스\s*(?:구조|관리)|메모리\s*(?:누수|사용량\s*분석)|큐\s*적체|서버|타임아웃|응답\s*지연|레이턴시|"
    r"\b(architecture|bottleneck|root\s+cause|troubleshoot(?:ing)?|scalability|high\s+availability)\b)"
)
SYS_FRAME = re.compile(
    r"(?i)(원인|가설|검증\s*(?:순서|계획|방법)|진단|병목|문제점|개선\s*(?:안|방안|방향|순서)|대안|"
    r"설계\s*(?:해|하고|하면|안|해\s*줘|관점|순서)|어떻게\s*(?:설계|줄이|개선|나눌|분리|고쳐|잡)|"
    r"왜\s*(?:이런|이렇게|발생|생겼|그런|느려|죽)|우선순위|비교|분석|검토|어느\s*(?:쪽|설계)|"
    r"어떤\s*구조|단계별|먼저\s*(?:확인|점검)|의심\s*되는|확인해\s*(?:야|볼)|"
    r"\b(how\s+would\s+you|design|root\s+cause|compare|analy[sz]e|propose|evaluate)\b)"
)
# 5) 복잡한 다중 제약 계획/최적화
PLAN_OPT = re.compile(
    r"(?i)(최적화|최소화|최대화|최적의?\s*(?:조합|안|계획|동선|경로|배분|배치|선택|업체|방법)|"
    r"가장\s*(?:효율적|빠른|저렴한|싸게|좋은)\s*(?:조합|방법|계획|경로|동선|선택|순서)|"
    r"비용\s*(?:최소|절감).{0,10}(?:방법|계획|조합)|시간\s*최소|"
    r"\b(optimi[sz]e|optimization|minimi[sz]e|maximi[sz]e|optimal\s+(?:plan|schedule|route|combination))\b)"
)
PLAN_OBJECT = re.compile(
    r"(?i)(일정|동선|경로|근무표|스케줄|배분|배정|할당|여행\s*(?:코스|일정|경로)|투어|"
    r"예산\s*(?:안|내|계획|배분)|자원\s*배분|인력\s*배치|좌석\s*배정|시간표|"
    r"\b(schedule|route|itinerary|allocation|assignment)\b)"
)
PLAN_CONSTRAINT = re.compile(
    r"(?i)(예산|제약|조건|이내|이하|이상|최소|최대|금지|반드시|동시에|겹치지|한\s*번만|하루에|"
    r"총\s*\d|\d+\s*(?:만원|원|시간|분|명|개|일)\s*(?:이내|이하|이상|안에|내로)|"
    r"고려(?:해서|해)|맞춰야|지켜야|제한|"
    r"\b(deadline|budget|constraints?|within|at\s+most|at\s+least|no\s+more\s+than|must)\b)"
)


def score_deep_reasoning(text: str) -> int:
    """v3.2: 수학·논리·과학·통계·계약 분석·시스템 설계·다중 제약 최적화 점수(>=2 → Glimmer).
    일상·날씨·뉴스·단순 추천·요약/번역/교정·메일 작성은 DEEP_VETO 로 0.
    """
    s = strip_attached_files((text or "").strip())
    if not s:
        return 0
    if any(p.search(s) for p in DEEP_VETO):
        return 0
    score = 0
    # --- 수학·기초 논리 (패치 B-1 확장) ---
    if PROOF.search(s):
        score += 2
    if sum(1 for p in LOGIC_CUES if p.search(s)) >= 2:
        score += 2
    notation = bool(MATH_NOTATION.search(s))
    hard = bool(MATH_OBJECT_HARD.search(s))
    soft = bool(MATH_OBJECT_SOFT.search(s))
    strong_ask = bool(MATH_ASK_STRONG.search(s))
    weak_ask = bool(MATH_ASK_WEAK.search(s))
    core = int(notation) + int(hard) + int(strong_ask)
    # 영문 수학 단어는 강한 질문이나 숫자 2개 이상이 있을 때만 추가 신호로 인정(오탐 방지).
    if MATH_OBJECT_EN.search(s) and (
        MATH_ASK_EN_STRONG.search(s) or len(re.findall(r"\d+(?:\.\d+)?", s)) >= 2
    ):
        core += 1
    if soft and core >= 1:
        core += 1
    if weak_ask and core >= 1:
        core += 1
    score += core
    # --- 1) 논리 퍼즐·제약 조건 ---
    if LOGIC_PUZZLE_STRONG.search(s):
        score += 2
    else:
        order_hits = sum(1 for p in ORDER_WORDS if p.search(s))
        if order_hits >= 2 and LOGIC_FRAME.search(s):
            score += 2
    # --- 2) 과학·물리·화학·통계 계산/분석 ---
    if SCI_OBJECT.search(s) and SCI_FRAME.search(s):
        score += 2
    elif SCI_UNIT.search(s) and re.search(r"(?:변환|환산|바꾸|바꿔|비교|어느\s*쪽|차이)", s):
        score += 2
    # --- 3) 계약서·약관 모순/충돌 분석 ---
    if DOC_OBJECT.search(s) and (DOC_CONFLICT.search(s) or DOC_REVIEW.search(s)):
        score += 2
    # --- 4) 코드 없는 시스템 설계·트러블슈팅 원인 분석 ---
    if SYS_TERM.search(s) and SYS_FRAME.search(s):
        score += 2
    # --- 5) 복잡한 다중 제약 계획/최적화 ---
    if PLAN_OPT.search(s) and (PLAN_OBJECT.search(s) or PLAN_CONSTRAINT.search(s)):
        score += 2
    elif PLAN_OBJECT.search(s) and len(set(PLAN_CONSTRAINT.findall(s))) >= 2:
        score += 2
    return score


# 이전 이름 호환(패치 원안): 수학·추론 감지 점수
score_math = score_deep_reasoning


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
    math_routing: bool = False,
    max_tokens=None,
    has_tools: bool = False,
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
    text = strip_attached_files(strip_intent_lock(extract_text(last).strip()))
    low = text.lower()
    if low.startswith("/glimmer"):
        return {"target": GLIMMER_ID, "reason": "override", "score": 0}
    if low.startswith("/quri"):
        return {"target": QURI_ID, "reason": "override", "score": 0}
    if has_image(last):
        # 글리머는 text-only(비전 없음) — 현재 턴 이미지는 무조건 QURI
        return {"target": QURI_ID, "reason": "vision_current_turn", "score": 0}
    if has_video(last):
        # 영상 첨부는 QURI의 영상 도구/프레임 확인 경로가 필요하므로 무조건 QURI
        return {"target": QURI_ID, "reason": "video_current_turn", "score": 0}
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
    mscore = score_deep_reasoning(text) if math_routing else 0
    if mscore >= 2:
        return {"target": GLIMMER_ID, "reason": "math_heuristic", "score": mscore}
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
def build_glimmer_payload(messages: Any, body=None, *, stream: bool = True,
                          hidden_call_ids: Optional[set] = None, reason: str = "") -> dict:
    """Glimmer 요청 본문. temperature 는 항상 GLIMMER_TEMPERATURE(1.0) — Qwen4 경로 온도는 건드리지 않는다.
    thinking_budget = min(4096, max_tokens - 답변 몫)으로 추론이 길어져도 최종 답변이 나오게 한다.
    """
    body = body or {}
    requested = body.get("max_tokens") or body.get("max_completion_tokens")
    if requested:
        try:
            max_tokens = max(1, min(int(requested), GLIMMER_MAX_TOKENS_CAP))
        except (TypeError, ValueError):
            max_tokens = GLIMMER_DEFAULT_MAX_TOKENS
    else:
        max_tokens = GLIMMER_DEFAULT_MAX_TOKENS

    # v3.2.8: max_tokens<=128 구간만 reserve=32 (128=생각96+답32),
    # 그 외 구간은 기존 max(32, max_tokens//4) 유지 (512=생각384), 큰 상한은 budget 4096 캡 유지.
    if max_tokens <= GLIMMER_ANSWER_RESERVE_SMALL_MAX:
        reserve = GLIMMER_ANSWER_RESERVE_MIN
    else:
        reserve = max(32, max_tokens // 4)
    budget = max(0, min(GLIMMER_THINKING_BUDGET, max_tokens - reserve))

    msgs = sanitize_messages_for_glimmer(messages, hidden_call_ids=hidden_call_ids)
    if reason == "math_heuristic":
        msgs = _swap_system_prompt(msgs, GLIMMER_SYSTEM_PROMPT, GLIMMER_MATH_PROMPT)

    payload = {
        "model": GLIMMER_ID,
        "messages": msgs,
        "temperature": GLIMMER_TEMPERATURE,
        "max_tokens": max_tokens,
        "thinking_budget": budget,
        "reasoning_effort": GLIMMER_REASONING_EFFORT,
        "stream": bool(stream),
    }
    for key in ("top_p", "seed", "stop"):
        if body.get(key) is not None:
            payload[key] = body[key]
    if stream:
        payload["stream_options"] = {"include_usage": True}
    return payload


def _swap_system_prompt(msgs, old: str, new: str) -> list:
    out = []
    for m in msgs:
        if m.get("role") == "system" and isinstance(m.get("content"), str):
            m = dict(m, content=m["content"].replace(old, new))
        out.append(m)
    return out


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


def _quri_client_thinking_off(body: dict) -> bool:
    """호출자가 thinking을 끄라고 했는지. 여러 표기를 모두 OFF로 본다."""
    if body.get("enable_thinking") is False:
        return True
    ctk = body.get("chat_template_kwargs")
    if isinstance(ctk, dict) and ctk.get("enable_thinking") is False:
        return True
    tb = body.get("thinking_budget")
    if isinstance(tb, (int, float)) and not isinstance(tb, bool) and tb == 0:
        return True
    effort = body.get("reasoning_effort")
    if isinstance(effort, str) and effort.strip().lower() in ("off", "none", "disabled", "false"):
        return True
    return False



def _apply_quri_thinking_plan(payload: dict, body: dict) -> dict:
    """QURI 경로 thinking 배분: max_tokens는 존중하고 그 안에서 답변 몫을 먼저 예약한다.

    reserve = min(max(max_tokens // 4, 128), 1024)
    budget  = min(4096, max_tokens - reserve)
    budget < 384 이면 thinking OFF (enable_thinking=false + thinking_budget=0 동시 전송).
    128이면 OFF, 512이면 생각 384. 호출자가 thinking OFF를 지시했으면 그대로 OFF.
    호출자가 더 작은 thinking_budget을 명시했으면 그 값을 넘지 않는다.
    """
    body = body or {}
    try:
        max_tokens = int(payload.get("max_tokens"))
    except (TypeError, ValueError):
        return payload
    if max_tokens <= 0:
        return payload

    def _off() -> dict:
        payload["enable_thinking"] = False
        payload["thinking_budget"] = 0
        ctk = payload.get("chat_template_kwargs")
        ctk = dict(ctk) if isinstance(ctk, dict) else {}
        ctk["enable_thinking"] = False
        payload["chat_template_kwargs"] = ctk
        # reasoning_effort만으로는 thinking이 다시 켜지는 경우가 있어 충돌 표기는 제거한다.
        payload.pop("reasoning_effort", None)
        return payload

    if _quri_client_thinking_off(body):
        return _off()

    reserve = min(max(max_tokens // 4, 128), 1024)
    budget = min(QURI_THINKING_BUDGET_CAP, max_tokens - reserve)
    explicit = body.get("thinking_budget")
    has_explicit = isinstance(explicit, (int, float)) and not isinstance(explicit, bool) and explicit > 0
    if has_explicit:
        budget = min(budget, int(explicit))
    if budget < QURI_THINKING_MIN_BUDGET and not has_explicit:
        return _off()
    payload["thinking_budget"] = budget
    return payload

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
    if payload.get("max_tokens") is None and body.get("max_completion_tokens") is not None:
        # 호출자 상한을 존중한다(늘리지 않음). oMLX에는 max_tokens로 전달.
        payload["max_tokens"] = body.get("max_completion_tokens")
    if payload.get("max_tokens") is None:
        payload["max_tokens"] = QURI_FALLBACK_MAX_TOKENS
    if payload.get("temperature") is None:
        payload["temperature"] = QURI_FALLBACK_TEMPERATURE
    _apply_quri_thinking_plan(payload, body)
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
    if target == QURI_ID:
        # 제목·태그 등 백그라운드 작업도 같은 thinking 배분을 적용한다.
        # Glimmer task 경로는 기존 동작 그대로 둔다.
        _apply_quri_thinking_plan(payload, body)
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
    """QURI(_quri_once)·_run_task 용: 기존 동작 유지 — content 가 비면 reasoning_content 로 대체."""
    try:
        msg = (data["choices"][0].get("message") or {})
        content = (msg.get("content") or "").strip()
        if content:
            return content
        return (msg.get("reasoning_content") or "").strip()
    except Exception:
        return ""


def answer_from_completion(data: dict) -> str:
    """Glimmer(_glimmer_once) 전용: 추론(reasoning_content)은 최종 답으로 치지 않는다."""
    try:
        msg = data["choices"][0].get("message") or {}
        return (msg.get("content") or "").strip()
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


# ---------------------------------------------------------------- v3.2: SSE 래퍼
# Open WebUI 0.14.0 functions.py 는 pipe 가 StreamingResponse 를 돌려주면 body_iterator 를 그대로 흘려보낸다.
# (async generator 를 돌려주면 뒤에 finish_reason=stop 청크와 [DONE]을 덧붙여 length 같은 실제 종료 사유를 덮는다.)
async def _as_sse(gen, model_label):
    try:
        async for item in gen:
            if isinstance(item, str):
                if not item:
                    continue
                item = _chunk(model_label, {"content": item})
            yield "data: %s\n\n" % json.dumps(item, ensure_ascii=False)
        yield "data: [DONE]\n\n"
    finally:
        await gen.aclose()


def _sse_response(gen, model_label):
    return StreamingResponse(_as_sse(gen, model_label), media_type="text/event-stream")


class Pipe:
    class Valves(BaseModel):
        enabled: bool = Field(default=True, description="v3 라우터 활성화")
        dry_run: bool = Field(default=False, description="True면 스왑·추론 없이 라우팅 결정만 반환")
        sticky_ttl_sec: int = Field(default=180, ge=30, le=1800, description="Glimmer sticky 유휴 TTL(초)")
        score_threshold: int = Field(default=2, ge=1, le=20, description="코딩 휴리스틱 점수 임계치")
        math_routing: bool = Field(default=True, description="수학·논리·과학·통계·계약 분석·시스템 설계·다중 제약 최적화를 Glimmer로")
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
            math_routing=bool(getattr(self.valves, "math_routing", True)),
            max_tokens=body.get("max_tokens") if body.get("max_tokens") is not None else body.get("max_completion_tokens"),
            has_tools=bool(body.get("tools")),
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
                return _sse_response(self._quri_stream(body, model_label, __event_emitter__, "disabled"), model_label)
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
                return _sse_response(self._glimmer_stream(
                    body, messages, model_label, __event_emitter__, reason, hidden_call_ids), model_label)
            return await self._glimmer_once(
                body, messages, model_label, __event_emitter__, reason, hidden_call_ids)

        ms.log("[router] target=QURI reason=%s score=%s stream=%s hidden=%d" % (reason, score, stream, len(hidden_call_ids)))
        if stream:
            return _sse_response(self._quri_stream(body, model_label, __event_emitter__, reason), model_label)
        return await self._quri_once(body, model_label, __event_emitter__, reason)

    # ---- Glimmer 직접 최종 응답 (sticky TTL 180초)
    async def _glimmer_stream(self, body, messages, model_label, emitter, reason, hidden_call_ids=None) -> AsyncGenerator[dict, None]:
        t0 = time.time()
        handle = None
        content_sent = False                     # reasoning은 '답을 보냄'으로 치지 않음
        finish = None
        usage = None
        fallback = None
        cid = "chatcmpl-" + uuid.uuid4().hex[:24]
        created = int(time.time())

        def chunk(delta=None, finish_reason=None):
            return _chunk(model_label, delta, finish_reason=finish_reason,
                          chunk_id=cid, created=created)

        try:
            handle = await ms.acquire_and_ensure(
                GLIMMER_ID, emitter=emitter, ttl_sec=int(self.valves.sticky_ttl_sec),
                source="router:glimmer")
            payload = build_glimmer_payload(
                messages, body, stream=True, hidden_call_ids=hidden_call_ids, reason=reason)

            # aclosing: 중간에 break해도 HTTP 연결이 닫혀 oMLX 생성이 중단됨
            async with aclosing(omlx_stream(payload, read_timeout=600.0)) as upstream:
                async for obj in upstream:
                    usage = obj.get("usage") or usage
                    ch = (obj.get("choices") or [{}])[0]
                    finish = ch.get("finish_reason") or finish
                    delta = ch.get("delta") or {}
                    out = {k: delta[k] for k in ("reasoning_content", "content") if delta.get(k)}
                    if (out.get("content") or "").strip():
                        content_sent = True
                    if out:
                        yield chunk(out)
                    if (not content_sent and not finish
                            and time.time() - t0 > GLIMMER_NO_CONTENT_DEADLINE):
                        fallback = "glimmer_reasoning_deadline"
                        break

            ms.touch_sticky_state(GLIMMER_ID)
            if not content_sent and not fallback and time.time() - t0 <= GLIMMER_FALLBACK_LATEST:
                fallback = "glimmer_empty_content"

            ms.log("[router] glimmer end swap=%s reason=%s temp=%s max_tokens=%s budget=%s "
                   "finish=%s content=%s fallback=%s tokens=%s total=%.1fs" % (
                       bool(handle.get("swapped")), reason, payload.get("temperature"),
                       payload.get("max_tokens"), payload.get("thinking_budget"),
                       finish, content_sent, fallback,
                       (usage or {}).get("completion_tokens"), time.time() - t0))

            if not fallback:
                if not content_sent:
                    yield chunk({"content": EMPTY_NOTICE})
                yield chunk({}, finish or "stop")          # length를 그대로 전달
                if usage and (body.get("stream_options") or {}).get("include_usage"):
                    yield dict(chunk(), choices=[], usage=usage)
                await self._emit(emitter, "Glimmer 응답 완료 (sticky %d초)"
                                 % int(self.valves.sticky_ttl_sec), done=True)
        except Exception as e:
            ms.log("[router] glimmer error: %r" % (e,))
            if content_sent:
                yield chunk({"content": "\n\n[오류: %s]" % e}, "stop")
                return
            fallback = "glimmer_error"
        finally:
            if handle is not None:                          # 폴백 전에 반드시 해제
                ms.release_switch(handle)
                handle = None

        if fallback:
            ms.log("[router] fallback -> QURI (reason=%s)" % fallback)
            await self._emit(emitter, "Glimmer가 답을 내지 못해 Quri로 전환합니다.")
            qbody = body
            if fallback != "glimmer_error":                 # 남은 시간이 적으므로 짧게
                qbody = dict(
                    body,
                    max_tokens=min(int(body.get("max_tokens") or FALLBACK_MAX_TOKENS),
                                   FALLBACK_MAX_TOKENS),
                    thinking_budget=FALLBACK_THINKING_BUDGET)
            async for item in self._quri_stream_core(qbody, model_label, emitter, fallback):
                yield item

    async def _glimmer_once(self, body, messages, model_label, emitter, reason, hidden_call_ids=None) -> dict:
        handle = None
        try:
            handle = await ms.acquire_and_ensure(
                GLIMMER_ID, emitter=emitter, ttl_sec=int(self.valves.sticky_ttl_sec),
                source="router:glimmer")
            payload = build_glimmer_payload(
                messages, body, stream=False, hidden_call_ids=hidden_call_ids, reason=reason)
            data = await omlx_complete(payload, read_timeout=600.0)
            ms.touch_sticky_state(GLIMMER_ID)
            content = answer_from_completion(data)
            finish = ((data.get("choices") or [{}])[0]).get("finish_reason") or "stop"
            ms.log("[router] glimmer once swap=%s reason=%s temp=%s max_tokens=%s budget=%s finish=%s content=%s" % (
                bool(handle.get("swapped")), reason, payload.get("temperature"),
                payload.get("max_tokens"), payload.get("thinking_budget"), finish, bool(content)))
            return {                                        # str로 반환하면 stop으로 덮임
                "id": "chatcmpl-" + uuid.uuid4().hex[:24],
                "object": "chat.completion",
                "created": int(time.time()),
                "model": model_label,
                "choices": [{"index": 0, "finish_reason": finish,
                             "message": {"role": "assistant",
                                         "content": content or EMPTY_NOTICE}}],
                "usage": data.get("usage") or {},
            }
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
