"""
title: Cua Image Window
description: 최신 스크린샷 N장 유지, Cua 반복 실패([LOOP-GUARD]) + 동일 ui_tree_revision 재스냅샷 차단, 크롬 원격 단축키([CRD-SHORTCUT-GUARD]), SSH 사전 점검([SSH-PREFLIGHT]), 셸 실패 루프 2회 경고 → 3회 글리머 강제 자문([GLIMMER-CONSULT]) → 하드캡 중단([HARD-STOP], tool_choice=none + tools 제거), UI 트리 슬라이딩 윈도우·1요소 1줄 경량 직렬화, [USER-INTENT-LOCK] tail 원문 고정 + 인용구 마스킹·4상태 의도 판별([READ-ONLY-GUARD]/[NO-SEND-GUARD]) 소프트 가드, get_window_state 도구 설명에 비GUI 오호출 방지 경계 1줄을 멱등 추가, 대형 도구 스키마(tool_get_window_state_post·tool_list_windows_post) 장황한 설명을 핵심 계약 보존 압축, tool_type_text_post 도구 설명과 메신저 문맥 tail에 긴 한글·여러 줄 pbcopy→⌘V·이미지 osascript PNGf→⌘V(modifiers 배열) 붙여넣기 규칙([MESSENGER-PASTE-GUARD])을 멱등 추가, [SSH-PREFLIGHT] TCP 22 실패 시 CRD/GUI 우회를 금지, v1.6.0 극한 하네스: 2단계 턴 서킷 브레이커([TURN-BRAKE] Soft→Hard — terminal_flag/연속 오류/반복/턴내 압축/호출 예산, Hard는 tool_choice=none+tools 제거+callable 단락 스텁), ~/.open-webui/uploads 전체 나열 실행 전 차단([TOOL-ENVELOPE] SCOPE_VIOLATION), 도구 출력 3,000자 초과 Head 1,200+Tail 1,500 다이제스트(/tmp/quri_logs 오프로드), v1.6.1 라이브 실측 수정: Open WebUI 0.14 provider_batch 도구 결과 JSON 앵벨로프({"results":[{...,"output":[{"type":"input_text","text":...}]}]}) 언랩 + input_text/output_text 파트·중첩 읽기로 TURN-BRAKE 라이브 발동 복구, 이미지 첨부 user 메시지도 텍스트가 있으면 턴 경계 인정([USER-INTENT-LOCK] 복구), v1.6.2 교차 검토 반영: provider_batch로 감싸진 get_window_state 출력 언랩→UI 트리 슬림→재래핑(이전 스냅샷 app= 이름 복구) + dict/list 엔벨로프·앞단 가드 문구 언랩 + 배치 개별 호출/오류 카운트 + 일반 로그·소스의 "retryable": false 오탐 방지 + 턴 경계 기준 일원화, v1.6.3 클로드 검토 반영: TURN-BRAKE를 주입 전 원본 메시지로 판정([USER-INTENT-LOCK] 주입이 반복 감지를 무력화하던 결함 수정) + TURN-BRAKE 반복은 정확 일치만(유사도 제거) + timeout 설정값 오탐 수정(exit_code 우선) + 브레이커 예외 시 fail-closed 도구 잠금 Open WebUI Filter.
version: 1.6.3
"""

from __future__ import annotations

import asyncio
import difflib
import functools
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

# 공유 브리지 모듈 경로 등록
_SHARED_DIR = str(Path.home() / "owui_shared")
if _SHARED_DIR not in sys.path:
    sys.path.insert(0, _SHARED_DIR)

try:
    import glimmer_bridge
except Exception:
    glimmer_bridge = None  # type: ignore

# --- 기존 Cua / CRD 태그 및 정규식 ---
LOOP_GUARD_TAG = "[LOOP-GUARD]"
LOOP_GUARD_WARNING = (
    "\n[LOOP-GUARD] 같은 호출이 2회 연속 상태 변화 없이 실패했습니다. 같은 키/클릭을 재시도하지 말고, "
    "macOS 창 제어는 tool_run_shell_post(open -a / osascript)을 쓰고, 창 포커스가 필요하면 "
    "search_tools(\"tool_bring_to_front_post tool_click_post\")를 호출하세요. "
    "원격 화면에서 막히면 사용자에게 알리세요."
)
_REV_RE = re.compile(r"ui_tree_revision\s*=\s*(\d+)")
_UNVERIFIED_RE = re.compile(r"effect\s+not\s+verified", re.IGNORECASE)
_NON_ACTION_TOOL_RE = re.compile(
    r"(get_window_state|get_desktop_state|list_windows|list_apps|get_screen_size|"
    r"get_cursor_position|check_permissions|health_report|zoom|search_tools)",
    re.IGNORECASE,
)
_EXEMPT_KEYS = frozenset({
    "up", "down", "left", "right", "tab", "backspace", "delete", "return",
    "enter", "space", "page_up", "page_down", "pageup", "pagedown",
})

CRD_GUARD_TAG = "[CRD-SHORTCUT-GUARD]"
CRD_SHORTCUT_WARNING_TEMPLATE = (
    "\n[CRD-SHORTCUT-GUARD] 방금 원격 데스크톱(<canvas>)에 보낸 수정자 단축키({combo})는 "
    "원격으로 전달되지 않고 일반 문자만 찍히거나 macOS Chrome이 가로챕니다. 같은 단축키를 다시 보내지 마세요.\n"
    "- 먼저 화면을 확인해 잘못 뜬 오류창(확인 버튼 클릭 또는 Escape)과 남은 글자를 정리하세요.\n"
    "- 원격 <canvas> 안에서는 Ctrl/Cmd+A/C/V/X 같은 수정자 단축키 대신 우클릭 메뉴·화면 클릭·텍스트 입력을 사용하세요."
)
_CRD_URL_RE = re.compile(r"remotedesktop\.google\.com/access/session/", re.IGNORECASE)
_CRD_ACCESS_RE = re.compile(r"remotedesktop\.google\.com/access", re.IGNORECASE)
_CRD_DESKTOP_FIELD_RE = re.compile(r'AXTextField\s+"데스크톱"')
_CRD_WINDOW_TITLE_RE = re.compile(r"Chrome\s*원격\s*데스크톱")
_CRD_WINDOW_ID_RE = re.compile(r"\[window_id:\s*(\d+)\]")
_CRD_PID_RE = re.compile(r"pid\s+(\d+)")
_CRD_BLOCKED_MODS = frozenset({
    "meta", "cmd", "command", "super", "win", "windows", "gui", "os", "⌘",
    "ctrl", "control", "ctl", "⌃",
    "alt", "option", "opt", "⌥", "option/alt",
})

# --- 신규 셸 루프 / SSH Preflight / Glimmer 강제 자문 / 하드캡 ---
SHELL_LOOP_GUARD_TAG = "[SHELL-LOOP-GUARD]"
SSH_PREFLIGHT_TAG = "[SSH-PREFLIGHT]"
# v1.5.3: TCP 22 응답 불가 시 CRD/GUI 우회 시도 금지 규칙(정확한 문구, 마지막 메시지 tail에만 주입)
SSH_PREFLIGHT_NO_BYPASS_RULE = (
    "원격 PC의 SSH(22번 포트)가 응답하지 않습니다(전원 꺼짐 또는 네트워크 단절). "
    "Chrome Remote Desktop(CRD)이나 list_windows/get_window_state 등 GUI 도구로 우회 시도하지 말고, "
    "즉시 사용자에게 원격 PC 전원 및 네트워크 상태를 확인해 달라고 보고하세요."
)
GLIMMER_CONSULT_TAG = "[GLIMMER-CONSULT]"
HARD_STOP_TAG = "[HARD-STOP]"

SHELL_LOOP_WARN_TEMPLATE = (
    "\n[SHELL-LOOP-GUARD] 유사한 셸 명령 실패가 {streak}회 반복됐습니다. "
    "같은 명령을 다시 실행하지 마세요. 전제 조건(인증키 등록·권한·서버 상태 등)을 바꾸는 "
    "다른 방법으로 전환하거나, 막힌 이유를 사용자에게 보고하고 멈추세요."
)
HARD_STOP_TEMPLATE = (
    "\n[HARD-STOP] 동일/유사 셸·도구 호출이 {count}회 반복되어 도구 호출을 강제 중단했습니다. "
    "더 이상 도구를 호출하지 말고, 지금까지 확인한 사실·막힌 원인·사용자가 직접 조치해야 할 사항을 "
    "간결히 보고하며 최종 답변으로 마무리하세요."
)

# 확장된 셸 도구 매칭
_SHELL_TOOL_RE = re.compile(
    r"(run_shell|shell_exec|exec_command|bash|terminal|ssh|cmd)",
    re.IGNORECASE,
)

# 셸 실패 판정 정규식 (exit_code!=0, 네트워크/인증/차단 오류 등)
_SHELL_FAIL_RE = re.compile(
    r"(?i)(exit_code\s*[:=]\s*[1-9]\d*|exit\s+status\s+[1-9]\d*|"
    r"connection\s+reset|permission\s+denied|connection\s+refused|"
    r"timed\s+out|timeout\s+(?:expired|exceeded|error)|no\s+route\s+to\s+host|"
    r"credential\s+files\s+are\s+blocked|command\s+not\s+found|"
    r"no\s+such\s+file\s+or\s+directory|authentication\s+failed|host\s+key\s+verification\s+failed)"
)

# 가드 블록 전체 제거용 (단일행·멀티라인 모두 정규화 시 배제)
_ALL_GUARD_BLOCK_RE = re.compile(
    r"\n?\[(?:SHELL-LOOP-GUARD|LOOP-GUARD|CRD-SHORTCUT-GUARD|SSH-PREFLIGHT|GLIMMER-CONSULT|HARD-STOP|USER-INTENT-LOCK|READ-ONLY-GUARD|NO-SEND-GUARD|TURN-BRAKE|MESSENGER-PASTE-GUARD)\][\s\S]*?(?=\n\[(?:SHELL-LOOP-GUARD|LOOP-GUARD|CRD-SHORTCUT-GUARD|SSH-PREFLIGHT|GLIMMER-CONSULT|HARD-STOP|USER-INTENT-LOCK|READ-ONLY-GUARD|NO-SEND-GUARD|TURN-BRAKE|MESSENGER-PASTE-GUARD)\]|\Z)"
)

# 결과/명령 정규화용 노이즈 패턴
_TIMESTAMP_RE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}[T\s]\d{1,2}:\d{2}:\d{2}(?:\.\d+)?Z?\b"
    r"|\b\d{1,2}:\d{2}:\d{2}(?:\.\d+)?\b"
)
_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_DURATION_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:ms|sec|secs|s)\b", re.IGNORECASE)
_SLEEP_RE = re.compile(r"\bsleep\s+\d+(?:\.\d+)?\b", re.IGNORECASE)
_TMP_PATH_RE = re.compile(r"/(?:tmp|var/folders)/[^\s'\";|&]+")
_WIN_TMP_RE = re.compile(r"[A-Za-z]:\\[^\s'\"|&]*\\Temp\\[^\s'\"|&]+", re.IGNORECASE)
# 로그·임시·스크립트 파일명 숫자 접미사 정규화: wsmcp2.log → wsmcp<N>.log, test_12.ps1 → test_<N>.ps1
_FILENAME_NUM_RE = re.compile(
    r"(?<=[A-Za-z_-])\d+(?=\.(?:log|txt|ps1|psm1|bat|cmd|sh|py|json|jsonl|out|err|tmp|bak|md|csv|xml|yml|yaml)\b)",
    re.IGNORECASE,
)
_BYTES_RE = re.compile(r"\b\d[\d,]*(?:\.\d+)?\s*(?:bytes?|KiB|MiB|GiB|KB|MB|GB|B)\b", re.IGNORECASE)
_LS_SIZE_RE = re.compile(r"(?<=\s)\d[\d,]*(?=\s+\d{4}-\d{2}-\d{2}\b)")
_PID_RE = re.compile(r"\b(pid|process_?id|owningprocess)\s*[:=]?\s*\d+\b", re.IGNORECASE)
_WS_RE = re.compile(r"\s+")
_SHELL_SIG_SIMILAR_RATIO = 0.80

# SSH Preflight 캐시: (host, port) -> (checked_ts, is_open, detail)
_SSH_PREFLIGHT_CACHE: dict[tuple[str, int], tuple[float, bool, str]] = {}

# ==================== v1.5.0: UI 트리 슬라이딩 윈도우·경량 직렬화 / v1.5.1: 의도 판별 ====================
INTENT_LOCK_TAG = "[USER-INTENT-LOCK]"
READ_ONLY_GUARD_TAG = "[READ-ONLY-GUARD]"
NO_SEND_GUARD_TAG = "[NO-SEND-GUARD]"
# v1.5.0 호환 별칭(v1.5.1부터 실제 주입 태그는 READ_ONLY_GUARD_TAG)
INTENT_READONLY_TAG = READ_ONLY_GUARD_TAG
UI_TREE_PLACEHOLDER_PREFIX = "[이전 UI 트리 생략:"

_UI_WINDOW_STATE_TOOL_RE = re.compile(r"(get_window_state|get_desktop_state)", re.IGNORECASE)
_UI_REV_RE = re.compile(r"ui_tree_revision\s*=\s*(\d+)")
_UI_REV_SHORT_RE = re.compile(r"(?<![A-Za-z_])(?:ui_tree_revision|rev)\s*=\s*(\d+)")
_UI_ELEMS_RE = re.compile(r"\belements\s*=\s*(\d+)")
_UI_WIN_PID_RE = re.compile(r"window_id\s*=\s*(\d+)\s+pid\s*=\s*(\d+)")
_UI_SNAPSHOT_RE = re.compile(r"\bsnapshot_id\s*=\s*(\w+)")
_UI_PLACEHOLDER_RE = re.compile(r"^\[이전 UI 트리 생략: app=(.*?), rev=(\d+), elements=(\d+)\]$")
_UI_HEADER_LINE_RE = re.compile(r"^\s*(window_id=\d+\s+pid=\d+.*?)\s*$")
_UI_TITLE_RE = re.compile(r'AXWindow\s+\\?"([^"\\]+)\\?"')
_UI_APP_PAIR_RE = re.compile(r'app=\\?"([^"\\]+)\\?"')
_UI_ELEMENT_START_RE = re.compile(r"^\s*- (?:\[(\d+)\]\s+)?([A-Za-z][A-Za-z0-9_]*)(.*)$")
_UI_TRUNCATED_RE = re.compile(r"\[Truncated:\s*\d+\s*characters,\s*limit\s*\d+\]")
_UI_STATE_TOOL_DETAIL_KEYS = ("detail", "full_output", "verbose")

REDUNDANT_SNAPSHOT_WARNING_TEMPLATE = (
    "\n[LOOP-GUARD] 같은 창의 ui_tree_revision={rev}이(가) 바뀌지 않았는데 다시 스냅샷했습니다"
    "(max_elements 등 인자만 바꾼 재호출 포함). 화면 상태가 그대로이니 같은 창을 다시 읽지 말고 "
    "지금 트리로 판단해 다음 행동을 하거나 사용자에게 보고하세요. 같은 rev로 세 번째 스냅샷은 하지 마세요."
)

# 백그라운드 작업(제목·태그·후속질문·검색쿼리·자동완성 등) 프롬프트에는 [USER-INTENT-LOCK]을 넣지 않는다
_BG_TASK_PROMPT_RE = re.compile(
    r"(###\s*Task:\s*Generate|Generate a concise title summarizing|Generate 1-3 broad tags|"
    r"Generate 3-5 useful messages|Predict 3-5 useful messages|"
    r"Determine the necessity of generating search queries|You are an autocompletion system|"
    r"Generate a detailed prompt for an? image generation task)",
    re.IGNORECASE,
)
# -------------------- v1.5.1: 한국어 의도 판별·인용구 마스킹 (Neon 설계 기준) --------------------
IntentMode = Literal["READ_ONLY", "DRAFT_ONLY", "WRITE_ALLOWED", "NEUTRAL"]

# 1) 인용구 마스킹: ASCII + 스마트/전각 따옴표·낫표 6종. 줄바꿈 제외·최대 120자 제한이라
#    닫는 따옴표를 빠뜨린 오타(unclosed quote)에서는 매칭되지 않아 문장이 통째로 날아가지 않는다.
_QUOTE_PATTERNS = [
    re.compile(r'"[^"\n]{1,120}"'),
    re.compile(r"'[^'\n]{1,120}'"),
    re.compile(r"“[^”\n]{1,120}”"),
    re.compile(r"‘[^’\n]{1,120}’"),
    re.compile(r"「[^」\n]{1,120}」"),
    re.compile(r"『[^』\n]{1,120}』"),
]


def mask_quoted_text(text: str) -> str:
    """인용구 내부 텍스트를 [QUOTED]로 마스킹해 인용된 쓰기 동사의 오탐을 방지한다."""
    masked = text
    for pat in _QUOTE_PATTERNS:
        masked = pat.sub(" [QUOTED] ", masked)
    return masked


