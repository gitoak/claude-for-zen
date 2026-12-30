#!/usr/bin/env python3
"""MCP server that lets Claude Code control the Zen browser through the Zen bridge."""
import json
import os
import socket
import sys
import threading
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as TooLate
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tools import INSTRUCTIONS, TOOLS  # noqa: E402

VERSION = "1.2.0"
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
CALL_TIMEOUT = 180  # Longer than the time Zen waits for the user to answer a question.
MAX_CALLS = 32  # Subagents share this server, and some of their calls only wait.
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
            return conn
        except OSError:
            conn.close()
    raise ToolError(NOT_CONNECTED)


class Zen:
    """One connection for as long as this server runs. Zen tells agents apart by it and notices when one is gone."""

    def __init__(self):
        self.lock = threading.Lock()
        self.conn = None
        self.waiting = {}
        self.counter = 0
        # The user sees this name in Zen and can tell several sessions apart.
        self.session = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()).name

    def ask(self, method, params, name=None, call=None):
        reply = Future()
        with self.lock:
            self.counter += 1
            number = self.counter
            agent = {"session": self.session, "call": call, **({"name": name} if name else {})}
            line = json.dumps({"id": number, "method": method, "params": params, "agent": agent}).encode() + b"\n"
            self.send(line, number, reply)
        try:
            message = reply.result(CALL_TIMEOUT)
        except TooLate:
            raise ToolError("Zen did not answer in time.") from None
        finally:
            with self.lock:
                self.waiting.pop(number, None)
        if message is None:
            raise ToolError(NOT_CONNECTED)
        if "error" in message:
            raise ToolError(message["error"])
        return message.get("result")

    def send(self, line, number, reply):
        """Zen may have been restarted since the last call, so try a second time with a new connection."""
        for _ in range(2):
            if not self.conn:
                self.conn = connect()
                threading.Thread(target=self.listen, args=(self.conn,), daemon=True).start()
            self.waiting[number] = (self.conn, reply)
            try:
                self.conn.sendall(line)
                return
            except OSError:
                self.conn = None
        raise ToolError(NOT_CONNECTED)

    def close(self):
        """The session has ended. Zen stops what is still running and frees its tabs."""
        with self.lock:
            if self.conn:
                self.conn.shutdown(socket.SHUT_RDWR)

    def listen(self, conn):
        try:
            with conn, conn.makefile("rb") as lines:
                for line in lines:
                    message = json.loads(line)
                    with self.lock:
                        _, reply = self.waiting.pop(message.get("id"), (None, None))
                    if reply:
                        reply.set_result(message)
        except (OSError, ValueError, RecursionError):
            pass
        with self.lock:
            if self.conn is conn:
                self.conn = None
            for number in [number for number, (used, _) in self.waiting.items() if used is conn]:
                self.waiting.pop(number)[1].set_result(None)


zen = Zen()


def to_content(result):
    if isinstance(result, str):
        return [{"type": "text", "text": result}]
    images = result.get("images") or [result["image"]]
    content = [{"type": "image", "data": image["data"], "mimeType": image["mimeType"]} for image in images]
    return [*content, {"type": "text", "text": result.get("text", "")}]


def call_tool(params, request_id):
    name = params.get("name")
    if name not in {tool["name"] for tool in TOOLS}:
        return {"content": [{"type": "text", "text": f"Unknown tool: {name}"}], "isError": True}
    try:
        arguments = dict(params.get("arguments") or {})
        agent = arguments.pop("agent", None)
        return {"content": to_content(zen.ask(name, arguments, agent, request_id))}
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
            result = call_tool(params, request_id)
        elif method == "ping":
            result = {}
        else:
            error = {"code": -32601, "message": f"Method not found: {method}"}
            return respond({"jsonrpc": "2.0", "id": request_id, "error": error})
    except Exception as failure:  # A broken call must not end the server.
        error = {"code": -32603, "message": f"{type(failure).__name__}: {failure}"}
        return respond({"jsonrpc": "2.0", "id": request_id, "error": error})
    respond({"jsonrpc": "2.0", "id": request_id, "result": result})


def cancel(request_id):
    """The user has stopped Claude, so the rest of a chain must not go on in Zen."""
    try:
        zen.ask("cancel", {"call": request_id})
    except ToolError:
        pass


def main():
    # Pages can contain broken characters, such as half an emoji. These must not cost the whole answer.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    with ThreadPoolExecutor(max_workers=MAX_CALLS) as pool:
        for line in sys.stdin:
            try:
                message = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(message, dict):
                continue
            if "id" in message and "method" in message:
                pool.submit(handle, message)
            elif message.get("method") == "notifications/cancelled":
                number = (message.get("params") or {}).get("requestId")
                threading.Thread(target=cancel, args=(number,), daemon=True).start()
        zen.close()


if __name__ == "__main__":
    main()
