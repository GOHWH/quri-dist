#!/usr/bin/env python3
"""Minimal Streamable-HTTP MCP client for Koharu 0.128.0's local server.

Koharu runs a small MCP server on http://127.0.0.1:7878/mcp while its GUI app
is open (source: crates/koharu-desktop/src/app.rs, `McpServer::start(7878, ...)`).

Live probe notes (2026-12-25, Koharu 0.128.0 on this Mac):
- Accept must include `text/event-stream` (a plain JSON Accept answers 406).
- Any request carrying an `Origin` header is refused with 403 (the server
  blocks browser pages), so this client never sends `Origin`.
- Responses are SSE: `event: message` / `data: {...}` lines, sometimes with
  blank `data:` lines that must be skipped. A plain JSON body is accepted too.

Standard library only.
"""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request

PROTOCOL_VERSION = "2025-06-18"

# tools/list of Koharu 0.128.0 (measured 2026-12-25).
EXPECTED_TOOLS = (
    "get_project",
    "get_page",
    "get_layer",
    "edit",
    "run",
    "wait",
    "stop",
    "unload",
    "view",
    "import",
    "export",
)

EXPECTED_SERVER_VERSION = "0.128.0"


class MCPError(Exception):
    """Any failure talking to the local MCP server."""


class MCPHttpError(MCPError):
    def __init__(self, status: int, body: str = ""):
        super().__init__("HTTP %s: %s" % (status, body[:300]))
        self.status = status
        self.body = body


def parse_sse_body(raw: str) -> list:
    """Turn an SSE (or plain JSON) response body into a list of JSON-RPC messages.

    Rules:
    - skip blank `data:` lines (the server emits them between events);
    - join consecutive `data:` lines of one event with newlines;
    - ignore `event:`, `id:`, `retry:` and comment lines.
    """
    text = (raw or "").strip()
    if not text:
        return []
    if text[0] in "{[":
        try:
            data = json.loads(text)
            return data if isinstance(data, list) else [data]
        except Exception:
            pass

    messages = []
    data_lines: list[str] = []

    def flush():
        if not data_lines:
            return
        payload = "\n".join(data_lines).strip()
        data_lines.clear()
        if not payload:  # blank data: lines are skipped
            return
        try:
            obj = json.loads(payload)
        except Exception:
            return
        if isinstance(obj, list):
            messages.extend(obj)
        else:
            messages.append(obj)

    for line in text.splitlines():
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
        elif line.strip() == "" and data_lines:
            flush()
    flush()
    return messages


class KoharuMCP:
    """JSON-RPC 2.0 over Koharu's Streamable-HTTP MCP endpoint."""

    def __init__(
        self,
        url: str = "http://127.0.0.1:7878/mcp",
        timeout: float = 30.0,
        client_name: str = "koharu-job",
        client_version: str = "1.0",
    ):
        self.url = url
        self.timeout = timeout
        self.client_name = client_name
        self.client_version = client_version
        self.session_id: str | None = None
        self.server_info: dict = {}
        self._id = 0

    # -- transport ---------------------------------------------------------
    def _post(self, payload: dict, timeout: float | None = None) -> tuple[int, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        # NOTE: never add an Origin header here — Koharu answers 403 to it.
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                sid = resp.headers.get("mcp-session-id") or resp.headers.get("Mcp-Session-Id")
                if sid:
                    self.session_id = sid
                status = getattr(resp, "status", resp.getcode())
                raw = resp.read().decode("utf-8", "replace")
                return status, raw
        except urllib.error.HTTPError as e:
            try:
                err_body = e.read().decode("utf-8", "replace")
            except Exception:
                err_body = ""
            raise MCPHttpError(e.code, err_body) from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as e:
            raise MCPError("request failed: %s" % (e,)) from None

    # -- JSON-RPC ----------------------------------------------------------
    def request(self, method: str, params: dict | None = None, timeout: float | None = None, notify: bool = False):
        if notify:
            payload = {"jsonrpc": "2.0", "method": method}
            if params is not None:
                payload["params"] = params
            self._post(payload, timeout)
            return None

        self._id += 1
        rid = self._id
        payload = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            payload["params"] = params
        status, raw = self._post(payload, timeout)
        for msg in parse_sse_body(raw):
            if isinstance(msg, dict) and msg.get("id") == rid:
                if "error" in msg and msg["error"] is not None:
                    err = msg["error"]
                    if isinstance(err, dict):
                        raise MCPError("%s error %s: %s" % (method, err.get("code"), err.get("message")))
                    raise MCPError("%s error: %s" % (method, err))
                return msg.get("result")
        raise MCPError("no JSON-RPC response for %s (id=%s, HTTP %s)" % (method, rid, status))

    def initialize(self, timeout: float | None = None) -> dict:
        result = self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": self.client_name, "version": self.client_version},
            },
            timeout=timeout,
        )
        self.server_info = (result or {}).get("serverInfo") or {}
        self.request("notifications/initialized", notify=True, timeout=timeout)
        return self.server_info

    def list_tools(self, timeout: float | None = None) -> list:
        result = self.request("tools/list", {}, timeout=timeout)
        return (result or {}).get("tools") or []

    def call_tool(self, name: str, arguments: dict | None = None, timeout: float | None = None):
        """Call one MCP tool. Returns (is_error, text, parsed_json_or_None)."""
        result = self.request(
            "tools/call", {"name": name, "arguments": arguments or {}}, timeout=timeout
        ) or {}
        is_error = bool(result.get("isError"))
        parts = []
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(item.get("text") or "")
        text = "\n".join(parts)
        parsed = None
        if text.strip():
            try:
                parsed = json.loads(text)
            except Exception:
                parsed = None
        if parsed is None and isinstance(result.get("structuredContent"), (dict, list)):
            parsed = result["structuredContent"]
        return is_error, text, parsed


def wait_port_open(host: str, port: int, timeout: float = 30.0, interval: float = 0.25) -> bool:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=1.0):
                return True
        except OSError:
            time.sleep(interval)
    return False


def wait_port_closed(host: str, port: int, timeout: float = 10.0, interval: float = 0.25) -> bool:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                pass
            time.sleep(interval)
        except OSError:
            return True
    return False