# 2) 부정 접미사 (띄어쓰기·구어체 변형 포함: 지 마/진 마/은 마/도 마/지 말고/지 않게/없이/금지)
_NEG_SUFFIX = (
    r"(?:지\s*는?\s*마(?:라|세요|쇼|요)?|지\s*말고|진\s*마(?:라|세요|쇼|요)?"
    r"|은\s*마(?:라|세요|쇼|요)?|도\s*마(?:라|세요|쇼|요)?|지\s*않(?:고|게)|없이|금지)"
)

# 전송 금지 (Return / 보내기 / 전송 부정 + "초안만")
_NO_SEND_RE = re.compile(
    rf"(?:보내|전송\s*(?:하|해)?|발송\s*(?:하|해)?|엔터\s*(?:치|누르|눌러)?|return|enter)\s*{_NEG_SUFFIX}"
    r"|초안\s*(?:만|으로)",
    re.IGNORECASE,
)

# 일반 쓰기 부정 (입력/답장 자체를 하지 말라는 표현 → 긍정 매칭 전 제거)
_NEG_WRITE_RE = re.compile(
    rf"(?:입력\s*(?:하|해)?|타이핑\s*(?:하|해)?|답장\s*(?:하|해)?|적(?:어|지)?|쓰|치)\s*{_NEG_SUFFIX}"
)

# 3) 긍정 쓰기(전송 포함) 패턴 — 명사 단독·과거 관형형(보낸/입력한/전송한) 제외, 현재 동작 어미 필수
_SEND_WRITE_RE = re.compile(
    r"(?:"
    r"보내(?:줘|주|라|고|요|자|봐|야|겠|\s|$)"
    r"|답장\s*(?:해|하(?:줘|라|고|자|세|실|여)|줘|주|보내|전송|남겨|남기|쳐|치|적어|써)"
    r"|(?:전송|발송)\s*(?:해|하(?:줘|라|고|자|세|실|여)|줘|주)"
    r"|(?:라고|다고)\s*(?:해\s*(?:줘|주|라|요)?|쳐\s*(?:줘|주)?|써\s*(?:줘|주)?|보내|답장)"
    r")"
)

# 4) 초안/입력 패턴 — 상태 표현("뭐가 써 있는지") 방지를 위해 요청·동작 어미 필수
_DRAFT_TYPE_RE = re.compile(
    r"(?:"
    r"(?:입력|타이핑)\s*(?:해|하(?:줘|라|고|자|세|실|여)|줘|주)"
    r"|(?:적어|써|쳐|남겨)\s*(?:둬|두|놓|놔|줘|주|라|보내)"
    r")"
)

# 5) 읽기 전용 패턴 (+ 상태 확인 "왔어?/왔는지/갔는지" — "답장 왔어?" 같은 명사형 질문)
_READ_RE = re.compile(
    r"(?:읽어|읽기|보여|봐\s*(?:줘|주|라|요)?|보라는|확인|뭐가|뭐\s*떠|무슨\s*내용|"
    r"내용\s*(?:만|좀|알려)|대화\s*내용|왔(?:어|나|니|는지|음)|갔(?:어|나|니|는지))"
)

# 6) 짧은 승인 응답(EC4) 및 직전 Assistant 제안 문맥 (len <= 12, 직전 assistant 마지막 200자)
_SHORT_CONFIRM_RE = re.compile(
    r"^(?:응|어|네|예|ㅇㅇ|웅|좋아|그래|알았어|해줘|진행해|그렇게\s*해(?:줘)?|부탁해)[.!~\s]*$"
)
_ASSISTANT_WRITE_OFFER_RE = re.compile(
    r"(?:보내|전송|답장|입력|적어|써|쳐).{0,25}(?:까요|드릴까|할까|보낼까|진행할까)\??"
)
_ASSISTANT_READ_OFFER_RE = re.compile(
    r"(?:읽어|확인|봐|보여|스크롤).{0,25}(?:까요|드릴까|할까)\??"
)
_SHORT_CONFIRM_MAX_LEN = 12
_SEND_RISK_KEY_RE = re.compile(r"^(?:return|enter|numpadenter)$", re.IGNORECASE)
_INTENT_LOCK_MAX_USERS = 2
_INTENT_LOCK_MAX_CHARS = 280



_TEXT_PART_TYPES = ("text", "input_text", "output_text")


