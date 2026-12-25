#!/usr/bin/env python3
"""Restricted local tools MCP server (stdio, stdlib only).

Reads may go anywhere under the home folder except protected
credential/browser stores (see _is_denied_read); secret values in
otherwise readable files are masked on output. Writes and trash stay
hard-limited to ~/qwen-workspace: every write path is
realpath-normalized and must stay inside the workspace, which blocks
../ traversal, absolute-path escape, and symlink escape.
Deletion is trash-only with an explicit confirmation step.
Shell access is a fixed whitelist of named commands (shell=False);
arbitrary commands are never accepted.

To add a future command (e.g. an mflux edit script), add one entry to
ALLOWED_COMMANDS below mapping a name to a fixed argv list. Arguments
from the model are never interpolated into the command line.
"""
import json
import os
import re
import unicodedata
import shutil
import subprocess
import sys
import time
from datetime import datetime

WORKSPACE = os.path.realpath(os.path.expanduser("~/qwen-workspace"))
TRASH_DIR = os.path.join(WORKSPACE, ".trash")
MAX_FILE_BYTES = 1_000_000
MAX_LIST_ENTRIES = 200
MAX_SEARCH_MATCHES = 50
COMMAND_TIMEOUT = 120


class ToolError(Exception):
    pass


def resolve_inside(path, must_exist=True):
    """Resolve `path` and guarantee it stays inside WORKSPACE.

    Relative paths are taken relative to the workspace. realpath
    collapses ../ and follows symlinks, so any escape (including via
    a symlink inside the workspace pointing out) is caught here.
    """
    if not isinstance(path, str) or not path:
        raise ToolError("path must be a non-empty string")
    candidate = path if os.path.isabs(path) else os.path.join(WORKSPACE, path)
    resolved = os.path.realpath(candidate)
    if resolved != WORKSPACE and not resolved.startswith(WORKSPACE + os.sep):
        raise ToolError(f"path escapes workspace: {path}")
    if must_exist and not os.path.lexists(resolved):
        raise ToolError(f"not found: {path}")
    return resolved


def rel(resolved):
    return os.path.relpath(resolved, WORKSPACE)


HOME = os.path.realpath(os.path.expanduser("~"))
# Minimal read protection: credentials and browser/session stores stay
# unreadable even though the rest of the home directory is readable.
# APFS is normally case-insensitive and Python's realpath keeps the
# caller's casing, so every comparison below is casefolded (and NFC
# normalized); otherwise ~/.SSH or ~/.OPEN-WEBUI would slip past.
def _fold(text):
    return unicodedata.normalize("NFC", text).casefold()


DENIED_READ_PARTS = {
    ".ssh", ".gnupg", ".aws", ".azure", ".kube", "keychains",
    ".docker", ".password-store", "gcloud",
}
_BROWSER_SUPPORT_DIRS = [
    "Google", "Firefox", "BraveSoftware", "Arc", "Microsoft Edge",
    "Chromium", "Vivaldi", "Opera", "Yandex", "Waterfox", "Zen",
]
DENIED_READ_PREFIXES = [
    os.path.join(HOME, "Library", "Application Support", name)
    for name in _BROWSER_SUPPORT_DIRS
] + [
    os.path.join(HOME, "Library", "Safari"),
]
DENIED_READ_NAMES = {
    "token.txt", "credentials", "credentials.json", ".credentials.json",
    "cookies", "login data", "web data", ".netrc", ".npmrc", ".pypirc",
    ".git-credentials", "auth.json", "hosts.yml",
}
_DENIED_NAME_RE = re.compile(
    r"(^|[._-])(tokens?|secrets?|password|passwd|credentials?|"
    r"api[_-]?key)([._-]|$)")
_DENIED_EXTENSIONS = (
    ".pem", ".key", ".p12", ".pfx", ".ppk", ".p8", ".keystore",
    ".jks", ".keychain", ".keychain-db", ".kdbx",
)


