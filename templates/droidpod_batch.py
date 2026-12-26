#!/usr/bin/env python3
"""Batch DroidPod MCP calls in one process. Token stays in the token file
(env DROIDPOD_TOKEN_FILE, default ~/.quri/droidpod_token.json; MCP URL env
DROIDPOD_MCP_URL — set your own DroidPod address, no token/address bundled).
Usage: echo '[{"name":"phone_status","arguments":{}}]' | droidpod_batch.py
       droidpod_batch.py --status
       echo -n "내용" | droidpod_batch.py --record-pending "수신자"   # 전송 전 기록(중복 차단)
       echo -n "내용" | droidpod_batch.py --record-sent "수신자"      # 말풍선 확인 후
       pending/sent 기록이 있으면 --record-pending이 차단된다. 의도한 재전송은 사용자 승인 후 --force.
"""
import hashlib, json, os, sys, time, urllib.request
from pathlib import Path
TOKEN_FILE = os.environ.get("DROIDPOD_TOKEN_FILE", str(Path.home() / ".quri" / "droidpod_token.json"))
URL = os.environ.get("DROIDPOD_MCP_URL", "https://<your-droidpod-host>/mcp")  # 본인 DroidPod MCP 주소로 교체/환경변수 설정
def _token():
    return json.loads(Path(TOKEN_FILE).expanduser().read_text())["access_token"]
def call(i, name, arguments):
    payload = {"jsonrpc":"2.0","id":i,"method":"tools/call","params":{"name":name,"arguments":arguments}}
    req = urllib.request.Request(URL, data=json.dumps(payload).encode(),
        headers={"Content-Type":"application/json","Accept":"application/json, text/event-stream",
                 "Authorization":f"Bearer {_token()}"}, method="POST")
    with urllib.request.urlopen(req, timeout=90) as r:
        d = json.loads(r.read())
    txt = ""
    for item in d.get("result",{}).get("content",[]):
        if item.get("type") == "text": txt += item["text"]
    if "error" in d: txt += json.dumps(d["error"], ensure_ascii=False)
    return txt
SEND_LOG = Path.home() / "qwen-workspace" / "droidpod-send-log.json"
def _send_hash(recipient, content):
    return hashlib.sha256((recipient + "\0" + content).encode()).hexdigest()
def _load_send_log():
    try:
        d = json.loads(SEND_LOG.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}
def _save_send_log(d):
    SEND_LOG.parent.mkdir(parents=True, exist_ok=True)
    tmp = SEND_LOG.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, SEND_LOG)
def record_send(recipient, content, status, force=False):
    """전송 기록: 해시만 저장(수신자·내용 원문 없음). pending/sent면 재전송 차단."""
    key = _send_hash(recipient, content)
    log = _load_send_log()
    cur = log.get(key) or {}
    if status == "pending" and cur.get("status") in ("pending", "sent") and not force:
        print(f"BLOCKED duplicate send: status={cur['status']} hash={key[:12]} "
              "이미 보냈거나 결과 불명이라 재전송 금지. 말풍선 확인 조회만 해라.")
        return 3
    now = int(time.time())
    log[key] = {"status": status, "created": cur.get("created", now), "updated": now}
    _save_send_log(log)
    print(f"{status} {key[:12]}")
    return 0

def main():
    if len(sys.argv) > 2 and sys.argv[1] in ("--record-pending", "--record-sent"):
        raise SystemExit(record_send(sys.argv[2], sys.stdin.read(),
                                     sys.argv[1].replace("--record-", ""),
                                     force="--force" in sys.argv))
    if len(sys.argv) > 1 and sys.argv[1] == "--status":
        calls = [{"name":"phone_status","arguments":{}}]
    else:
        calls = json.load(sys.stdin)
    for i, c in enumerate(calls, 1):
        print(f"=== {i} {c['name']} ===")
        try: print(call(i, c["name"], c.get("arguments", {}))[:6000])
        except Exception as e: print("ERROR", type(e).__name__, e)
if __name__ == "__main__": main()
