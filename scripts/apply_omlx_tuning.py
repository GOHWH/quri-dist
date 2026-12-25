#!/usr/bin/env python3
"""apply_omlx_tuning.py — oMLX 권장 튜닝 템플릿을 기존 설정에 안전하게 병합.

- templates/omlx/settings.template.json      : 개인 키·경로·호스트 별칭을 제거한 순수 튜닝 템플릿
- templates/omlx/model_settings.template.json: 모델별 순수 튜닝 템플릿

원칙
  1) 기존 ~/.omlx/settings.json 이 있으면 **화이트리스트에 있는 튜닝 키만** 덮어쓴다.
     - 인증(키) · 모델 경로 · MCP 설정 경로 · 서버 별칭 · CORS · TLS 경로 · 로그 경로 ·
       허깅페이스 토큰 · 웹 검색 키 · SSD 캐시 경로 등은 손대지 않는다.
     - 변경이 있으면 먼저 settings.json.bak-YYYYMMDD-HHMMSS 로 백업한다.
  2) 기존 ~/.omlx/settings.json 이 없으면 **settings.json 을 새로 만들지 않는다.**
     - oMLX.app 첫 실행 마법사(모델 폴더 · 포트 · API 키)가 settings.json 없는 상태에서
       시작되도록 두고, 템플릿은 ~/.quri/omlx/settings.template.json 에 보관한다.
     - 첫 실행 뒤 이 스크립트(또는 install.sh --apply)를 다시 실행하면 튜닝값만 병합된다.
  3) model_settings.json 은 모델별 수치만 담으므로
     - 있으면 템플릿에 있는 모델의 튜닝 키만 병합(다른 모델·다른 키는 보존, 백업 생성),
     - 없으면 템플릿을 그대로 복사한다.

사용법:
  python3 scripts/apply_omlx_tuning.py            # DRY-RUN (변경 없음)
  python3 scripts/apply_omlx_tuning.py --apply    # 실제 병합/백업
  옵션: --omlx-dir DIR (기본: $OMLX_BASE_PATH 또는 ~/.omlx)
        --quri-dir DIR (기본: ~/.quri)
        --template-dir DIR (기본: 이 스크립트 기준 ../templates/omlx)
"""
from __future__ import annotations

import argparse
import copy
import datetime
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_TEMPLATE_DIR = os.path.join(os.path.dirname(HERE), "templates", "omlx")

# settings.json 중 기존 파일에 병합할 순수 튜닝 키 (섹션, 키)
SETTINGS_MERGE_KEYS = [
    ("server", "sse_keepalive_mode"),
    ("server", "auto_start_on_launch"),
    ("server", "burst_decode_mode"),
    ("server", "preserve_mid_system_cache"),
    ("server", "distributed_inference_enabled"),
    ("server", "max_audio_upload_size"),
    ("server", "max_image_upload_size"),
    ("server", "max_request_body_size"),
    ("server", "max_image_side_length"),
    ("server", "gpu_keep_warm_interval"),
    ("server", "gpu_keep_warm_idle_window"),
    ("model", "hide_helper_models"),
    ("memory", "prefill_memory_guard"),
    ("memory", "memory_guard_tier"),
    ("memory", "memory_guard_custom_ceiling_gb"),
    ("memory", "soft_threshold"),
    ("memory", "hard_threshold"),
    ("memory", "prefill_safe_zone_ratio"),
    ("memory", "prefill_min_chunk_tokens"),
    ("scheduler", "max_concurrent_requests"),
    ("scheduler", "embedding_batch_size"),
    ("scheduler", "chunked_prefill"),
    ("scheduler", "prefill_priority"),
    ("scheduler", "concurrent_priority"),
    ("scheduler", "decode_fairness"),
    ("cache", "enabled"),
    ("cache", "hot_cache_only"),
    ("cache", "gdn_ssd_split_enabled"),
    ("cache", "gdn_snapshot_storage"),
    ("cache", "gdn_ssd_pending_max_size"),
    ("cache", "gdn_sidecar_precision"),
    ("cache", "ssd_cache_max_size"),
    ("cache", "hot_cache_max_size"),
    ("cache", "hot_cache_write_through"),
    ("cache", "ane_compile_cache"),
    ("cache", "initial_cache_blocks"),
    ("sampling", "max_context_window"),
    ("integrations", "splash_kv_format"),
    ("integrations", "splash_activations"),
    ("integrations", "splash_ane_prefill"),
    ("integrations", "splash_exact_cached_states"),
    ("integrations", "splash_strict_thinking"),
    ("ui", "language"),
    ("idle_timeout", "idle_timeout_seconds"),
]

# model_settings.json 병합 시 건드리지 않는 UI 상태 키
MODEL_UI_STATE_KEYS = {"is_pinned", "is_default", "is_hidden", "is_favorite"}