def _text_of(content: Any) -> str:
    """메시지 content에서 텍스트를 안전하게 꺼낸다(문자열·text/input_text/output_text 파트·중첩 리스트/딕트)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out: list[str] = []
        for part in content:
            if isinstance(part, str):
                out.append(part)
            elif isinstance(part, dict):
                ptype = part.get("type")
                text = part.get("text")
                if ptype in _TEXT_PART_TYPES or (ptype is None and isinstance(text, str)):
                    out.append(text if isinstance(text, str) else "")
                elif isinstance(part.get("content"), (list, dict)):
                    nested = _text_of(part["content"])
                    if nested:
                        out.append(nested)
        return "\n".join(out)
    if isinstance(content, dict):
        ptype = content.get("type")
        text = content.get("text")
        if ptype in _TEXT_PART_TYPES or (ptype is None and isinstance(text, str)):
            return text if isinstance(text, str) else ""
        for key in ("output", "results", "content"):
            value = content.get(key)
            if isinstance(value, (list, dict)):
                nested = _text_of(value)
                if nested:
                    return nested
    return ""


_PROVIDER_BATCH_KEY_RE = re.compile(r'\{\s*"results"\s*:\s*\[')
_PROVIDER_BATCH_PREFIX_MAX = 600


def _provider_batch_entries(obj: Any) -> list | None:
    """provider_batch 결과 엔벨로프(dict {"results": [...]} 또는 엔트리 list)에서 results 엔트리 목록을 꺼낸다.

    v1.6.2: 일반 도구 출력(예: get_window_state의 {"results": ["[image]", "트리"]})처럼 results가 문자열 목록이면 None.
    """
    if isinstance(obj, dict):
        results = obj.get("results")
    elif isinstance(obj, list):
        results = obj
    else:
        return None
    if not isinstance(results, list) or not results:
        return None
    if not any(isinstance(entry, dict) and ("output" in entry or "tool_name" in entry) for entry in results):
        return None
    return results


def _provider_batch_join(entries: Any) -> str:
    """provider_batch results 엔트리들의 output 텍스트를 한 텍스트로 합친다."""
    chunks: list[str] = []
    if isinstance(entries, list):
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            out = entry.get("output")
            if isinstance(out, str):
                if out:
                    chunks.append(out)
            elif isinstance(out, (list, dict)):
                t = _text_of(out)
                if t:
                    chunks.append(t)
    return "\n".join(chunk for chunk in chunks if chunk)


def _find_provider_batch_envelope(text: str) -> tuple[str, dict, str] | None:
    """문자열에서 provider_batch JSON 엔벨로프를 찾아 (앞 문구, 파싱된 obj, 뒤 문구)를 돌려준다.

    v1.6.2: JSON 앞에 짧은 가드/접두 문구가 붙어 있어도 `{"results":` 위치부터 raw_decode 한다.
    접두가 _PROVIDER_BATCH_PREFIX_MAX보다 길면 일반 텍스트로 보고 건드리지 않는다(뒤 문구는 제한 없음).
    """
    if not isinstance(text, str) or '"results"' not in text:
        return None
    starts: list[int] = []
    stripped = text.strip()
    if stripped.startswith("{"):
        starts.append(text.find("{"))
    for match in _PROVIDER_BATCH_KEY_RE.finditer(text):
        pos = match.start()
        if pos not in starts:
            starts.append(pos)
    starts.sort()
    for start in starts:
        if start < 0 or start > _PROVIDER_BATCH_PREFIX_MAX:
            continue
        try:
            obj, end_rel = json.JSONDecoder().raw_decode(text[start:])
        except Exception:
            continue
        if isinstance(obj, dict) and _provider_batch_entries(obj) is not None:
            end = start + end_rel
            return text[:start], obj, text[end:]
    return None


def _unwrap_provider_batch_text(content: Any) -> str:
    """provider_batch 도구 결과 엔벨로프(str/dict/list)에서 실제 출력 텍스트만 꺼낸다.

    Open WebUI 0.14 provider_batch 앵벨로프({"results":[{"tool_name":..., "output":[{"type":"input_text","text":"..."}]}]})를
    풀지 않으면 "[TOOL-ENVELOPE] ... retryable: false" 감지가 빗나간다(라이브 TURN-BRAKE 미발동 원인).
    v1.6.2: content가 문자열뿐 아니라 dict/list 엔벨로프여도 안전하게 언랩하고,
    JSON 앞에 짧은 가드/접두 문구가 붙어 있어도 `{"results":` 위치부터 raw_decode 한다.
    get_window_state 같은 {"results": ["[image]", "ui tree..."], ...} 형식은 건드리지 않는다(results 항목이 문자열).
    """
    if isinstance(content, str):
        text = content
    else:
        entries = _provider_batch_entries(content)
        if entries is not None:
            joined = _provider_batch_join(entries)
            if joined:
                return joined
        text = _text_of(content)
    if not isinstance(text, str) or '"results"' not in text:
        return text
    found = _find_provider_batch_envelope(text)
    if found is None:
        return text
    _prefix, obj, _suffix = found
    joined = _provider_batch_join(obj.get("results"))
    return joined if joined else text


def _provider_batch_entries_of(content: Any) -> list | None:
    """tool content(str/dict/list)가 provider_batch 결과 엔벨로프면 results 엔트리 목록을 돌려준다."""
    if content is None:
        return None
    if isinstance(content, str):
        text = content
    else:
        entries = _provider_batch_entries(content)
        if entries is not None:
            return entries
        text = _text_of(content)
    found = _find_provider_batch_envelope(text)
    if found is None:
        return None
    return _provider_batch_entries(found[1])


def _provider_batch_entry_text(entry: Any) -> str:
    """provider_batch results 엔트리 1개의 출력 텍스트."""
    if not isinstance(entry, dict):
        return ""
    out = entry.get("output")
    if isinstance(out, str):
        return out
    if isinstance(out, (list, dict)):
        return _text_of(out)
    return ""


def _provider_batch_call_args(raw_args: Any) -> list[dict[str, Any]]:
    """call_tool 배치 인자({"calls":[{"tool_name":..., "params":...}]})에서 개별 호출 인자 목록을 꺼낸다."""
    d = _tool_args_dict(raw_args)
    calls = d.get("calls")
    if isinstance(calls, list):
        return [c for c in calls if isinstance(c, dict)]
    return []


def _tool_result_text(content: Any) -> str:
    """tool 메시지 content(str/list/input_text 파트/provider_batch JSON·dict·list 엔벨로프)에서 실제 도구 출력 텍스트를 얻는다."""
    return _unwrap_provider_batch_text(content)


def _append_text_to_msg(msg: dict[str, Any], addition: str) -> dict[str, Any]:
    content = msg.get("content")
    if isinstance(content, str):
        new_content: Any = content + addition
    elif isinstance(content, list):
        new_content = list(content) + [{"type": "text", "text": addition}]
    elif content is None:
        new_content = addition.lstrip("\n")
    else:
        new_content = str(content) + addition
    return {**msg, "content": new_content}


def _image_signature(content: Any) -> str | None:
    if not isinstance(content, list):
        return None
    digest = hashlib.sha1()
    found = False
    for part in content:
        if isinstance(part, dict) and part.get("type") in ("image_url", "input_image"):
            image = part.get("image_url")
            url = image.get("url", "") if isinstance(image, dict) else (image or "")
            if isinstance(url, str) and url:
                digest.update(url.encode("utf-8", "ignore"))
                found = True
    return digest.hexdigest()[:12] if found else None


def _canonical_args(raw: Any) -> str:
    if isinstance(raw, str):
        try:
            obj = json.loads(raw)
        except Exception:
            return raw.strip()
    elif isinstance(raw, dict):
        obj = raw
    else:
        return str(raw)
    try:
        return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    except Exception:
        return str(obj)


def _normalize_shell_args(raw: Any) -> tuple[str, str]:
    """셸 명령 인자를 정규화해 (정규화 시그니처, 원문 명령) 튜플로 반환한다."""
    args_dict = _tool_args_dict(raw)
    cmd = ""
    for key in ("command", "cmd", "script", "shell", "input"):
        if isinstance(args_dict.get(key), str):
            cmd = args_dict[key]
            break
    if not cmd:
        cmd = _canonical_args(raw)

    norm = _SLEEP_RE.sub("sleep <N>", cmd)
    norm = _TMP_PATH_RE.sub("/tmp/<TMP>", norm)
    norm = _WIN_TMP_RE.sub("<TMP>", norm)
    norm = _TIMESTAMP_RE.sub("<TS>", norm)
    norm = _DATE_RE.sub("<DATE>", norm)
    norm = _FILENAME_NUM_RE.sub("<N>", norm)
    norm = _WS_RE.sub(" ", norm).strip()
    return norm, cmd.strip()


def _shell_sig_similar(a: str, b: str) -> bool:
    """숫자 접미사·검증 꼬리만 살짝 다른 같은 계열의 변형 셸 명령인지 판정한다."""
    if not a or not b:
        return False
    if a == b:
        return True
    longest = max(len(a), len(b))
    if abs(len(a) - len(b)) > longest * 0.5:
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= _SHELL_SIG_SIMILAR_RATIO


def _normalize_tool_result(text: str) -> str:
    """가드 문구·타임스탬프·소요시간·말단 공백을 제거해 결과 동등성 비교에 사용한다."""
    cleaned = _ALL_GUARD_BLOCK_RE.sub("", text or "")
    cleaned = _TIMESTAMP_RE.sub("<TS>", cleaned)
    cleaned = _DURATION_RE.sub("<DUR>", cleaned)
    cleaned = _BYTES_RE.sub("<BYTES>", cleaned)
    cleaned = _LS_SIZE_RE.sub("<BYTES>", cleaned)
    cleaned = _PID_RE.sub(r"\1 <PID>", cleaned)
    cleaned = _TMP_PATH_RE.sub("/tmp/<TMP>", cleaned)
    cleaned = _WIN_TMP_RE.sub("<TMP>", cleaned)
    cleaned = _FILENAME_NUM_RE.sub("<N>", cleaned)
    cleaned = _DATE_RE.sub("<DATE>", cleaned)
    lines = [line.rstrip() for line in cleaned.strip().splitlines() if line.strip()]
    return "\n".join(lines).strip()


def _is_shell_failure(raw_text: str) -> bool:
    cleaned = _ALL_GUARD_BLOCK_RE.sub("", raw_text or "")
    # v1.6.3: exit_code가 명시돼 있으면 그것이 우선한다(성공 출력 속 "timeout" 설정값 오탐 방지).
    m = re.search(r"(?m)^\s*exit_code\s*[:=]\s*(-?\d+)", cleaned)
    if m:
        return int(m.group(1)) != 0
    return bool(_SHELL_FAIL_RE.search(cleaned))


def _is_exempt_press_key(name: str, args_sig: str) -> bool:
    if "press_key" not in name.lower():
        return False
    try:
        obj = json.loads(args_sig)
    except Exception:
        return False
    if not isinstance(obj, dict):
        return False
    key = str(obj.get("key", "")).strip().lower()
    modifiers = obj.get("modifiers") or []
    if isinstance(modifiers, str):
        modifiers = [modifiers]
    return key in _EXEMPT_KEYS and not modifiers


def _is_turn_boundary(message: dict, placeholder: str = "[이전 스크린샷 생략됨]") -> bool:
    """실제 사용자 발화만 턴 경계로 판정한다(텍스트 없는 이미지 전용·치환된 스크린샷·가드 메시지 제외).

    v1.6.1: 이미지 첨부(user content가 [text, image_url] 파트 리스트) user 메시지도 텍스트가 있으면
    턴 경계로 인정한다 — 예전에는 이미지 파트가 있다는 이유만으로 제외해 [USER-INTENT-LOCK]과
    셸/도구 루프 가드(_analyze_shell_and_tools)가 이미지 턴에서 통째로 건너뛰어졌다(라이브 10:52 증상).
    """
    if message.get("role") != "user":
        return False
    text = _text_of(message.get("content")).strip()
    if not text:
        return False
    # _sanitize가 치환한 이미지 전용 user 메시지가 경계로 오인되는 버그 방지
    non_placeholder = [line.strip() for line in text.splitlines() if line.strip() and line.strip() != placeholder]
    if not non_placeholder:
        return False
    # v1.6.2: 합성 user 메시지(가드 주입·압축 요약·도구 이미지 안내 등)는 실제 사용자 발화가 아니다
    if text.startswith(_SYNTHETIC_USER_PREFIXES):
        return False
    return True


def _tool_args_dict(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


def _target_ids(args: dict) -> tuple[Any, Any]:
    pid = args.get("pid")
    wid = args.get("window_id")
    target = args.get("target")
    if isinstance(target, dict):
        if pid is None:
            pid = target.get("pid")
        if wid is None:
            wid = target.get("window_id")
    return pid, wid


def _detect_blocked_shortcut(args: dict) -> str | None:
    if not isinstance(args, dict):
        return None
    key_raw = args.get("key")
    key = str(key_raw).strip() if key_raw is not None else ""
    mods_raw = args.get("modifiers") or []
    if isinstance(mods_raw, str):
        mods_raw = [mods_raw]
    mods = {str(m).strip().lower() for m in mods_raw if str(m).strip()}
    hit = mods & _CRD_BLOCKED_MODS
    if hit:
        return "+".join(sorted(hit)) + (f"+{key}" if key else "")
    if "+" in key:
        parts = [p.strip().lower() for p in key.split("+") if p.strip()]
        if len(parts) >= 2 and any(p in _CRD_BLOCKED_MODS for p in parts[:-1]):
            return key
    return None


def _loop_guard_target_index(messages: list[Any], placeholder: str) -> int | None:
    last_boundary = -1
    for i, message in enumerate(messages):
        if isinstance(message, dict) and _is_turn_boundary(message, placeholder):
            last_boundary = i
    if last_boundary < 0 or last_boundary + 1 >= len(messages):
        return None

    call_map: dict[str, tuple[str, str]] = {}
    actions: list[dict[str, Any]] = []
    snapshots: list[str] = []
    image_sigs: list[str] = []
    last_tool_index: int | None = None

    for idx in range(last_boundary + 1, len(messages)):
        message = messages[idx]
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        if role == "assistant":
            for tc in (message.get("tool_calls") or []):
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") or {}
                if isinstance(fn, dict) and fn.get("name") and tc.get("id"):
                    call_map[str(tc["id"])] = (str(fn["name"]), _canonical_args(fn.get("arguments", "")))
        elif role == "tool":
            last_tool_index = idx
            text = _tool_result_text(message.get("content"))
            snapshots.extend(_snapshot_revs_from_text(text))
            tc_id = message.get("tool_call_id")
            name, args_sig = call_map.get(str(tc_id), ("", "")) if tc_id is not None else ("", "")
            if not name:
                name = str(message.get("name") or "")
            if name and not _NON_ACTION_TOOL_RE.search(name):
                actions.append({
                    "name": name,
                    "sig": args_sig,
                    "unverified": bool(_UNVERIFIED_RE.search(text)),
                })
        elif role == "user":
            sig = _image_signature(message.get("content"))
            if sig:
                image_sigs.append(sig)

    if last_tool_index is None or len(actions) < 2:
        return None
    last = actions[-1]
    if _is_exempt_press_key(last["name"], last["sig"]):
        return None

    streak = 0
    for action in reversed(actions):
        if action["name"] == last["name"] and action["sig"] == last["sig"]:
            streak += 1
        else:
            break
    if streak < 2:
        return None

    streak_actions = actions[-streak:]
    unverified = any(a["unverified"] for a in streak_actions)
    rev_unchanged = len(snapshots) >= 2 and snapshots[-1] == snapshots[-2]
    if not (unverified or rev_unchanged):
        return None
    if len(image_sigs) >= 2 and image_sigs[-1] != image_sigs[-2]:
        return None
    return last_tool_index


def _crd_shortcut_guard_target(messages: list[Any]) -> tuple[int, str] | None:
    call_map: dict[str, tuple[str, dict]] = {}
    win_crd: dict[tuple[Any, Any], bool] = {}
    pid_crd: dict[Any, bool] = {}
    last_assistant = -1

    for idx, message in enumerate(messages):
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        if role == "assistant":
            last_assistant = idx
            for tc in (message.get("tool_calls") or []):
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") or {}
                if isinstance(fn, dict) and fn.get("name") and tc.get("id") is not None:
                    call_map[str(tc["id"])] = (str(fn["name"]), _tool_args_dict(fn.get("arguments")))
            continue
        if role != "tool":
            continue

        tc_id = message.get("tool_call_id")
        name, args = call_map.get(str(tc_id), (str(message.get("name") or ""), {})) if tc_id is not None else (str(message.get("name") or ""), {})
        low = name.lower()
        text = _tool_result_text(message.get("content"))

        if "get_window_state" in low:
            pid, wid = _target_ids(args)
            if pid is None and wid is None:
                continue
            is_crd = bool(_CRD_URL_RE.search(text) or (_CRD_ACCESS_RE.search(text) and _CRD_DESKTOP_FIELD_RE.search(text)))
            win_crd[(pid, wid)] = is_crd
            if pid is not None:
                pid_crd[pid] = is_crd
        elif "list_windows" in low:
            for line in text.splitlines():
                if not _CRD_WINDOW_TITLE_RE.search(line):
                    continue
                m_wid = _CRD_WINDOW_ID_RE.search(line)
                m_pid = _CRD_PID_RE.search(line)
                if m_wid and m_pid:
                    pid, wid = int(m_pid.group(1)), int(m_wid.group(1))
                    if (pid, wid) not in win_crd:
                        win_crd[(pid, wid)] = True
                        pid_crd[pid] = True

    if last_assistant < 0:
        return None
    round_tools = [
        i for i in range(last_assistant + 1, len(messages))
        if isinstance(messages[i], dict) and messages[i].get("role") == "tool"
    ]
    if not round_tools:
        return None
    target_idx = round_tools[-1]
    if CRD_GUARD_TAG in _text_of(messages[target_idx].get("content")):
        return None

    for i in round_tools:
        msg = messages[i]
        tc_id = msg.get("tool_call_id")
        name, args = call_map.get(str(tc_id), (str(msg.get("name") or ""), {})) if tc_id is not None else (str(msg.get("name") or ""), {})
        if "press_key" not in name.lower():
            continue
        combo = _detect_blocked_shortcut(args)
        if not combo:
            continue
        pid, wid = _target_ids(args)
        is_crd = win_crd.get((pid, wid), False) if wid is not None else (pid_crd.get(pid, False) if pid is not None else False)
        if is_crd:
            return target_idx, combo
    return None


def _analyze_shell_and_tools(
    messages: list[Any],
    placeholder: str,
    pingpong_window: int,
    ssh_host: str,
) -> dict[str, Any] | None:
    """현재 턴의 도구 호출을 분석해 연속 실패·동일 반복·도구 교차 핑퐁·SSH 대상 여부를 계산한다."""
    last_boundary = -1
    for i, message in enumerate(messages):
        if isinstance(message, dict) and _is_turn_boundary(message, placeholder):
            last_boundary = i
    if last_boundary < 0 or last_boundary + 1 >= len(messages):
        return None

    user_goal = _text_of(messages[last_boundary].get("content")).strip()
    call_map: dict[str, tuple[str, Any]] = {}
    actions: list[dict[str, Any]] = []

    for idx in range(last_boundary + 1, len(messages)):
        message = messages[idx]
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        if role == "assistant":
            for tc in (message.get("tool_calls") or []):
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") or {}
                if isinstance(fn, dict) and fn.get("name") and tc.get("id"):
                    call_map[str(tc["id"])] = (str(fn["name"]), fn.get("arguments", ""))
        elif role == "tool":
            tc_id = message.get("tool_call_id")
            name, raw_args = call_map.get(str(tc_id), (str(message.get("name") or ""), "")) if tc_id is not None else (str(message.get("name") or ""), "")
            if not name:
                continue
            raw_text = _tool_result_text(message.get("content"))
            is_shell = bool(_SHELL_TOOL_RE.search(name))
            norm_sig, raw_cmd = _normalize_shell_args(raw_args) if is_shell else (_canonical_args(raw_args), _canonical_args(raw_args))
            actions.append({
                "index": idx,
                "name": name,
                "is_shell": is_shell,
                "norm_sig": norm_sig,
                "raw_cmd": raw_cmd,
                "norm_result": _normalize_tool_result(raw_text),
                "is_fail": _is_shell_failure(raw_text) if is_shell else False,
            })

    if not actions:
        return None

    last = actions[-1]

    # 1) 연속 동일 (도구 + 정규화 인자 + 정규화 결과)
    exact_streak = 0
    for a in reversed(actions):
        if a["name"] == last["name"] and a["norm_sig"] == last["norm_sig"] and a["norm_result"] == last["norm_result"]:
            exact_streak += 1
        else:
            break

    # 2) 연속 셸 실패 streak (같은 명령·같은 결과·숫자만 바뀐 변형 명령이면 결과 미세 차이와 무관하게 누적)
    fail_streak = 0
    if last["is_shell"] and last["is_fail"]:
        for a in reversed(actions):
            if (
                a["is_shell"]
                and a["is_fail"]
                and (
                    a["norm_sig"] == last["norm_sig"]
                    or a["norm_result"] == last["norm_result"]
                    or _shell_sig_similar(a["norm_sig"], last["norm_sig"])
                )
            ):
                fail_streak += 1
            else:
                break

    # 3) 도구 교차 핑퐁 카운터 (최근 pingpong_window회 내 동일 정규화 호출·결과 빈도)
    recent = actions[-max(2, pingpong_window):]
    pingpong_count = sum(
        1 for a in recent
        if a["name"] == last["name"] and a["norm_sig"] == last["norm_sig"] and a["norm_result"] == last["norm_result"]
    )

    is_ssh_target = bool(
        last["is_shell"] and ("ssh " in last["raw_cmd"].lower() or ssh_host in last["raw_cmd"])
    )

    # Glimmer 자문용 요약 컨텍스트
    recent_lines = []
    for a in actions[-6:]:
        res_snip = a["norm_result"].replace("\n", " | ")[:220]
        recent_lines.append(f"- {a['name']}({a['raw_cmd'][:180]}) -> {res_snip}")

    return {
        "target_index": last["index"],
        "is_shell": last["is_shell"],
        "is_fail": last["is_fail"],
        "exact_streak": exact_streak,
        "fail_streak": fail_streak,
        "pingpong_count": pingpong_count,
        "last_name": last["name"],
        "last_cmd": last["raw_cmd"],
        "last_result": last["norm_result"],
        "is_ssh_target": is_ssh_target,
        "user_goal": user_goal[:600],
        "recent_summary": "\n".join(recent_lines),
    }


async def _check_ssh_preflight(host: str, port: int, timeout_sec: float, ttl_sec: int) -> tuple[bool, str]:
    """지정한 SSH 호스트:포트 TCP 연결 가능 여부를 비동기 소켓으로 0.8s 이내 점검(60s 캐시)."""
    now = time.monotonic()
    key = (host, port)
    cached = _SSH_PREFLIGHT_CACHE.get(key)
    if cached and (now - cached[0]) < ttl_sec:
        return cached[1], cached[2]

    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout_sec)
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        _SSH_PREFLIGHT_CACHE[key] = (now, True, "reachable")
        return True, "reachable"
    except Exception as e:
        detail = f"{type(e).__name__}: {e}"
        _SSH_PREFLIGHT_CACHE[key] = (now, False, detail)
        return False, detail


# ==================== v1.5.0: UI 트리 슬라이딩 윈도우·경량 직렬화 + 원문 의도 고정 (함수) ====================
def _tool_call_map(messages: Any) -> dict[str, tuple[str, dict]]:
    """assistant tool_calls에서 call_id -> (도구명, 인자dict) 매핑을 만든다."""
    call_map: dict[str, tuple[str, dict]] = {}
    if not isinstance(messages, list):
        return call_map
    for m in messages:
        if isinstance(m, dict) and m.get("role") == "assistant":
            for tc in (m.get("tool_calls") or []):
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") or {}
                if isinstance(fn, dict) and fn.get("name") and tc.get("id") is not None:
                    call_map[str(tc["id"])] = (str(fn["name"]), _tool_args_dict(fn.get("arguments")))
    return call_map


def _snapshot_revs_from_text(text: str) -> list[str]:
    """툴 결과 텍스트에서 ui_tree_revision 목록을 뽑는다(생략 placeholder의 rev= 포함)."""
    if not text:
        return []
    revs = _UI_REV_RE.findall(text)
    if revs:
        return revs
    if text.strip().startswith(UI_TREE_PLACEHOLDER_PREFIX):
        m = _UI_REV_SHORT_RE.search(text)
        if m:
            return [m.group(1)]
    return []


def _ui_tree_snapshot_meta(text: str) -> dict[str, Any] | None:
    """get_window_state 출력(또는 생략 placeholder)에서 트리 메타를 뽑는다. UI 트리가 아니면 None."""
    if not text:
        return None
    ph = _UI_PLACEHOLDER_RE.match(text.strip())
    if ph:
        return {"placeholder": True, "app": ph.group(1), "rev": ph.group(2), "elements": int(ph.group(3)),
                "window_id": None, "pid": None, "snapshot_id": None}
    mrev = _UI_REV_RE.search(text) or _UI_REV_SHORT_RE.search(text)
    if not mrev:
        return None
    meta: dict[str, Any] = {"placeholder": False, "rev": mrev.group(1), "elements": None,
                            "app": None, "window_id": None, "pid": None, "snapshot_id": None}
    m = _UI_ELEMS_RE.search(text)
    if m:
        meta["elements"] = int(m.group(1))
    m = _UI_WIN_PID_RE.search(text)
    if m:
        meta["window_id"], meta["pid"] = m.group(1), m.group(2)
    m = _UI_SNAPSHOT_RE.search(text)
    if m:
        meta["snapshot_id"] = m.group(1)
    tm = _UI_TITLE_RE.search(text) or _UI_APP_PAIR_RE.search(text)
    if tm:
        meta["app"] = tm.group(1)
    return meta


def _ui_ws_meta(txt: str) -> dict[str, Any] | None:
    """UI 스냅샷 메타. provider_batch로 감싸진 텍스트면 언랩본에서 다시 읽어 app= 이름을 복구한다(v1.6.2)."""
    meta = _ui_tree_snapshot_meta(txt)
    if meta and (meta.get("placeholder") or meta.get("app")):
        return meta
    inner = _unwrap_provider_batch_text(txt)
    if isinstance(inner, str) and inner != txt:
        meta2 = _ui_tree_snapshot_meta(inner)
        if meta2 is not None and (meta2.get("app") or not meta):
            return meta2
    return meta


def _ui_detail_requested(args: Any) -> bool:
    """detail/full_output/verbose=true 또는 tree_format=elements|both면 원본 트리를 보존한다."""
    if not isinstance(args, dict):
        return False
    if any(args.get(k) is True for k in _UI_STATE_TOOL_DETAIL_KEYS):
        return True
    tf = str(args.get("tree_format") or "").strip().lower()
    if tf in ("elements", "both"):
        return True
    # v1.6.2: provider_batch call_tool 인자({"calls":[{"tool_name":..., "params": {...}|JSON str}]}) 안의 개별 요청도 확인
    calls = args.get("calls")
    if isinstance(calls, list):
        for call in calls:
            if not isinstance(call, dict):
                continue
            params = call.get("params")
            if isinstance(params, str):
                try:
                    params = json.loads(params)
                except Exception:
                    continue
            if isinstance(params, dict) and _ui_detail_requested(params):
                return True
    return False


def _ui_tail_is_attr_or_empty(tail: str) -> bool:
    """닫는 따옴표 뒤 꼬리가 빈 문자열·속성([...])·라벨(...)뿐인지 판정한다(문장 중간 따옴표 오인 방지)."""
    t = (tail or "").strip()
    if t == "":
        return True
    if t.startswith("("):
        _lbl, after = _ui_parse_balanced_paren(t)
        return _ui_strip_attrs(after).strip() == ""
    if t.startswith("["):
        t2 = _ui_strip_attrs(t).strip()
        if t2 == "":
            return True
        if t2.startswith("("):
            _lbl, after = _ui_parse_balanced_paren(t2)
            return _ui_strip_attrs(after).strip() == ""
        return False
    return False


def _ui_strip_attrs(s: str) -> str:
    """[actions=[...]] 같은 대괄호 속성 그룹을 중첩 깊이로 제거한다."""
    out: list[str] = []
    depth = 0
    in_str = False
    for ch in s or "":
        if ch == '"':
            in_str = not in_str
            if depth == 0:
                out.append(ch)
        elif not in_str and ch == "[":
            depth += 1
        elif not in_str and ch == "]" and depth > 0:
            depth -= 1
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def _ui_parse_balanced_paren(s: str) -> tuple[str | None, str]:
    """s가 '('로 시작하면 중첩 괄호를 세어 (라벨, 나머지)를 반환한다."""
    t = (s or "").lstrip()
    if not t.startswith("("):
        return None, t
    depth = 0
    for i, ch in enumerate(t):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return t[1:i].strip(), t[i + 1:].strip()
    return t[1:].strip(), ""


def _ui_parse_element(block: list[str]) -> tuple[dict[str, Any] | None, str | None]:
    """트리 요소 블록(첫 줄 `- [id] Role ...` + 값 연속 줄)을 (요소, 남은 노트)로 파싱한다."""
    first = block[0] if block else ""
    m = _UI_ELEMENT_START_RE.match(first)
    if not m:
        return None, None
    idx, role, rest = m.group(1), m.group(2), m.group(3)
    value: str | None = None
    note: str | None = None
    post_label: str | None = None
    remaining = list(block[1:])
    val_pos = rest.find('= "')
    if val_pos >= 0:
        pre = rest[:val_pos]
        s = rest[val_pos + 3:]
        parts: list[str] = []
        ended = False
        tail_after = ""
        while True:
            cand = None
            for i, ch in enumerate(s):
                if ch == '"' and _ui_tail_is_attr_or_empty(s[i + 1:]):
                    cand = i
            if cand is not None:
                parts.append(s[:cand])
                value = "\n".join(parts)
                tail_after = s[cand + 1:]
                ended = True
                break
            parts.append(s)
            if not remaining:
                value = "\n".join(parts)
                break
            s = remaining.pop(0)
        if ended:
            lbl, after = _ui_parse_balanced_paren(tail_after)
            if lbl:
                post_label = lbl
            rest_after = _WS_RE.sub(" ", _ui_strip_attrs(after)).strip()
            if rest_after and not post_label:
                post_label = rest_after
        if remaining:
            tail_txt = "\n".join(remaining).strip()
            if tail_txt:
                note = tail_txt
    else:
        pre = rest
        if remaining:
            tail_txt = "\n".join(remaining).strip()
            if tail_txt:
                note = tail_txt
    pre_clean = _WS_RE.sub(" ", _ui_strip_attrs(pre or "")).strip()
    label = None
    if pre_clean.startswith("(") and pre_clean.endswith(")"):
        label = pre_clean[1:-1].strip()
    elif pre_clean.startswith('"') and pre_clean.endswith('"') and len(pre_clean) >= 2:
        label = pre_clean[1:-1].strip()
    elif pre_clean:
        label = pre_clean
    if label and label.lower().startswith("menus collapsed"):
        label = "menus collapsed"
    if post_label and post_label.lower().startswith("menus collapsed"):
        post_label = "menus collapsed"
    return {"id": idx, "role": role, "label": label, "post_label": post_label, "value": value}, note


def _ui_format_element(item: dict[str, Any]) -> str:
    role = str(item.get("role") or "?")
    short_role = role[2:] if role.startswith("AX") else role
    label = item.get("label")
    post_label = item.get("post_label")
    value = item.get("value")
    v = None if value is None else str(value).replace("\n", "\\n")
    if short_role == "StaticText" and item.get("id") is None and not label and v is not None:
        seg = f'"{v}"'
        if post_label:
            seg += f" ({post_label})"
        return seg
    seg = ""
    if item.get("id") is not None:
        seg += f"[{item['id']}] "
    seg += short_role
    if label:
        seg += f" ({label})"
    if v is not None:
        seg += f'="{v}"'
    if post_label:
        seg += f" ({post_label})"
    return seg


def _slim_ui_tree_markdown(tree: str) -> str:
    """cua-driver get_window_state Markdown 트리를 1요소 1줄 경량 형식으로 바꾼다.

    - 요소 라인: `[id] Role (label) = "value"` (들여쓰기·actions/custom_actions/help 등 속성 제거)
    - 값(채팅 메시지 본문 등)은 글자 누락 없이 그대로 보존(줄바꿈만 literal \\n 로 압축)
    - 빈 컨테이너/메뉴 collapsed 안내는 축약
    """
    if not tree:
        return tree
    lines = tree.splitlines()
    start = None
    for i, l in enumerate(lines):
        if _UI_ELEMENT_START_RE.match(l):
            start = i
            break
    if start is None:
        return tree
    meta = _ui_tree_snapshot_meta(tree) or {}
    header = None
    for l in lines[:start]:
        m = _UI_HEADER_LINE_RE.match(l)
        if m:
            header = m.group(1).strip()
            break
    out_lines: list[str] = []
    if header:
        if meta.get("app") and "app=" not in header:
            header = header + f' app="{meta["app"]}"'
        out_lines.append(header)
    elif meta.get("rev"):
        out_lines.append("rev=" + str(meta.get("rev")))
    if meta.get("snapshot_id"):
        out_lines.append(f"element_token = {meta['snapshot_id']}:N")
    blocks: list[list[str]] = []
    cur: list[str] | None = None
    for l in lines[start:]:
        if re.match(r"^\s*- ", l):
            if cur:
                blocks.append(cur)
            cur = [l]
        elif cur is not None:
            cur.append(l)
    if cur:
        blocks.append(cur)
    notes: list[str] = []
    for block in blocks:
        item, note = _ui_parse_element(block)
        if note:
            if "PARTIAL TREE" in note:
                notes.append("⚠️ PARTIAL TREE: node budget cut (retry larger max_elements or use query)")
            else:
                notes.append(note.strip())
        if item is not None:
            out_lines.append(_ui_format_element(item))
    out_lines.extend(notes)
    return "\n".join(out_lines)


def _ui_json_decode_fragment(s: str) -> str:
    """JSON 문자열 본문(이스케이프 포함, 절단 포함)을 파이썬 문자열로 복원한다."""
    out: list[str] = []
    i = 0
    n = len(s or "")
    while i < n:
        c = s[i]
        if c == "\\" and i + 1 < n:
            nxt = s[i + 1]
            if nxt == "n":
                out.append("\n")
                i += 2
                continue
            if nxt == "t":
                out.append("\t")
                i += 2
                continue
            if nxt == "r":
                out.append("\r")
                i += 2
                continue
            if nxt == '"':
                out.append('"')
                i += 2
                continue
            if nxt == "\\":
                out.append("\\")
                i += 2
                continue
            if nxt == "/":
                out.append("/")
                i += 2
                continue
            if nxt == "u" and i + 6 <= n:
                try:
                    out.append(chr(int(s[i + 2:i + 6], 16)))
                    i += 6
                    continue
                except Exception:
                    pass
        out.append(c)
        i += 1
    return "".join(out)


def _slim_window_state_text(text: str) -> str:
    """get_window_state/get_desktop_state 결과 텍스트에서 AX 트리만 경량화한다(이미지·다른 파트는 그대로)."""
    if not text or not _UI_REV_RE.search(text):
        return text
    try:
        obj = json.loads(text)
    except Exception:
        obj = None
    if isinstance(obj, dict) and isinstance(obj.get("results"), list):
        res = obj["results"]
        changed = False
        for i, part in enumerate(res):
            if isinstance(part, str) and _UI_REV_RE.search(part):
                slimmed = _slim_ui_tree_markdown(part)
                if slimmed != part:
                    res[i] = slimmed
                    changed = True
        if changed:
            return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        return text
    # 절단(예: tools.output_max_chars)으로 JSON 파싱이 실패한 경우에만 트리 문자열부터 복원해 경량화.
    # (JSON 뒤에 가드 문구가 붙은 이미 처리된 텍스트는 건드리지 않는다)
    if not _UI_TRUNCATED_RE.search(text):
        return text
    m = re.search(r"window_id=\d+", text)
    if not m:
        return text
    start = m.start()
    qpos = text.rfind('"', 0, start)
    raw_tree = text[qpos + 1:] if qpos >= 0 else text[start:]
    truncated = False
    tm = _UI_TRUNCATED_RE.search(raw_tree)
    if tm:
        raw_tree = raw_tree[:tm.start()]
        truncated = True
    tree = _ui_json_decode_fragment(raw_tree)
    slim = _slim_ui_tree_markdown(tree)
    if truncated:
        slim += "\n[원본 출력 상한에서 절단된 트리를 경량화 후 재구성]"
    enc = json.dumps(slim, ensure_ascii=False)
    if qpos >= 0:
        return text[:qpos] + enc + "]}"
    return enc


def _slim_provider_batch_ui_text(text: str) -> str:
    """provider_batch JSON 앵벨로프로 감싸진 get_window_state 출력을 언랩→UI 트리 슬림→원래 구조로 재래핑한다(v1.6.2).

    output 파트 안의 UI 트리 텍스트만 슬림하고 이미지·비-UI 텍스트·앞뒤 가드 문구는 그대로 둔다.
    """
    found = _find_provider_batch_envelope(text)
    if found is None:
        return text
    prefix, obj, suffix = found
    results = obj.get("results")
    if not isinstance(results, list):
        return text
    changed = False
    for entry in results:
        if not isinstance(entry, dict):
            continue
        out = entry.get("output")
        if isinstance(out, str):
            if _UI_REV_RE.search(out):
                slimmed = _slim_window_state_text(out)
                if slimmed != out:
                    entry["output"] = slimmed
                    changed = True
        elif isinstance(out, list):
            for j, part in enumerate(out):
                if isinstance(part, str):
                    if _UI_REV_RE.search(part):
                        slimmed = _slim_window_state_text(part)
                        if slimmed != part:
                            out[j] = slimmed
                            changed = True
                elif isinstance(part, dict):
                    ptype = part.get("type")
                    ptext = part.get("text")
                    if (
                        isinstance(ptext, str)
                        and (ptype in _TEXT_PART_TYPES or ptype is None)
                        and _UI_REV_RE.search(ptext)
                    ):
                        slimmed = _slim_window_state_text(ptext)
                        if slimmed != ptext:
                            part["text"] = slimmed
                            changed = True
    if not changed:
        return text
    return prefix + json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + suffix


def _slim_ws_content_parts(content: list[Any]) -> list[Any]:
    """content 파트 리스트에서 텍스트 파트의 UI 트리(또는 provider_batch 래핑 트리)만 슬림하고 이미지 파트는 보존한다(v1.6.2)."""
    changed = False
    new_parts = list(content)
    for i, part in enumerate(new_parts):
        if isinstance(part, str):
            if not _UI_REV_RE.search(part):
                continue
            slimmed = _slim_window_state_text(part)
            if slimmed == part:
                slimmed = _slim_provider_batch_ui_text(part)
            if slimmed != part:
                new_parts[i] = slimmed
                changed = True
        elif isinstance(part, dict):
            ptype = part.get("type")
            ptext = part.get("text")
            if not (isinstance(ptext, str) and _UI_REV_RE.search(ptext)):
                continue
            if ptype in _TEXT_PART_TYPES or ptype is None:
                slimmed = _slim_window_state_text(ptext)
                if slimmed == ptext:
                    slimmed = _slim_provider_batch_ui_text(ptext)
                if slimmed != ptext:
                    new_parts[i] = {**part, "text": slimmed}
                    changed = True
    return new_parts if changed else content


def _ui_rewrite_messages(messages: list[Any], keep_latest: int = 1, slim_enabled: bool = True) -> list[Any]:
    """(1) 모든 UI 트리 스냅샷을 경량화(detail 요청은 원본 보존), (2) 최신 keep_latest개 외에는 1줄 placeholder."""
    call_map = _tool_call_map(messages)
    new_msgs = list(messages)
    changed = False

    def _is_ws_tool(m: dict) -> bool:
        txt = _text_of(m.get("content"))
        if not txt:
            return False
        name, _args = call_map.get(str(m.get("tool_call_id")), (str(m.get("name") or ""), {}))
        return (
            bool(_UI_WINDOW_STATE_TOOL_RE.search(name or ""))
            or bool(_UI_REV_RE.search(txt))
            or txt.strip().startswith(UI_TREE_PLACEHOLDER_PREFIX)
        )

    if slim_enabled:
        for i, m in enumerate(new_msgs):
            if not isinstance(m, dict) or m.get("role") != "tool":
                continue
            content = m.get("content")
            txt = _text_of(content)
            if not txt or txt.strip().startswith(UI_TREE_PLACEHOLDER_PREFIX):
                continue
            _name, args = call_map.get(str(m.get("tool_call_id")), (str(m.get("name") or ""), {}))
            if not _is_ws_tool(m):
                continue
            if _ui_detail_requested(args):
                continue
            if isinstance(content, list):
                # v1.6.2: 파트 리스트 content는 텍스트 파트만 슬림해 이미지 파트를 보존한다
                new_content = _slim_ws_content_parts(content)
                if new_content is not content:
                    new_msgs[i] = {**m, "content": new_content}
                    changed = True
                continue
            slimmed = _slim_window_state_text(txt)
            if slimmed == txt:
                # v1.6.2: provider_batch JSON으로 감싸진 get_window_state 출력은 언랩→슬림→재래핑
                slimmed = _slim_provider_batch_ui_text(txt)
            if slimmed != txt:
                new_msgs[i] = {**m, "content": slimmed}
                changed = True

    snap_idxs: list[int] = []
    for i, m in enumerate(new_msgs):
        if not isinstance(m, dict) or m.get("role") != "tool":
            continue
        if not _is_ws_tool(m):
            continue
        txt = _text_of(m.get("content"))
        if _ui_ws_meta(txt):
            snap_idxs.append(i)
    keep = max(1, int(keep_latest or 1))
    if len(snap_idxs) > keep:
        for i in snap_idxs[:-keep]:
            m = new_msgs[i]
            txt = _text_of(m.get("content"))
            if txt.strip().startswith(UI_TREE_PLACEHOLDER_PREFIX):
                continue
            meta = _ui_ws_meta(txt) or {}
            app = (meta.get("app") or "").strip() or "window"
            ph = (
                f"[이전 UI 트리 생략: app={app[:40]}, rev={meta.get('rev', '?')}, "
                f"elements={meta.get('elements', '?')}]"
            )
            new_msgs[i] = {**m, "content": ph}
            changed = True
    return new_msgs if changed else messages


def _same_rev_snapshot_guard(messages: list[Any], placeholder: str = "[이전 스크린샷 생략됨]") -> tuple[int, dict[str, Any]] | None:
    """같은 창(pid, window_id)을 같은 ui_tree_revision으로 다시 스냅샷하면(인자만 달라도) [LOOP-GUARD] 대상."""
    last_boundary = -1
    for i, message in enumerate(messages):
        if isinstance(message, dict) and _is_turn_boundary(message, placeholder):
            last_boundary = i
    if last_boundary < 0 or last_boundary + 1 >= len(messages):
        return None
    call_map = _tool_call_map(messages)
    snaps: list[dict[str, Any]] = []
    for idx in range(last_boundary + 1, len(messages)):
        message = messages[idx]
        if not isinstance(message, dict) or message.get("role") != "tool":
            continue
        txt = _tool_result_text(message.get("content"))
        name, args = call_map.get(str(message.get("tool_call_id")), (str(message.get("name") or ""), {}))
        if not (
            _UI_WINDOW_STATE_TOOL_RE.search(name or "")
            or _UI_REV_RE.search(txt)
            or txt.strip().startswith(UI_TREE_PLACEHOLDER_PREFIX)
        ):
            continue
        meta = _ui_tree_snapshot_meta(txt)
        if not meta or not meta.get("rev"):
            continue
        pid, wid = _target_ids(args)
        if pid is not None and wid is not None:
            win = (str(pid), str(wid))
        else:
            win = (str(meta.get("pid")), str(meta.get("window_id")))
        snaps.append({"idx": idx, "rev": str(meta["rev"]), "win": win,
                      "placeholder": bool(meta.get("placeholder"))})
    if len(snaps) < 2:
        return None
    last = snaps[-1]
    if last["placeholder"]:
        return None
    prior = [s for s in snaps[:-1] if s["rev"] == last["rev"] and s["win"] == last["win"]]
    if not prior:
        return None
    return last["idx"], {"rev": last["rev"], "count": len(prior) + 1, "win": last["win"]}


def classify_turn_intent(user_text: str, prev_assistant_text: str = "") -> IntentMode:
    """최신 사용자 발화(원문)와 직전 Assistant 발화만으로 현재 턴의 UI 쓰기 권한을 판별한다.

    컴팩션 요약문은 입력으로 받지 않아 과거 요약에 의한 의도 왜곡을 차단한다.
    반환: READ_ONLY / DRAFT_ONLY / WRITE_ALLOWED / NEUTRAL
    """
    raw = (user_text or "").strip()
    if not raw or _BG_TASK_PROMPT_RE.search(raw):
        return "NEUTRAL"

    # (1) 짧은 긍정 승인 응답(예: "응", "네")은 직전 Assistant의 마지막 제안 문맥으로 판별
    if len(raw) <= _SHORT_CONFIRM_MAX_LEN and _SHORT_CONFIRM_RE.match(raw):
        tail_ctx = (prev_assistant_text or "").strip()[-200:]
        if _ASSISTANT_WRITE_OFFER_RE.search(tail_ctx):
            return "WRITE_ALLOWED"
        if _ASSISTANT_READ_OFFER_RE.search(tail_ctx):
            return "READ_ONLY"
        return "NEUTRAL"

    # (2) 인용구 마스킹
    masked = mask_quoted_text(raw)

    # (3) 부정 쓰기/전송 절 탐지 후 텍스트에서 제거 (오탐 방지)
    has_no_send = bool(_NO_SEND_RE.search(masked))
    cleaned = _NO_SEND_RE.sub(" ", masked)
    cleaned = _NEG_WRITE_RE.sub(" ", cleaned)

    has_send_write = bool(_SEND_WRITE_RE.search(cleaned))
    has_draft_type = bool(_DRAFT_TYPE_RE.search(cleaned))
    has_read = bool(_READ_RE.search(cleaned))

    # (4) 우선순위 판정
    if has_no_send:
        # "적어두고 보내진 마" / "초안만 입력해줘" -> 입력 허용, Return·전송만 금지
        if has_draft_type or "입력창" in cleaned or "초안" in masked:
            return "DRAFT_ONLY"
        # "보내지 말고 읽어줘" -> 완전 읽기 전용
        return "READ_ONLY"

    if has_send_write or has_draft_type:
        return "WRITE_ALLOWED"

    if has_read:
        return "READ_ONLY"

    return "NEUTRAL"


def _has_write_intent(text: str) -> bool:
    """v1.5.1 호환: 쓰기/전송/초안 명령이 있는지(WRITE_ALLOWED)."""
    return classify_turn_intent(text) == "WRITE_ALLOWED"


def _is_read_only_intent(text: str, prev_assistant_text: str = "") -> bool:
    """v1.5.1 호환: 읽기 전용 의도인지(READ_ONLY). 짧은 승인은 직전 제안 문맥을 함께 본다."""
    return classify_turn_intent(text, prev_assistant_text) == "READ_ONLY"


def _recent_user_texts(
    messages: list[Any],
    limit: int = _INTENT_LOCK_MAX_USERS,
    placeholder: str = "[이전 스크린샷 생략됨]",
) -> list[str]:
    texts: list[str] = []
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if isinstance(m, dict) and _is_turn_boundary(m, placeholder):
            t = _text_of(m.get("content")).strip()
            if t:
                texts.append(t)
                if len(texts) >= limit:
                    break
    texts.reverse()
    return texts


def _prev_assistant_text(
    messages: list[Any], boundary_idx: int, placeholder: str = "[이전 스크린샷 생략됨]"
) -> str:
    """최신 user 경계(boundary_idx) 직전의 assistant 텍스트(가장 가까운 비어 있지 않은 것)."""
    for i in range(boundary_idx - 1, -1, -1):
        m = messages[i]
        if isinstance(m, dict) and m.get("role") == "assistant":
            t = _text_of(m.get("content")).strip()
            if t:
                return t
    return ""


def _is_type_risk_action(name: str, args: Any) -> bool:
    low = (name or "").lower()
    return "type_text" in low or "type-text" in low


def _is_return_key_action(name: str, args: Any) -> bool:
    """press_key Return/Enter(전송 계열) 도구 호출인지."""
    low = (name or "").lower()
    if "press_key" in low or "press-key" in low or "hotkey" in low:
        d = args if isinstance(args, dict) else {}
        key = str(d.get("key") or "").strip().lower()
        if _SEND_RISK_KEY_RE.match(key) or key.endswith("return") or key.endswith("enter"):
            return True
    return False


def _is_send_risk_action(name: str, args: Any) -> bool:
    """입력·전송 계열(비가역에 가까운) 도구 호출인지: type_text, press_key Return/Enter."""
    return _is_type_risk_action(name, args) or _is_return_key_action(name, args)


def _turn_intent_context(
    messages: list[Any], placeholder: str = "[이전 스크린샷 생략됨]"
) -> dict[str, Any]:
    """마지막 user 경계 이후 턴의 (모드, 최신 사용자 원문, 직전 assistant, 위험 행동 여부)를 모은다."""
    last_boundary = -1
    last_user_text = ""
    for i, m in enumerate(messages):
        if isinstance(m, dict) and _is_turn_boundary(m, placeholder):
            last_boundary = i
            last_user_text = _text_of(m.get("content")).strip()
    ctx: dict[str, Any] = {
        "boundary": last_boundary,
        "user_text": last_user_text,
        "prev_assistant": "",
        "mode": "NEUTRAL",
        "type_risk": False,
        "send_risk": False,
        "last_tool_idx": None,
    }
    if last_boundary < 0 or last_boundary + 1 >= len(messages):
        return ctx
    prev = _prev_assistant_text(messages, last_boundary, placeholder)
    mode = classify_turn_intent(last_user_text, prev)
    call_map = _tool_call_map(messages)
    type_risk = False
    send_risk = False
    last_tool_idx = None
    for idx in range(last_boundary + 1, len(messages)):
        m = messages[idx]
        if not isinstance(m, dict):
            continue
        if m.get("role") == "assistant":
            for tc in (m.get("tool_calls") or []):
                fn = tc.get("function") or {}
                if isinstance(fn, dict):
                    nm = str(fn.get("name") or "")
                    args = _tool_args_dict(fn.get("arguments"))
                    if _is_type_risk_action(nm, args):
                        type_risk = True
                    if _is_return_key_action(nm, args):
                        send_risk = True
        elif m.get("role") == "tool":
            last_tool_idx = idx
            nm, args = call_map.get(str(m.get("tool_call_id")), (str(m.get("name") or ""), {}))
            if _is_type_risk_action(nm, args):
                type_risk = True
            if _is_return_key_action(nm, args):
                send_risk = True
    ctx.update({
        "prev_assistant": prev,
        "mode": mode,
        "type_risk": type_risk,
        "send_risk": send_risk,
        "last_tool_idx": last_tool_idx,
    })
    return ctx


def _read_intent_guard_target(
    messages: list[Any], placeholder: str = "[이전 스크린샷 생략됨]"
) -> tuple[int, str] | None:
    """읽기 전용 의도 턴에서 입력/전송 도구 호출이 있었으면 (마지막 tool 메시지 idx, 사용자 원문)을 반환."""
    ctx = _turn_intent_context(messages, placeholder)
    if ctx["mode"] != "READ_ONLY" or ctx["last_tool_idx"] is None:
        return None
    if not (ctx["type_risk"] or ctx["send_risk"]):
        return None
    return ctx["last_tool_idx"], ctx["user_text"]


# ==================== v1.5.2: get_window_state 도구 설명 경계 1줄 ====================
WINDOW_STATE_BOUNDARY_SENTENCE = (
    "Read currently visible on-screen UI/text of a running macOS app window. "
    "Do NOT use for logs, configs, local files, code, or SSH."
)
_WINDOW_STATE_TOOL_NAME_HINT = "get_window_state"


def _apply_window_state_tool_boundary(body: Any) -> Any:
    """요청 body["tools"]의 get_window_state 도구 설명 끝에 비GUI 오호출 방지 경계 1줄을 멱등 추가한다.

    설명(description)만 바꾸며 이름·파라미터·도구 수·메시지(시스템 프롬프트 포함)는 건드리지 않는다.
    """
    if not isinstance(body, dict):
        return body
    tools = body.get("tools")
    if not isinstance(tools, list) or not tools:
        return body
    changed = False
    new_tools: list[Any] = []
    for t in tools:
        if isinstance(t, dict):
            fn = t.get("function") if isinstance(t.get("function"), dict) else t
            name = str(fn.get("name") or "")
            desc = fn.get("description")
            if (
                _WINDOW_STATE_TOOL_NAME_HINT in name.lower()
                and isinstance(desc, str)
                and WINDOW_STATE_BOUNDARY_SENTENCE not in desc
            ):
                new_fn = dict(fn)
                new_fn["description"] = desc.rstrip() + "\n\n" + WINDOW_STATE_BOUNDARY_SENTENCE
                if fn is not t:
                    nt = dict(t)
                    nt["function"] = new_fn
                else:
                    nt = new_fn
                new_tools.append(nt)
                changed = True
                continue
        new_tools.append(t)
    if not changed:
        return body
    return {**body, "tools": new_tools}

# ==================== v1.5.4: 대형 도구 스키마 설명 압축 ====================
# cua-driver 바이너리는 수정할 수 없으므로 요청 body["tools"]의 설명 문자열만
# 핵심 계약(이름·타입·enum·기본값·required·파라미터 구조)을 그대로 둔 채 압축한다.
# 대상은 cua-driver 0.73.7 의 장황한 원문(prefix로 식별)과 이미 압축된 문구뿐이며,
# 그 밖의 도구·설명은 바이트 그대로 둔다. 멱등(같은 입력 → 같은 출력).
_TOOL_SCHEMA_COMPACT: dict[str, dict[str, Any]] = {
    "tool_get_window_state_post": {
        "match_prefix": 'Snapshot a window: the accessibility tree plus a screenshot. By default the tree is ONE compact Markdown rendering',
        "description": 'Snapshot a macOS app window: AX tree + screenshot. Default compact Markdown; row `[N]` = element_token `<snapshot_id>:N` (pass token to click/type_text/press_key). tree_format: markdown | elements | both (~2x). Start narrow: max_elements (default 250), query (substring, `a|b` = either), max_depth. Re-reads: since:"latest" or a prior snapshot_id returns only changes (+ ~ -) with a NEW snapshot_id. include_screenshot:false = tree only; include_accessibility_tree:false = screenshot only. Errors: window_id_not_found; window_owner_pid_mismatch (names the real owner_pid; Open/Save panels belong to a panel service); degraded_reason ax_window_unresolved / ax_app_launching = empty tree (re-snapshot; for an app\'s own popup menu snapshot ax_host_window_id); app_unresponsive = wait; screen_locked = wake/unlock the Mac. AX trees can be wrong on Electron/Catalyst/virtualized surfaces: cross-check the screenshot.',
        "param_desc": {
        'capture_mode': 'DEPRECATED, ignored.',
        'display_only': 'Display-only pixels (not actionable).',
        'full_output': 'Full response; not with since.',
        'include_accessibility_tree': 'false = screenshot only.',
        'include_screenshot': 'false = tree only.',
        'max_depth': 'Depth cap. Default 25.',
        'max_dimension': 'Screenshot long-edge cap (px).',
        'max_elements': 'Node cap. Default 250 (2000 with full_output).',
        'max_image_dimension': 'Screenshot long-edge override (px); 0 = native.',
        'pid': 'Process ID.',
        'query': 'Substring filter; `a|b` = either.',
        'screenshot_format': 'png (default) | jpeg.',
        'screenshot_out_file': 'Write screenshot to this path.',
        'screenshot_quality': 'JPEG quality 1-95. Default 85.',
        'session': 'Session label.',
        'since': 'Prior snapshot_id or "latest": diff only.',
        'timeout_ms': 'Walk budget (ms). Default 1000.',
        'tree_format': 'markdown | elements | both.',
        'verbose': 'Extra notes.',
        'window_id': 'Window ID from list_windows.',
    },
    },
    "tool_list_windows_post": {
        "match_prefix": 'List top-level windows known to WindowServer',
        "description": 'List windows known to WindowServer (incl. off-screen): without pid, normal windows + modal panels; with pid, every layer. Filter with app or pid (an unfiltered call lists every window). Skip kind "window_sharing_indicator". Per record: window_id, pid, app_name, title, bounds, layer, z_index, is_on_screen, space_ids, current_space_id, on_current_space. Frontmost = max z_index (null = unknown).',
        "param_desc": {
        'app': 'Name substring (case-insensitive) or bundle id.',
        'on_screen_only': 'Current Space only.',
        'pid': 'Only this pid, every layer.',
        'session': 'Session label.',
    },
    },
}


def _compress_heavy_tool_schemas(body: Any) -> Any:
    """요청 body["tools"]의 대형 cua-driver 도구 설명을 압축한다(멱등).

    이름·파라미터 구조·타입·enum·기본값·required 는 건드리지 않고 description 문자열만 바꾼다.
    """
    if not isinstance(body, dict):
        return body
    tools = body.get("tools")
    if not isinstance(tools, list) or not tools:
        return body
    changed = False
    new_tools: list[Any] = []
    for t in tools:
        if isinstance(t, dict):
            fn = t.get("function") if isinstance(t.get("function"), dict) else t
            name = str(fn.get("name") or "")
            spec = _TOOL_SCHEMA_COMPACT.get(name)
            desc = fn.get("description")
            if (
                spec
                and isinstance(desc, str)
                and (
                    desc.startswith(spec["match_prefix"])
                    or desc == spec["description"]
                    or desc == spec["description"] + "\n\n" + WINDOW_STATE_BOUNDARY_SENTENCE
                )
            ):
                new_fn = dict(fn)
                new_fn["description"] = spec["description"]
                params = fn.get("parameters")
                if isinstance(params, dict) and isinstance(params.get("properties"), dict):
                    new_props = {}
                    for k, v in params["properties"].items():
                        pdesc = spec["param_desc"].get(k)
                        if pdesc and isinstance(v, dict) and isinstance(v.get("description"), str):
                            nv = dict(v)
                            nv["description"] = pdesc
                            new_props[k] = nv
                        else:
                            new_props[k] = v
                    new_params = dict(params)
                    new_params["properties"] = new_props
                    new_fn["parameters"] = new_params
                if fn is not t:
                    nt = dict(t)
                    nt["function"] = new_fn
                else:
                    nt = new_fn
                new_tools.append(nt)
                changed = True
                continue
        new_tools.append(t)
    if not changed:
        return body
    return {**body, "tools": new_tools}


# ==================== v1.5.5: 메신저 긴 한글·여러 줄 입력은 pbcopy → ⌘V ====================
KAKAO_PASTE_GUARD_TAG = "[MESSENGER-PASTE-GUARD]"
_MESSENGER_PASTE_RULE_TEXT = (
    "긴 글·한글·여러 줄(줄바꿈)을 카카오톡·피클 등 메신저에 입력할 때는 이 도구(tool_type_text_post)를 쓰지 마세요"
    "(특히 delivery_mode:\"foreground\" 0ms 키입력은 한글 조합·줄바꿈이 4줄 전후로 씹힘). "
    "대신 ① tool_run_shell_post로 `LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 pbcopy <<'QURI_EOF'` 줄 아래에 보낼 원문을 그대로 넣고 그 아래 `QURI_EOF`로 닫아 클립보드 복사 → "
    "② tool_press_key_post(key=\"v\", modifiers=[\"cmd\"], pid, window_id)로 붙여넣기 — 반드시 복수형 배열 modifiers:[\"cmd\"] 명시(단수 modifier:\"cmd\"는 무시되어 한글 'ㅍ'만 찍힘) → "
    "③ tool_get_window_state_post로 입력창에 전문이 그대로 들어갔는지 확인한 뒤에만 Enter(Return) 1회로 전송하세요. "
    "이미지는 같은 방식으로 `osascript -e 'set the clipboard to (read (POSIX file \"/abs/path.png\") as «class PNGf»)'`로 클립보드에 올린 뒤 "
    "tool_press_key_post(key=\"v\", modifiers=[\"cmd\"], pid, window_id)로 붙여넣으세요(실패 시 카톡 + 첨부 버튼 사용)."
)
TYPE_TEXT_MESSENGER_PASTE_RULE = "메신저 긴 한글·여러 줄 입력(pbcopy→⌘V): " + _MESSENGER_PASTE_RULE_TEXT
KAKAO_PASTE_GUARD_RULE = "\n" + KAKAO_PASTE_GUARD_TAG + " " + TYPE_TEXT_MESSENGER_PASTE_RULE
_TYPE_TEXT_TOOL_NAME = "tool_type_text_post"
_TYPE_TEXT_TOOL_PREFIX = "Insert text via `AXSetAttribute(kAXSelectedText)` into the element given by `element_token`"
_MESSENGER_CONTEXT_RE = re.compile(r"카카오톡|카톡|KakaoTalk|메시지\s*입력", re.IGNORECASE)
_MESSENGER_SCAN_MAX_MESSAGES = 60


def _apply_type_text_paste_rule(body: Any) -> Any:
    """요청 body["tools"]의 tool_type_text_post 설명 끝에 메신저 pbcopy→⌘V 규칙을 멱등 추가한다.

    cua-driver 원문 설명(prefix로 식별)에만 적용한다. 이름·파라미터·도구 수·메시지(시스템 프롬프트 포함)는 건드리지 않는다.
    """
    if not isinstance(body, dict):
        return body
    tools = body.get("tools")
    if not isinstance(tools, list) or not tools:
        return body
    changed = False
    new_tools: list[Any] = []
    for t in tools:
        if isinstance(t, dict):
            fn = t.get("function") if isinstance(t.get("function"), dict) else t
            name = str(fn.get("name") or "")
            desc = fn.get("description")
            if (
                name == _TYPE_TEXT_TOOL_NAME
                and isinstance(desc, str)
                and desc.startswith(_TYPE_TEXT_TOOL_PREFIX)
                and TYPE_TEXT_MESSENGER_PASTE_RULE not in desc
            ):
                new_fn = dict(fn)
                new_fn["description"] = desc.rstrip() + "\n\n" + TYPE_TEXT_MESSENGER_PASTE_RULE
                if fn is not t:
                    nt = dict(t)
                    nt["function"] = new_fn
                else:
                    nt = new_fn
                new_tools.append(nt)
                changed = True
                continue
        new_tools.append(t)
    if not changed:
        return body
    return {**body, "tools": new_tools}


def _is_messenger_context(messages: list[Any], max_messages: int = _MESSENGER_SCAN_MAX_MESSAGES) -> bool:
    """최근 메시지들(본문·도구 호출 인자)에 카카오톡·메시지 입력 등 메신저 문맥 신호가 있는지 본다."""
    if not isinstance(messages, list):
        return False
    seen = 0
    for m in reversed(messages):
        if seen >= max_messages:
            break
        if not isinstance(m, dict):
            continue
        seen += 1
        t = _text_of(m.get("content"))
        if t and _MESSENGER_CONTEXT_RE.search(t[:20000]):
            return True
        for tc in (m.get("tool_calls") or []):
            fn = tc.get("function") if isinstance(tc, dict) else None
            if isinstance(fn, dict):
                args = str(fn.get("arguments") or "")[:2000]
                if _MESSENGER_CONTEXT_RE.search(args):
                    return True
    return False


def _messenger_paste_guard_target(messages: list[Any], placeholder: str = "[이전 스크린샷 생략됨]") -> int | None:
    """메신저 문맥이고 읽기 전용이 아닌 턴이면 규칙을 붙일 마지막 메시지 index를 돌려준다."""
    if not isinstance(messages, list) or not messages:
        return None
    if not _is_messenger_context(messages):
        return None
    ctx = _turn_intent_context(messages, placeholder)
    mode = ctx.get("mode") or "NEUTRAL"
    if mode == "NEUTRAL":
        # 첫 요청처럼 user 메시지 뒤에 assistant/tool 이 아직 없으면 ctx.mode 가 NEUTRAL 이므로 원문으로 직접 판별
        mode = classify_turn_intent(ctx.get("user_text") or "", ctx.get("prev_assistant") or "")
    if mode == "READ_ONLY":
        return None
    return len(messages) - 1


# ==================== v1.6.0: 극한 하네스 1·2순위 ====================
# 1순위: 2단계 턴 서킷 브레이커([TURN-BRAKE] Soft→Hard) + 경로 스코프 차단(SCOPE_VIOLATION) + [TOOL-ENVELOPE] 계약
# 2순위: 도구 출력 Head/Tail 다이제스트(3,000자 초과 → 앞 1,200자 + 뒤 1,500자, 원본 /tmp/quri_logs 오프로드)
TURN_BRAKE_TAG = "[TURN-BRAKE]"
TURN_BRAKE_SOFT_MESSAGE = (
    "\n[TURN-BRAKE] 현재 시도에서 진전이 없거나 호출 한도에 근접했습니다. "
    "새 탐색·우회 시도를 중단하고 지금까지 확인된 사실과 실패 원인만 사용자에게 짧게 보고하세요."
)
TURN_BRAKE_HARD_ENVELOPE: dict[str, Any] = {
    "status": "harness_halted",
    "reason": "TURN_LIMIT_OR_LOOP",
    "action": "도구 실행이 잠겼습니다. 추가 호출 없이 현재까지의 결과와 막힌 지점을 사용자에게 보고하세요.",
}
TURN_BRAKE_HARD_MESSAGE = "\n" + TURN_BRAKE_TAG + " " + json.dumps(TURN_BRAKE_HARD_ENVELOPE, ensure_ascii=False)
TOOL_ENVELOPE_TAG = "[TOOL-ENVELOPE]"
# v1.6.2: 합성 user 메시지(가드 주입·압축 요약·도구 이미지 안내 등)는 실제 사용자 발화가 아니므로 턴 경계에서 제외한다.
# _is_turn_boundary와 _harness_turn_boundary_index(_evaluate_turn_brake)가 이 한 기준을 함께 쓴다.
_SYNTHETIC_USER_PREFIXES = (
    SHELL_LOOP_GUARD_TAG,
    HARD_STOP_TAG,
    GLIMMER_CONSULT_TAG,
    TURN_BRAKE_TAG,
    "[CONVERSATION SUMMARY]",
    "Here are the images from the tool results above",
)
SCOPE_VIOLATION_ENVELOPE: dict[str, Any] = {
    "status": "blocked",
    "error_code": "SCOPE_VIOLATION",
    "retryable": False,
    "summary": "~/.open-webui/uploads 전체 나열은 차단된 경로입니다(특정 첨부 파일 1개 직접 읽기만 허용).",
    "forbidden_actions": ["list_uploads_dir", "search_uploads_dir", "retry_with_glob"],
    "next_hint": "STOP_AND_ASK_USER",
}

_UPLOADS_PATH_RE = re.compile(
    r"(?i)(?:~|/Users/[^\s'\"`;|&()<>]+)?(?:/)?(?:\.open-webui|open-webui)[/\\]uploads(?P<rest>[^\n]*)"
)
_SCOPE_GUARD_TOOL_RE = re.compile(
    r"(run_shell|run_allowed_command|list_directory|search_files|read_file|write_file|trash_file|run_python|run_code|shell|exec)",
    re.IGNORECASE,
)
_HARNESS_WRAP_ATTR = "__harness_scope_guard__"
_HARNESS_STUB_ATTR = "__harness_halted_stub__"

# 턴별 상태(압축 횟수 추적 + Hard Stop 고정). chat_id 키, 최대 _TURN_BRAKE_STATE_MAX개 유지.
_TURN_BRAKE_STATE: dict[str, dict[str, Any]] = {}
_TURN_BRAKE_STATE_MAX = 128

# 도구 출력 다이제스트 설정
DIGEST_LOG_DIR = "/tmp/quri_logs"
_DIGEST_MARK = "[DIGEST:"
_DIGEST_MAP: dict[str, str] = {}


_TOOL_ENVELOPE_TOP_KEYS = ("status", "error_code", "retryable", "forbidden_actions", "next_hint", "reason")


def _parse_tool_envelope(text: str) -> dict[str, Any] | None:
    """도구 결과에서 표준 엔벨로프 JSON([TOOL-ENVELOPE] 또는 최상위 JSON 엔벨로프)을 찾는다.

    v1.6.2: 일반 로그·소스 코드 안에 적힌 '"retryable": false' 같은 문자열은 절대 엔벨로프로 보지 않는다.
    인정 형식은 (1) [TOOL-ENVELOPE] 태그 바로 뒤의 JSON 객체, (2) 텍스트 전체가 실제 JSON 객체로 파싱되고
    그 최상위 키가 엔벨로프 키(status/error_code/retryable 등)인 경우뿐이다.
    """
    if not text or not isinstance(text, str):
        return None
    idx = text.find(TOOL_ENVELOPE_TAG)
    if idx != -1:
        candidate = text[idx + len(TOOL_ENVELOPE_TAG):].lstrip()
        # 태그 바로 뒤가 JSON 객체({)가 아니면(예: 소스 코드 속 '[TOOL-ENVELOPE]' 문자열 리터럴) 엔벨로프가 아니다
        if candidate.startswith("{"):
            try:
                obj, _ = json.JSONDecoder().raw_decode(candidate)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass
            out: dict[str, Any] = {}
            m = re.search(r'"status"\s*:\s*"([a-z_]+)"', candidate[:3000])
            if m:
                out["status"] = m.group(1)
            m = re.search(r'"error_code"\s*:\s*"([A-Z0-9_]+)"', candidate[:3000])
            if m:
                out["error_code"] = m.group(1)
            m = re.search(r'"retryable"\s*:\s*(true|false)', candidate[:3000])
            if m:
                out["retryable"] = (m.group(1) == "true")
            return out or None
    stripped = text.strip()
    if not stripped.startswith("{"):
        return None
    try:
        obj, _end = json.JSONDecoder().raw_decode(stripped)
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None
    if not any(k in obj for k in _TOOL_ENVELOPE_TOP_KEYS):
        return None
    return obj


def _tool_result_is_terminal(text: str) -> bool:
    env = _parse_tool_envelope(text)
    if env:
        if env.get("retryable") is False:
            return True
        if str(env.get("status") or "") in ("blocked", "harness_halted", "fatal_error"):
            return True
        if env.get("error_code") == "SCOPE_VIOLATION":
            return True
    return False


def _tool_result_is_scope_blocked(text: str) -> bool:
    if not text:
        return False
    env = _parse_tool_envelope(text)
    return bool(env and (env.get("status") == "blocked" or env.get("error_code") == "SCOPE_VIOLATION"))


def _tool_result_is_error(text: str) -> bool:
    """연속 실패 카운트용: 셸 실패·terminal 엔벨로프·Open WebUI 'Error:'·0이 아닌 exit_code·트레이스백."""
    if not text:
        return False
    if _is_shell_failure(text):
        return True
    if _tool_result_is_terminal(text):
        return True
    env = _parse_tool_envelope(text)
    if env and str(env.get("status") or "") in ("empty_result", "recoverable_error", "fatal_error", "blocked", "harness_halted"):
        return True
    if re.search(r"(?m)^\s*(?:Error\s*:|Traceback \(most recent call last\))", text):
        return True
    m = re.search(r"(?m)^\s*exit_code\s*[:=]\s*(-?\d+)", text)
    if m:
        try:
            if int(m.group(1)) != 0:
                return True
        except Exception:
            pass
    return False


def _scope_violation_for_call(tool_name: str, kwargs: dict[str, Any]) -> dict[str, Any] | None:
    """도구 실행 전 인자 검사: uploads 디렉터리 전체 나열이면 SCOPE_VIOLATION 엔벨로프를 반환한다."""
    if not isinstance(tool_name, str) or not _SCOPE_GUARD_TOOL_RE.search(tool_name):
        return None
    parts: list[str] = []
    try:
        for k, v in (kwargs or {}).items():
            if isinstance(k, str) and k.startswith("__"):
                continue
            if isinstance(v, str):
                parts.append(v)
            elif isinstance(v, (list, tuple)):
                parts.extend(str(x) for x in v if isinstance(x, (str, int, float)))
            elif isinstance(v, dict):
                parts.append(json.dumps(v, ensure_ascii=False))
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                parts.append(str(v))
    except Exception:
        return None
    text = "\n".join(parts)
    if not _UPLOADS_PATH_RE.search(text):
        return None
    for m in _UPLOADS_PATH_RE.finditer(text):
        rest = m.group("rest") or ""
        tok_m = re.match(r"^[/\\]?([^\s'\"`;|&()<>]*)", rest)
        token = tok_m.group(1) if tok_m else ""
        if not token or any(ch in token for ch in "*?[{") or token.startswith(("~", "$")):
            return dict(SCOPE_VIOLATION_ENVELOPE)
    return None


def _make_scope_guarded(orig: Any, tool_name: str) -> Any:
    if getattr(orig, _HARNESS_WRAP_ATTR, False):
        return orig

    @functools.wraps(orig)
    async def guarded(*args: Any, **kwargs: Any) -> Any:
        violation = _scope_violation_for_call(tool_name, kwargs)
        if violation is not None:
            return violation
        return await orig(*args, **kwargs)

    try:
        setattr(guarded, _HARNESS_WRAP_ATTR, True)
    except Exception:
        pass
    return guarded


def _install_harness_wrappers(metadata: Any, enabled: bool = True) -> int:
    """metadata['tools'] callable을 경로 스코프 가드 래퍼로 감싼다(멱등). uploads 전체 나열을 실행 전에 차단한다."""
    if not enabled or not isinstance(metadata, dict):
        return 0
    tools = metadata.get("tools")
    if not isinstance(tools, dict):
        return 0
    wrapped = 0
    for name, entry in list(tools.items()):
        if not isinstance(entry, dict):
            continue
        cb = entry.get("callable")
        if cb is None:
            continue
        if getattr(cb, _HARNESS_WRAP_ATTR, False):
            continue
        inner = getattr(cb, "__function__", None)
        if callable(inner) and not getattr(inner, _HARNESS_WRAP_ATTR, False):
            try:
                cb.__function__ = _make_scope_guarded(inner, str(name))
                setattr(cb, _HARNESS_WRAP_ATTR, True)
                wrapped += 1
            except Exception:
                continue
        else:
            try:
                entry["callable"] = _make_scope_guarded(cb, str(name))
                wrapped += 1
            except Exception:
                continue
    return wrapped


async def _harness_halted_stub(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """Hard Stop 후 metadata['tools'] callable 자리에 들어가는 단락 스텁(실제 도구 미실행)."""
    return dict(TURN_BRAKE_HARD_ENVELOPE)


_harness_halted_stub.__harness_halted_stub__ = True  # type: ignore[attr-defined]


def _install_halted_tool_stubs(metadata: Any) -> int:
    if not isinstance(metadata, dict):
        return 0
    tools = metadata.get("tools")
    if not isinstance(tools, dict):
        return 0
    n = 0
    for _name, entry in list(tools.items()):
        if isinstance(entry, dict) and not getattr(entry.get("callable"), _HARNESS_STUB_ATTR, False):
            entry["callable"] = _harness_halted_stub
            n += 1
    return n


def _harness_turn_boundary_index(messages: list[Any], placeholder: str = "[이전 스크린샷 생략됨]") -> int:
    """v1.6.2: _is_turn_boundary와 같은 단일 기준으로 마지막 실제 user 발화 위치를 찾는다.

    합성 user 메시지(가드 주입·[CONVERSATION SUMMARY]·도구 이미지 안내 "Here are the images from the tool results above...")는
    경계로 보지 않는다.
    """
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if isinstance(m, dict) and _is_turn_boundary(m, placeholder):
            return i
    return -1


def _conversation_summary_texts(messages: list[Any]) -> list[str]:
    out: list[str] = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        t = _text_of(m.get("content"))
        if t.lstrip().startswith("[CONVERSATION SUMMARY]"):
            out.append(t.strip())
    return out


def _turn_brake_state_key(metadata: Any) -> str:
    if isinstance(metadata, dict):
        for k in ("chat_id", "message_id"):
            v = metadata.get(k)
            if v:
                return str(v)
    return "default"


_TURN_CALL_LOG = Path.home() / "qwen-workspace" / "turn-call-log.jsonl"


def _log_turn_calls(state_key: str, info: dict[str, Any]) -> None:
    """턴별 도구 호출 로그(JSONL). 도구 이름·횟수만 남기고 인자·내용·토큰은 남기지 않는다."""
    try:
        state = _TURN_BRAKE_STATE.get(state_key) or {}
        marker = (info.get("boundary"), info.get("total_calls"))
        if state.get("last_logged_marker") == marker:
            return
        state["last_logged_marker"] = marker
        rec = {
            "ts": int(time.time()),
            "chat": hashlib.sha256(str(state_key).encode()).hexdigest()[:12],
            "total": info.get("total_calls"),
            "shell": info.get("shell_calls"),
            "tools": info.get("tool_counts") or {},
            "consecutive_errors": info.get("consecutive_errors"),
            "soft": bool(info.get("soft")),
            "hard": bool(info.get("hard")),
        }
        _TURN_CALL_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(_TURN_CALL_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _evaluate_turn_brake(
    messages: list[Any],
    state_key: str,
    soft_errors: int = 2,
    hard_errors: int = 3,
    repeat_limit: int = 3,
    soft_shell: int = 15,
    soft_total: int = 20,
    hard_shell: int = 25,
    hard_total: int = 32,
    soft_compactions: int = 1,
    hard_compactions: int = 2,
) -> dict[str, Any] | None:
    """현재 사용자 턴의 도구 호출·실패·압축 횟수를 결정론적으로 계산해 Soft/Hard 발동 여부를 돌려준다."""
    boundary = _harness_turn_boundary_index(messages)
    if boundary < 0:
        return None
    summaries = _conversation_summary_texts(messages)
    state = _TURN_BRAKE_STATE.get(state_key)

    call_map: dict[str, tuple[str, str]] = {}
    actions: list[dict[str, Any]] = []
    for idx in range(boundary + 1, len(messages)):
        m = messages[idx]
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role == "assistant":
            for tc in (m.get("tool_calls") or []):
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") or {}
                if isinstance(fn, dict) and fn.get("name") and tc.get("id"):
                    call_map[str(tc["id"])] = (str(fn["name"]), fn.get("arguments", ""))
        elif role == "tool":
            tc_id = m.get("tool_call_id")
            name, raw_args = (
                call_map.get(str(tc_id), (str(m.get("name") or ""), ""))
                if tc_id is not None
                else (str(m.get("name") or ""), "")
            )
            if not name:
                continue
            content = m.get("content")
            pb_entries = _provider_batch_entries_of(content)
            if pb_entries and all(isinstance(e, dict) and str(e.get("tool_name") or "").strip() for e in pb_entries):
                # v1.6.2: provider_batch results 배열 안의 각 개별 tool 결과가 호출 수/오류 수에 각각 반영되도록 엔트리별 action으로 센다.
                batch_calls = _provider_batch_call_args(raw_args)
                for j, entry in enumerate(pb_entries):
                    entry_name = str(entry.get("tool_name") or "").strip()
                    entry_args: Any = raw_args
                    if len(batch_calls) == len(pb_entries):
                        params = batch_calls[j].get("params")
                        if params is not None:
                            entry_args = params
                    entry_text = _provider_batch_entry_text(entry)
                    is_shell = bool(_SHELL_TOOL_RE.search(entry_name))
                    norm_sig = _normalize_shell_args(entry_args)[0] if is_shell else _canonical_args(entry_args)
                    actions.append({
                        "index": idx,
                        "name": entry_name,
                        "is_shell": is_shell,
                        "norm_sig": norm_sig,
                        "norm_result": _normalize_tool_result(entry_text),
                        "error": _tool_result_is_error(entry_text),
                        "terminal": _tool_result_is_terminal(entry_text),
                        "scope_blocked": _tool_result_is_scope_blocked(entry_text),
                    })
                continue
            raw_text = _tool_result_text(content)
            is_shell = bool(_SHELL_TOOL_RE.search(name))
            norm_sig = _normalize_shell_args(raw_args)[0] if is_shell else _canonical_args(raw_args)
            actions.append({
                "index": idx,
                "name": name,
                "is_shell": is_shell,
                "norm_sig": norm_sig,
                "norm_result": _normalize_tool_result(raw_text),
                "error": _tool_result_is_error(raw_text),
                "terminal": _tool_result_is_terminal(raw_text),
                "scope_blocked": _tool_result_is_scope_blocked(raw_text),
            })

    if not actions:
        # 도구 호출 없는 턴 시작 → 상태 초기화(요약은 기준선으로만 기록)
        _TURN_BRAKE_STATE[state_key] = {"summaries": set(summaries), "compactions": 0, "hard_stopped": False, "soft_fired": False, "soft_injected": False}
        if len(_TURN_BRAKE_STATE) > _TURN_BRAKE_STATE_MAX:
            _TURN_BRAKE_STATE.pop(next(iter(_TURN_BRAKE_STATE)))
        return None

    if state is None:
        state = {"summaries": set(summaries), "compactions": 0, "hard_stopped": False, "soft_fired": False, "soft_injected": False}
        _TURN_BRAKE_STATE[state_key] = state
    known = state.setdefault("summaries", set())
    new_summaries = [s for s in summaries if s not in known]
    if new_summaries:
        known.update(new_summaries)
        state["compactions"] = int(state.get("compactions") or 0) + len(new_summaries)

    total_calls = len(actions)
    shell_calls = sum(1 for a in actions if a["is_shell"])
    consecutive_errors = 0
    for a in reversed(actions):
        if a["error"]:
            consecutive_errors += 1
        else:
            break
    last = actions[-1]
    repeat_count = 0
    for a in actions:
        if (
            a["name"] == last["name"]
            and a["norm_sig"] == last["norm_sig"]
            and a["norm_result"] == last["norm_result"]
        ):
            # v1.6.3: 동일 인자(정확 일치) + 동일 결과만 무진전 반복으로 센다(유사도 비교는 좌표 다른 탭 오탐이라 제거)
            repeat_count += 1
    terminal_flag = any(a["terminal"] for a in actions)
    # v1.6.1: terminal 결과 뒤에 도구가 한 번이라도 더 호출됐으면 Hard(재호출 결과가 또 terminal이어도 성립).
    # v1.6.0은 "마지막 terminal 위치 < len-1"만 봐서, 같은 NO_TEXT_BLOCKS를 또 받은 재호출(라이브 10:53~)은
    # terminal_recalled=False가 되어 Soft조차 1회뿐이었다.
    terminal_recalled = any(a["terminal"] for a in actions[:-1])
    scope_blocked = any(a["scope_blocked"] for a in actions)
    mid_turn_compactions = int(state.get("compactions") or 0)

    soft = bool(
        terminal_flag
        or consecutive_errors >= soft_errors
        or repeat_count >= repeat_limit
        or mid_turn_compactions >= soft_compactions
        or shell_calls >= soft_shell
        or total_calls >= soft_total
    )
    hard = bool(
        state.get("hard_stopped")
        or terminal_recalled
        or consecutive_errors >= hard_errors
        or mid_turn_compactions >= hard_compactions
        or scope_blocked
        or shell_calls >= hard_shell
        or total_calls >= hard_total
    )
    if soft:
        state["soft_fired"] = True
    if hard:
        state["hard_stopped"] = True
    tool_counts: dict[str, int] = {}
    for a in actions:
        tool_counts[a["name"]] = tool_counts.get(a["name"], 0) + 1
    return {
        "soft": soft or hard,
        "hard": hard,
        "total_calls": total_calls,
        "tool_counts": tool_counts,
        "shell_calls": shell_calls,
        "consecutive_errors": consecutive_errors,
        "repeat_count": repeat_count,
        "terminal_flag": terminal_flag,
        "terminal_recalled": terminal_recalled,
        "scope_blocked": scope_blocked,
        "mid_turn_compactions": mid_turn_compactions,
        "boundary": boundary,
    }


def _digest_log_path(text: str) -> str:
    """같은 원문에는 항상 같은 로그 경로를 돌려준다(Prefix Cache 불변 — 요청마다 경로가 바뀌지 않게)."""
    key = hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:16]
    cached = _DIGEST_MAP.get(key)
    if cached and os.path.exists(cached):
        return cached
    os.makedirs(DIGEST_LOG_DIR, exist_ok=True)
    index_path = os.path.join(DIGEST_LOG_DIR, "index.json")
    index: dict[str, str] = {}
    try:
        with open(index_path, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        if isinstance(loaded, dict):
            index = {str(k): str(v) for k, v in loaded.items()}
    except Exception:
        index = {}
    path = index.get(key)
    if not path or not os.path.exists(path):
        ts = time.strftime("%Y%m%d_%H%M%S")
        seq = len(index) + 1
        while True:
            cand = os.path.join(DIGEST_LOG_DIR, "%s_%03d.log" % (ts, seq))
            if not os.path.exists(cand):
                break
            seq += 1
        with open(cand, "w", encoding="utf-8") as f:
            f.write(text)
        path = cand
        index[key] = path
        try:
            tmp = index_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(index, f, ensure_ascii=False)
            os.replace(tmp, index_path)
        except Exception:
            pass
    _DIGEST_MAP[key] = path
    return path


def _digest_tool_text(
    text: str,
    tool_name: str | None = None,
    threshold: int = 3000,
    head_len: int = 1200,
    tail_len: int = 1500,
) -> str:
    """3,000자 초과 도구 출력을 앞 1,200자 + 뒤 1,500자로 다이제스트하고 원본은 /tmp/quri_logs에 저장한다."""
    if not isinstance(text, str) or len(text) <= threshold:
        return text
    if _DIGEST_MARK in text:
        return text
    if tool_name and _UI_WINDOW_STATE_TOOL_RE.search(tool_name):
        return text
    head_probe = text[:2000]
    if (
        "data:image/" in head_probe
        or "ui_tree_revision" in text[:4000]
        or ('"results":' in head_probe and "[image]" in head_probe)
    ):
        return text
    try:
        path = _digest_log_path(text)
    except Exception:
        return text
    total = len(text)
    middle = text[head_len: total - tail_len]
    omitted_lines = len(middle.splitlines()) if middle else 0
    marker = "\n... [DIGEST: 총 %d자 / %d줄 생략됨 · 전체 로그: %s] ...\n" % (total, omitted_lines, path)
    return text[:head_len] + marker + text[-tail_len:]


def _digest_tool_outputs(
    out: dict,
    enabled: bool = True,
    threshold: int = 3000,
    head_len: int = 1200,
    tail_len: int = 1500,
) -> dict:
    """메시지 목록의 tool 결과 중 3,000자 초과(UI 트리·이미지 데이터 제외)를 Head/Tail 다이제스트한다(결정론적·멱등)."""
    if not enabled or not isinstance(out, dict):
        return out
    messages = out.get("messages")
    if not isinstance(messages, list) or not messages:
        return out
    try:
        call_map = _tool_call_map(messages)
    except Exception:
        call_map = {}
    new_messages = list(messages)
    changed = False
    for i, m in enumerate(messages):
        if not isinstance(m, dict) or m.get("role") != "tool":
            continue
        content = m.get("content")
        if not isinstance(content, str) or len(content) <= threshold:
            continue
        name = None
        tcid = m.get("tool_call_id")
        if tcid is not None and str(tcid) in call_map:
            name = call_map[str(tcid)][0]
        elif m.get("name"):
            name = str(m.get("name"))
        new_content = _digest_tool_text(content, name, threshold, head_len, tail_len)
        if new_content != content:
            new_messages[i] = {**m, "content": new_content}
            changed = True
    if not changed:
        return out
    return {**out, "messages": new_messages}


class Filter:

    """이미지 윈도우 + Cua/CRD/SSH-Preflight/셸 루프 가드 + Glimmer 강제 자문 + 하드캡 + v1.6.2 턴 서킷 브레이커/스코프 가드/다이제스트 Open WebUI Filter."""

    class Valves(BaseModel):
        enabled: bool = Field(default=True, description="필터 전체 활성화 여부")
        max_images: int = Field(default=2, ge=1, le=8, description="히스토리에서 유지할 최신 이미지 수")
        placeholder: str = Field(default="[이전 스크린샷 생략됨]", description="생략된 이미지 대체 텍스트")

        # 셸 루프 및 하드캡 임계치
        shell_warn_streak: int = Field(default=2, ge=2, le=10, description="셸 실패 경고 시작 연속 횟수")
        consult_trigger_streak: int = Field(default=3, ge=2, le=10, description="서버 주도 Glimmer 강제 자문 임계치")
        hard_stop_streak: int = Field(default=4, ge=3, le=12, description="[HARD-STOP] 도구 호출 강제 중단 임계치")
        pingpong_window: int = Field(default=8, ge=4, le=20, description="도구 교차 핑퐁 감지 슬라이딩 윈도우 크기")

        # SSH Preflight 설정
        ssh_preflight_enabled: bool = Field(default=True, description="SSH 포트 사전 점검 활성화")
        ssh_host: str = Field(default="", description="SSH 점검 대상 호스트 (비우면 사전 점검 비활성)")
        ssh_port: int = Field(default=22, ge=1, le=65535, description="SSH 점검 포트")
        ssh_timeout_sec: float = Field(default=0.8, ge=0.2, le=5.0, description="SSH 소켓 타임아웃(초)")
        ssh_cache_ttl_sec: int = Field(default=60, ge=5, le=600, description="SSH 점검 캐시 TTL(초)")

        # Glimmer 강제 자문 설정
        glimmer_auto_consult: bool = Field(default=True, description="3회 실패 시 Glimmer 자문 자동 호출 여부")
        dry_run: bool = Field(default=True, description="True면 실제 모델 스왑 없이 [DRY-RUN] 자문만 주입")
        consult_cooldown_sec: int = Field(default=120, ge=10, le=900, description="필터 강제 자문 쿨다운(초)")
        consult_window_sec: int = Field(default=900, ge=60, le=3600, description="필터 강제 자문 윈도우(초)")
        consult_max_per_window: int = Field(default=2, ge=1, le=10, description="윈도우당 강제 자문 상한")

        # v1.5.0: UI 트리 윈도우·경량 직렬화 + 원문 의도 고정
        ui_tree_slim: bool = Field(default=True, description="get_window_state AX 트리를 1요소 1줄로 경량화")
        ui_tree_keep_latest: int = Field(default=1, ge=1, le=4, description="원문 유지할 최신 UI 트리 스냅샷 수(이전은 1줄 생략)")
        intent_lock_enabled: bool = Field(default=True, description="최근 사용자 원문을 tail에 고정([USER-INTENT-LOCK])")
        read_only_guard_enabled: bool = Field(default=True, description="읽기 의도 요청에서 입력/전송 직전 소프트 경고")
        messenger_paste_guard_enabled: bool = Field(default=True, description="카카오톡 등 메신저 문맥 쓰기 턴 tail에 pbcopy→⌘V 붙여넣기 규칙 주입")

        # v1.6.0: 극한 하네스 — 2단계 턴 서킷 브레이커 / 경로 스코프 차단 / 도구 출력 다이제스트
        turn_brake_enabled: bool = Field(default=True, description="2단계 턴 서킷 브레이커([TURN-BRAKE] Soft→Hard) 활성화")
        turn_brake_soft_errors: int = Field(default=2, ge=2, le=8, description="Soft: 연속 오류/빈 결과 임계치")
        turn_brake_hard_errors: int = Field(default=3, ge=2, le=12, description="Hard: 연속 오류/빈 결과 임계치")
        turn_brake_repeat: int = Field(default=3, ge=2, le=10, description="Soft: 동일·유사 도구 호출 반복 임계치")
        turn_brake_soft_shell: int = Field(default=15, ge=2, le=20, description="Soft: 턴 내 셸 호출 임계치")
        turn_brake_soft_total: int = Field(default=20, ge=2, le=30, description="Soft: 턴 내 전체 도구 호출 임계치")
        turn_brake_hard_shell: int = Field(default=25, ge=2, le=30, description="Hard: 턴 내 셸 호출 임계치")
        turn_brake_hard_total: int = Field(default=32, ge=2, le=50, description="Hard: 턴 내 전체 도구 호출 임계치")
        turn_brake_soft_compactions: int = Field(default=1, ge=1, le=5, description="Soft: 턴 내 압축 발생 임계치")
        turn_brake_hard_compactions: int = Field(default=2, ge=1, le=8, description="Hard: 턴 내 압축 발생 임계치")
        scope_guard_enabled: bool = Field(default=True, description="도구 실행 전 ~/.open-webui/uploads 전체 나열 차단(SCOPE_VIOLATION)")
        tool_digest_enabled: bool = Field(default=True, description="도구 출력 3,000자 초과 시 Head/Tail 다이제스트")
        tool_digest_threshold: int = Field(default=3000, ge=500, le=20000, description="다이제스트 적용 최소 글자 수")
        tool_digest_head: int = Field(default=1200, ge=100, le=10000, description="다이제스트 앞부분 유지 글자 수")
        tool_digest_tail: int = Field(default=1500, ge=100, le=10000, description="다이제스트 뒷부분 유지 글자 수")

    IMAGE_TYPES = ("image_url", "input_image")

    def __init__(self):
        self.valves = self.Valves()

    @classmethod
    def _is_image_block(cls, part: Any) -> bool:
        return isinstance(part, dict) and part.get("type") in cls.IMAGE_TYPES

    def _sanitize(self, body: Any) -> Any:
        if not isinstance(body, dict) or not getattr(self.valves, "enabled", True):
            return body
        messages = body.get("messages")
        if not isinstance(messages, list) or not messages:
            return body

        keep = max(1, int(getattr(self.valves, "max_images", 2) or 2))
        placeholder_text = getattr(self.valves, "placeholder", None) or "[이전 스크린샷 생략됨]"

        seen_images = 0
        changed = False
        new_messages_reversed: list[Any] = []

        for message in reversed(messages):
            if not isinstance(message, dict):
                new_messages_reversed.append(message)
                continue
            content = message.get("content")
            if not isinstance(content, list) or not any(self._is_image_block(p) for p in content):
                new_messages_reversed.append(message)
                continue

            new_content_reversed: list[Any] = []
            msg_changed = False
            for part in reversed(content):
                if self._is_image_block(part):
                    if seen_images < keep:
                        seen_images += 1
                        new_content_reversed.append(part)
                    else:
                        new_content_reversed.append({"type": "text", "text": placeholder_text})
                        msg_changed = True
                        changed = True
                else:
                    new_content_reversed.append(part)
            new_messages_reversed.append({**message, "content": list(reversed(new_content_reversed))} if msg_changed else message)

        if not changed:
            return body
        new_messages_reversed.reverse()
        return {**body, "messages": new_messages_reversed}

    def _apply_tag_once(self, body: dict, target_index: int | None, tag: str, addition: str) -> dict:
        if target_index is None or not isinstance(body, dict):
            return body
        messages = body.get("messages")
        if not isinstance(messages, list) or not (0 <= target_index < len(messages)):
            return body
        target = messages[target_index]
        if not isinstance(target, dict) or tag in _text_of(target.get("content")):
            return body
        new_messages = list(messages)
        new_messages[target_index] = _append_text_to_msg(target, addition)
        return {**body, "messages": new_messages}

    async def _run_forced_glimmer_consult(self, analysis: dict[str, Any], chat_id: str) -> str:
        """fail_streak >= consult_trigger_streak 시 서버가 직접 Glimmer 자문을 호출한다."""
        if self.valves.dry_run:
            return (
                f"\n{GLIMMER_CONSULT_TAG} [DRY-RUN] 모델 스왑 생략됨 "
                f"(fail_streak={analysis['fail_streak']}, exact={analysis['exact_streak']}, pingpong={analysis['pingpong_count']}).\n"
                "DIAGNOSIS: 동일 셸 실패 반복 감지(드라이런).\n"
                "NEXT_STEPS:\n"
                "1. [USER] 인증/권한 등 선행 조건 확인 후 재시도 | Expect: 원인 해소"
            )

        if glimmer_bridge is None:
            return f"\n{GLIMMER_CONSULT_TAG} glimmer_bridge 로드 실패로 자동 자문을 건너뜁니다. 사용자에게 보고하세요."

        question = (
            f"Agent is stuck in a shell failure loop (fail_streak={analysis['fail_streak']}).\n"
            f"User goal: {analysis['user_goal']}\n"
            f"Repeated command: {analysis['last_cmd'][:400]}\n"
            f"Latest error: {analysis['last_result'][:600]}\n"
            "Provide root-cause diagnosis and concrete alternative or user escalation."
        )
        context = glimmer_bridge.preserve_head_tail(
            glimmer_bridge.redact_secrets(f"Recent tool calls:\n{analysis['recent_summary']}"),
            max_chars=3000,
        )
        clean_q = glimmer_bridge.redact_secrets(question)
        state_hash = glimmer_bridge.make_state_hash(clean_q, context)

        blocked = glimmer_bridge.check_guard_quota(
            chat_id=chat_id,
            bucket="filter_consult",
            state_hash=state_hash,
            cooldown_sec=self.valves.consult_cooldown_sec,
            window_sec=self.valves.consult_window_sec,
            max_per_window=self.valves.consult_max_per_window,
        )
        if blocked:
            return f"\n{GLIMMER_CONSULT_TAG} {blocked}"

        ok, reply = await glimmer_bridge.invoke_glimmer(
            question=clean_q + glimmer_bridge.CONSULT_SUFFIX,
            context=context,
            mode="consult",
            max_tokens=1536,
            temperature=0.4,
            warmup_quri=False,
        )
        if ok:
            glimmer_bridge.record_guard_success(
                chat_id=chat_id,
                bucket="filter_consult",
                state_hash=state_hash,
                window_sec=self.valves.consult_window_sec,
            )
            return f"\n{GLIMMER_CONSULT_TAG}\n{reply}"
        return f"\n{GLIMMER_CONSULT_TAG} 자동 자문 실패({reply}). 같은 명령을 반복하지 말고 사용자에게 보고하세요."

    def _rewrite_ui_trees(self, out: dict) -> dict:
        """request 훅에서만 UI 트리 경량화 + 이전 스냅샷 1줄 생략을 적용한다(inlet은 이미지 정리만)."""
        messages = out.get("messages")
        if not isinstance(messages, list) or not messages:
            return out
        try:
            new_msgs = _ui_rewrite_messages(
                messages,
                keep_latest=int(getattr(self.valves, "ui_tree_keep_latest", 1) or 1),
                slim_enabled=bool(getattr(self.valves, "ui_tree_slim", True)),
            )
        except Exception:
            return out
        if new_msgs is messages:
            return out
        return {**out, "messages": new_msgs}

    def _post_guards(self, out: dict, metadata: Any = None, raw_messages: Any = None) -> dict:
        """모든 가드 경로(조기 반환 포함)에서 같은 rev 재스냅샷 가드와 [USER-INTENT-LOCK]을 적용한다."""
        try:
            dup = _same_rev_snapshot_guard(out.get("messages") or [])
            if dup is not None:
                idx, info = dup
                out = self._apply_tag_once(
                    out,
                    idx,
                    LOOP_GUARD_TAG,
                    REDUNDANT_SNAPSHOT_WARNING_TEMPLATE.format(rev=info["rev"]),
                )
        except Exception:
            pass
        try:
            out = self._apply_intent_lock(out)
        except Exception:
            pass
        try:
            out = self._apply_messenger_paste_guard(out)
        except Exception:
            pass
        try:
            out = self._apply_turn_brake(out, metadata, raw_messages=raw_messages)
        except Exception as exc:  # v1.6.3: fail-closed
            out = self._turn_brake_fail_closed(out, metadata, exc)
        return out

    def _apply_turn_brake_hard(self, out: dict, target_index: int) -> dict:
        """Hard Stop: tail에 harness_halted 엔벨로프를 1회 주입한다(멱등)."""
        messages = out.get("messages")
        if not isinstance(messages, list) or not (0 <= target_index < len(messages)):
            return out
        target = messages[target_index]
        if not isinstance(target, dict):
            return out
        if TURN_BRAKE_HARD_MESSAGE.strip() in _text_of(target.get("content")):
            return out
        new_messages = list(messages)
        new_messages[target_index] = _append_text_to_msg(target, TURN_BRAKE_HARD_MESSAGE)
        return {**out, "messages": new_messages}

    def _turn_brake_fail_closed(self, out: dict, metadata: Any, exc: Exception) -> dict:
        """v1.6.3: 브레이커 판정 예외 시 조용히 통과하지 않고 로그 + 도구 잠금(fail-closed)."""
        print(f"[TURN-BRAKE] evaluate failed, locking tools: {type(exc).__name__}: {exc}", file=sys.stderr)
        messages = out.get("messages")
        if isinstance(messages, list) and messages:
            out = self._apply_turn_brake_hard(out, len(messages) - 1)
        out = {**out, "tool_choice": "none"}
        out.pop("tools", None)
        try:
            _install_halted_tool_stubs(metadata)
        except Exception:
            pass
        return out

    def _apply_turn_brake(self, out: dict, metadata: Any = None, raw_messages: Any = None) -> dict:
        """v1.6.0 2단계 턴 서킷 브레이커: Soft는 tail 유도 1회, Hard는 도구 비활성 + callable 단락 스텁."""
        if not getattr(self.valves, "turn_brake_enabled", True):
            return out
        messages = out.get("messages")
        if not isinstance(messages, list) or not messages:
            return out
        state_key = _turn_brake_state_key(metadata)
        try:
            # v1.6.3: 가드 주입 전 원본 메시지로 판정한다(주입 태그가 결과 비교를 오염시키는 결함 수정).
            info = _evaluate_turn_brake(
                raw_messages if isinstance(raw_messages, list) and raw_messages else messages,
                state_key,
                soft_errors=int(getattr(self.valves, "turn_brake_soft_errors", 2)),
                hard_errors=int(getattr(self.valves, "turn_brake_hard_errors", 3)),
                repeat_limit=int(getattr(self.valves, "turn_brake_repeat", 3)),
                soft_shell=int(getattr(self.valves, "turn_brake_soft_shell", 15)),
                soft_total=int(getattr(self.valves, "turn_brake_soft_total", 20)),
                hard_shell=int(getattr(self.valves, "turn_brake_hard_shell", 25)),
                hard_total=int(getattr(self.valves, "turn_brake_hard_total", 32)),
                soft_compactions=int(getattr(self.valves, "turn_brake_soft_compactions", 1)),
                hard_compactions=int(getattr(self.valves, "turn_brake_hard_compactions", 2)),
            )
        except Exception as exc:
            return self._turn_brake_fail_closed(out, metadata, exc)
        if not info:
            return out
        state = _TURN_BRAKE_STATE.get(state_key) or {}
        _log_turn_calls(state_key, info)
        target_idx = len(messages) - 1
        if info["hard"]:
            out = self._apply_turn_brake_hard(out, target_idx)
            out = {**out, "tool_choice": "none"}
            out.pop("tools", None)
            _install_halted_tool_stubs(metadata)
            state["soft_injected"] = True
            return out
        if info["soft"] and not state.get("soft_injected"):
            out = self._apply_tag_once(out, target_idx, TURN_BRAKE_TAG, TURN_BRAKE_SOFT_MESSAGE)
            state["soft_injected"] = True
        return out

    def _apply_messenger_paste_guard(self, out: dict) -> dict:
        """v1.5.5: 카카오톡 등 메신저 문맥의 쓰기 턴이면 마지막 메시지(tail)에 pbcopy→⌘V 붙여넣기 규칙을 멱등 주입한다."""
        if not getattr(self.valves, "messenger_paste_guard_enabled", True):
            return out
        messages = out.get("messages")
        if not isinstance(messages, list) or not messages:
            return out
        idx = _messenger_paste_guard_target(messages)
        if idx is None:
            return out
        return self._apply_tag_once(out, idx, KAKAO_PASTE_GUARD_TAG, KAKAO_PASTE_GUARD_RULE)

    def _apply_intent_lock(self, out: dict) -> dict:
        """최근 사용자 원문을 마지막 메시지(tail)에만 기계적으로 고정하고, 턴 의도에 맞는 소프트 가드를 붙인다.

        v1.5.1: READ_ONLY → [READ-ONLY-GUARD](type_text·press_key Return/Enter), DRAFT_ONLY → [NO-SEND-GUARD](press_key Return/Enter에만). 시스템 프롬프트는 건드리지 않는다.
        """
        messages = out.get("messages")
        if not isinstance(messages, list) or not messages:
            return out
        last_i = len(messages) - 1
        last_txt = _text_of(messages[last_i].get("content"))
        ctx = _turn_intent_context(messages)
        users = _recent_user_texts(messages)
        user_text = ctx["user_text"]
        is_short_confirm = bool(
            user_text and len(user_text) <= _SHORT_CONFIRM_MAX_LEN and _SHORT_CONFIRM_RE.match(user_text)
        )
        if getattr(self.valves, "intent_lock_enabled", True) and INTENT_LOCK_TAG not in last_txt:
            if users and not _BG_TASK_PROMPT_RE.search(users[-1] or ""):
                quoted = []
                if is_short_confirm and ctx["mode"] in ("WRITE_ALLOWED", "READ_ONLY") and ctx["prev_assistant"]:
                    # 짧은 승인: 옛 읽기/쓰기 요청을 섞지 않고 "최신 승인 + 직전 제안"만 인용
                    approval = " ".join(users[-1].split())
                    proposal = " ".join(ctx["prev_assistant"].split())
                    if len(proposal) > 160:
                        proposal = proposal[-160:]
                    quoted.append(f'- "{approval}"')
                    quoted.append(f'- 직전 어시스턴트 제안: "{proposal}" (사용자가 승인)')
                else:
                    for t in users:
                        tt = " ".join(t.split())
                        if len(tt) > _INTENT_LOCK_MAX_CHARS:
                            tt = tt[:_INTENT_LOCK_MAX_CHARS - 1] + "…"
                        quoted.append(f'- "{tt}"')
                addition = (
                    "\n" + INTENT_LOCK_TAG + " 최근 사용자 원문(요약·변형 금지, 이 문장을 기준으로 판단):\n"
                    + "\n".join(quoted)
                )
                out = self._apply_tag_once(out, last_i, INTENT_LOCK_TAG, addition)
        if not getattr(self.valves, "read_only_guard_enabled", True):
            return out
        mode = ctx["mode"]
        short = " ".join(user_text.split())
        if len(short) > 160:
            short = short[:159] + "…"
        if mode == "READ_ONLY" and ctx["last_tool_idx"] is not None and (ctx["type_risk"] or ctx["send_risk"]):
            warn = (
                "\n" + READ_ONLY_GUARD_TAG + " 읽기 전용 요청입니다: \"" + short + "\" — "
                "type_text, press_key(Return), 전송 버튼 클릭 등 앱 상태를 변경하는 쓰기 도구를 호출하지 마세요. "
                "정말로 전송이 필요해 보이면 사용자에게 먼저 확인하세요."
            )
            out = self._apply_tag_once(out, last_i, READ_ONLY_GUARD_TAG, warn)
        elif mode == "DRAFT_ONLY" and ctx["send_risk"] and ctx["last_tool_idx"] is not None:
            warn = (
                "\n" + NO_SEND_GUARD_TAG + " 초안 작성 전용 요청입니다: \"" + short + "\" — "
                "입력창에 type_text는 허용되지만 press_key(Return) 또는 전송 버튼 클릭은 절대 실행하지 마세요."
            )
            out = self._apply_tag_once(out, last_i, NO_SEND_GUARD_TAG, warn)
        return out

    async def inlet(self, body: dict, __user__: dict | None = None) -> dict:
        """inlet은 초기 이미지 정리만 수행해 request와의 이중 가드 평가를 방지한다."""
        return self._sanitize(body)

    async def request(
        self,
        body: dict,
        __user__: dict | None = None,
        __metadata__: dict | None = None,
    ) -> dict:
        """매 LLM 요청 직전 단일 평가 진입점(idempotent)."""
        if not isinstance(body, dict) or not getattr(self.valves, "enabled", True):
            return body

        raw_messages = body.get("messages")  # v1.6.3: 주입 전 원본(TURN-BRAKE 판정용)
        placeholder = getattr(self.valves, "placeholder", None) or "[이전 스크린샷 생략됨]"
        # v1.5.5: tool_type_text_post 설명에 메신저 pbcopy→⌘V 규칙(멱등) → v1.5.4: 대형 cua-driver 도구 스키마 설명 압축(멱등) → v1.5.2: 경계 1줄 추가
        out = _apply_type_text_paste_rule(body)
        out = _compress_heavy_tool_schemas(out)
        out = _apply_window_state_tool_boundary(out)
        out = self._sanitize(out)
        # v1.5.0: UI 트리 경량 직렬화 + 이전 스냅샷 1줄 생략(최신 1개만 유지)
        out = self._rewrite_ui_trees(out)
        # v1.6.0: 메타데이터(chat_id) 확보 → 도구 래퍼(경로 스코프 가드, 실행 전 차단) 설치 + 도구 출력 다이제스트
        md = __metadata__ if isinstance(__metadata__, dict) else None
        if md is None and isinstance(body.get("metadata"), dict):
            md = body.get("metadata")
        try:
            _install_harness_wrappers(md, enabled=bool(getattr(self.valves, "scope_guard_enabled", True)))
        except Exception:
            pass
        out = _digest_tool_outputs(
            out,
            enabled=bool(getattr(self.valves, "tool_digest_enabled", True)),
            threshold=int(getattr(self.valves, "tool_digest_threshold", 3000) or 3000),
            head_len=int(getattr(self.valves, "tool_digest_head", 1200) or 1200),
            tail_len=int(getattr(self.valves, "tool_digest_tail", 1500) or 1500),
        )
        messages = out.get("messages")
        if not isinstance(messages, list) or not messages:
            return out

        # 1) 기존 Cua [LOOP-GUARD]
        try:
            loop_idx = _loop_guard_target_index(messages, placeholder)
            out = self._apply_tag_once(out, loop_idx, LOOP_GUARD_TAG, LOOP_GUARD_WARNING)
        except Exception:
            pass

        # 2) 기존 Chrome 원격 단축키 [CRD-SHORTCUT-GUARD]
        try:
            crd = _crd_shortcut_guard_target(out.get("messages") or [])
            if crd is not None:
                out = self._apply_tag_once(
                    out,
                    crd[0],
                    CRD_GUARD_TAG,
                    CRD_SHORTCUT_WARNING_TEMPLATE.format(combo=crd[1]),
                )
        except Exception:
            pass

        # 3) 셸/도구 루프 분석 + SSH Preflight + Glimmer 강제 자문 + 하드캡
        try:
            analysis = _analyze_shell_and_tools(
                out.get("messages") or [],
                placeholder=placeholder,
                pingpong_window=self.valves.pingpong_window,
                ssh_host=self.valves.ssh_host,
            )
        except Exception:
            analysis = None

        if not analysis:
            return self._post_guards(out, md, raw_messages=raw_messages)

        target_idx = analysis["target_index"]

        # 3-a) [SSH-PREFLIGHT]
        if self.valves.ssh_preflight_enabled and self.valves.ssh_host and analysis["is_ssh_target"]:
            try:
                ok, detail = await _check_ssh_preflight(
                    self.valves.ssh_host,
                    self.valves.ssh_port,
                    self.valves.ssh_timeout_sec,
                    self.valves.ssh_cache_ttl_sec,
                )
                if not ok:
                    preflight_msg = (
                        f"\n{SSH_PREFLIGHT_TAG} {self.valves.ssh_host}:{self.valves.ssh_port} TCP 연결 불가({detail}). "
                        "SSH 재시도를 중단하고 호스트 전원/방화벽/sshd 상태를 먼저 확인하거나 사용자에게 보고하세요.\n"
                        + SSH_PREFLIGHT_NO_BYPASS_RULE
                    )
                    out = self._apply_tag_once(out, target_idx, SSH_PREFLIGHT_TAG, preflight_msg)
            except Exception:
                pass

        eff_fail = max(analysis["fail_streak"], analysis["pingpong_count"] if analysis["is_fail"] else 0)
        eff_repeat = max(analysis["exact_streak"], analysis["pingpong_count"], eff_fail)

        # 3-b) [HARD-STOP]: role:"user" 추가 금지 → tool 메시지 본문 경고 + tool_choice="none" + tools 제거
        if eff_repeat >= self.valves.hard_stop_streak:
            stop_msg = HARD_STOP_TEMPLATE.format(count=eff_repeat)
            out = self._apply_tag_once(out, target_idx, HARD_STOP_TAG, stop_msg)
            out = {**out, "tool_choice": "none"}
            out.pop("tools", None)
            return self._post_guards(out, md, raw_messages=raw_messages)

        # 3-c) fail_streak >= 3 (또는 설정 임계치): 서버가 직접 Glimmer 자문 주입
        if (
            self.valves.glimmer_auto_consult
            and analysis["is_shell"]
            and eff_fail >= self.valves.consult_trigger_streak
        ):
            target_msg = (out.get("messages") or [])[target_idx]
            if GLIMMER_CONSULT_TAG not in _text_of(target_msg.get("content")):
                chat_id = str((__metadata__ or {}).get("chat_id") or "default")
                consult_block = await self._run_forced_glimmer_consult(analysis, chat_id)
                out = self._apply_tag_once(out, target_idx, GLIMMER_CONSULT_TAG, consult_block)
            return self._post_guards(out, md, raw_messages=raw_messages)

        # 3-d) fail_streak == 2 또는 exact_streak == 2: 1차 경고
        if analysis["is_shell"] and max(eff_fail, analysis["exact_streak"]) >= self.valves.shell_warn_streak:
            warn_msg = SHELL_LOOP_WARN_TEMPLATE.format(streak=max(eff_fail, analysis["exact_streak"]))
            out = self._apply_tag_once(out, target_idx, SHELL_LOOP_GUARD_TAG, warn_msg)

        return self._post_guards(out, md, raw_messages=raw_messages)