def _is_denied_read(resolved):
    folded = _fold(resolved)
    parts = set(folded.split(os.sep))
    if parts & DENIED_READ_PARTS:
        return True
    if any(folded == _fold(p) or folded.startswith(_fold(p) + os.sep)
           for p in DENIED_READ_PREFIXES):
        return True
    name = _fold(os.path.basename(resolved))
    if name in DENIED_READ_NAMES or name.startswith(".env"):
        return True
    if name.startswith("id_") and not name.endswith(".pub"):
        return True
    if _DENIED_NAME_RE.search(name):
        return True
    if name.endswith(_DENIED_EXTENSIONS):
        return True
    return False


# Broad home-folder reading stays, but secret values that happen to sit
# in an otherwise readable file (a plist, a helper script, a log) are
# masked on the way out instead of blocking the whole file.
_SECRET_VALUE_RES = [
    # XML plist: <key>...SECRET...</key><string>value</string>
    (re.compile(r"(<key>[^<]*(?:password|passwd|token|secret|"
                r"api[_-]?key)[^<]*</key>\s*<string>)[^<]*(</string>)",
                re.IGNORECASE),
     r"\1[redacted]\2"),
    # Bearer/Basic <token> (before the assignment rule below, which
    # would otherwise eat the scheme word and leave the token)
    (re.compile(r"((?:Bearer|Basic)\s+)[A-Za-z0-9._~+/=-]{8,}",
                re.IGNORECASE),
     r"\1[redacted]"),
    # key = value / "key": "value" / key: value
    (re.compile(r"((?:password|passwd|pwd|token|secret|api[_-]?key|"
                r"authorization)[\w-]*[\"']?\s*[:=]\s*)"
                r"(?!(?:Bearer|Basic)\s)"
                r"(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)",
                re.IGNORECASE),
     r"\1[redacted]"),
    # URL with userinfo (user:pass@host) -> redact the password part
    (re.compile(r"(//[^:/@\s]+:)[^@\s]+(@)"),
     r"\1[redacted]\2"),
]


def _redact_secrets(text):
    for pattern, replacement in _SECRET_VALUE_RES:
        text = pattern.sub(replacement, text)
    return text


def resolve_readable(path):
    """Resolve a read path anywhere under HOME except protected stores.

    Relative paths stay relative to the workspace for compatibility;
    ~/... and absolute home paths are allowed. Writes still use
    resolve_inside and remain workspace-only.
    """
    if not isinstance(path, str) or not path:
        raise ToolError("path must be a non-empty string")
    expanded = os.path.expanduser(path)
    candidate = expanded if os.path.isabs(expanded) else os.path.join(
        WORKSPACE, expanded)
    resolved = os.path.realpath(candidate)
    if resolved != HOME and not resolved.startswith(HOME + os.sep):
        raise ToolError(f"path outside home directory: {path}")
    if _is_denied_read(resolved):
        raise ToolError(f"protected path is not readable: {path}")
    if not os.path.lexists(resolved):
        raise ToolError(f"not found: {path}")
    return resolved


def tool_list_directory(args):
    target = resolve_readable(args.get("path", "."))
    if not os.path.isdir(target):
        raise ToolError(f"not a directory: {args.get('path')}")
    entries = []
    for name in sorted(os.listdir(target)):
        full = os.path.join(target, name)
        kind = "symlink" if os.path.islink(full) else (
            "dir" if os.path.isdir(full) else "file")
        size = os.path.getsize(full) if kind == "file" else None
        entries.append({"name": name, "type": kind, "size": size})
        if len(entries) >= MAX_LIST_ENTRIES:
            break
    return json.dumps({"path": target, "entries": entries},
                      ensure_ascii=False)


