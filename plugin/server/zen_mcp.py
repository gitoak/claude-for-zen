#!/usr/bin/env python3
"""MCP server that lets Claude Code control the Zen browser through the Zen bridge."""
import json
import os
import socket
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tools import INSTRUCTIONS, TOOLS  # noqa: E402

VERSION = "1.0.0"
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
CALL_TIMEOUT = 180  # Longer than the time Zen waits for the user to answer a question.
NOT_CONNECTED = (
    "Zen is not connected. Ask the user to start Zen and to check that the "
    "Zen Bridge extension is installed and enabled there."
)

output_lock = threading.Lock()


class ToolError(Exception):
    pass


def candidate_sockets():
    if override := os.environ.get("ZEN_BRIDGE_SOCKET"):
        return [Path(override)]
    base = os.environ.get("XDG_RUNTIME_DIR")
    folder = Path(base) / "zen-bridge" if base else Path(f"/tmp/zen-bridge-{os.getuid()}")
    try:
        if folder.lstat().st_uid != os.getuid():
            return []
        found = [(p.stat().st_mtime, p) for p in folder.glob("*.sock")]
    except OSError:
        return []
    return [p for _, p in sorted(found, reverse=True)]


def connect():
    for path in candidate_sockets():
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            conn.connect(str(path))
            conn.settimeout(CALL_TIMEOUT)
            return conn
        except OSError:
            conn.close()
    raise ToolError(NOT_CONNECTED)


def ask_zen(method, params):
    """Send one request on a connection of its own, so that calls can run in parallel."""
    with connect() as conn:
        try:
            conn.sendall(json.dumps({"id": 1, "method": method, "params": params}).encode() + b"\n")
            with conn.makefile("rb") as lines:
                line = lines.readline()
        except TimeoutError:
            raise ToolError("Zen did not answer in time.") from None
        except OSError:
            raise ToolError(NOT_CONNECTED) from None
    if not line:
        raise ToolError(NOT_CONNECTED)
    reply = json.loads(line)
    if "error" in reply:
        raise ToolError(reply["error"])
    return reply.get("result")


def to_content(result):
    if isinstance(result, str):
        return [{"type": "text", "text": result}]
    images = result.get("images") or [result["image"]]
    content = [{"type": "image", "data": image["data"], "mimeType": image["mimeType"]} for image in images]
    return [*content, {"type": "text", "text": result.get("text", "")}]


def call_tool(params):
    name = params.get("name")
    if name not in {tool["name"] for tool in TOOLS}:
        return {"content": [{"type": "text", "text": f"Unknown tool: {name}"}], "isError": True}
    try:
        return {"content": to_content(ask_zen(name, params.get("arguments") or {}))}
    except ToolError as error:
        return {"content": [{"type": "text", "text": str(error)}], "isError": True}


def respond(message):
    with output_lock:
        sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def handle(message):
    method, params, request_id = message.get("method"), message.get("params") or {}, message["id"]
    try:
        if method == "initialize":
            wanted = params.get("protocolVersion")
            result = {
                "protocolVersion": wanted if wanted in PROTOCOLS else PROTOCOLS[0],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "zen", "title": "Zen", "version": VERSION},
                "instructions": INSTRUCTIONS,
            }
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            result = call_tool(params)
        elif method == "ping":
            result = {}
        else:
            error = {"code": -32601, "message": f"Method not found: {method}"}
            return respond({"jsonrpc": "2.0", "id": request_id, "error": error})
    except Exception as failure:  # A broken call must not end the server.
        error = {"code": -32603, "message": f"{type(failure).__name__}: {failure}"}
        return respond({"jsonrpc": "2.0", "id": request_id, "error": error})
    respond({"jsonrpc": "2.0", "id": request_id, "result": result})


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdin.reconfigure(encoding="utf-8")
    with ThreadPoolExecutor(max_workers=8) as pool:
        for line in sys.stdin:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict) and "id" in message and "method" in message:
                pool.submit(handle, message)


if __name__ == "__main__":
    main()
