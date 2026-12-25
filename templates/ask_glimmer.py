"""
ask_glimmer — 공통 glimmer_bridge를 사용하는 Open WebUI Tool.
영속 가드 상태, mode 화이트리스트, 강화 시크릿 마스킹, 성공 후 쿼터 기록, finally 언로드 검증 적용.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SHARED_DIR = str(Path.home() / "owui_shared")
if _SHARED_DIR not in sys.path:
    sys.path.insert(0, _SHARED_DIR)

import glimmer_bridge  # noqa: E402

MAX_QUESTION_CHARS = 16000
MAX_CONTEXT_CHARS = 12000
CONSULT_MAX_CONTEXT_CHARS = 4000

CODE_MAX_TOKENS = 12288
CONSULT_MAX_TOKENS = 1536

# 모드별 영속 스톰 가드 정책
GUARD_POLICIES = {
    "consult": {"cooldown_sec": 120, "window_sec": 900, "max_per_window": 2},
    "code": {"cooldown_sec": 5, "window_sec": 900, "max_per_window": 18},
}
VALID_MODES = frozenset(GUARD_POLICIES.keys())


class Tools:
    async def ask_glimmer(
        self,
        question: str,
        context: str = "",
        mode: str = "code",
        __metadata__: dict | None = None,
        __event_emitter__=None,
        __chat_id__: str | None = None,
    ) -> str:
        """
        Default backend for ALL non-trivial coding, algorithm, math, and debugging tasks (30B dense, text-only, NO vision). Accuracy over speed.
        CALL IMMEDIATELY ON TURN 1 (mode="code"): any coding/algorithm/math problem, competitive coding, data structures, one-shot code that must be right first try, bug diagnosis, race/async issues, multi-function or branching changes — do NOT solve first.
        CALL ON FAILURE (mode="code"): right after 1 failed test/error on code you wrote (pass prompt, code, exact error/diff).
        CALL FOR GUI/OPS STUCK ESCALATION (mode="consult"): after 2+ failed GUI/remote-PC steps, OS/CLI/strategy only (no vision; not for coordinates/focus/click retries).
        HANDLE DIRECTLY ONLY: casual chat, Q&A, summary, translation, writing; trivial 1-line shell/file/log ops, app open/close, single-value config edits; vision or GUI clicking.
        Never pass credentials/PINs/tokens. Do not rewrite Glimmer's core logic unless fixing an explicit formatting requirement.
        """
        raw_mode = str(mode or "code").strip().lower()
        if raw_mode not in VALID_MODES:
            return f"Glimmer call aborted: invalid mode '{mode}'. Allowed modes: {sorted(VALID_MODES)}."
        mode = raw_mode

        question = (question or "").strip()
        context = context or ""
        if not question:
            return "Glimmer call aborted: question is empty."
        if len(question) > MAX_QUESTION_CHARS:
            return (
                f"Glimmer call aborted: question is too long ({len(question)} chars, "
                f"limit {MAX_QUESTION_CHARS}). Summarize or trim the question before calling Glimmer."
            )

        # 시크릿 마스킹 + 상단([AVAILABLE_TOOLS])/하단(최근 로그) 동시 보존
        clean_q = glimmer_bridge.redact_secrets(question)
        ctx_limit = CONSULT_MAX_CONTEXT_CHARS if mode == "consult" else MAX_CONTEXT_CHARS
        clean_ctx = glimmer_bridge.preserve_head_tail(glimmer_bridge.redact_secrets(context), ctx_limit)

        chat_id = str(
            __chat_id__
            or (__metadata__.get("chat_id") if isinstance(__metadata__, dict) else None)
            or "default"
        )
        policy = GUARD_POLICIES[mode]
        state_hash = glimmer_bridge.make_state_hash(clean_q, clean_ctx)

        # 영속 파일 기반 3중 가드(쿨다운 / 윈도우 상한 / 동일 해시)
        blocked = glimmer_bridge.check_guard_quota(
            chat_id=chat_id,
            bucket=f"tool_{mode}",
            state_hash=state_hash,
            cooldown_sec=policy["cooldown_sec"],
            window_sec=policy["window_sec"],
            max_per_window=policy["max_per_window"],
        )
        if blocked:
            return blocked

        payload_q = clean_q + glimmer_bridge.CONSULT_SUFFIX if mode == "consult" else clean_q
        max_tokens = CONSULT_MAX_TOKENS if mode == "consult" else CODE_MAX_TOKENS

        ok, reply = await glimmer_bridge.invoke_glimmer(
            question=payload_q,
            context=clean_ctx,
            mode=mode,
            max_tokens=max_tokens,
            temperature=0.4 if mode == "consult" else 0.25,
            reasoning_effort="low",
            warmup_quri=False,
            __event_emitter__=__event_emitter__,
        )

        # 실제 성공 시에만 쿼터·해시 기록 (실패/락 타임아웃 시 횟수 소모 방지)
        if ok:
            glimmer_bridge.record_guard_success(
                chat_id=chat_id,
                bucket=f"tool_{mode}",
                state_hash=state_hash,
                window_sec=policy["window_sec"],
            )
        return reply