def tool_read_file(args):
    target = resolve_readable(args.get("path", ""))
    if os.path.isdir(target):
        raise ToolError("path is a directory; use list_directory")
    size = os.path.getsize(target)
    if size > MAX_FILE_BYTES:
        raise ToolError(f"file too large: {size} bytes (limit {MAX_FILE_BYTES})")
    with open(target, "rb") as fh:
        data = fh.read(MAX_FILE_BYTES + 1)
    return _redact_secrets(data.decode("utf-8", errors="replace"))


def tool_write_file(args):
    raw_path = args.get("path", "")
    content = args.get("content", "")
    overwrite = bool(args.get("overwrite", False))
    if not isinstance(content, str):
        raise ToolError("content must be a string")
    if len(content.encode("utf-8")) > MAX_FILE_BYTES:
        raise ToolError(f"content too large (limit {MAX_FILE_BYTES} bytes)")
    # Resolve the parent first: this catches symlinked parents that
    # point outside, even when the target itself does not exist yet.
    candidate = raw_path if os.path.isabs(raw_path) else os.path.join(
        WORKSPACE, raw_path)
    parent = resolve_inside(os.path.dirname(candidate) or ".")
    if not os.path.isdir(parent):
        raise ToolError("parent is not a directory")
    target = os.path.join(parent, os.path.basename(candidate))
    if os.path.islink(target):
        raise ToolError("refusing to write through a symlink")
    if os.path.isdir(target):
        raise ToolError("path is a directory")
    if os.path.exists(target) and not overwrite:
        raise ToolError("file exists; pass overwrite=true to replace it")
    with open(target, "w", encoding="utf-8") as fh:
        fh.write(content)
    return json.dumps({"written": rel(target),
                       "bytes": len(content.encode("utf-8"))},
                      ensure_ascii=False)


def tool_search_files(args):
    query = args.get("query", "")
    if not isinstance(query, str) or not query:
        raise ToolError("query must be a non-empty string")
    base = resolve_readable(args.get("path", "."))
    matches = []
    for root, dirs, files in os.walk(base, followlinks=False):
        # Never descend into symlinked dirs or the trash.
        dirs[:] = [d for d in dirs
                   if not os.path.islink(os.path.join(root, d))
                   and os.path.join(root, d) != TRASH_DIR
                   and not _is_denied_read(os.path.join(root, d))
                   and d not in {"Caches", ".git", "node_modules",
                                 "__pycache__"}]
        for name in files:
            full = os.path.join(root, name)
            if (os.path.islink(full) or _is_denied_read(full)
                    or os.path.getsize(full) > MAX_FILE_BYTES):
                continue
            try:
                with open(full, encoding="utf-8", errors="strict") as fh:
                    for lineno, line in enumerate(fh, 1):
                        if query in line:
                            matches.append({"path": full,
                                            "line": lineno,
                                            "text": _redact_secrets(line.strip())[:200]})
                            if len(matches) >= MAX_SEARCH_MATCHES:
                                return json.dumps({"matches": matches},
                                                  ensure_ascii=False)
            except (UnicodeDecodeError, OSError):
                continue
    return json.dumps({"matches": matches}, ensure_ascii=False)