MISSING = object()


def same_value(a, b):
    """JSON 비교 (bool 과 숫자를 구분)."""
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return a == b and type(a) is type(b)


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def dump_json_atomic(path, data, mode=None):
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, "." + os.path.basename(path) + ".tmp-%d" % os.getpid())
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    if mode is not None:
        try:
            os.chmod(tmp, mode)
        except OSError:
            pass
    os.replace(tmp, path)


def backup_path(target):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    cand = "%s.bak-%s" % (target, stamp)
    n = 2
    while os.path.exists(cand):
        cand = "%s.bak-%s-%d" % (target, stamp, n)
        n += 1
    return cand


def merge_settings(template, existing):
    """existing 을 바꾸지 않고 병합본과 변경 목록을 반환."""
    merged = copy.deepcopy(existing)
    changes = []
    for section, key in SETTINGS_MERGE_KEYS:
        tsec = template.get(section)
        if not isinstance(tsec, dict) or key not in tsec:
            continue
        val = tsec[key]
        cur_sec = merged.get(section)
        if not isinstance(cur_sec, dict):
            cur_sec = {}
            merged[section] = cur_sec
        cur = cur_sec.get(key, MISSING)
        if cur is MISSING or not same_value(cur, val):
            cur_sec[key] = copy.deepcopy(val)
            changes.append("%s.%s: %s -> %s" % (
                section, key,
                "<없음>" if cur is MISSING else json.dumps(cur, ensure_ascii=False),
                json.dumps(val, ensure_ascii=False),
            ))
    return merged, changes


def merge_model_settings(template, existing):
    merged = copy.deepcopy(existing)
    models = merged.get("models")
    if not isinstance(models, dict):
        models = {}
        merged["models"] = models
    tmodels = template.get("models") or {}
    added = []
    changed = []
    for mid, tcfg in tmodels.items():
        if not isinstance(tcfg, dict):
            continue
        cur = models.get(mid)
        if not isinstance(cur, dict):
            models[mid] = copy.deepcopy(tcfg)
            added.append(mid)
            continue
        keys = []
        for k, v in tcfg.items():
            if k in MODEL_UI_STATE_KEYS:
                continue
            old = cur.get(k, MISSING)
            if old is MISSING or not same_value(old, v):
                cur[k] = copy.deepcopy(v)
                keys.append(k)
        if keys:
            changed.append("%s (%d키)" % (mid, len(keys)))
    return merged, added, changed


