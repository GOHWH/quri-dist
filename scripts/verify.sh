#!/usr/bin/env bash
# verify.sh — Quri 팩/설치 후 헬스 체크 (읽기 전용)
#
# 사용법:
#   bash scripts/verify.sh              # 팩 + 설치된 파일 + 라이브 서비스 + DB 검증
#   bash scripts/verify.sh --pack-only  # 팩 자체만 검증 (설치/서비스 확인 생략)
#
# 기준 도구: 내장 14개 + 로컬 MCP 서버 2개 = 16개 / 함수 3개 / 모델 표시 1개({{AI_NAME}}) + 숨김 14행 (외부 PC 원격 제어 도구 제외)
# 2단계 설정: 1단계 기본 코어 10개(전부 ON) + 2단계 선택 확장 6개(개별 선택 · 기본 OFF · install.env 의 EXTRAS)
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PACK_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PACK_ONLY=0
[[ "${1:-}" == "--pack-only" ]] && PACK_ONLY=1

PASS=0; WARN=0; FAIL=0
ok()   { PASS=$((PASS+1)); echo "  [PASS] $*"; }
warn() { WARN=$((WARN+1)); echo "  [WARN] $*"; }
fail() { FAIL=$((FAIL+1)); echo "  [FAIL] $*"; }

echo "== Quri verify ($([[ $PACK_ONLY -eq 1 ]] && echo 'pack-only' || echo 'full')) · $PACK_DIR =="

# 1) 필수 파일
echo "-- 1. 팩 구성"
for rel in README.md MODELS_GUIDE.md 설치시작.command \
  scripts/install.sh scripts/download_models.sh scripts/assemble_qwen_omni.sh scripts/check_models.py \
  scripts/register_owui.py scripts/verify.sh scripts/secret_and_privacy_scan.sh scripts/apply_omlx_tuning.py \
  templates/omlx/settings.template.json templates/omlx/model_settings.template.json \
  templates/smart_router_v3_pipe.py templates/model_switcher.py templates/glimmer_bridge.py \
  templates/find_ui_coord_tool.py templates/holo2_worker.py templates/cua_image_window_filter.py \
  templates/glimmer_router_filter.py templates/ask_glimmer.py templates/system_prompt.template.md \
  templates/owui_seed.json templates/permission_core.md \
  templates/image_gen.py templates/image_edit.py templates/image_gen_qwen.py templates/image_show.py \
  templates/video_gen.py templates/web_tools.py templates/python_exec.py templates/mac_status.py \
  templates/doc_media_tools.py templates/info_tools.py templates/koharu_translate.py templates/personal_search.py \
  templates/koharu_job.py templates/koharu_mcp.py templates/koharu_config.toml templates/koharu_no_text_cache.json \
  templates/pinned_rules.yaml templates/consolidate_memory.py \
  templates/run_ltx_25.sh templates/run_ltx_10eros.sh templates/unload_omlx_all.sh templates/upscale_image.sh templates/upscale_video.sh \
  templates/upscale_pipe.py templates/upscale_image.py \
  templates/qwen_local_tools.py templates/mcpo-config.template.json templates/run-mcpo.sh \
  templates/com.quri.mcpo-qwen.plist.template \
  templates/quri_v3_proxy.py templates/com.quri.quri-v3-proxy.plist.template \
  templates/save_bench_results.py templates/벤치결과저장.command \
  templates/droidpod_batch.py \
  templates/guides/remote-gui.md templates/guides/browser.md templates/guides/droidpod.md templates/guides/heavy-apps.md; do
  if [[ -s "$PACK_DIR/$rel" ]]; then ok "파일 $rel"; else fail "파일 없음/빈 파일: $rel"; fi
