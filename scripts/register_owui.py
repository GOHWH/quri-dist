#!/usr/bin/env python3
"""
register_owui.py — 클린 Open WebUI 시드/등록 스크립트 (개인 DB 복제 금지)

배포팩의 깨끗한 시드(templates/owui_seed.json)와 렌더링된 템플릿 파일들을
사용자의 Open WebUI SQLite DB(~/.open-webui/webui.db)에 등록/갱신한다.

도구 구성 (총 16개 = 내장 14개 + 로컬 MCP 서버 2개, 외부 PC 원격 제어 도구 제외)
  - 내장 Python 도구 14종: ask_glimmer, find_ui_coord, image_gen, image_edit,
    image_gen_qwen, image_show, video_gen, web_tools, python_exec, mac_status,
    doc_media_tools, info_tools, koharu_translate, personal_search
  - 로컬 MCP 서버 2종(tool_server.connections): server:cua-driver, server:qwen-local-tools
권한 단계별 활성 도구
  1단계(안전) : 내장 6개 (ask_glimmer, image_show, web_tools, info_tools, mac_status, doc_media_tools)
  2단계(표준) : 내장 14개 전부 (로컬 서버 2개는 등록만 되고 비활성)
  3단계(파워) : 내장 14개 + 로컬 서버 2개 = 16개 전부 활성
  always_loaded(상시 로드) : 1단계 5개 · 2단계 7개 · 3단계 12개(읽기 GUI 2 + read_file/list_directory + find_ui_coord 포함, 쓰기 GUI 11개는 deferred 유지)
  설정 : tools.output_max_chars 12000 · chat.context_compaction 26000 tokens / 20% · defer_threshold 350
  사용자 설정 : seed 의 user_settings(ui.collapseIntermediateSteps=true · 중간 단계 접기)를 관리자 user.settings JSON 에 병합
  모델 : 드롭다운에는 {{AI_NAME}} v3(smart_router_v3) 1개만 표시. 나머지 모델 행(oMLX raw 노출
         가능 모델: Swift-Qwen4·Muse-Glimmer·Holo2-4B-4bit 등)은 삭제하지 않고 is_active=0 +
         meta.hidden=true 로 숨긴다(시드 models[*].is_active / hidden / placeholder).

- 개인 DB를 복사하지 않는다. 오직 명시된 function/tool/model/config 행만 upsert.
- 쓰기 전 sqlite3 Backup API로 일관 백업(.bak-YYYYMMDD-HHMMSS) + integrity_check.
- --dry-run 은 DB를 읽기 전용으로 열어 변경 예정만 출력한다.
- 관리자 계정(user 테이블)은 직접 만들지 않는다. Open WebUI를 한 번 실행해
  관리자 계정을 만든 뒤 이 스크립트를 --apply 로 실행한다.

사용 예:
  python3 scripts/register_owui.py --dry-run
  python3 scripts/register_owui.py --apply --tier 2
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
import uuid
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PACK_DIR_DEFAULT = SCRIPT_DIR.parent

BUILTIN_TOOL_IDS = [
    "ask_glimmer", "find_ui_coord", "image_gen", "image_edit", "image_gen_qwen",
    "image_show", "video_gen", "web_tools", "python_exec", "mac_status",
    "doc_media_tools", "info_tools", "koharu_translate", "personal_search",
]
TIER1_TOOL_IDS = [
    "ask_glimmer", "image_show", "web_tools", "info_tools", "mac_status", "doc_media_tools",
]
LOCAL_SERVER_TOOL_IDS = ["server:cua-driver", "server:qwen-local-tools"]
ALL_TOOL_IDS = BUILTIN_TOOL_IDS + LOCAL_SERVER_TOOL_IDS  # 16

ALWAYS_LOADED_TIER = {
    1: {"update_memory", "web_search", "web_fetch", "get_mac_status", "ask_glimmer"},
    2: {"update_memory", "web_search", "web_fetch", "run_python", "get_mac_status",
        "ask_glimmer", "find_ui_coord"},
    3: {"update_memory", "web_search", "web_fetch", "run_python", "get_mac_status",
        "ask_glimmer", "tool_run_shell_post", "find_ui_coord",
        "tool_list_windows_post", "tool_get_window_state_post",
        "tool_read_file_post", "tool_list_directory_post"},
}


def active_tool_ids(tier: int) -> list[str]:
    if tier == 1:
        return list(TIER1_TOOL_IDS)
    if tier == 2:
        return list(BUILTIN_TOOL_IDS)
    return list(ALL_TOOL_IDS)


def load_secrets(path: Path) -> dict:
    out = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    except Exception:
        pass
    return out


def substitute_keys(obj, secrets: dict):
    """{{OMLX_API_KEY}} / {{MCPO_API_KEY}} 를 secrets.env 값으로 치환."""
    omlx = secrets.get("OMLX_API_KEY", "")
    mcpo = secrets.get("MCPO_API_KEY", "")
    if isinstance(obj, dict):
        return {k: substitute_keys(v, secrets) for k, v in obj.items()}
    if isinstance(obj, list):
        return [substitute_keys(v, secrets) for v in obj]
    if isinstance(obj, str):
        return (obj.replace("{{OMLX_API_KEY}}", omlx)
                   .replace("{{MCPO_API_KEY}}", mcpo))
    return obj


def read_seed(seed_path: Path, secrets: dict) -> dict:
    seed = json.loads(seed_path.read_text(encoding="utf-8"))
    return substitute_keys(seed, secrets)


def now_ms() -> int:
    return int(time.time() * 1000)


def table_exists(db: sqlite3.Connection, name: str) -> bool:
    r = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
    return r is not None


def find_admin(db: sqlite3.Connection, email: str | None):
    if not table_exists(db, "user"):
        return None
    if email:
        r = db.execute("SELECT id, email, role FROM user WHERE lower(email)=lower(?)", (email,)).fetchone()
        if r:
            return r
    r = db.execute("SELECT id, email, role FROM user WHERE role='admin' ORDER BY created_at LIMIT 1").fetchone()
    return r


def resolve_home_file(home: Path, rel: str) -> Path:
    return home / rel


def build_plan(seed: dict, home: Path, system_prompt_path: Path, tier: int):
    """계산 단계: 파일 존재 확인 + 등록 객체 목록 구성."""
    errors = []
    plan = {"functions": [], "tools": [], "models": [], "config": [], "user_settings": {}}

    if not system_prompt_path.exists():
        errors.append(f"시스템 프롬프트 파일 없음: {system_prompt_path}")
        system_prompt = ""
    else:
        system_prompt = system_prompt_path.read_text(encoding="utf-8")
        if "{{" in system_prompt and "}}" in system_prompt:
            errors.append("시스템 프롬프트에 치환되지 않은 플레이스홀더가 남아 있습니다.")

    active = active_tool_ids(tier)
    active_set = set(active)

    for fid, meta in seed["functions"].items():
        fp = resolve_home_file(home, meta["file"])
        if not fp.exists():
            errors.append(f"함수 파일 없음: {fp}")
            continue
        plan["functions"].append({
            "id": fid,
            "name": meta["name"],
            "type": meta.get("type") or "filter",
            "content": fp.read_text(encoding="utf-8"),
            "meta": json.dumps(meta.get("meta", {}), ensure_ascii=False),
            "valves": json.dumps(meta.get("valves", {}), ensure_ascii=False),
            "is_active": int(meta.get("is_active", 1)),
            "is_global": int(meta.get("is_global", 0)),
        })

    for tid, meta in seed["tools"].items():
        fp = resolve_home_file(home, meta["file"])
        if not fp.exists():
            errors.append(f"도구 파일 없음: {fp}")
            continue
        plan["tools"].append({
            "id": tid,
            "name": meta["name"],
            "content": fp.read_text(encoding="utf-8"),
            "specs": json.dumps(meta.get("specs", []), ensure_ascii=False),
            "meta": json.dumps(meta.get("meta", {}), ensure_ascii=False),
            "valves": json.dumps(meta.get("valves", {}), ensure_ascii=False),
            "is_active": 1 if tid in active_set else 0,
        })

    for mid, meta in seed["models"].items():
        # 모델 숨김: is_active=0 + meta.hidden=true (행은 삭제하지 않음)
        is_active = int(meta.get("is_active", 1))
        hidden = bool(meta.get("hidden", False))
        placeholder = bool(meta.get("placeholder", False))
        if placeholder:
            # oMLX raw 노출 모델을 드롭다운에서 가리기 위한 최소 숨김 행
            params = {}
            mmeta = {}
            if hidden:
                mmeta["hidden"] = True
            mname = meta.get("name") or mid
        else:
            params = {
                "system": system_prompt,
                "temperature": meta.get("temperature", 0.4),
                "max_tokens": meta.get("max_tokens", 6144),
                "custom_params": meta.get("custom_params", {}),
            }
            mmeta = {
                "description": meta.get("description", ""),
                "i18n": None,
                "capabilities": meta.get("capabilities", {}),
                "knowledge": [],
                "subagents": None,
                "voice": None,
                "voice_avatar": None,
                "background_image_url": None,
                "toolIds": [t for t in meta.get("toolIds", []) if t in active_set],
                "builtinTools": meta.get("builtinTools", {"memory": True}),
            }
            if hidden:
                mmeta["hidden"] = True
            mname = meta["name"]
        plan["models"].append({
            "id": mid,
            "name": mname,
            "base_model_id": None,
            "params": json.dumps(params, ensure_ascii=False),
            "meta": json.dumps(mmeta, ensure_ascii=False),
            "is_active": is_active,
            "hidden": hidden,
        })

    for k, v in seed.get("config", {}).items():
        if k == "tool_server.connections" and isinstance(v, list):
            # 로컬 MCP 서버 2개 연결: 3단계에서만 enable=true, 1·2단계는 등록만(비활성)
            conns = []
            for c in v:
                c2 = json.loads(json.dumps(c))
                c2.setdefault("config", {})["enable"] = (tier == 3)
                conns.append(c2)
            plan["config"].append({"key": k, "value": json.dumps(conns, ensure_ascii=False)})
        elif k == "chat.tool_search.always_loaded" and isinstance(v, list):
            allowed = ALWAYS_LOADED_TIER.get(tier, set())
            plan["config"].append({"key": k, "value": json.dumps([n for n in v if n in allowed], ensure_ascii=False)})
        else:
            plan["config"].append({"key": k, "value": json.dumps(v, ensure_ascii=False)})

    us = seed.get("user_settings") or {}
    if isinstance(us, dict):
        plan["user_settings"] = us
    return plan, errors


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="클린 Open WebUI 시드 등록")
    ap.add_argument("--db", default=os.path.expanduser("~/.open-webui/webui.db"))
    ap.add_argument("--home", default=os.path.expanduser("~"))
    ap.add_argument("--seed", default=os.path.expanduser("~/.quri/owui_seed.json"))
    ap.add_argument("--pack-dir", default=str(PACK_DIR_DEFAULT))
    ap.add_argument("--system-prompt", default=os.path.expanduser("~/.quri/system_prompt.md"))
    ap.add_argument("--secrets-file", default=os.path.expanduser("~/.quri/secrets.env"))
    ap.add_argument("--tier", type=int, choices=[1, 2, 3], default=2)
    ap.add_argument("--admin-email", default=None)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    apply = bool(args.apply) and not args.dry_run
    db_path = Path(os.path.expanduser(args.db))
    home = Path(os.path.expanduser(args.home))
    seed_path = Path(os.path.expanduser(args.seed))
    if not seed_path.exists():
        alt = Path(args.pack_dir) / "templates" / "owui_seed.json"
        if alt.exists():
            seed_path = alt
    sys_prompt = Path(os.path.expanduser(args.system_prompt))
    secrets = load_secrets(Path(os.path.expanduser(args.secrets_file)))

    print(f"[register_owui] mode={'APPLY' if apply else 'DRY-RUN'} tier={args.tier} db={db_path}")
    if not seed_path.exists():
        print(f"ERROR: 시드 파일 없음: {seed_path}")
        return 2
    seed = read_seed(seed_path, secrets)
    plan, errors = build_plan(seed, home, sys_prompt, args.tier)
    if errors:
        for e in errors:
            print("  ERROR:", e)
        if apply:
            return 1

    db_exists = db_path.exists() and db_path.stat().st_size > 0
    if not db_exists:
        if apply:
            print("ERROR: Open WebUI DB가 없습니다. 먼저 Open WebUI를 한 번 실행해 관리자 계정을 만든 뒤 다시 실행하세요.")
            print("       예상 경로:", db_path)
            return 1
        print("  NOTE: DB가 아직 없습니다(DRY-RUN이라 생성하지 않음). Open WebUI 첫 실행 후 등록할 수 있습니다.")
        admin = None
        conn = None
    else:
        if apply:
            # 1) 일관 백업 (sqlite3 Backup API)
            ts = time.strftime("%Y%m%d-%H%M%S")
            bak = db_path.with_name(db_path.name + f".bak-{ts}")
            src = sqlite3.connect(str(db_path), timeout=10.0)
            dst = sqlite3.connect(str(bak))
            try:
                src.backup(dst)
                dst.commit()
            finally:
                dst.close()
                src.close()
            os.chmod(bak, 0o600)
            chk = sqlite3.connect(str(bak))
            try:
                ok = chk.execute("PRAGMA integrity_check").fetchone()[0]
            finally:
                chk.close()
            print(f"  BACKUP: {bak} (integrity_check={ok})")
            if ok != "ok":
                print("ERROR: 백업 integrity_check 실패 — 중단한다.")
                return 1
            conn = sqlite3.connect(str(db_path), timeout=10.0)
        else:
            uri = "file:" + str(db_path) + "?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=10.0)
        admin = find_admin(conn, args.admin_email)

    if db_exists:
        print(f"  admin user: {admin[0] if admin else 'NONE'}")
        if admin is None:
            msg = "관리자 계정이 없습니다. Open WebUI 첫 실행에서 관리자 계정을 만든 뒤 다시 실행하세요."
            print(("  ERROR: " if apply else "  NOTE: ") + msg)
            if conn:
                conn.close()
            if apply:
                return 1

    user_id = admin[0] if admin else "00000000-0000-0000-0000-000000000000"

    def classify(table: str, rid: str):
        if conn is None or not table_exists(conn, table):
            return "NEW"
        row = conn.execute(f"SELECT 1 FROM {table} WHERE id=?", (rid,)).fetchone()
        return "UPDATE" if row else "INSERT"

    # ---- 함수 ----
    for it in plan["functions"]:
        action = classify("function", it["id"])
        print(f"  [function] {it['id']:<20} {action:<6} name={it['name']} active={it['is_active']} global={it['is_global']} len={len(it['content'])}")
        if apply and conn is not None:
            if action == "UPDATE":
                conn.execute(
                    "UPDATE function SET user_id=?, name=?, type=?, content=?, meta=?, valves=?, is_active=?, is_global=?, updated_at=?, version_id=? WHERE id=?",
                    (user_id, it["name"], it["type"], it["content"], it["meta"], it["valves"], it["is_active"], it["is_global"], now_ms(), str(uuid.uuid4()), it["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO function (id, user_id, name, type, content, meta, valves, is_active, is_global, updated_at, created_at, version_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (it["id"], user_id, it["name"], it["type"], it["content"], it["meta"], it["valves"], it["is_active"], it["is_global"], now_ms(), now_ms(), str(uuid.uuid4())),
                )

    # ---- 도구 (내장 14개) ----
    for it in plan["tools"]:
        action = classify("tool", it["id"])
        print(f"  [tool]     {it['id']:<20} {action:<6} name={it['name']} active={it['is_active']} len={len(it['content'])}")
        if apply and conn is not None:
            if action == "UPDATE":
                conn.execute(
                    "UPDATE tool SET user_id=?, name=?, content=?, specs=?, meta=?, valves=?, is_active=?, updated_at=?, version_id=? WHERE id=?",
                    (user_id, it["name"], it["content"], it["specs"], it["meta"], it["valves"], it["is_active"], now_ms(), str(uuid.uuid4()), it["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO tool (id, user_id, name, content, specs, meta, valves, updated_at, created_at, version_id, is_active) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (it["id"], user_id, it["name"], it["content"], it["specs"], it["meta"], it["valves"], now_ms(), now_ms(), str(uuid.uuid4()), it["is_active"]),
                )

    # ---- 모델 ----
    for it in plan["models"]:
        action = classify("model", it["id"])
        print(f"  [model]    {it['id']:<64} {action:<6} name={it['name']} active={it['is_active']} hidden={it['hidden']}")
        if apply and conn is not None:
            if action == "UPDATE":
                conn.execute(
                    "UPDATE model SET user_id=?, base_model_id=?, name=?, params=?, meta=?, is_active=?, updated_at=?, version_id=? WHERE id=?",
                    (user_id, it["base_model_id"], it["name"], it["params"], it["meta"], it["is_active"], now_ms(), str(uuid.uuid4()), it["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO model (id, user_id, base_model_id, name, params, meta, updated_at, created_at, is_active, version_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (it["id"], user_id, it["base_model_id"], it["name"], it["params"], it["meta"], now_ms(), now_ms(), it["is_active"], str(uuid.uuid4())),
                )

    # ---- 설정 ----
    for it in plan["config"]:
        extra = ""
        if it["key"] == "tool_server.connections":
            try:
                cs = json.loads(it["value"])
                extra = " (" + ", ".join(f"{c.get('info', {}).get('id')}:enable={str(bool(c.get('config', {}).get('enable'))).lower()}" for c in cs) + ")"
            except Exception:
                pass
        elif it["key"] == "chat.tool_search.always_loaded":
            try:
                extra = f" ({len(json.loads(it['value']))}개)"
            except Exception:
                pass
        print(f"  [config]   {it['key']:<44} SET{extra}")
        if apply and conn is not None:
            conn.execute(
                "INSERT INTO config (key, value, updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (it["key"], it["value"], now_ms()),
            )

    # ---- 사용자 설정 (중간 단계 접기 등 · 관리자 user.settings JSON 병합) ----
    us_plan = plan.get("user_settings") or {}
    if us_plan:
        us_flat = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in us_plan.items())
        print(f"  [user_settings] {us_flat} (admin user.settings)")
        if apply and conn is not None and admin is not None:
            row = conn.execute("SELECT settings FROM user WHERE id=?", (admin[0],)).fetchone()
            try:
                cur = json.loads(row[0]) if row and row[0] else {}
            except Exception:
                cur = {}
            if not isinstance(cur, dict):
                cur = {}

            def deep_merge(base, add):
                out = dict(base)
                for k, v in add.items():
                    if isinstance(v, dict) and isinstance(out.get(k), dict):
                        out[k] = deep_merge(out[k], v)
                    else:
                        out[k] = v
                return out

            merged = deep_merge(cur, us_plan)
            conn.execute("UPDATE user SET settings=? WHERE id=?", (json.dumps(merged, ensure_ascii=False), admin[0]))
            print("  APPLIED: admin user.settings 병합")
        elif not apply:
            print("  (DRY-RUN) admin user.settings 병합 예정")
        elif admin is None:
            print("  NOTE: 관리자 계정 없음 — Open WebUI 첫 실행 후 재실행 시 user.settings 반영")

    if apply and conn is not None:
        conn.commit()
        print("  APPLIED: Open WebUI DB 등록 완료")
    elif not apply:
        print("  DRY-RUN: DB 변경 없음")

    active = active_tool_ids(args.tier)
    builtin_active = [t for t in BUILTIN_TOOL_IDS if t in set(active)]
    local_active = [t for t in LOCAL_SERVER_TOOL_IDS if t in set(active)]
    vis_models = [m["id"] for m in plan["models"] if int(m["is_active"]) == 1]
    hid_models = [m["id"] for m in plan["models"] if int(m["is_active"]) == 0]
    print(f"  요약: 내장 도구 {len(plan['tools'])}/14 등록 (활성 {len(builtin_active)}) · "
          f"로컬 서버 {len(LOCAL_SERVER_TOOL_IDS)}/2 등록 (활성 {len(local_active)}) · "
          f"함수 {len(plan['functions'])}/3 · 모델 표시 {len(vis_models)}/{len(plan['models'])} ({vis_models}) "
          f"· 숨김 {len(hid_models)} · 권한 {args.tier}단계 활성 {len(active)}/16")
    if conn is not None:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
