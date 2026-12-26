#!/usr/bin/env python3
"""Save oMLX benchmark results that otherwise live only in server memory.

Reads (never starts/cancels) these oMLX admin endpoints:
  GET /admin/api/bench/active
  GET /admin/api/bench/{bench_id}/results
  GET /admin/api/bench/accuracy/queue/status
  GET /admin/api/bench/accuracy/results

Performance runs have no list endpoint in oMLX 0.8.9, so completed runs
whose bench_id is no longer "active" can be included with --bench-id.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = os.environ.get("OMLX_BASE_URL", "http://127.0.0.1:8000")
SECRET_KEYS = {
    "api_key",
    "apikey",
    "authorization",
    "password",
    "secret",
    "token",
    "access_token",
    "refresh_token",
}


def redact(value: Any) -> Any:
    """Remove credentials from API payloads before writing them to disk."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if lowered in SECRET_KEYS or lowered.endswith("_api_key"):
                out[key] = "[redacted]" if item else item
            elif lowered in {"base_url", "url", "endpoint"} and isinstance(item, str):
                out[key] = redact_url(item)
            else:
                out[key] = redact(item)
        return out
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def redact_url(url: str) -> str:
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return "[redacted-url]"
    if not parts.scheme or not parts.hostname:
        return url
    host = parts.hostname
    if parts.port:
        host = f"{host}:{parts.port}"
    return urllib.parse.urlunsplit((parts.scheme, host, parts.path, "", ""))


def fetch_json(base_url: str, path: str, timeout: float) -> tuple[Any | None, str | None]:
    url = base_url.rstrip("/") + path
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
        return json.loads(body.decode("utf-8")), None
    except (OSError, ValueError, urllib.error.URLError) as exc:
        return None, f"{type(exc).__name__}: {exc}"


def default_out_dir() -> Path:
    env = os.environ.get("QURI_BENCH_RESULTS_DIR")
    if env:
        return Path(env).expanduser()
    script_dir = Path(__file__).resolve().parent
    if script_dir.name == "qwen-workspace":
        return script_dir / "bench-results"
    return Path.home() / "qwen-workspace" / "bench-results"


def fmt(value: Any, suffix: str = "") -> str:
    if value is None or value == "":
        return "-"
    if isinstance(value, bool):
        return "예" if value else "아니오"
    if isinstance(value, float):
        text = f"{value:,.2f}".rstrip("0").rstrip(".")
    elif isinstance(value, int):
        text = f"{value:,}"
    else:
        text = str(value)
    return text + suffix