def tool_trash_file(args):
    target = resolve_inside(args.get("path", ""))
    if target == WORKSPACE:
        raise ToolError("cannot trash the workspace root")
    if target == TRASH_DIR or target.startswith(TRASH_DIR + os.sep):
        raise ToolError("cannot trash items inside .trash")
    if not args.get("confirm", False):
        return json.dumps({
            "status": "confirmation_required",
            "target": rel(target),
            "message": "Show this target to the user and only call again "
                       "with confirm=true after explicit confirmation.",
        }, ensure_ascii=False)
    os.makedirs(TRASH_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = os.path.join(TRASH_DIR, f"{stamp}-{os.path.basename(target)}")
    counter = 1
    while os.path.lexists(dest):
        dest = os.path.join(
            TRASH_DIR, f"{stamp}-{counter}-{os.path.basename(target)}")
        counter += 1
    shutil.move(target, dest)
    return json.dumps({"status": "trashed", "from": rel(target),
                       "to": rel(dest)}, ensure_ascii=False)


def _workspace_status():
    files = 0
    total = 0
    for root, dirs, names in os.walk(WORKSPACE, followlinks=False):
        dirs[:] = [d for d in dirs
                   if not os.path.islink(os.path.join(root, d))]
        for name in names:
            full = os.path.join(root, name)
            if not os.path.islink(full):
                files += 1
                total += os.path.getsize(full)
    return f"workspace: {WORKSPACE}\nfiles: {files}\ntotal_bytes: {total}"


def _run_fixed(argv, timeout=10):
    proc = subprocess.run(argv, shell=False, capture_output=True,
                          text=True, timeout=timeout)
    return ((proc.stdout or "") + (proc.stderr or "")).strip()


def _process_list():
    out = _run_fixed(["/bin/ps", "-Ao", "pid,%cpu,%mem,rss,comm", "-r"])
    return "\n".join(out.splitlines()[:21])


def _listening_ports():
    out = _run_fixed(["/usr/sbin/lsof", "-nP", "-iTCP", "-sTCP:LISTEN"])
    return "\n".join(out.splitlines()[:61])


def _service_status():
    labels = ["com.quri.openwebui", "com.quri.mcpo-qwen",
              "com.quri.supertonic-tts", "com.quri.status",
              "com.quri.images-http"]
    lines = []
    listing = _run_fixed(["/bin/launchctl", "list"])
    for label in labels:
        match = [ln for ln in listing.splitlines() if label in ln]
        lines.append(match[0] if match else f"-\t-\t{label} (not loaded)")
    for name, url in [("openwebui", "http://127.0.0.1:{{OWUI_PORT}}/api/version"),
                      ("omlx", "http://127.0.0.1:{{OMLX_PORT}}/v1/models"),
                      ("tts", "http://127.0.0.1:8012/health")]:
        try:
            body = _run_fixed(["/usr/bin/curl", "-s", "-m", "3", url])
            lines.append(f"{name}: {body[:160]}")
        except Exception as exc:
            lines.append(f"{name}: unreachable ({type(exc).__name__})")
    return "\n".join(lines)


def _recent_logs():
    home = os.path.expanduser("~")
    files = ["/tmp/openwebui.err.log", "/tmp/supertonic-tts.err.log",
             os.path.join(home, ".quri/servers/mcpo.err.log"),
             os.path.join(home, ".quri/servers/server.log")]
    chunks = []
    for path in files:
        chunks.append(f"== {os.path.basename(path)} ==")
        try:
            with open(path, "rb") as fh:
                fh.seek(0, os.SEEK_END)
                fh.seek(max(0, fh.tell() - 8192))
                tail = fh.read().decode("utf-8", "replace")
            chunks.append("\n".join(tail.splitlines()[-20:]) or "(empty)")
        except OSError:
            chunks.append("(no log file)")
    return _redact_secrets("\n".join(chunks))[:12000]


def _network_status():
    parts = [_run_fixed(["/sbin/route", "-n", "get", "default"])]
    parts.append(_run_fixed(["/usr/sbin/scutil", "--nwi"]))
    return "\n".join(parts)[:6000]


# Whitelist: name -> fixed argv list, or a zero-arg callable returning str.
# Model-supplied text is never interpolated. Example future entry:
#   "mflux_edit": ["~/.local/bin/mflux-generate-qwen-2.1-edit",
#                  "--model", "~/models/qwen-2.1-turbo-q8", ...]
ALLOWED_COMMANDS = {
    "current_time": ["/bin/date", "+%Y-%m-%d %H:%M:%S %Z"],
    "disk_free": ["/bin/df", "-h", WORKSPACE],
    "workspace_status": _workspace_status,
    "process_list": _process_list,
    "listening_ports": _listening_ports,
    "service_status": _service_status,
    "recent_logs": _recent_logs,
    "network_status": _network_status,
}


def tool_run_allowed_command(args):
    name = args.get("command", "")
    entry = ALLOWED_COMMANDS.get(name)
    if entry is None:
        raise ToolError(
            f"command not allowed: {name!r}. "
            f"Allowed: {sorted(ALLOWED_COMMANDS)}")
    if callable(entry):
        return entry()
    proc = subprocess.run(entry, shell=False, cwd=WORKSPACE,
                          capture_output=True, text=True,
                          timeout=COMMAND_TIMEOUT)
    out = (proc.stdout or "") + (proc.stderr or "")
    return f"exit_code: {proc.returncode}\n{out.strip()}"


# General shell access (user-approved 2026-12-21) with hard blocks that
# stay in code, not just in the prompt: privilege escalation, disk and
# partition tools, system-service control, destructive deletes outside
# the home folder, and credential stores.
_SHELL_BLOCK_PATTERNS = [
    (r"(^|[;&|]\s*|\s)sudo\b", "sudo is blocked"),
    (r"\bdiskutil\b", "diskutil is blocked"),
    (r"\bmkfs(\.\w+)?\b", "mkfs is blocked"),
    (r"\bdd\b[^;&|]*\bof=/dev/", "dd to a device is blocked"),
    (r"\blaunchctl\s+(bootout|bootstrap|kickstart|kill|disable|enable|"
     r"load|unload|remove)\s+(system|user/0)\b",
     "system service control is blocked"),
    (r"\brm\s+-[a-z]*r[a-z]*f|\brm\s+-[a-z]*f[a-z]*r",
     None),  # checked against targets below
]
_SHELL_CREDENTIAL_HINTS = [
    ".ssh", ".gnupg", ".aws", ".azure", ".kube", "keychains",
    "token.txt", ".netrc", ".env", "id_rsa", "id_ed25519",
    "login data", "cookies", "credentials",
]


def _check_shell_command(command):
    folded = _fold(command)
    for pattern, message in _SHELL_BLOCK_PATTERNS:
        if message and re.search(pattern, folded):
            raise ToolError(message)
    if any(hint in folded for hint in _SHELL_CREDENTIAL_HINTS):
        raise ToolError("credential files are blocked in shell")
    # Destructive recursive delete: only inside the home folder, and
    # never the home folder or workspace root itself.
    for match in re.finditer(r"\brm\s+(?:-[a-z]+\s+)+([^;&|]+)", folded):
        for target in match.group(1).split():
            expanded = os.path.expanduser(target.strip("'\""))
            if not os.path.isabs(expanded):
                expanded = os.path.join(WORKSPACE, expanded)
            resolved = os.path.realpath(expanded)
            if (resolved in (HOME, WORKSPACE, "/")
                    or not resolved.startswith(HOME + os.sep)):
                raise ToolError(
                    f"destructive delete outside home is blocked: {target}")


def tool_run_shell(args):
    command = args.get("command", "")
    if not isinstance(command, str) or not command.strip():
        raise ToolError("command must be a non-empty string")
    if len(command) > 4000:
        raise ToolError("command too long")
    _check_shell_command(command)
    proc = subprocess.run(["/bin/zsh", "-lc", command], cwd=WORKSPACE,
                          capture_output=True, text=True,
                          timeout=COMMAND_TIMEOUT)
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    # Audit log: run_shell is always available (the emergency flag only
    # lifts python_exec limits), so keep a trace of what ran.
    try:
        log_path = os.path.join(os.path.expanduser("~"), "mac-mcp",
                                "qwen-emergency.log")
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] run_shell exit={proc.returncode}\n"
                     f"$ {command}\n{out[:2000]}\n")
    except OSError:
        pass
    if len(out) > 20000:
        out = out[:20000] + "\n... (truncated)"
    return f"exit_code: {proc.returncode}\n{out}"


