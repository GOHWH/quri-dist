"""
title: Accuracy-First Glimmer Router Filter
description: Legacy Turn-1 ask_glimmer directive filter. Disabled by default because smart_router_v3 is the single routing authority; if re-enabled, attached-file metadata is ignored and video work fast-passes.
version: 1.0.1
"""

from __future__ import annotations

import re
from typing import Optional

from pydantic import BaseModel, Field

ROUTING_TAG = "[ROUTING DIRECTIVE - MANDATORY]"

ATTACHED_FILES_RE = re.compile(
    r"<attached_files\b[^>]*>.*?</attached_files\s*>|<attached_files\b[^>]*/>",
    re.IGNORECASE | re.DOTALL,
)
VIDEO_ATTACHMENT_RE = re.compile(
    r"content_type\s*=\s*[\"']video/|\.(?:mp4|mov|m4v|webm|mkv|avi)(?:[\"']|\?|#|$)",
    re.IGNORECASE,
)
VIDEO_ACTION_RE = re.compile(
    r"영상\s*(만들|생성|편집|수정|연장)|영상(?:이|을|를)?\s*(이어지게|이어서)|이\s*영상\s*(이어지게|이어서|연장)",
    re.IGNORECASE,
)

DIRECTIVE_BODY = (
    "This task involves coding, algorithm, math, or non-trivial logic. "
    'You MUST call `ask_glimmer(mode="code")` immediately on Turn 1 with the FULL problem statement/context '
    "(do NOT truncate, do NOT attempt to solve it directly first). "
    "When Glimmer returns the solution, preserve its core logic without rewriting and format only as requested."
)


class Filter:
    class Valves(BaseModel):
        enabled: bool = Field(default=False, description="Legacy filter; keep disabled while smart_router_v3 routes")
        score_threshold: int = Field(
            default=2, ge=1, le=20, description="Minimum heuristic score to force ask_glimmer on Turn 1"
        )
        debug_header: bool = Field(default=False, description="Prepend debug score tag to injected instruction")

    # 1) 명백한 일상·1줄 제어(짧은 메시지만) 빠른 통과 패턴
    FAST_PASS_PATTERNS = [
        re.compile(
            r"^(안녕|고마워|잘\s*자|날씨|몇\s*시|번역해|요약해|열어줘|꺼줘|틀어줘|볼륨|밝기|스크린샷|"
            r"사진\s*보여줘|계산해\s*줘|검색해\s*줘|찾아줘|알람|타이머)",
            re.IGNORECASE,
        ),
    ]

    # 2) 강한 코딩/알고리즘 신호 (+2점: 단독으로 즉시 위임)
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
        # 명시적 코드 작성/수정·알고리즘 풀이 요청
        re.compile(
            r"(?i)(코드|코딩|프로그램|스크립트|함수|알고리즘)\s*(를|을|로|이|가)?\s*"
            r"(작성|짜|짜줘|짜\s*줘|구현|풀어|풀어줘|고쳐|고쳐줘|수정|수정해|리팩터|리팩토링|만들어)"
        ),
        # 영어 코드 작성/수정 요청
        re.compile(
            r"(?i)\b(write|create|implement|fix|debug|refactor|optimi[sz]e|solve)\b.{0,40}"
            r"\b(code|function|program|script|algorithm|solution|bug)\b"
        ),
    ]

    # 3) 중간 신호 (+1점: 2개 이상 조합 시 위임)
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

    def __init__(self):
        self.valves = self.Valves()

    def _has_image(self, msg: dict) -> bool:
        content = msg.get("content")
        if isinstance(content, list):
            return any(
                isinstance(part, dict) and part.get("type") in ("image_url", "image", "input_image")
                for part in content
            )
        return False

    @staticmethod
    def _strip_attached_files(text: str) -> str:
        if not text or "<attached_files" not in text.lower():
            return text or ""
        return ATTACHED_FILES_RE.sub("", text).strip()

    def _has_video(self, msg: dict) -> bool:
        raw_text = self._extract_text(msg)
        if any(VIDEO_ATTACHMENT_RE.search(block) for block in ATTACHED_FILES_RE.findall(raw_text)):
            return True

        def _metadata_has_video(value) -> bool:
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

    def _extract_text(self, msg: dict) -> str:
        content = msg.get("content", "")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(
                part.get("text", "")
                for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            )
        return ""

    def _score_prompt(self, text: str) -> int:
        stripped = self._strip_attached_files((text or "").strip())
        if not stripped:
            return 0
        # 짧은 일상 대화·단순 명령 오탐 방지
        if len(stripped) < 40 and any(p.search(stripped) for p in self.FAST_PASS_PATTERNS):
            return 0

        score = 0
        for pat in self.STRONG_SIGNALS:
            if pat.search(stripped):
                score += 2
        for pat in self.MEDIUM_SIGNALS:
            if pat.search(stripped):
                score += 1
        # 긴 코드/스펙 문서는 +1 보너스
        if len(stripped) >= 600 and (
            "def " in stripped or "input" in stripped.lower() or "return" in stripped.lower()
        ):
            score += 1
        return score

    def score_prompt(self, text: str) -> int:
        """Public helper for tests/diagnostics."""
        return self._score_prompt(text)

    async def inlet(self, body: dict, __user__: Optional[dict] = None) -> dict:
        if not isinstance(body, dict) or not getattr(self.valves, "enabled", True):
            return body

        messages = body.get("messages")
        if not isinstance(messages, list) or not messages:
            return body

        last_msg = messages[-1]
        if not isinstance(last_msg, dict) or last_msg.get("role") != "user":
            return body

        # 이미지 포함 요청은 비전 없는 글리머 강제 제외
        if self._has_image(last_msg):
            return body

        text = self._extract_text(last_msg)
        # idempotent: 이미 지시문이 붙어 있으면 다시 붙이지 않는다
        if ROUTING_TAG in text:
            return body
        if self._has_video(last_msg) or VIDEO_ACTION_RE.search(self._strip_attached_files(text)):
            return body

        score = self._score_prompt(text)
        if score < int(getattr(self.valves, "score_threshold", 2) or 2):
            return body

        tag = f"[router_score={score}] " if self.valves.debug_header else ""
        directive = f"\n\n{ROUTING_TAG} {tag}{DIRECTIVE_BODY}"

        new_messages = list(messages)
        content = last_msg.get("content")
        if isinstance(content, str):
            new_msg = dict(last_msg)
            new_msg["content"] = content + directive
        elif isinstance(content, list):
            new_msg = dict(last_msg)
            new_msg["content"] = list(content) + [{"type": "text", "text": directive}]
        else:
            return body
        new_messages[-1] = new_msg
        return {**body, "messages": new_messages}
