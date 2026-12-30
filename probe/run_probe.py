#!/usr/bin/env python3
"""Run the Zen feasibility probe in a throwaway profile and print the result.

Never touches your real Zen profile. The extension is loaded as a temporary
add-on through Marionette, on a random localhost port, until Zen is closed.
"""
import argparse, json, shutil, socket, subprocess, sys, tempfile, time, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULT = "zen-probe-result.json"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Marionette:
    def __init__(self, port, timeout=30):
        end = time.time() + timeout
        while True:
            try:
                self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
                break
            except OSError:
                if time.time() > end:
                    raise
                time.sleep(0.3)
        self.next_id = 0
        self._read()

    def _exact(self, n):
        data = b""
        while len(data) < n:
            chunk = self.sock.recv(n - len(data))
            if not chunk:
                raise ConnectionError("Marionette closed the connection")
            data += chunk
        return data

    def _read(self):
        size = b""
        while (c := self._exact(1)) != b":":
            size += c
        return json.loads(self._exact(int(size)))

    def cmd(self, name, params):
        self.next_id += 1
        msg = json.dumps([0, self.next_id, name, params]).encode()
        self.sock.sendall(b"%d:" % len(msg) + msg)
        _, _, error, value = self._read()
        if error:
            raise RuntimeError(error)
        return value


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--zen", default="zen-browser", help="Zen executable")
    ap.add_argument("--headless", action="store_true")
    args = ap.parse_args()

    profile = Path(tempfile.mkdtemp(prefix="zen-probe-"))
    port = free_port()
    prefs = {
        "zen.welcome-screen.seen": True,
        "extensions.experiments.enabled": True,
        "marionette.port": port,
    }
    (profile / "user.js").write_text(
        "".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in prefs.items())
    )
    xpi = profile / "probe.xpi"
    with zipfile.ZipFile(xpi, "w") as z:
        for f in sorted((HERE / "extension").iterdir()):
            z.write(f, f.name)

    cmd = [args.zen, "--no-remote", "--marionette", "--profile", str(profile)]
    if args.headless:
        cmd.append("--headless")
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        m = Marionette(port)
        m.cmd("WebDriver:NewSession", {})
        m.cmd("Addon:Install", {"path": str(xpi), "temporary": True})
        result = profile / RESULT
        end = time.time() + 30
        while not result.exists():
            if time.time() > end:
                sys.exit("The probe wrote no result within 30 s")
            time.sleep(0.3)
        time.sleep(0.3)
        data = json.loads(result.read_text())
        print(json.dumps(data, indent=2, ensure_ascii=False))
        failed = [k for k, v in data.items() if isinstance(v, str) and v.startswith("ERROR")]
        sys.exit(1 if failed else 0)
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == "__main__":
    main()
