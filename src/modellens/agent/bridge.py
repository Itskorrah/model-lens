"""Standalone stdio MCP server. Runs *inside* the disposable Linux container."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from typing import Any

TOOL = {
    "name": "terminal",
    "description": "Run a shell command in the isolated writable repository. Changes persist. No network. Use to list, read, edit and test files.",
    "inputSchema": {
        "type": "object",
        "properties": {"command": {"type": "string"}},
        "required": ["command"],
        "additionalProperties": False,
    },
}


def terminal(command: str) -> tuple[bool, str]:
    if not command or len(command) > 32000 or sys.platform != "linux":
        return False, "unsupported command or platform"
    with tempfile.TemporaryFile() as output:
        child = subprocess.Popen(
            ["/bin/sh", "-c", command],
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            child.wait(30)
        except subprocess.TimeoutExpired:
            return False, "Command timed out"
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            child.wait()
        output.seek(0)
        return child.returncode == 0, output.read(16000).decode(errors="replace")


def respond(message: dict[str, Any]) -> dict[str, Any] | None:
    if "id" not in message:
        return None
    reply: dict[str, Any] = {"jsonrpc": "2.0", "id": message["id"]}
    method = message.get("method")
    params = message.get("params", {})
    if method == "initialize":
        version = params.get("protocolVersion")
        reply["result"] = {
            "protocolVersion": version
            if version in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
            else "2025-06-18",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "lens", "version": "1.0"},
        }
    elif method == "tools/list":
        reply["result"] = {"tools": [TOOL]}
    elif method == "ping":
        reply["result"] = {}
    elif method == "tools/call" and params.get("name") == "terminal":
        start = time.monotonic()
        ok, text = terminal(params["arguments"]["command"])
        reply["result"] = {
            "isError": not ok,
            "structuredContent": {"ok": ok, "ms": round((time.monotonic() - start) * 1000)},
            "content": [{"type": "text", "text": text or "(no output)"}],
        }
    else:
        reply["error"] = {"code": -32601, "message": "Unsupported method"}
    return reply


if __name__ == "__main__":
    for line in sys.stdin:
        response = respond(json.loads(line))
        if response:
            print(json.dumps(response), flush=True)