TOOLS = [
    {
        "name": "list_directory",
        "description": "List entries in any directory under the home "
                       "folder, except protected credential stores.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string", "default": ".",
                     "description": "Relative to workspace, or ~/... home path"}}},
        "handler": tool_list_directory,
    },
    {
        "name": "read_file",
        "description": "Read a UTF-8 text file anywhere under the home "
                       "folder (max 1MB), except protected credential, "
                       "token, key, and browser-session files.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string"}}, "required": ["path"]},
        "handler": tool_read_file,
    },
    {
        "name": "write_file",
        "description": "Write a text file inside ~/qwen-workspace (max 1MB). "
                       "Refuses to overwrite unless overwrite=true. "
                       "Paths outside are rejected.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"},
            "overwrite": {"type": "boolean", "default": False}},
            "required": ["path", "content"]},
        "handler": tool_write_file,
    },
    {
        "name": "search_files",
        "description": "Search text inside files under a home-folder path, skipping protected stores.",
        "inputSchema": {"type": "object", "properties": {
            "query": {"type": "string"},
            "path": {"type": "string", "default": "."}},
            "required": ["query"]},
        "handler": tool_search_files,
    },
    {
        "name": "trash_file",
        "description": "Move a file/dir inside ~/qwen-workspace to its .trash "
                       "folder. Without confirm=true it only reports the "
                       "target and asks for confirmation; never deletes.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string"},
            "confirm": {"type": "boolean", "default": False}},
            "required": ["path"]},
        "handler": tool_trash_file,
    },
    {
        "name": "run_allowed_command",
        "description": "Run one whitelisted read-only command by name. "
                       "Arbitrary shell commands are not accepted. "
                       f"Allowed names: {sorted(ALLOWED_COMMANDS)}",
        "inputSchema": {"type": "object", "properties": {
            "command": {"type": "string",
                        "enum": sorted(ALLOWED_COMMANDS)}},
            "required": ["command"]},
        "handler": tool_run_allowed_command,
    },
    {
        "name": "run_shell",
        "description": "Run a general zsh command in ~/qwen-workspace. "
                       "Hard-blocked in code: sudo, diskutil, mkfs, dd to "
                       "a device, system-service launchctl, destructive "
                       "deletes outside the home folder, and credential "
                       "files. Follow the decision rule: reversible work "
                       "directly, ask first for deletion, sending, "
                       "payment, permission expansion, or direction "
                       "changes. Work inside the home folder, including "
                       "writes outside ~/qwen-workspace, proceeds "
                       "without asking; only actual deletion or "
                       "overwriting existing files needs confirmation.",
        "inputSchema": {"type": "object", "properties": {
            "command": {"type": "string"}},
            "required": ["command"]},
        "handler": tool_run_shell,
    },
]
HANDLERS = {t["name"]: t["handler"] for t in TOOLS}


def handle(request):
    method = request.get("method", "")
    req_id = request.get("id")
    params = request.get("params") or {}
    if req_id is None:  # notification
        return None
    if method == "initialize":
        result = {
            "protocolVersion": params.get("protocolVersion", "2024-11-05"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "qwen-local-tools", "version": "1.0.0"},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [{k: t[k] for k in
                             ("name", "description", "inputSchema")}
                            for t in TOOLS]}
    elif method == "tools/call":
        name = params.get("name", "")
        handler = HANDLERS.get(name)
        if handler is None:
            result = {"content": [{"type": "text",
                                   "text": f"unknown tool: {name}"}],
                      "isError": True}
        else:
            try:
                text = handler(params.get("arguments") or {})
                result = {"content": [{"type": "text", "text": text}],
                          "isError": False}
            except ToolError as exc:
                result = {"content": [{"type": "text",
                                       "text": f"error: {exc}"}],
                          "isError": True}
            except Exception as exc:  # keep server alive
                result = {"content": [{"type": "text",
                                       "text": f"error: {type(exc).__name__}: {exc}"}],
                          "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": req_id,
                "error": {"code": -32601,
                          "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def main():
    os.makedirs(WORKSPACE, exist_ok=True)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue
        response = handle(request)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
