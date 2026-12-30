#!/usr/bin/env python3
"""Native messaging host for the Zen bridge extension.

Zen starts this program and talks to it over stdin/stdout. It opens a socket that
only the current user can reach and passes requests from MCP servers on to Zen.
"""
import json
import os
import queue
import socket
import stat
import struct
import sys
import threading
import time
from pathlib import Path

MAX_TO_BROWSER = 1_000_000  # Gecko refuses larger messages from a native host.
MAX_LINE = 1_000_000


def socket_dir():
    """Return a directory that belongs to this user and is closed to others."""
    base = os.environ.get("XDG_RUNTIME_DIR")
    path = Path(base) / "zen-bridge" if base else Path(f"/tmp/zen-bridge-{os.getuid()}")
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise SystemExit(f"{path} is not a directory owned by this user")
    path.chmod(0o700)
    return path


def is_alive(path):
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    probe.settimeout(1)
    try:
        probe.connect(str(path))
        return True
    except OSError:
        return False
    finally:
        probe.close()


class Host:
    def __init__(self):
        self.lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.pending = {}
        self.counter = 0
        self.clients = 0

    def to_browser(self, message):
        data = json.dumps(message).encode()
        if len(data) > MAX_TO_BROWSER:
            raise ValueError("request is too large")
        with self.write_lock:
            sys.stdout.buffer.write(struct.pack("=I", len(data)) + data)
            sys.stdout.buffer.flush()

    @staticmethod
    def write_client(conn, replies):
        """Runs in a thread of its own, because a session that has been stopped with Ctrl+Z does not read."""
        try:
            while (message := replies.get()) is not None:
                conn.sendall(json.dumps(message).encode() + b"\n")
        except OSError:
            pass

    def serve_client(self, conn):
        client = queue.SimpleQueue()  # The replies for this client
        threading.Thread(target=self.write_client, args=(conn, client), daemon=True).start()
        with self.lock:
            self.clients += 1
            number = self.clients  # Tells Zen which session a request comes from. Clients cannot choose it.
        try:
            with conn, conn.makefile("rb") as lines:
                while line := lines.readline(MAX_LINE + 1):
                    if len(line) > MAX_LINE:
                        break
                    self.handle_request(client, number, line)
        except OSError:
            pass
        finally:
            client.put(None)
            with self.lock:
                self.pending = {k: v for k, v in self.pending.items() if v[0] is not client}
            try:
                self.to_browser({"gone": number})
            except OSError:
                pass

    def handle_request(self, client, client_number, line):
        try:
            request = json.loads(line)
            request_id, method = request["id"], request["method"]
        except (ValueError, KeyError, TypeError, RecursionError):
            return
        with self.lock:
            self.counter += 1
            number = self.counter
            self.pending[number] = (client, request_id)
        try:
            self.to_browser({
                "id": number, "method": method, "params": request.get("params") or {},
                "client": client_number, "agent": request.get("agent") or {},
            })
        except (ValueError, OSError, RecursionError) as error:
            with self.lock:
                self.pending.pop(number, None)
            client.put({"id": request_id, "error": str(error)})

    def accept_clients(self, server):
        while True:
            try:
                conn, _ = server.accept()
                _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                if uid != os.getuid():
                    conn.close()
                    continue
                threading.Thread(target=self.serve_client, args=(conn,), daemon=True).start()
            except (OSError, RuntimeError):
                time.sleep(0.2)  # For example too many open files. Others may still be able to connect later.

    def read_browser(self):
        stdin = sys.stdin.buffer
        while len(header := stdin.read(4)) == 4:
            size = struct.unpack("=I", header)[0]
            data = stdin.read(size)
            if len(data) < size:
                return
            message = json.loads(data)
            with self.lock:
                target = self.pending.pop(message.pop("id", None), None)
            if target:
                client, request_id = target
                client.put({"id": request_id, **message})


def main():
    folder = socket_dir()
    for old in folder.glob("*.sock"):
        if not is_alive(old):
            old.unlink(missing_ok=True)
    path = folder / f"{os.getpid()}.sock"
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    os.umask(0o177)
    server.bind(str(path))
    server.listen()
    host = Host()
    threading.Thread(target=host.accept_clients, args=(server,), daemon=True).start()
    try:
        host.read_browser()  # Returns when Zen closes the connection.
    finally:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