def pct(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "-"
    return f"{value * 100:.2f}%"


def first(row: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if row.get(key) is not None:
            return row[key]
    return None


def performance_summary(snapshot: dict[str, Any]) -> list[str]:
    lines = ["## Performance (처리량)", ""]
    perf = snapshot["performance"]
    active = perf.get("active") or {}
    runs = perf.get("runs") or []

    if active.get("running"):
        lines.append(
            "- 진행 중: "
            f"모델 `{active.get('model_id') or '-'}` · bench_id `{active.get('bench_id') or '-'}` · "
            f"외부 엔드포인트 {fmt(active.get('external'))} · "
            f"context `{active.get('context_profile') or '-'}`"
        )
    if not runs:
        lines.append("- 저장된 Performance 런 없음")
        lines.append(
            "- 참고: oMLX에는 완료된 Performance 런 목록 API가 없어서, "
            "완료 후에는 `--bench-id <id>`로 지정해야 가져올 수 있습니다."
        )
        lines.append("")
        return lines

    for run in runs:
        bench_id = run.get("bench_id") or "-"
        meta = run.get("_active_metadata") or {}
        model = first(run, "model_id") or meta.get("model_id")
        external = first(run, "external")
        if external is None:
            external = meta.get("external")
        lines.append(f"### `{bench_id}`")
        lines.append("")
        lines.append(
            f"- 모델: `{model or '알 수 없음'}` · 외부 엔드포인트: {fmt(external)} · "
            f"상태: `{run.get('status') or '-'}` · context: `{run.get('context_profile') or meta.get('context_profile') or '-'}`"
        )
        upload = run.get("upload_state") or {}
        if upload:
            lines.append(
                f"- 업로드 상태: `{upload.get('state') or upload.get('status') or '-'}`"
                + (f" ({upload.get('skipped_reason')})" if upload.get("skipped_reason") else "")
            )
        if run.get("error"):
            lines.append(f"- 오류: {run['error']}")
        rows = run.get("results") or []
        if not rows:
            lines.append("- 결과 행 없음 (아직 측정 전이거나 진행 중)")
            lines.append("")
            continue
        lines.extend(
            [
                "",
                "| 종류 | pp | tg/batch | pp TPS | tg TPS | TTFT(ms) | E2E(s) | 전체 TPS | prompt tok | completion tok |",
                "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for row in rows:
            if not isinstance(row, dict):
                continue
            kind = row.get("test_type") or ("batch" if row.get("batch_size") else "single")
            pp = first(row, "pp", "requested_pp", "prompt_tokens")
            tg = first(row, "tg", "batch_size", "completion_tokens")
            pp_tps = first(row, "pp_tps", "processing_tps")
            tg_tps = first(row, "tg_tps", "gen_tps")
            ttft = first(row, "ttft_ms", "avg_ttft_ms")
            lines.append(
                "| "
                + " | ".join(
                    [
                        str(kind),
                        fmt(pp),
                        fmt(tg),
                        fmt(pp_tps),
                        fmt(tg_tps),
                        fmt(ttft),
                        fmt(row.get("e2e_latency_s")),
                        fmt(row.get("total_throughput")),
                        fmt(row.get("prompt_tokens")),
                        fmt(row.get("completion_tokens", row.get("total_gen_tokens"))),
                    ]
                )
                + " |"
            )
        lines.append("")
    return lines


def accuracy_summary(snapshot: dict[str, Any]) -> list[str]:
    lines = ["## Intelligence (정확도)", ""]
    acc = snapshot["accuracy"]
    status = acc.get("queue_status") or {}
    payload = acc.get("results_payload") or {}
    results = payload.get("results") or []

    running = status.get("running", payload.get("running"))
    current_model = status.get("current_model") or payload.get("current_model")
    current_id = status.get("current_bench_id") or payload.get("current_bench_id")
    if running:
        progress = status.get("last_progress") or {}
        detail = progress.get("message") or status.get("phase") or "진행 중"
        lines.append(
            f"- 진행 중: 모델 `{current_model or '-'}` · bench_id `{current_id or '-'}` · {detail}"
        )
        lines.append("")
    if not results:
        lines.append("- 누적된 Intelligence 결과 없음")
        lines.append("")
        return lines

    totals: dict[tuple[str, bool], dict[str, float]] = defaultdict(
        lambda: {"correct": 0, "total": 0, "time_s": 0.0, "suites": 0}
    )
    for row in results:
        if not isinstance(row, dict):
            continue
        key = (str(row.get("model_id") or "-"), bool(row.get("external")))
        totals[key]["correct"] += float(row.get("correct") or 0)
        totals[key]["total"] += float(row.get("total") or 0)
        totals[key]["time_s"] += float(row.get("time_s") or 0)
        totals[key]["suites"] += 1

    lines.append("### 모델별 합계")
    lines.append("")
    lines.append("| 모델 | 외부 | 스위트 | 정답 | 정확도 | 시간(s) |")
    lines.append("|---|---|---:|---:|---:|---:|")
    for (model, external), total in sorted(totals.items()):
        accuracy = total["correct"] / total["total"] if total["total"] else None
        lines.append(
            f"| `{model}` | {fmt(external)} | {fmt(int(total['suites']))} | "
            f"{fmt(int(total['correct']))}/{fmt(int(total['total']))} | {pct(accuracy)} | "
            f"{fmt(round(total['time_s'], 1))} |"
        )

    lines.extend(
        [
            "",
            "### 스위트별 결과",
            "",
            "| 모델 | 외부 | 벤치마크 | 정확도 | 정답 | 유효응답 정확도 | 시간(s) | 잘림 | 빈응답 | 오류성 응답 |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in results:
        if not isinstance(row, dict):
            continue
        error_like = sum(
            int(row.get(key) or 0)
            for key in (
                "timeout_count",
                "http_error_count",
                "connection_error_count",
                "invalid_response_count",
                "parse_error_count",
            )
        )
        lines.append(
            f"| `{row.get('model_id') or '-'}` | {fmt(row.get('external'))} | "
            f"{row.get('benchmark') or '-'} | {pct(row.get('accuracy'))} | "
            f"{fmt(row.get('correct'))}/{fmt(row.get('total'))} | "
            f"{pct(row.get('valid_answer_accuracy'))} | {fmt(row.get('time_s'))} | "
            f"{fmt(row.get('truncated_count'))} | {fmt(row.get('empty_content_count'))} | "
            f"{fmt(error_like)} |"
        )
    lines.append("")
    return lines


def make_summary(snapshot: dict[str, Any], json_name: str) -> str:
    lines = [
        "# oMLX 벤치 결과 스냅샷",
        "",
        f"- 저장 시각: {snapshot['saved_at']}",
        f"- 원본 JSON: `{json_name}`",
        f"- oMLX 주소: `{snapshot['omlx_base_url']}`",
        "",
    ]
    errors = snapshot.get("fetch_errors") or {}
    if errors:
        lines.append("## 조회 오류")
        lines.append("")
        for name, error in errors.items():
            lines.append(f"- `{name}`: {error}")
        lines.append("")
    lines.extend(performance_summary(snapshot))
    lines.extend(accuracy_summary(snapshot))
    lines.append(
        "> 외부 엔드포인트 결과는 omlx.ai 리더보드에 업로드되지 않으며, "
        "이 파일이 로컬 영구 기록입니다."
    )
    lines.append("")
    return "\n".join(lines)


def unique_paths(out_dir: Path, stamp: str) -> tuple[Path, Path]:
    for index in range(1, 10000):
        suffix = "" if index == 1 else f"-{index}"
        json_path = out_dir / f"bench-{stamp}{suffix}.json"
        md_path = out_dir / f"bench-{stamp}{suffix}.md"
        if not json_path.exists() and not md_path.exists():
            return json_path, md_path
    raise RuntimeError("사용 가능한 파일명을 찾지 못했습니다")


def write_new(path: Path, text: str) -> None:
    # O_EXCL via open("x"): never overwrite an earlier snapshot.
    with path.open("x", encoding="utf-8") as handle:
        handle.write(text)


def main() -> int:
    parser = argparse.ArgumentParser(description="oMLX 벤치 결과를 JSON+요약 MD로 저장")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="oMLX 주소 (기본: %(default)s)")
    parser.add_argument("--out-dir", type=Path, default=None, help="저장 폴더")
    parser.add_argument(
        "--bench-id",
        action="append",
        default=[],
        help="완료된 Performance bench_id (여러 번 지정 가능)",
    )
    parser.add_argument("--timeout", type=float, default=10.0, help="API 조회 제한 시간(초)")
    args = parser.parse_args()

    base_url = args.base_url.rstrip("/")
    out_dir = (args.out_dir or default_out_dir()).expanduser()
    errors: dict[str, str] = {}

    active, error = fetch_json(base_url, "/admin/api/bench/active", args.timeout)
    if error:
        errors["performance_active"] = error
        active = None

    bench_ids: list[str] = []
    env_ids = os.environ.get("OMLX_BENCH_IDS", "")
    for bench_id in [*args.bench_id, *env_ids.split(",")]:
        bench_id = bench_id.strip()
        if bench_id and bench_id not in bench_ids:
            bench_ids.append(bench_id)
    active_meta: dict[str, Any] = {}
    if isinstance(active, dict):
        if active.get("bench_id"):
            active_meta[str(active["bench_id"])] = {
                "model_id": active.get("model_id"),
                "external": active.get("external"),
                "context_profile": active.get("context_profile"),
                "queue_id": active.get("queue_id"),
            }
            if str(active["bench_id"]) not in bench_ids:
                bench_ids.append(str(active["bench_id"]))
        for queued in active.get("queue") or []:
            if isinstance(queued, dict) and queued.get("bench_id"):
                qid = str(queued["bench_id"])
                active_meta[qid] = {
                    "model_id": queued.get("model_id"),
                    "external": queued.get("external"),
                    "context_profile": queued.get("context_profile"),
                }
                if qid not in bench_ids:
                    bench_ids.append(qid)

    perf_runs: list[Any] = []
    for bench_id in bench_ids:
        quoted = urllib.parse.quote(bench_id, safe="")
        payload, error = fetch_json(
            base_url, f"/admin/api/bench/{quoted}/results", args.timeout
        )
        if error:
            errors[f"performance_results:{bench_id}"] = error
        elif isinstance(payload, dict):
            if bench_id in active_meta:
                payload["_active_metadata"] = active_meta[bench_id]
            perf_runs.append(payload)

    acc_status, error = fetch_json(
        base_url, "/admin/api/bench/accuracy/queue/status", args.timeout
    )
    if error:
        errors["accuracy_queue_status"] = error
        acc_status = None
    acc_results, error = fetch_json(
        base_url, "/admin/api/bench/accuracy/results", args.timeout
    )
    if error:
        errors["accuracy_results"] = error
        acc_results = None

    acc_rows = []
    if isinstance(acc_results, dict):
        acc_rows = acc_results.get("results") or []
    perf_running = bool(isinstance(active, dict) and active.get("running"))
    acc_running = bool(
        (isinstance(acc_status, dict) and acc_status.get("running"))
        or (isinstance(acc_results, dict) and acc_results.get("running"))
    )
    has_anything = bool(perf_runs or acc_rows or perf_running or acc_running)

    if not has_anything:
        print("저장할 벤치 결과가 없습니다.")
        print("- Performance: 진행 중 런 없음 (완료 런은 --bench-id로 지정하세요)")
        print("- Intelligence: 누적 결과 없음")
        if errors:
            print("- 조회 오류:")
            for name, message in errors.items():
                print(f"  - {name}: {message}")
        return 2

    now = datetime.now().astimezone()
    snapshot = {
        "saved_at": now.isoformat(timespec="seconds"),
        "omlx_base_url": redact_url(base_url),
        "performance": {"active": active, "runs": perf_runs},
        "accuracy": {"queue_status": acc_status, "results_payload": acc_results},
        "fetch_errors": errors,
    }
    snapshot = redact(snapshot)

    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%d-%H%M%S")
    json_path, md_path = unique_paths(out_dir, stamp)
    write_new(json_path, json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n")
    try:
        write_new(md_path, make_summary(snapshot, json_path.name))
    except Exception:
        # Keep the JSON snapshot even if summary rendering ever fails.
        raise

    print(f"저장 완료: {json_path}")
    print(f"요약 파일: {md_path}")
    if perf_running or acc_running:
        print("주의: 벤치가 진행 중이라 현재까지의 스냅샷입니다. 완료 후 다시 실행하세요.")
    if errors:
        print("일부 조회 오류가 있었습니다:")
        for name, message in errors.items():
            print(f"- {name}: {message}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
