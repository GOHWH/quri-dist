#!/usr/bin/env python3
"""
check_models.py — 모델 프리셋(Lite / Standard / Full) 검증기 (읽기 전용)

사용자가 지정한 모델 루트 폴더(1개 또는 2개 이상, --model-dir 반복 가능)를
읽기 전용으로 스캔하여 프리셋별 모델 폴더의 존재·최소 크기·핵심 파일을 검사한다.
아무 파일도 생성·수정·삭제하지 않는다.

사용 예:
  python3 scripts/check_models.py --preset full --model-dir ~/models --model-dir /Volumes/<VOLUME>/models
  python3 scripts/check_models.py --preset lite --model-dir ~/models
  python3 scripts/check_models.py --json --preset standard --model-dir ~/models
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# name, preset tier, expected_bytes, min_bytes, markers, min_safetensors, hf_repo
MODELS = [
    {
        "name": "Swift-Qwen4-35B-A3B-Heretic-Multilingual-Fix-MLX-Splash-4bit",
        "tier": "lite",
        "expected_bytes": 35372468524,
        "min_bytes": 30000000000,
        "markers": ["config.json", "model.safetensors.index.json"],
        "min_safetensors": 1,
        "hf_repo": "CreeJee/Swift-Qwen4-35B-A3B-Multilingual-Fix-MLX-Splash-4bit (대응 변환본, 파일 구성 확인 필요)",
        "role": "메인 LLM (Qwen4 35B A3B, MLX Splash 4bit)",
    },
    {
        "name": "Qwen4-35B-A3B-Dflash2",
        "tier": "lite",
        "expected_bytes": 790346883,
        "min_bytes": 600000000,
        "markers": ["config.json", "model.safetensors"],
        "min_safetensors": 1,
        "hf_repo": "RadixArk/Qwen4-35B-A3B-Dflash2",
        "role": "메인 LLM DFlash2 드래프터",
    },
    {
        "name": "Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit",
        "tier": "lite",
        "expected_bytes": 19542776899,
        "min_bytes": 17000000000,
        "markers": ["config.json", "model.safetensors.index.json"],
        "min_safetensors": 1,
        "hf_repo": "mlx-community/Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit",
        "role": "보조 LLM Glimmer 1.5 30B (ask_glimmer / Smart Router)",
    },
    {
        "name": "Muse-Glimmer-1.5-30B-DFlash2-MLX-4bit",
        "tier": "lite",
        "expected_bytes": 1711070893,
        "min_bytes": 1400000000,
        "markers": ["config.json", "model.safetensors"],
        "min_safetensors": 1,
        "hf_repo": "kaisers/Muse-Glimmer-1.5-30B-DFlash2-MLX-8bit (4bit 변환본은 구성 확인 필요)",
        "role": "Glimmer DFlash2 드래프터",
    },
    {
        "name": "Holo2-4B-4bit",
        "tier": "lite",
        "expected_bytes": 3108089253,
        "min_bytes": 2500000000,
        "markers": ["config.json", "model.safetensors"],
        "min_safetensors": 1,
        "hf_repo": "mlx-community/Holo2-4B-4bit",
        "role": "GUI 좌표 워커 (find_ui_coord)",
    },
    {
        "name": "z-image-turbo-4bit",
        "tier": "standard",
        "expected_bytes": 5902984498,
        "min_bytes": 4500000000,
        "markers": ["transformer/model.safetensors.index.json"],
        "min_safetensors": 1,
        "hf_repo": "Tongyi-MAI/Z-Image-Turbo (mflux 4bit 변환본)",
        "role": "이미지 생성 Z-Image-Turbo 4bit (선택 도구)",
    },
    {
        "name": "loras",
        "tier": "standard",
        "expected_bytes": 1776278165,
        "min_bytes": 500000000,
        "markers": [],
        "min_safetensors": 4,
        "hf_repo": "(공개 배포 없음 — 별도 확보/로컬 변환)",
        "role": "LoRA 모음 (선택 도구)",
    },
    {
        "name": "ltx-2.5-q8",
        "tier": "full",
        "expected_bytes": 74718758789,
        "min_bytes": 60000000000,
        "markers": ["transformer-distilled.safetensors"],
        "min_safetensors": 1,
        "hf_repo": "dgrauet/ltx-2.5-mlx-q8",
        "role": "영상 생성 LTX 2.5 q8 (선택 도구)",
    },
    {
        "name": "LTX-2.3-10Eros-MLX-q8",
        "tier": "full",
        "expected_bytes": 66895858868,
        "min_bytes": 55000000000,
        "markers": ["transformer-distilled-1.1.safetensors"],
        "min_safetensors": 1,
        "hf_repo": "TenStrip/LTX2.3-10Eros (MLX int8 변환본, 구성 확인 필요)",
        "role": "영상 생성 LTX 2.3 10Eros q8 (선택 도구)",
    },
    {
        "name": "qwen-2.1-turbo-q8",
        "tier": "full",
        "expected_bytes": 17785500919,
        "min_bytes": 14000000000,
        "markers": ["transformer/model.safetensors.index.json"],
        "min_safetensors": 1,
        "hf_repo": "Qwen/Qwen-Image-2.1-Turbo (mflux q8 변환본)",
        "role": "Qwen-Image-2.1-Turbo q8 (선택 도구)",
    },
    {
        "name": "qwen-omni-q8",
        "tier": "full",
        "expected_bytes": 17785500845,
        "min_bytes": 14000000000,
        "markers": ["transformer/model.safetensors.index.json"],
        "min_safetensors": 1,
        "hf_repo": "(공개 배포 없음 — 로컬 mflux 변환본)",
        "role": "Qwen-Image-2.1 Omni q8 (선택 도구)",
    },
    {
        "name": "text-encoders",
        "tier": "full",
        "expected_bytes": 8068021302,
        "min_bytes": 6500000000,
        "markers": ["gemma-3-12b-it-4bit/config.json"],
        "min_safetensors": 1,
        "hf_repo": "mlx-community/gemma-3-12b-it-4bit",
        "role": "LTX 텍스트 인코더 번들",
    },
]

PRESETS = {
    "lite": ["lite"],
    "standard": ["lite", "standard"],
    "full": ["lite", "standard", "full"],
}


def human(n: int) -> str:
    b = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024 or unit == "TB":
            return f"{b:.1f} {unit}" if unit != "B" else f"{int(b)} B"
        b /= 1024.0
    return f"{n} B"


def dir_stats(path: Path):
    """(total_bytes, safetensors_count) without following nested symlinks."""
    total = 0
    st_count = 0
    try:
        for cur, dirs, files in os.walk(path):
            for fn in files:
                fp = os.path.join(cur, fn)
                try:
                    st = os.stat(fp)
                    total += st.st_size
                except OSError:
                    continue
                if fn.endswith(".safetensors"):
                    st_count += 1
    except OSError:
        pass
    return total, st_count


def check_one(model: dict, roots: list[Path]):
    """Return dict with status OK/MISSING/SMALL/INCOMPLETE and details."""
    name = model["name"]
    candidates = []
    seen = set()
    for root in roots:
        p = root / name
        try:
            exists = p.exists()
        except OSError:
            exists = False
        if not exists:
            continue
        real = os.path.realpath(str(p))
        if real in seen:
            continue
        seen.add(real)
        candidates.append((p, Path(real)))
    if not candidates:
        return {"status": "MISSING", "path": None, "size": 0, "note": "폴더 없음", "model": model}
    best = None
    for p, real in candidates:
        size, st_count = dir_stats(real)
        missing_markers = [m for m in model["markers"] if not (real / m).exists()]
        ok_size = size >= model["min_bytes"]
        ok_st = st_count >= model.get("min_safetensors", 0)
        if ok_size and not missing_markers and ok_st:
            return {
                "status": "OK",
                "path": str(p),
                "real_path": str(real),
                "size": size,
                "note": "정상",
                "model": model,
            }
        reason = []
        if not ok_size:
            reason.append(f"용량 부족({human(size)} < 최소 {human(model['min_bytes'])})")
        if missing_markers:
            reason.append("핵심 파일 없음: " + ", ".join(missing_markers))
        if not ok_st:
            reason.append(f".safetensors {st_count}개 < {model.get('min_safetensors', 0)}개")
        cand = {
            "status": "SMALL" if not ok_size else "INCOMPLETE",
            "path": str(p),
            "real_path": str(real),
            "size": size,
            "note": "; ".join(reason),
            "model": model,
        }
        if best is None or cand["size"] > best["size"]:
            best = cand
    return best


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Quri 모델 프리셋 검증기 (읽기 전용)")
    ap.add_argument("--preset", choices=["lite", "standard", "full", "all"], default="full",
                    help="검사할 프리셋 (기본 full)")
    ap.add_argument("--model-dir", action="append", default=None,
                    help="모델 루트 폴더 (여러 번 지정 가능). 기본: ~/models")
    ap.add_argument("--json", action="store_true", help="JSON으로 결과 출력")
    ap.add_argument("--list-presets", action="store_true", help="프리셋 목록과 모델을 출력")
    args = ap.parse_args(argv)

    if args.list_presets:
        for p in ("lite", "standard", "full"):
            tiers = PRESETS[p]
            names = [m["name"] for m in MODELS if m["tier"] in tiers]
            total = sum(m["expected_bytes"] for m in MODELS if m["tier"] in tiers)
            print(f"[{p}] {len(names)}개 · 약 {human(total)}")
            for n in names:
                print("   -", n)
        return 0

    roots = [Path(os.path.expanduser(d)) for d in (args.model_dir or ["~/models"])]
    roots = [r for r in roots if r.exists()]
    if not roots:
        print("ERROR: 지정한 모델 폴더가 하나도 없습니다:", ", ".join(args.model_dir or ["~/models"]))
        return 2

    selected_tiers = PRESETS["full"] if args.preset == "all" else PRESETS[args.preset]
    required = [m for m in MODELS if m["tier"] in selected_tiers]
    results = [check_one(m, roots) for m in required]

    if args.json:
        out = []
        for r in results:
            m = r["model"]
            out.append({
                "name": m["name"],
                "tier": m["tier"],
                "role": m["role"],
                "hf_repo": m["hf_repo"],
                "expected_bytes": m["expected_bytes"],
                "min_bytes": m["min_bytes"],
                "status": r["status"],
                "found_path": r["path"],
                "size_bytes": r["size"],
                "note": r["note"],
            })
        print(json.dumps({"preset": args.preset, "roots": [str(r) for r in roots], "models": out},
                         ensure_ascii=False, indent=1))
    else:
        print(f"Quri 모델 검증 · 프리셋={args.preset} · 루트={', '.join(str(r) for r in roots)}")
        print("-" * 112)
        print(f"{'상태':<10} {'모델':<62} {'기대':>10} {'실제':>10}  비고")
        print("-" * 112)
        for r in results:
            m = r["model"]
            status = {"OK": "[OK]", "MISSING": "[없음]", "SMALL": "[작음]", "INCOMPLETE": "[불완전]"}.get(r["status"], r["status"])
            name = m["name"] if len(m["name"]) <= 62 else m["name"][:59] + "..."
            actual = human(r["size"]) if r["size"] else "-"
            note = "" if r["status"] == "OK" else r["note"]
            print(f"{status:<10} {name:<62} {human(m['expected_bytes']):>10} {actual:>10}  {note}")
        print("-" * 112)
        ok = sum(1 for r in results if r["status"] == "OK")
        print(f"결과: {ok}/{len(results)} OK")
        for p in ("lite", "standard", "full"):
            tiers = PRESETS[p]
            req = [m for m in MODELS if m["tier"] in tiers]
            res = [check_one(m, roots) for m in req]
            c = sum(1 for r in res if r["status"] == "OK")
            print(f"  프리셋 {p:<8} {c}/{len(res)}")

    all_ok = all(r["status"] == "OK" for r in results)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