def main():
    ap = argparse.ArgumentParser(description="oMLX 권장 튜닝 템플릿 안전 병합")
    ap.add_argument("--apply", action="store_true", help="실제로 병합/백업 (없으면 DRY-RUN)")
    ap.add_argument("--omlx-dir", default=None, help="oMLX 설정 폴더 (기본: $OMLX_BASE_PATH 또는 ~/.omlx)")
    ap.add_argument("--quri-dir", default=None, help="Quri 보조 설정 폴더 (기본: ~/.quri)")
    ap.add_argument("--template-dir", default=DEFAULT_TEMPLATE_DIR, help="templates/omlx 폴더")
    args = ap.parse_args()

    apply = bool(args.apply)
    omlx_dir = os.path.expanduser(
        args.omlx_dir or os.environ.get("OMLX_BASE_PATH") or os.path.join("~", ".omlx")
    )
    quri_dir = os.path.expanduser(args.quri_dir or os.path.join("~", ".quri"))
    tdir = os.path.abspath(os.path.expanduser(args.template_dir))

    t_set = os.path.join(tdir, "settings.template.json")
    t_ms = os.path.join(tdir, "model_settings.template.json")
    for p in (t_set, t_ms):
        if not os.path.isfile(p):
            sys.stderr.write("ERROR: oMLX 템플릿 없음: %s\n" % p)
            return 2
    try:
        tmpl_set = load_json(t_set)
        tmpl_ms = load_json(t_ms)
    except Exception as e:
        sys.stderr.write("ERROR: oMLX 템플릿 JSON 읽기 실패: %s\n" % e)
        return 2

    mode_txt = "APPLY" if apply else "DRY-RUN"
    print("  [oMLX 튜닝 %s] 설정 폴더: %s" % (mode_txt, omlx_dir.replace(os.path.expanduser("~"), "~", 1)))

    # ---------- settings.json ----------
    set_target = os.path.join(omlx_dir, "settings.json")
    if os.path.isfile(set_target):
        try:
            cur_set = load_json(set_target)
        except Exception as e:
            sys.stderr.write("ERROR: 기존 settings.json 을 읽을 수 없습니다(수정하지 않음): %s\n" % e)
            return 1
        if not isinstance(cur_set, dict):
            sys.stderr.write("ERROR: 기존 settings.json 형식이 객체가 아닙니다(수정하지 않음).\n")
            return 1
        merged_set, set_changes = merge_settings(tmpl_set, cur_set)
        if not set_changes:
            print("  · settings.json: 이미 권장 튜닝값과 동일 (건너뜀)")
        else:
            print("  · settings.json: 튜닝 키 %d개 병합 예정 (인증·모델 경로·MCP 경로·서버 별칭 등은 그대로 보존)" % len(set_changes))
            for c in set_changes[:12]:
                print("      - %s" % c)
            if len(set_changes) > 12:
                print("      - … 외 %d개" % (len(set_changes) - 12))
            if apply:
                try:
                    mode = os.stat(set_target).st_mode & 0o777
                    bak = backup_path(set_target)
                    shutil.copy2(set_target, bak)
                    dump_json_atomic(set_target, merged_set, mode)
                except Exception as e:
                    sys.stderr.write("ERROR: settings.json 병합 실패: %s\n" % e)
                    return 1
                print("    백업: %s" % bak.replace(os.path.expanduser("~"), "~", 1))
                print("    작성: %s (튜닝 키만 반영)" % set_target.replace(os.path.expanduser("~"), "~", 1))
    else:
        print("  · settings.json: 없음 → 새로 만들지 않음 (oMLX 첫 실행 마법사가 모델 폴더·포트·API 키를 설정하도록)")
        keep_tpl = os.path.join(quri_dir, "omlx", "settings.template.json")
        if apply:
            try:
                os.makedirs(os.path.dirname(keep_tpl), exist_ok=True)
                shutil.copyfile(t_set, keep_tpl)
                try:
                    os.chmod(keep_tpl, 0o644)
                except OSError:
                    pass
            except Exception as e:
                sys.stderr.write("ERROR: settings 템플릿 보관 실패: %s\n" % e)
                return 1
            print("    템플릿 보관: %s" % keep_tpl.replace(os.path.expanduser("~"), "~", 1))
        else:
            print("    (DRY-RUN) 템플릿 보관 예정: %s" % keep_tpl.replace(os.path.expanduser("~"), "~", 1))
        print("    안내: oMLX.app 을 먼저 한 번 실행해 초기 설정을 마친 뒤 install.sh --apply")
        print("          (또는 python3 scripts/apply_omlx_tuning.py --apply) 를 다시 실행하면 튜닝값만 병합됩니다.")

    # ---------- model_settings.json ----------
    ms_target = os.path.join(omlx_dir, "model_settings.json")
    if os.path.isfile(ms_target):
        try:
            cur_ms = load_json(ms_target)
        except Exception as e:
            sys.stderr.write("ERROR: 기존 model_settings.json 을 읽을 수 없습니다(수정하지 않음): %s\n" % e)
            return 1
        if not isinstance(cur_ms, dict):
            sys.stderr.write("ERROR: 기존 model_settings.json 형식이 객체가 아닙니다(수정하지 않음).\n")
            return 1
        merged_ms, ms_added, ms_changed = merge_model_settings(tmpl_ms, cur_ms)
        if not ms_added and not ms_changed:
            print("  · model_settings.json: 이미 권장 튜닝값과 동일 (건너뜀)")
        else:
            print("  · model_settings.json: 모델 튜닝 병합 예정 — 새 모델 %d개 · 변경 모델 %d개 (다른 모델·UI 상태 키는 보존)" % (len(ms_added), len(ms_changed)))
            for m in ms_added:
                print("      + %s" % m)
            for m in ms_changed:
                print("      ~ %s" % m)
            if apply:
                try:
                    mode = os.stat(ms_target).st_mode & 0o777
                    bak = backup_path(ms_target)
                    shutil.copy2(ms_target, bak)
                    dump_json_atomic(ms_target, merged_ms, mode)
                except Exception as e:
                    sys.stderr.write("ERROR: model_settings.json 병합 실패: %s\n" % e)
                    return 1
                print("    백업: %s" % bak.replace(os.path.expanduser("~"), "~", 1))
                print("    작성: %s" % ms_target.replace(os.path.expanduser("~"), "~", 1))
    else:
        if apply:
            try:
                os.makedirs(omlx_dir, exist_ok=True)
                shutil.copyfile(t_ms, ms_target)
                try:
                    os.chmod(ms_target, 0o644)
                except OSError:
                    pass
            except Exception as e:
                sys.stderr.write("ERROR: model_settings.json 생성 실패: %s\n" % e)
                return 1
            print("  · model_settings.json: 없음 → 템플릿으로 생성: %s" % ms_target.replace(os.path.expanduser("~"), "~", 1))
        else:
            print("  · model_settings.json: 없음 → (DRY-RUN) 템플릿으로 생성 예정: %s" % ms_target.replace(os.path.expanduser("~"), "~", 1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