done
for sh in "$PACK_DIR"/scripts/*.sh "$PACK_DIR"/templates/*.sh; do
  [[ -e "$sh" ]] || continue
  if bash -n "$sh" 2>/dev/null; then ok "bash -n $(echo "$sh" | sed "s|$PACK_DIR/||")"; else fail "bash -n $(echo "$sh" | sed "s|$PACK_DIR/||")"; fi
  if [[ -x "$sh" ]]; then ok "실행권한 755 $(echo "$sh" | sed "s|$PACK_DIR/||")"; else warn "실행권한 없음: $(echo "$sh" | sed "s|$PACK_DIR/||")"; fi
done
if bash -n "$PACK_DIR/설치시작.command" 2>/dev/null; then ok "bash -n 설치시작.command"; else fail "bash -n 설치시작.command"; fi
if [[ -x "$PACK_DIR/설치시작.command" ]]; then ok "실행권한 755 설치시작.command"; else warn "실행권한 없음: 설치시작.command"; fi
if bash -n "$PACK_DIR/templates/벤치결과저장.command" 2>/dev/null; then ok "bash -n templates/벤치결과저장.command"; else fail "bash -n templates/벤치결과저장.command"; fi
if [[ -x "$PACK_DIR/templates/벤치결과저장.command" ]]; then ok "실행권한 755 templates/벤치결과저장.command"; else warn "실행권한 없음: templates/벤치결과저장.command"; fi

# 1b) oMLX 튜닝 템플릿 (JSON 파싱 · 필수 튜닝값 · 개인 키/경로 0건)
echo "-- 1b. oMLX 튜닝 템플릿"
if python3 - "$PACK_DIR" >/tmp/quri_omlx_tpl_check.txt 2>&1 <<'PY'
import base64, json, os, sys
pack = sys.argv[1]
setp = os.path.join(pack, "templates/omlx/settings.template.json")
msp = os.path.join(pack, "templates/omlx/model_settings.template.json")
errs = []
try:
    s = json.load(open(setp, encoding="utf-8"))
    m = json.load(open(msp, encoding="utf-8"))
except Exception as e:
    print("ERROR JSON:", e); sys.exit(1)

# 필수 순수 튜닝값
def expect(cond, msg):
    if not cond:
        errs.append(msg)
expect(s.get("sampling", {}).get("max_context_window") == 49152, "sampling.max_context_window != 49152")
expect(s.get("memory", {}).get("memory_guard_tier") == "custom", "memory.memory_guard_tier != custom")
expect(s.get("memory", {}).get("memory_guard_custom_ceiling_gb") == 26.0, "memory_guard_custom_ceiling_gb != 26.0")
expect(s.get("memory", {}).get("soft_threshold") == 0.95, "soft_threshold != 0.95")
expect(s.get("memory", {}).get("hard_threshold") == 0.99, "hard_threshold != 0.99")
expect(s.get("scheduler", {}).get("max_concurrent_requests") == 2, "scheduler.max_concurrent_requests != 2")
expect(s.get("scheduler", {}).get("chunked_prefill") is True, "scheduler.chunked_prefill != true")
expect(isinstance(s.get("cache"), dict) and s["cache"].get("enabled") is True, "cache.* missing")
integ = s.get("integrations", {})
expect(integ.get("splash_kv_format") == "int8", "splash_kv_format != int8")
expect(integ.get("splash_activations") == "bf16", "splash_activations != bf16")
expect(integ.get("splash_ane_prefill") is True, "splash_ane_prefill != true")
expect(integ.get("splash_exact_cached_states") is False, "splash_exact_cached_states != false")
expect(s.get("model", {}).get("hide_helper_models") is True, "model.hide_helper_models != true")
expect(s.get("ui", {}).get("language") == "ko", "ui.language != ko")
expect("idle_timeout_seconds" in s.get("idle_timeout", {}) and s["idle_timeout"]["idle_timeout_seconds"] is None, "idle_timeout.idle_timeout_seconds != null")

# 개인/기기 종속 키 부재 (인증·모델 경로·MCP 경로·서버 별칭 등)
expect("auth" not in s, "auth section present")
expect("model_dir" not in s.get("model", {}) and "model_dirs" not in s.get("model", {}), "model_dir/model_dirs present")
expect("config_path" not in s.get("mcp", {}), "mcp.config_path present")
expect("server_aliases" not in s.get("server", {}), "server.server_aliases present")
expect(not s.get("huggingface", {}).get("token"), "huggingface.token non-empty")
expect(not integ.get("web_search_brave_api_key"), "web_search_brave_api_key non-empty")
expect(not s.get("tls", {}).get("cert_file") and not s.get("tls", {}).get("key_file"), "tls cert/key path present")
expect(s.get("logging", {}).get("log_dir") is None, "logging.log_dir non-null")
expect(s.get("cache", {}).get("ssd_cache_dir") is None, "cache.ssd_cache_dir non-null")

def walk_keys(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k, v
            for kv in walk_keys(v):
                yield kv
    elif isinstance(o, list):
        for v in o:
            for kv in walk_keys(v):
                yield kv
for k, v in walk_keys(s):
    if k in ("api_key", "secret_key", "sub_keys", "server_aliases", "config_path"):
        errs.append("forbidden key: " + k)
    if k in ("api_key", "secret_key", "token") and isinstance(v, str) and v:
        errs.append("non-empty credential key: " + k)

# model_settings 필수 튜닝값
models = m.get("models", {})
q = models.get("Swift-Qwen4-35B-A3B-Heretic-Multilingual-Fix-MLX-Splash-4bit", {})
expect(q.get("temperature") == 0.4 and q.get("top_p") == 0.9 and q.get("top_k") == 20, "Qwen4 sampling mismatch")
expect(q.get("repetition_penalty") == 1.06 and q.get("presence_penalty") == 0.2, "Qwen4 penalty mismatch")
expect(q.get("thinking_budget_enabled") is True and q.get("thinking_budget_tokens") == 4096, "Qwen4 thinking budget mismatch")
expect(q.get("dflash_enabled") is True and q.get("dflash_draft_model") == "Qwen4-35B-A3B-Dflash2", "Qwen4 dflash mismatch")
expect(q.get("max_context_window") == 49152 and q.get("trust_remote_code") is True, "Qwen4 ctx/trust mismatch")
g = models.get("Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit", {})
expect(g.get("temperature") == 0.7 and g.get("top_p") == 0.95 and g.get("top_k") == 64, "Glimmer sampling mismatch")
expect(g.get("dflash_enabled") is True and g.get("dflash_draft_model") == "Muse-Glimmer-1.5-30B-DFlash2-MLX-4bit", "Glimmer dflash mismatch")
expect(g.get("dflash_block_size") == 8 and g.get("dflash_draft_quant_enabled") is False, "Glimmer dflash block/quant mismatch")
expect(g.get("skip_vision_encoder") is True and g.get("trust_remote_code") is True, "Glimmer vision/trust mismatch")
for mid in ("text_encoder", "gemma-3-12b-it-4bit", "Holo2-4B-4bit"):
    expect(mid in models, "missing model entry: " + mid)

# 원문 금지 토큰 (개인어·경로·호스트) — 팩 스캔 게이트와 같은 방식으로 인코딩 보관
FORBIDDEN_B64 = "Z29qd2gKdGFpbDRhMGQyNgpzazEwMDB3bwpra25kMTYKMTkyLjE2OC4KMTAwLjcwLgoxMDAuMTEwLgpnb21hYwovdXNlcnMvCnRzLm5ldA=="
forbidden_tokens = [w for w in base64.b64decode(FORBIDDEN_B64).decode("utf-8").splitlines() if w] + ["auth"]
for fp in (setp, msp):
    raw = open(fp, "r", encoding="utf-8").read().lower()
    for tok in forbidden_tokens:
        if tok in raw:
            errs.append("forbidden literal in %s: %s" % (os.path.basename(fp), tok))

if errs:
    for e in errs:
        print("ERROR:", e)
    sys.exit(1)
print("OK oMLX templates: settings keys + model tuning values + 0 forbidden literals")
PY
then
  ok "oMLX 튜닝 템플릿 2개 JSON·필수 튜닝값·금지 키/토큰 0건"
else
  fail "oMLX 튜닝 템플릿 검증 실패"; cat /tmp/quri_omlx_tpl_check.txt
fi

# 1c) owui_seed.json · 라우터 v3.2.10 정합성 (표시명 {{AI_NAME}} 유지 · glimmer_router 레거시 비활성 · video_gen anime · 10Eros 네거티브)
echo "-- 1c. owui_seed.json · 라우터 v3.2.10 정합성"
if python3 - "$PACK_DIR" >/tmp/quri_seed_check.txt 2>&1 <<'PY'
import json, os, sys
pack = sys.argv[1]
errs = []
d = json.load(open(os.path.join(pack, "templates/owui_seed.json"), encoding="utf-8"))
sr = d["functions"]["smart_router_v3"]
if sr.get("name") != "{{AI_NAME}}": errs.append("smart_router_v3 name=%r" % (sr.get("name"),))
man = sr.get("meta", {}).get("manifest", {})
if man.get("title") != "{{AI_NAME}}": errs.append("smart_router_v3 manifest.title=%r" % (man.get("title"),))
if man.get("version") != "3.2.10": errs.append("smart_router_v3 manifest.version=%r" % (man.get("version"),))
if sr.get("meta", {}).get("description") != "Quri v3 - Qwen4 35B A3B + Muse Glimmer 1.5 30B": errs.append("smart_router_v3 meta.description")
md = d["models"]["smart_router_v3"]
if md.get("name") != "{{AI_NAME}}": errs.append("model smart_router_v3 name=%r" % (md.get("name"),))
if md.get("description") != "Quri v3 - Qwen4 35B A3B + Muse Glimmer 1.5 30B": errs.append("model smart_router_v3 description")
gr = d["functions"]["glimmer_router"]
if int(gr.get("is_active", 1)) != 0: errs.append("glimmer_router is_active=%r (기대 0)" % (gr.get("is_active"),))
if gr.get("valves", {}).get("enabled") is not False: errs.append("glimmer_router valves.enabled=%r (기대 false)" % (gr.get("valves", {}).get("enabled"),))
if gr.get("meta", {}).get("manifest", {}).get("version") != "1.0.1": errs.append("glimmer_router manifest.version")
vg = None
for sp in d["tools"]["video_gen"]["specs"]:
    if sp.get("name") == "generate_video": vg = sp
if vg is None: errs.append("video_gen generate_video spec missing")
else:
    if "anime" not in vg.get("parameters", {}).get("properties", {}).get("model_type", {}).get("enum", []): errs.append("video_gen model_type enum anime missing")
    if "CONTINUING AN UPLOADED VIDEO" not in vg.get("description", ""): errs.append("video_gen description continuation rule missing")
    if "PROMPT: always pass a detailed prompt" not in vg.get("description", ""): errs.append("video_gen description empty-prompt auto-expand rule missing")
    if "AUTOMATIC SAFETY NET" not in vg.get("description", ""): errs.append("video_gen description anime auto-detect safety net missing")
    if "Attached-character identity lock:" not in vg.get("description", ""): errs.append("video_gen description anime attached-character identity lock missing")
    _vgp = vg.get("parameters", {})
    if "prompt" in (_vgp.get("required") or []): errs.append("video_gen prompt is still required (빈 프롬프트 자동 확장이므로 required 해제)")
    _vgprops = _vgp.get("properties", {})
    if "if prompt is accidentally empty the tool builds a context-based default prompt" not in _vgprops.get("prompt", {}).get("description", ""): errs.append("video_gen prompt param auto-expand note missing")
    if "Attached-character identity lock" in vg.get("description", "") and "pose, hand/foot positions, joint directions, start-middle-end motion, character count/positions" in _vgprops.get("prompt", {}).get("description", ""): errs.append("video_gen prompt param still has old anime pose-expansion text")
    if "AUTO: if the prompt contains anime/2D/ANIMSTY/illustration/cartoon signals" not in _vgprops.get("model_type", {}).get("description", ""): errs.append("video_gen model_type auto-route note missing")
    if "anime wins over exposure signals" not in _vgprops.get("model_type", {}).get("description", ""): errs.append("video_gen model_type exposure safety-net note missing")
    if "photoreal adult/NSFW/exposure person video" not in _vgprops.get("model_type", {}).get("description", ""): errs.append("video_gen model_type portrait_nsfw scope note missing")
    if "anime wins over exposure signals" not in vg.get("description", "") or "strong adult-exposure signals" not in vg.get("description", ""): errs.append("video_gen description exposure safety net missing")
    if "full-body or event scenes included" not in vg.get("description", ""): errs.append("video_gen description portrait_nsfw non-closeup scope missing")
    if "scene without photoreal adult exposure" not in vg.get("description", ""): errs.append("video_gen description general exclusion missing")
rt = open(os.path.join(pack, "templates/smart_router_v3_pipe.py"), encoding="utf-8").read()
if not rt.startswith('"""\ntitle: {{AI_NAME}}\n'): errs.append("router header title is not {{AI_NAME}}")
if "\nversion: 3.2.10\n" not in rt[:4000]: errs.append("router version is not 3.2.10")
for tok in ("GLIMMER_MAX_TOKENS_CAP", "GLIMMER_THINKING_BUDGET", "GLIMMER_ANSWER_RESERVE_MIN", "GLIMMER_ANSWER_RESERVE_SMALL_MAX", "_apply_quri_thinking_plan", "score_deep_reasoning", "strip_attached_files", "max_tokens=None,", "has_tools: bool = False,"):
    if tok not in rt: errs.append("router missing " + tok)
for _fn in ("image_gen_qwen.py", "image_edit.py"):
    _it = open(os.path.join(pack, "templates", _fn), encoding="utf-8").read()
    if "Adult/exposed prompts are automatically completed in code with this" not in _it: errs.append(_fn + " missing adult-expression auto-in-code wording")
    if "Apply this expression when using this tool for adult/exposed prompts" in _it: errs.append(_fn + " still has old prompt-level adult wording")
    for _tok in ("USER_ADULT_RE", "USER_NEGATION_RE", "_adult_state", "_latest_user_text", "_sanitize_tail", "__messages__=None"):
        if _tok not in _it: errs.append(_fn + " missing " + _tok)
    if "natural skin tone, face not flushed red" in _it.split('"""')[-2] if _it.count('"""') >= 2 else False: errs.append(_fn + " docstring still has old fixed adult wording")
igt = open(os.path.join(pack, "templates/image_gen.py"), encoding="utf-8").read()
if "__messages__=None" not in igt: errs.append("image_gen.py missing __messages__ param")
if "NIPPLE_PHRASE" in igt or "FACE_PHRASE" in igt or "fixed adult expression" in igt: errs.append("image_gen.py (Z-Image) must not carry adult fixed-expression logic")
vt = open(os.path.join(pack, "templates/video_gen.py"), encoding="utf-8").read()
for tok in ("_extract_last_frame", "_concat_videos", "-continued.mp4", "_ANIME_PROMPT_RE", "_resolve_video_branch", "_default_video_prompt", "Attached-character identity lock:", "_NSFW_PROMPT_RE", "_NSFW_NEG_RE", "_has_strong_exposure_signal", 'if mt_raw in ("", "general") and _has_strong_exposure_signal(prompt):', "anime wins over exposure signals", "full-body or event scenes included"):
    if tok not in vt: errs.append("video_gen.py missing " + tok)
gt = open(os.path.join(pack, "templates/glimmer_router_filter.py"), encoding="utf-8").read()
if "\nversion: 1.0.1\n" not in gt[:1000]: errs.append("glimmer_router_filter version is not 1.0.1")
if "enabled: bool = Field(default=False" not in gt: errs.append("glimmer_router_filter not disabled by default")
cu = d["functions"]["cua_image_window"]
if cu.get("meta", {}).get("manifest", {}).get("version") != "1.6.3": errs.append("cua_image_window manifest.version=%r (기대 1.6.3)" % (cu.get("meta", {}).get("manifest", {}).get("version"),))
if "fail-closed 도구 잠금" not in cu.get("meta", {}).get("description", ""): errs.append("cua_image_window meta.description v1.6.3 missing")
if "fail-closed 도구 잠금" not in cu.get("meta", {}).get("manifest", {}).get("description", ""): errs.append("cua_image_window manifest.description v1.6.3 missing")
_specs = {sp.get("name"): sp.get("description", "") for t in d["tools"].values() for sp in t.get("specs", [])}
for _tok in ("guides/browser.md",):
    if _tok not in _specs.get("web_fetch", "") or _tok not in _specs.get("find_ui_coord", ""): errs.append("guides/browser.md reference missing in web_fetch/find_ui_coord specs")
for _sig in ("vision input",):
    if _sig not in _specs.get("show_image", ""): errs.append("show_image specs missing vision note")
if "ECB 기준환율" not in _specs.get("get_exchange_rate", ""): errs.append("get_exchange_rate specs missing source note")
if "Koharu 앱을 GUI로 열지 마라" not in _specs.get("koharu_translate", ""): errs.append("koharu_translate specs missing GUI rule")
if "macOS 접근 권한 대기로 건너뛰었습니다" not in _specs.get("search_personal_files", ""): errs.append("search_personal_files specs missing permission note")
lt = open(os.path.join(pack, "templates/run_ltx_10eros.sh"), encoding="utf-8").read()
for tok in ("futanari", "hermaphrodite", "intersex", "penis on woman", "female with penis", "mixed genitalia", "fused bodies", "bad anatomy", "deformed genitalia", "extra limbs", "extra hands", "extra legs"):
    if tok not in lt: errs.append("run_ltx_10eros.sh missing negative: " + tok)
px = open(os.path.join(pack, "templates/quri_v3_proxy.py"), encoding="utf-8").read()
if 'MODEL_ID = "quri-v3"' not in px or '"8010"' not in px: errs.append("quri_v3_proxy.py model/port mismatch")
if '"has_tools"' not in px or "max_completion_tokens" not in px: errs.append("quri_v3_proxy.py missing max_tokens/has_tools pass-through")
if "Qwen-only" in _specs.get("edit_image", "") or "Qwen-only" in _specs.get("generate_image_qwen", ""): errs.append("image tool specs still have old Qwen-only wording")
if "automatically completed in code with this tool's fixed expression and natural face/skin-tone wording" not in _specs.get("edit_image", ""): errs.append("edit_image specs missing auto-in-code adult wording")
if "this tool automatically applies its fixed adult expression in code" not in _specs.get("generate_image_qwen", ""): errs.append("generate_image_qwen specs missing auto-in-code adult wording")
if "Apply this expression when using this tool for adult/exposed prompts" in _specs.get("edit_image", "") or "apply this expression when using this tool for adult/exposed prompts" in _specs.get("generate_image_qwen", ""): errs.append("image tool specs still have old prompt-level adult wording")
if "natural skin tone, face not flushed red" in _specs.get("edit_image", "") or "small soft flat nipples" in _specs.get("generate_image_qwen", ""): errs.append("image tool specs still carry fixed adult phrase inline")
pl = open(os.path.join(pack, "templates/com.quri.quri-v3-proxy.plist.template"), encoding="utf-8").read()
if "{{QURI_SERVERS_DIR}}/quri-v3-proxy.out.log" not in pl or "com.quri.quri-v3-proxy" not in pl: errs.append("quri-v3-proxy plist template mismatch")
if errs:
    for e in errs: print("ERROR:", e)
    sys.exit(1)
print("OK seed: smart_router_v3 3.2.10 · {{AI_NAME}} · glimmer_router off · cua_image_window 1.6.3 · video_gen anime auto-detect/identity lock/빈 prompt 해제 · 10Eros 12 negatives · proxy · guides/specs · 이미지 도구 코드 자동 성인 표현(19:24) · video_gen 노출 안전망(19:35)")
PY
then
  ok "owui_seed.json · 라우터 v3.2.10 정합성 (표시명 {{AI_NAME}} · glimmer_router 비활성 · cua v1.6.3 · video_gen anime 자동감지/첨부 캐릭터 고정/빈 prompt 자동 확장 · 10Eros 네거티브 12 · 프록시 max_tokens/has_tools · 이미지 도구 코드 자동 성인 표현(19:24) · video_gen 노출 안전망(19:35) · guides 도구 설명)"
else
  fail "owui_seed.json · 라우터 v3.2.10 정합성 실패"; cat /tmp/quri_seed_check.txt
fi

# 1d) 압축 시스템 프롬프트 · cua_image_window v1.6.3 · guides · droidpod_batch 정적 검증
echo "-- 1d. 압축 프롬프트 · 가이드 · 하네스 v1.6.3"
if python3 - "$PACK_DIR" >/tmp/quri_prompt_check.txt 2>&1 <<'PY'
import base64, os, re, sys
pack = sys.argv[1]
errs = []
PERSONAL_B64 = "7Jq07Zi4CuycoOuCmArsoJXrr7gK7Jqw7KeECuycoO2ZmArro6jrr7gK7Iuc7Luk7Y+wCg=="
NET_B64 = "aHR0cDovLzEwMC4KdHMubmV0CnNrMTAwMHdvCmtrbmQxNgpnb2p3aApnb21hYwpzZWVrZXIK"
b64 = base64.b64decode
personal_words = [w for w in b64(PERSONAL_B64).decode("utf-8").splitlines() if w]
net_words = [w for w in b64(NET_B64).decode("utf-8").splitlines() if w]
sp = open(os.path.join(pack, "templates/system_prompt.template.md"), encoding="utf-8").read()
if not (5800 <= len(sp) <= 7600): errs.append("system_prompt.template.md length=%d (압축본 기대 5,800~7,600)" % len(sp))
for tok in ("{{PERMISSION_SECTION}}", "{{AI_NAME}}", "{{USER_NAME}}", "{{USER_ADDRESS}}"):
    if tok not in sp: errs.append("system_prompt missing placeholder " + tok)
if "{{PERMISSION_TIER_SECTION}}" in sp: errs.append("system_prompt has tier placeholder (2단계 구조 아님)")
for tok in ("# 2. 권한·보안", "# 4. 도구 선택", "이전에 만든·보낸 영상을 언급하면", "~/qwen-workspace/guides/", "image_show(local_path=...)", "이번 채팅에서 {{USER_NAME}}이 수신자와 전문을 둘 다 직접 적은 전송"):
    if tok not in sp: errs.append("system_prompt missing: " + tok)
if '\"서브\" 명시 시에만 `image_gen_qwen`' not in sp: errs.append("system_prompt missing: 서브 image_gen_qwen trigger")
if "Qwen 명시 시에만" in sp: errs.append("system_prompt has old Qwen trigger wording")
for bad in personal_words:
    if bad in sp: errs.append("system_prompt personal name: " + bad[:1] + "***")
cu = open(os.path.join(pack, "templates/cua_image_window_filter.py"), encoding="utf-8").read()
if not cu.startswith('"""\ntitle: Cua Image Window\n'): errs.append("cua filter header title")
if "\nversion: 1.6.3\n" not in cu[:6000]: errs.append("cua filter version is not 1.6.3")
for tok in ("_turn_brake_fail_closed", "_log_turn_calls", "_TURN_CALL_LOG", "turn-call-log.jsonl", "raw_messages: Any = None", "hard_errors: int = 3", "turn_brake_hard_shell: int = Field(default=25", "turn_brake_hard_total: int = Field(default=32", "exit_code\\s*[:=]\\s*(-?\\d+)", "_turn_brake_fail_closed(out, metadata, exc)"):
    if tok not in cu: errs.append("cua filter missing v1.6.3 token: " + tok)
if "유사도 비교는 좌표 다른 탭 오탐이라 제거" not in cu: errs.append("cua filter repeat_count still uses similarity (v1.6.3 정확 일치 주석 누락)")
is_ = open(os.path.join(pack, "templates/image_show.py"), encoding="utf-8").read()
for tok in ("_vision_data_uri", '"data:image/jpeg;base64,"', "The image is attached to this tool result for your vision inspection", "return [\n", "{IMAGE_BASE_URL}"):
    if tok not in is_: errs.append("image_show.py missing vision return token: " + tok)
guides = {
 "remote-gui.md": ["원격 GUI 가이드", "tool_bring_to_front_post", "승인받는다"],
 "browser.md": ["브라우저 가이드", "find_ui_coord", "읽기 요청 시 입력·전송 금지"],
 "droidpod.md": ["DroidPod 가이드", "droidpod_batch.py", "DROIDPOD_MCP_URL", "DROIDPOD_TOKEN_FILE", "--record-pending", "{{AI_NAME}}"],
 "heavy-apps.md": ["무거운 로컬 앱 가이드", "언로드 래퍼"],
}
for fn, toks in guides.items():
    p = os.path.join(pack, "templates/guides", fn)
    if not os.path.isfile(p): errs.append("guide missing: " + fn); continue
    g = open(p, encoding="utf-8").read()
    for tok in toks:
        if tok not in g: errs.append("%s missing: %s" % (fn, tok))
    for bad in net_words:
        if bad.lower() in g.lower(): errs.append("%s has forbidden literal: %s" % (fn, bad[:1] + "***"))
db_ = open(os.path.join(pack, "templates/droidpod_batch.py"), encoding="utf-8").read()
for tok in ("DROIDPOD_MCP_URL", "DROIDPOD_TOKEN_FILE", "<your-droidpod-host>", "--record-pending", "--record-sent", "BLOCKED duplicate send"):
    if tok not in db_: errs.append("droidpod_batch.py missing: " + tok)
if "https://" in db_.replace("https://<your-droidpod-host>/mcp", ""): errs.append("droidpod_batch.py has non-placeholder https URL")
rt25 = open(os.path.join(pack, "templates/run_ltx_25.sh"), encoding="utf-8").read()
for tok in ('LTX_LORA="${LTX_LORA:-}"', 'LTX_LORA_STRENGTH="${LTX_LORA_STRENGTH:-1.0}"', '["--lora", ltx_lora, str(ltx_lora_strength)]', "127.0.0.1:{{HOLO2_PORT}}"):
    if tok not in rt25: errs.append("run_ltx_25.sh missing LoRA token: " + tok)
if errs:
    for e in errs: print("ERROR:", e)
    sys.exit(1)
print("OK prompt/guides/harness: prompt %d chars · cua 1.6.3 · guides 4 · droidpod_batch placeholders · run_ltx_25 LoRA" % len(sp))
PY
then
  ok "압축 시스템 프롬프트 · cua v1.6.3 · guides 4종 · droidpod_batch · run_ltx_25 LoRA"
else
  fail "압축 프롬프트 · 가이드 · 하네스 v1.6.3 검증 실패"; cat /tmp/quri_prompt_check.txt
fi

# 2) Python 컴파일 (팩 안에 __pycache__ 를 만들지 않도록 compile() 사용)
echo "-- 2. Python 컴파일"
COMPILE_RC=0
while IFS= read -r py; do
  [[ -z "$py" ]] && continue
  if python3 -c "import sys;compile(open(sys.argv[1],encoding='utf-8').read(),sys.argv[1],'exec')" "$py" 2>/dev/null; then
    ok "compile $(echo "$py" | sed "s|$PACK_DIR/||")"
  else
    fail "compile $(echo "$py" | sed "s|$PACK_DIR/||")"; COMPILE_RC=1
  fi
done < <(find "$PACK_DIR/templates" "$PACK_DIR/scripts" -name '*.py' | sort)

# 3) 개인정보·비밀값 스캔
echo "-- 3. 개인정보·비밀값 스캔"
if bash "$PACK_DIR/scripts/secret_and_privacy_scan.sh" "$PACK_DIR" >/tmp/quri_scan_out.txt 2>&1; then
  ok "$(tail -1 /tmp/quri_scan_out.txt)"
else
  fail "비밀값/개인정보 스캔 실패"; cat /tmp/quri_scan_out.txt
fi

# 4) SHA256SUMS (있으면)
if [[ -f "$PACK_DIR/SHA256SUMS.txt" ]]; then
  echo "-- 4. SHA256SUMS"
  if (cd "$PACK_DIR" && shasum -a 256 -c SHA256SUMS.txt >/tmp/quri_sha_out.txt 2>&1); then
    ok "SHA256SUMS $(grep -c 'OK$' /tmp/quri_sha_out.txt)개 일치"
  else
    fail "SHA256SUMS 불일치"; grep -v ': OK$' /tmp/quri_sha_out.txt | head -20
  fi
fi

if [[ "$PACK_ONLY" -eq 0 ]]; then
  # 설치 설정 읽기
  QURI_DIR="$HOME/.quri"
  INSTALL_ENV="$QURI_DIR/install.env"
  if [[ -f "$INSTALL_ENV" ]]; then
    USER_NAME=""; USER_ADDRESS=""; AI_NAME=""; EXTRAS=""; MODEL_PRESET="standard"; MODEL_DIRS=""
    OWUI_PORT="3000"; OMLX_PORT="8000"; HOLO2_PORT="8766"; MCPO_PORT="8001"; IMAGE_PORT="8444"; STATUS_PORT="8003"
    while IFS= read -r line; do
      case "$line" in
        USER_NAME=*) USER_NAME="${line#*=}"; USER_NAME="${USER_NAME//\"/}" ;;
        USER_ADDRESS=*) USER_ADDRESS="${line#*=}"; USER_ADDRESS="${USER_ADDRESS//\"/}" ;;
        AI_NAME=*) AI_NAME="${line#*=}"; AI_NAME="${AI_NAME//\"/}" ;;
        EXTRAS=*) EXTRAS="${line#*=}"; EXTRAS="${EXTRAS//\"/}" ;;
        MODEL_PRESET=*) MODEL_PRESET="${line#*=}"; MODEL_PRESET="${MODEL_PRESET//\"/}" ;;
        MODEL_DIRS=*) MODEL_DIRS="${line#*=}"; MODEL_DIRS="${MODEL_DIRS//\"/}" ;;
        OWUI_PORT=*) OWUI_PORT="${line#*=}"; OWUI_PORT="${OWUI_PORT//\"/}" ;;
        OMLX_PORT=*) OMLX_PORT="${line#*=}"; OMLX_PORT="${OMLX_PORT//\"/}" ;;
        HOLO2_PORT=*) HOLO2_PORT="${line#*=}"; HOLO2_PORT="${HOLO2_PORT//\"/}" ;;
        MCPO_PORT=*) MCPO_PORT="${line#*=}"; MCPO_PORT="${MCPO_PORT//\"/}" ;;
        IMAGE_PORT=*) IMAGE_PORT="${line#*=}"; IMAGE_PORT="${IMAGE_PORT//\"/}" ;;
        STATUS_PORT=*) STATUS_PORT="${line#*=}"; STATUS_PORT="${STATUS_PORT//\"/}" ;;
      esac
    done < "$INSTALL_ENV"
    ok "install.env 로드 (선택 확장=${EXTRAS:-none}, 프리셋=$MODEL_PRESET)"
  else
    warn "install.env 없음: $INSTALL_ENV (apply 전이면 정상)"
    OWUI_PORT=3000; OMLX_PORT=8000; HOLO2_PORT=8766; MCPO_PORT=8001; IMAGE_PORT=8444; STATUS_PORT=8003; EXTRAS=""; MODEL_PRESET=standard; MODEL_DIRS="$HOME/models"
  fi

  # 5) 렌더 파일 & 잔존 플레이스홀더
  echo "-- 5. 렌더 파일/플레이스홀더"
  for f in "$HOME/owui_shared/smart_router_v3_pipe.py" "$HOME/owui_shared/model_switcher.py" \
           "$HOME/owui_shared/glimmer_bridge.py" "$HOME/owui_shared/find_ui_coord_tool.py" \
           "$HOME/owui_shared/holo2_worker.py" "$HOME/owui_shared/ask_glimmer.py" \
           "$HOME/owui_shared/image_gen.py" "$HOME/owui_shared/image_edit.py" \
           "$HOME/owui_shared/image_gen_qwen.py" "$HOME/owui_shared/image_show.py" \
           "$HOME/owui_shared/video_gen.py" "$HOME/owui_shared/web_tools.py" \
           "$HOME/owui_shared/python_exec.py" "$HOME/owui_shared/mac_status.py" \
           "$HOME/owui_shared/doc_media_tools.py" "$HOME/owui_shared/info_tools.py" \
           "$HOME/owui_shared/koharu_translate.py" "$HOME/owui_shared/personal_search.py" \
           "$HOME/qwen-workspace/koharu/koharu_job.py" "$HOME/qwen-workspace/koharu/koharu_mcp.py" \
           "$HOME/qwen-workspace/koharu/config.preset.toml" "$HOME/qwen-workspace/koharu/no_text_cache.json" \
           "$HOME/.koharu/config.toml" "$HOME/qwen-workspace/memory/pinned_rules.yaml" \
           "$HOME/qwen-workspace/memory-consolidation/consolidate_memory.py" \
           "$HOME/qwen-workspace/cua_image_window_filter.py" "$HOME/qwen-workspace/glimmer_router_filter.py" \
           "$HOME/qwen-workspace/run_ltx_25.sh" "$HOME/qwen-workspace/run_ltx_10eros.sh" \
           "$HOME/images/unload_omlx_all.sh" \
           "$HOME/qwen-workspace/upscale_image.sh" "$HOME/qwen-workspace/upscale_video.sh" \
           "$HOME/upscalers/upscale_pipe.py" "$HOME/upscalers/upscale_image.py" \
           "$QURI_DIR/servers/qwen_local_tools.py" "$QURI_DIR/servers/mcpo-config.json" \
           "$QURI_DIR/servers/run-mcpo.sh" "$QURI_DIR/servers/com.quri.mcpo-qwen.plist" \
           "$HOME/owui_shared/quri_v3_proxy.py" "$QURI_DIR/servers/com.quri.quri-v3-proxy.plist" \
           "$HOME/qwen-workspace/save_bench_results.py" "$HOME/qwen-workspace/벤치결과저장.command" \
           "$HOME/qwen-workspace/droidpod_batch.py" \
           "$HOME/qwen-workspace/guides/remote-gui.md" "$HOME/qwen-workspace/guides/browser.md" \
           "$HOME/qwen-workspace/guides/droidpod.md" "$HOME/qwen-workspace/guides/heavy-apps.md" \
           "$QURI_DIR/system_prompt.md" "$QURI_DIR/owui_seed.json"; do
    if [[ -f "$f" ]]; then
      left="$(grep -v -e '{{OMLX_API_KEY}}' -e '{{MCPO_API_KEY}}' "$f" | grep -c '{{' || true)"
      if [[ "$left" == "0" ]]; then ok "렌더 $(echo "$f" | sed "s|$HOME|~|g")"; else fail "플레이스홀더 잔존: $(echo "$f" | sed "s|$HOME|~|g") ($left)"; fi
    else
      fail "렌더 파일 없음: $(echo "$f" | sed "s|$HOME|~|g")"
    fi
  done

  if [[ -x "$HOME/images/unload_omlx_all.sh" ]]; then ok "실행권한 755 ~/images/unload_omlx_all.sh"; else fail "실행권한 없음: ~/images/unload_omlx_all.sh"; fi
  if grep -q "unload_omlx_all.sh" "$HOME/qwen-workspace/run_ltx_25.sh" && grep -q "unload_omlx_all.sh" "$HOME/qwen-workspace/run_ltx_10eros.sh"; then ok "LTX 스크립트가 ~/images/unload_omlx_all.sh 호출"; else fail "LTX 스크립트 unload 헬퍼 참조 없음"; fi
  if [[ -x "$HOME/qwen-workspace/koharu/koharu_job.py" ]]; then ok "실행권한 755 ~/qwen-workspace/koharu/koharu_job.py"; else fail "실행권한 없음: ~/qwen-workspace/koharu/koharu_job.py"; fi
  if [[ -x "$HOME/qwen-workspace/droidpod_batch.py" ]]; then ok "실행권한 755 ~/qwen-workspace/droidpod_batch.py"; else fail "실행권한 없음: ~/qwen-workspace/droidpod_batch.py"; fi
  if [[ -f "$HOME/qwen-workspace/memory/pinned_rules.yaml" ]]; then
    _prsha="$(shasum -a 256 "$HOME/qwen-workspace/memory/pinned_rules.yaml" | awk '{print $1}')"
    _prexp="$(awk '{print $1}' "$HOME/qwen-workspace/memory/pinned_rules.sha256" 2>/dev/null)"
    if [[ -n "$_prsha" && "$_prsha" == "$_prexp" ]]; then ok "메모리 Tier1 pinned_rules.yaml sha256 일치"; else fail "pinned_rules.yaml sha256 불일치"; fi
  else fail "메모리 Tier1 pinned_rules.yaml 없음"; fi

  # 6) 비밀값 파일 권한
  echo "-- 6. 비밀값 파일"
  SECRET_FILE="$QURI_DIR/secrets.env"
  if [[ -f "$SECRET_FILE" ]]; then
    perm="$(stat -c '%a' "$SECRET_FILE" 2>/dev/null || stat -f '%Lp' "$SECRET_FILE" 2>/dev/null || echo '?')"
    if [[ "$perm" == "600" ]]; then ok "secrets.env 권한 600"; else warn "secrets.env 권한이 600이 아님: $perm"; fi
    for k in OMLX_API_KEY WEBUI_SECRET_KEY MCPO_API_KEY CUA_DRIVER_API_KEY; do
      if grep -q "^${k}=.\+" "$SECRET_FILE"; then ok "$k 존재"; else fail "$k 없음"; fi
    done
  else
    fail "secrets.env 없음"
  fi

  # 7) 라이브 서비스 헬스
  echo "-- 6b. oMLX 권장 튜닝 적용 상태 (참고)"
  OMLX_DIR_CHK="${OMLX_BASE_PATH:-$HOME/.omlx}"
  if [[ -f "$OMLX_DIR_CHK/settings.json" ]]; then
    OMLX_DRY_OUT="$(python3 "$PACK_DIR/scripts/apply_omlx_tuning.py" --template-dir "$PACK_DIR/templates/omlx" --omlx-dir "$OMLX_DIR_CHK" --quri-dir "$QURI_DIR" 2>&1 || true)"
    if echo "$OMLX_DRY_OUT" | grep -q "settings.json: 이미 권장 튜닝값과 동일"; then
      ok "oMLX settings.json 권장 튜닝값 반영됨"
    else
      warn "oMLX settings.json 에 권장 튜닝값 미반영 — bash scripts/install.sh --apply 재실행"
    fi
    if [[ -f "$OMLX_DIR_CHK/model_settings.json" ]] && echo "$OMLX_DRY_OUT" | grep -q "model_settings.json: 이미 권장 튜닝값과 동일"; then
      ok "oMLX model_settings.json 권장 튜닝값 반영됨"
    else
      warn "oMLX model_settings.json 에 권장 튜닝값 미반영 — bash scripts/install.sh --apply 재실행"
    fi
  else
    warn "oMLX settings.json 없음 — oMLX 첫 실행(환영 마법사) 후 bash scripts/install.sh --apply 재실행 시 튜닝값 병합"
  fi

  echo "-- 7. 라이브 서비스 헬스"
  code_of() { curl -s -m 4 -o /dev/null -w '%{http_code}' "$1" 2>/dev/null || echo "000"; }
  c="$(code_of "http://127.0.0.1:$OWUI_PORT/health")"; [[ "$c" == "200" ]] && ok "Open WebUI :$OWUI_PORT /health 200" || fail "Open WebUI :$OWUI_PORT HTTP $c"
  c="$(code_of "http://127.0.0.1:$OMLX_PORT/api/status")"; [[ "$c" == "200" ]] && ok "oMLX :$OMLX_PORT /api/status 200" || fail "oMLX :$OMLX_PORT HTTP $c"
  c="$(code_of "http://127.0.0.1:$HOLO2_PORT/health")"; [[ "$c" == "200" ]] && ok "Holo2 :$HOLO2_PORT /health 200" || fail "Holo2 :$HOLO2_PORT HTTP $c"
  c="$(code_of "http://127.0.0.1:$MCPO_PORT/docs")"
  if [[ "$c" == "200" || "$c" == "401" || "$c" == "403" ]]; then ok "mcpo 로컬 MCP 서버 :$MCPO_PORT 응답 $c (인증 필요)"; else warn "mcpo 로컬 MCP 서버 :$MCPO_PORT 응답 $c (기본 코어 · run-mcpo.sh 실행)"; fi

  # 8) DB 등록 상태 (읽기 전용) — 내장 14 / 로컬 서버 2 / 함수 3 / 2단계 설정(기본 코어 10 + 선택 확장 6)
  echo "-- 8. Open WebUI DB 등록 (내장 14 / 로컬 서버 2 / 함수 3)"
  DB_PATH="$HOME/.open-webui/webui.db"
  if [[ -f "$DB_PATH" ]]; then
    python3 - "$DB_PATH" "$EXTRAS" "$OMLX_PORT" "$MCPO_PORT" <<'PY'
import json, sqlite3, sys
dbp, extras_csv, omlx_port, mcpo_port = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
OPTIONAL = ["image_gen", "image_edit", "image_gen_qwen", "video_gen", "koharu_translate", "python_exec"]
CORE_BUILTIN = ["ask_glimmer", "web_tools", "info_tools", "mac_status", "doc_media_tools",
                "image_show", "find_ui_coord", "personal_search"]
extras = [t for t in extras_csv.split(",") if t]
extras_set = set(extras)
con = sqlite3.connect("file:" + dbp + "?mode=ro", uri=True)
def one(q, a=()):
    r = con.execute(q, a).fetchone()
    return r[0] if r else None
ok = True

def check(cond, msg):
    global ok
    print(("PASS" if cond else "FAIL"), msg)
    ok = ok and bool(cond)

# 함수 3/3 등록 — smart_router_v3 · cua_image_window 활성 / glimmer_router 레거시 비활성(단일 라우팅)
need_fn = [("smart_router_v3", 1), ("cua_image_window", 1), ("glimmer_router", 0)]
fn_act = 0
for f, want in need_fn:
    a = one("select is_active from function where id=?", (f,))
    check(a == want, f"function {f} active={a} (기대 {want})")
    fn_act += 1 if a == 1 else 0
gv_raw = one("select valves from function where id='glimmer_router'")
try:
    gv_en = json.loads(gv_raw or "{}").get("enabled", True)
except Exception:
    gv_en = None
check(gv_en is False, f"function glimmer_router valves.enabled={gv_en} (기대 false · 단일 라우팅)")
print(f"COUNT 함수 활성 {fn_act}/3 (등록 3: smart_router_v3 · cua_image_window 활성 / glimmer_router 레거시 비활성)")
# cua_image_window v1.6.3 반영 확인
fv = one("select json_extract(meta,'$.manifest.version') from function where id='cua_image_window'")
check(fv == "1.6.3", f"function cua_image_window version={fv} (기대 1.6.3)")
ftxt = one("select content from function where id='cua_image_window'") or ""
check(all(x in ftxt for x in ("SSH_PREFLIGHT_NO_BYPASS_RULE", "WINDOW_STATE_BOUNDARY_SENTENCE", "READ_ONLY_GUARD_TAG", "_compress_heavy_tool_schemas", "KAKAO_PASTE_GUARD_TAG", "TURN-BRAKE", "SCOPE_VIOLATION", "_unwrap_provider_batch_text", "_is_turn_boundary", "_turn_brake_fail_closed", "_log_turn_calls", "raw_messages")),
      "function cua_image_window has v1.6.3 guards (…기존 가드 + TURN-BRAKE · SCOPE_VIOLATION · _turn_brake_fail_closed · _log_turn_calls · raw_messages)")
for _tid, _tok in (("koharu_translate", "NO_TEXT_BLOCKS"), ("personal_search", "search_personal_files")):
    _tc = one("select content from tool where id=?", (_tid,)) or ""
    check(_tok in _tc, f"tool {_tid} content has {_tok}")
check("1.0.3" in (one("select content from tool where id='koharu_translate'") or ""), "tool koharu_translate version 1.0.3")
# smart_router_v3 v3.2.10 반영 확인
srv = one("select json_extract(meta,'$.manifest.version') from function where id='smart_router_v3'")
check(srv == "3.2.10", f"function smart_router_v3 version={srv} (기대 3.2.10)")
srtxt = one("select content from function where id='smart_router_v3'") or ""
check(all(x in srtxt for x in ('HOLO2_PREEMPT_TIMEOUT", "2.0"', "HOLO2_PREEMPT_TIMEOUT", "strip_intent_lock", "_try_acquire_task_gpu_lock", "TASK_GPU_LOCK_PATH", "GLIMMER_MAX_TOKENS_CAP", "GLIMMER_THINKING_BUDGET", "GLIMMER_ANSWER_RESERVE_MIN", "GLIMMER_ANSWER_RESERVE_SMALL_MAX", "_apply_quri_thinking_plan", "score_deep_reasoning", "finish_reason", "strip_attached_files", "max_tokens=None,", "has_tools: bool = False,")), "function smart_router_v3 has v3.2.10 features (Holo2 선제 /unload timeout=2.0 · strip_intent_lock · __task__ GPU 락 가드 · 깊은 추론 라우팅 · thinking_budget · Glimmer 작은 구간 답변 예약 32 · finish_reason · attached_files 제거 · max_tokens/has_tools 라우터 전달)")
# image_edit / image_gen_qwen 언로드 수정
for _tid in ("image_edit", "image_gen_qwen"):
    _tt = one("select content from tool where id=?", (_tid,)) or ""
    check(all(x in _tt for x in ("_omlx_headers", "_extract_loaded_models", "_fetch_omlx_status", "_is_omlx_empty", "_post_unload")), f"tool {_tid} has oMLX unload fix (loaded_models SSOT · fail-closed)")
    check("Adult/exposed prompts are automatically completed in code with this" in _tt and "Apply this expression when using this tool for adult/exposed prompts" not in _tt, f"tool {_tid} adult-expression auto-in-code wording (구 prompt-level 문구 제거)")
    check(all(x in _tt for x in ("USER_ADULT_RE", "USER_NEGATION_RE", "_adult_state", "_latest_user_text", "_sanitize_tail")), f"tool {_tid} adult decision priority + tail sanitize helpers")
_vgc = one("select content from tool where id='video_gen'") or ""
check(all(x in _vgc for x in ("_NSFW_PROMPT_RE", "_NSFW_NEG_RE", "_has_strong_exposure_signal", 'if mt_raw in ("", "general") and _has_strong_exposure_signal(prompt):', "anime wins over exposure signals")), "tool video_gen exposure safety net (_resolve_video_branch: general/empty + strong exposure → portrait_nsfw, anime first)")
_vgs = one("select specs from tool where id='video_gen'") or ""
check("anime wins over exposure signals" in _vgs and "full-body or event scenes included" in _vgs, "tool video_gen specs exposure safety-net wording")
_igc = one("select content from tool where id='image_gen'") or ""
check("__messages__=None" in _igc and "NIPPLE_PHRASE" not in _igc and "FACE_PHRASE" not in _igc, "tool image_gen (Z-Image) has __messages__ param and no adult fixed-expression logic")
_igc2 = one("select content from tool where id='image_edit'") or ""
check("FACE_PHRASE" in _igc2 and "natural skin tone, face not flushed red, no excessive blushing" in _igc2, "tool image_edit applies face/skin-tone wording in code (FACE_PHRASE)")
for tid, want in (("ask_glimmer", 1250), ("find_ui_coord", 1209)):
    spc = one("select length(specs) from tool where id=?", (tid,))
    check(spc == want, f"tool {tid} compressed schema specs={spc} (기대 {want})")

# 내장 도구 14개 = 기본 코어 8 + 선택 확장 6 등록/활성
BUILTIN = CORE_BUILTIN + OPTIONAL
LOCAL_IDS = ["cua-driver", "qwen-local-tools"]
exp_active = len(CORE_BUILTIN) + len(extras)  # 기본 코어 8은 항상 활성
exp_total = len(CORE_BUILTIN) + len(LOCAL_IDS) + len(extras)  # 10 + 선택 수
present = 0
act = 0
missing = []
for t in BUILTIN:
    r = con.execute("select is_active from tool where id=?", (t,)).fetchone()
    if r is None:
        missing.append(t)
        continue
    present += 1
    should = (t in CORE_BUILTIN) or (t in extras_set)
    if (r[0] == 1) != should:
        check(False, f"tool {t} is_active={r[0]} (expected {1 if should else 0})")
    else:
        act += 1 if r[0] == 1 else 0
check(present == 14, f"내장 도구 등록 {present}/14 (missing={missing})")
check(act == exp_active, f"내장 도구 활성 {act}/14 (기본 코어 8 + 선택 확장 {len(extras)} 기대 {exp_active})")
for t in CORE_BUILTIN:
    r = con.execute("select is_active from tool where id=?", (t,)).fetchone()
    check(r is not None and r[0] == 1, f"기본 코어 도구 {t} 활성")
for t in OPTIONAL:
    r = con.execute("select is_active from tool where id=?", (t,)).fetchone()
    exp = 1 if t in extras_set else 0
    check(r is not None and r[0] == exp, f"선택 확장 {t} is_active={None if r is None else r[0]} (기대 {exp})")

# 로컬 MCP 서버 2개 연결
conns = []
raw = one("select value from config where key='tool_server.connections'")
try:
    conns = json.loads(raw) if raw else []
except Exception:
    conns = []
ids = [(c.get("info") or {}).get("id") for c in conns]
registered = [i for i in LOCAL_IDS if i in ids]
enabled = [ (c.get("info") or {}).get("id") for c in conns if (c.get("config") or {}).get("enable") is True ]
bad = [c for c in conns if "windows" in (((c.get("info") or {}).get("id") or "") + " " + (c.get("url") or "")).lower()]
check(len(conns) == 2 and len(registered) == 2, f"tool_server.connections 로컬 서버 2/2 등록 (ids={ids})")
exp_enabled = 2  # 로컬 MCP 서버 2개는 1단계 기본 코어라 항상 활성
check(len(enabled) == exp_enabled, f"로컬 서버 활성 {len(enabled)}/2 (기본 코어 기대 {exp_enabled})")
check(not bad, "tool_server.connections 에 외부 PC 원격 제어 서버 없음")
for c in conns:
    url = c.get("url", "")
    if (":" + mcpo_port) not in url:
        check(False, f"tool_server url port mismatch: {url}")
    if c.get("key") in ("", "{{MCPO_API_KEY}}", None):
        check(False, f"tool_server key missing: {url}")

# 모델 toolIds (16개 중 활성 도구와 일치 · 기본 코어 10 + 선택 확장 수)
exp_toolids = 10 + len(extras)
for m in ["smart_router_v3", "Swift-Qwen4-35B-A3B-Heretic-Multilingual-Fix-MLX-Splash-4bit"]:
    meta_raw = one("select meta from model where id=?", (m,))
    try:
        tids = json.loads(meta_raw).get("toolIds", []) if meta_raw else []
    except Exception:
        tids = []
    bad_ids = [t for t in tids if "windows" in t.lower()]
    check(len(tids) == exp_toolids and not bad_ids, f"model {m} toolIds {len(tids)}/16 (기본 코어 10 + 선택 확장 {len(extras)} 기대 {exp_toolids}, 외부PC원격={len(bad_ids)})")

# 모델 숨김 상태: 드롭다운에는 {{AI_NAME}}(smart_router_v3) 1개만 (나머지는 삭제 없이 is_active=0 + meta.hidden=true)
HIDDEN_MODELS = [
    "Swift-Qwen4-35B-A3B-Heretic-Multilingual-Fix-MLX-Splash-4bit",
    "Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit",
    "Holo2-4B-4bit",
    "Qwen4-35B-A3B-Dflash2",
    "Muse-Glimmer-1.5-30B-DFlash2-MLX-4bit",
    "z-image-turbo-4bit",
    "text_encoder",
    "transformer",
    "vae",
    "ltx-2.5-q8",
    "LTX-2.3-10Eros-MLX-q8",
    "qwen-2.1-turbo-q8",
    "qwen-omni-q8",
    "gemma-3-12b-it-4bit",
]
active_models = [r[0] for r in con.execute("select id from model where is_active=1 order by id").fetchall()]
check(active_models == ["smart_router_v3"], f"표시 모델 1개 = smart_router_v3 (실제 active={active_models})")
sr_meta = one("select meta from model where id='smart_router_v3'")
try:
    sr_hidden = json.loads(sr_meta).get("hidden") if sr_meta else None
except Exception:
    sr_hidden = None
check(sr_hidden is not True, f"smart_router_v3 hidden 아님 (hidden={sr_hidden})")
bad_hidden = []
for hm_id in HIDDEN_MODELS:
    hrow = con.execute("select is_active, meta from model where id=?", (hm_id,)).fetchone()
    if hrow is None:
        bad_hidden.append(f"{hm_id}:missing"); continue
    try:
        hv = json.loads(hrow[1] or "{}").get("hidden")
    except Exception:
        hv = None
    if int(hrow[0]) != 0 or hv is not True:
        bad_hidden.append(f"{hm_id}(active={hrow[0]},hidden={hv})")
check(not bad_hidden, f"숨김 모델 행 {len(HIDDEN_MODELS)}개 is_active=0+meta.hidden=true (문제={bad_hidden})")

# admin user.settings: 중간 단계 접기 (관리자 계정이 있을 때만 검사)
_ur = con.execute("select settings from user where role='admin' order by created_at limit 1").fetchone()
if _ur is not None:
    try:
        _uj = json.loads(_ur[0] or "{}")
    except Exception:
        _uj = {}
    check((_uj.get("ui") or {}).get("collapseIntermediateSteps") is True, "user.settings ui.collapseIntermediateSteps=true")
else:
    print("INFO admin user 없음 — Open WebUI 첫 실행 후 register_owui.py --apply 재실행 시 ui.collapseIntermediateSteps=true 반영")

# always_loaded 정합성 (기본 코어 11개 + python_exec 선택 시 run_python 1개)
al_raw = one("select value from config where key='chat.tool_search.always_loaded'")
try:
    al = json.loads(al_raw) if al_raw else []
except Exception:
    al = []
exp_al = 11 + (1 if "python_exec" in extras_set else 0)
check(len(al) == exp_al, f"chat.tool_search.always_loaded {len(al)}개 (기본 코어 11 + python_exec 선택 시 1 기대 {exp_al}) -> {al}")
check(("run_python" in al) == ("python_exec" in extras_set), f"always_loaded run_python 포함={('run_python' in al)} (python_exec 선택={('python_exec' in extras_set)})")
WRITE_GUI = ["tool_click_post", "tool_type_text_post", "tool_press_key_post", "tool_scroll_post",
             "tool_bring_to_front_post", "tool_launch_app_post", "tool_get_desktop_state_post",
             "tool_zoom_post", "tool_check_permissions_post", "tool_health_report_post", "tool_list_apps_post"]
check(not any(n in al for n in WRITE_GUI), f"always_loaded 쓰기 GUI 11개는 deferred 유지 (겹침={[n for n in WRITE_GUI if n in al]})")
rd = ["tool_list_windows_post", "tool_get_window_state_post", "tool_read_file_post", "tool_list_directory_post"]
check(all(n in al for n in rd) and "find_ui_coord" in al,
      "always_loaded에 읽기 GUI 2개 + read_file/list_directory + find_ui_coord 포함 (%s)" % ", ".join(rd))
omc = one("select value from config where key='tools.output_max_chars'")
check(str(omc) == "12000", f"config tools.output_max_chars={omc} (기대 12000)")
ct = one("select value from config where key='chat.context_compaction.token_threshold'")
cr = one("select value from config where key='chat.context_compaction.retention_percentage'")
check(str(ct) == "26000" and str(cr) == "20", f"config chat.context_compaction={ct}/{cr} (기대 26000/20)")
dt = one("select value from config where key='chat.tool_search.defer_threshold'")
check(str(dt) == "350", f"config chat.tool_search.defer_threshold={dt} (기대 350)")

# ui.default_models · openai base
dm = one("select value from config where key='ui.default_models'")
check(dm == '"smart_router_v3"', f"config ui.default_models={dm}")
base = one("select value from config where key='openai.api_base_urls'")
check(bool(base and (":" + omlx_port) in base), f"config openai.api_base_urls={base}")

print(f"COUNT 요약: 내장 도구 14 (등록 {present}, 활성 {act}) · 로컬 서버 2 (등록 {len(registered)}, 활성 {len(enabled)}) · 함수 {fn_act}/3 · 모델 표시 {len(active_models)}개(active) + 숨김 {len(HIDDEN_MODELS)}행 · 모델 toolIds {exp_toolids}/16 · 기본 코어 10 + 선택 확장 {len(extras)}/6 = 활성 {exp_total}/16")
sys.exit(0 if ok else 1)
PY
    DB_RC=$?
    [[ $DB_RC -eq 0 ]] && ok "DB 등록·카운트 검증 (내장 14 / 로컬 서버 2 / 함수 3)" || fail "DB 등록·카운트 검증 실패"
  else
    warn "Open WebUI DB 없음: ~/.open-webui/webui.db"
  fi

  # 9) 모델 검증
  echo "-- 9. 모델 프리셋 검증"
  CARGS=()
  IFS=':' read -ra DIRS <<< "$MODEL_DIRS"
  for d in "${DIRS[@]}"; do [[ -n "$d" ]] && CARGS+=(--model-dir "$d"); done
  [[ "${#CARGS[@]}" -eq 0 ]] && CARGS=(--model-dir "$HOME/models")
  python3 "$PACK_DIR/scripts/check_models.py" --preset "$MODEL_PRESET" "${CARGS[@]}" >/tmp/quri_models_out.txt 2>&1
  mrc=$?
  tail -4 /tmp/quri_models_out.txt
  [[ $mrc -eq 0 ]] && ok "모델 프리셋 $MODEL_PRESET 충족" || warn "모델 프리셋 $MODEL_PRESET 일부 누락 (MODELS_GUIDE.md 참고)"
fi

echo
echo "도구 카운트 기준: 내장 14 / 로컬 서버 2 / 함수 3(활성 2 + glimmer_router 레거시 비활성) / 도구 16개 (외부 PC 원격 제어 도구 제외) · 모델 표시 1({{AI_NAME}}) + 숨김 14 · 2단계 설정(기본 코어 10 + 선택 확장 ${EXTRAS:-none})"
echo "리포트: PASS=$PASS WARN=$WARN FAIL=$FAIL"
[[ "$FAIL" -eq 0 ]]
