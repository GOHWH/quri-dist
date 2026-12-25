#!/usr/bin/env bash
# secret_and_privacy_scan.sh — 배포 전 자동 게이트 (개인정보·비밀값 0건 검사)
#
# 사용법:
#   bash scripts/secret_and_privacy_scan.sh [--extra-secrets <파일>] [검사할_폴더]
#
# - 기본 검사 폴더: 이 스크립트가 들어 있는 팩의 루트(scripts/..)
# - --extra-secrets <파일>: 실제 비밀값 리터럴을 한 줄에 하나씩 담은 파일(팩 밖에 둘 것).
#   이 값들이 팩 안에 그대로 존재하는지도 대조합니다.
# - 종료 코드: 0 = 0건(통과), 1 = 발견(실패), 2 = 사용법 오류.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET=""
EXTRA=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --extra-secrets) EXTRA="${2:-}"; shift 2 ;;
    -h|--help) sed -n '1,14p' "$0"; exit 0 ;;
    -*) echo "알 수 없는 옵션: $1" >&2; exit 2 ;;
    *) TARGET="$1"; shift ;;
  esac
done
if [[ -z "$TARGET" ]]; then TARGET="$(cd "$SCRIPT_DIR/.." && pwd)"; fi
if [[ ! -d "$TARGET" ]]; then echo "ERROR: 폴더 없음: $TARGET" >&2; exit 2; fi
if [[ -n "$EXTRA" && ! -f "$EXTRA" ]]; then echo "ERROR: 비밀값 파일 없음: $EXTRA" >&2; exit 2; fi

# 개인정보·호스트·금지 도구 표시 목록(평문으로 두지 않도록 인코딩 보관)
FORBIDDEN_B64='7J6l7Jq07Zi4CuyatO2YuArsnKDrgpgK66Oo66+4CuuupOymiArsoJXrr7gK7Jqw7KeECuycoO2ZmArshqHslYUK7Iah7IKwCuuLueynhArtmITrjIDsoJzssqAKZ29qd2gKc2sxMDAwd28Ka2tuZDE2CjE5Mi4xNjguMC4KdGFpbDRhMGQyNgp0cy5uZXQKMTAwLjExMC4xMTkuNAoxMDMuODQuMTU1Lgp3aW5kb3dzLW1jcApzZXJ2ZXI6d2luZG93cy1tY3AKd2luZG93c19tY3AKd2luX2pfa2V5Ci53aW5kb3dzLW1jcC1rZXk='

python3 - "$TARGET" "$FORBIDDEN_B64" "$EXTRA" <<'PY'
import base64
import os
import re
import sys

target, blob, extra = sys.argv[1], sys.argv[2], (sys.argv[3] if len(sys.argv) > 3 else "")
words = [w for w in base64.b64decode(blob).decode("utf-8").splitlines() if w]

extra_secrets = []
if extra:
    with open(extra, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            v = line.strip()
            if len(v) >= 8 and not v.startswith("#"):
                extra_secrets.append(v)

# 비밀값 패턴 (자기 자신의 정규식 문자열과 일치하지 않도록 문자 클래스 사용)
patterns = [
    ("private-key-block", re.compile(r"-----BEGIN [A-Z ]+PRIV[A]TE KEY-----")),
    ("openai-style-key", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("bearer-token", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{16,}")),
    ("hex-key-assignment", re.compile(r"(?i)(api[_-]?key|secret|token|passw(or)?d)\s*[:=]\s*['\"]?[0-9a-f]{32,}['\"]?")),
    ("ssh-public-key", re.compile(r"\bssh-(?:rsa|ed25519|ecdsa)\s+[A-Za-z0-9+/=]{20,}")),
    ("url-basic-auth", re.compile(r"://[^/\s:@]+:[^/\s@]+@")),
]

hits = []
files_scanned = 0
for cur, dirs, files in os.walk(target):
    dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
    for fn in files:
        fp = os.path.join(cur, fn)
        rel = os.path.relpath(fp, target)
        # 1) 파일 이름 검사
        low_name = fn.lower()
        for w in words:
            if w.lower() in low_name:
                hits.append((rel, 1, "filename:" + w[:1] + "***"))
        try:
            if os.path.getsize(fp) > 20 * 1024 * 1024:
                continue
            with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                text = f.read()
        except Exception:
            continue
        files_scanned += 1
        low = text.lower()
        # 2) 금지 단어(대소문자 무시)
        for w in words:
            wl = w.lower()
            start = 0
            while True:
                idx = low.find(wl, start)
                if idx < 0:
                    break
                line_no = low.count("\n", 0, idx) + 1
                hits.append((rel, line_no, "forbidden-word:" + w[:1] + "***"))
                start = idx + len(wl)
        # 3) 비밀값 패턴
        for pname, pat in patterns:
            for m in pat.finditer(text):
                line_no = text.count("\n", 0, m.start()) + 1
                hits.append((rel, line_no, "secret-pattern:" + pname))
        # 4) 실제 비밀값 리터럴 대조
        for sec in extra_secrets:
            if sec in text:
                line_no = text.count("\n", 0, text.find(sec)) + 1
                hits.append((rel, line_no, "extra-secret-literal"))
        for sec in extra_secrets:
            if sec.lower() in low_name:
                hits.append((rel, 1, "extra-secret-filename"))

if hits:
    print(f"SCAN FAIL: {len(hits)} hit(s) in {target}")
    for rel, ln, kind in hits[:80]:
        print(f"  - {rel}:{ln}  [{kind}]")
    if len(hits) > 80:
        print(f"  ... and {len(hits) - 80} more")
    sys.exit(1)

print(f"SCAN PASS: 0 hits · files_scanned={files_scanned} · forbidden_literals={len(words)} · extra_secrets={len(extra_secrets)} · target={target}")
sys.exit(0)
PY
