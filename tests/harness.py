"""Starts Zen in a throwaway profile and home folder, with the extension and the MCP server.

Nothing here touches the real Zen profile or the real home folder.
"""
import concurrent.futures
import ctypes
import faulthandler
import functools
import http.server
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ZEN = os.environ.get("ZEN_BINARY") or shutil.which("zen-browser") or "/opt/zen-browser-bin/zen-bin"


def end_with_parent():
    """Ask Linux to stop the started program when the test itself ends, however that happens."""
    ctypes.CDLL(None).prctl(1, signal.SIGTERM)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def at_once(*calls):
    with concurrent.futures.ThreadPoolExecutor(len(calls)) as pool:
        return [job.result() for job in [pool.submit(call) for call in calls]]


def wait_for(check, timeout=15, what="condition"):
    end = time.time() + timeout
    while time.time() < end:
        if value := check():
            return value
        time.sleep(0.1)
    raise TimeoutError(f"Timed out waiting for {what}")


class Marionette:
    """Minimal client for the remote control that is built into Gecko. Only used by the tests."""

    def __init__(self, port):
        def attempt():
            try:
                return socket.create_connection(("127.0.0.1", port), timeout=30)
            except OSError:
                return None
        self.sock = wait_for(attempt, 30, "Marionette")
        self.lock = threading.Lock()
        self.number = 0
        self._read()
        self.command("WebDriver:NewSession", {"unhandledPromptBehavior": "ignore"})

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

    def command(self, name, params):
        with self.lock:
            self.number += 1
            message = json.dumps([0, self.number, name, params]).encode()
            self.sock.sendall(b"%d:" % len(message) + message)
            _, _, error, value = self._read()
        if error:
            raise RuntimeError(error.get("message"))
        return value

    def chrome(self, script, *args):
        """Run a script in Zen's own window."""
        self.command("Marionette:SetContext", {"value": "chrome"})
        return self.command(
            "WebDriver:ExecuteScript", {"script": script, "args": list(args), "sandbox": "system"}
        )["value"]


class McpClient:
    def __init__(self, env):
        self.process = subprocess.Popen(
            [sys.executable, ROOT / "plugin/server/zen_mcp.py"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env, text=True, encoding="utf-8",
        )
        self.number = 0
        self.lock = threading.Lock()
        self.replies = {}
        self.arrived = threading.Condition()
        threading.Thread(target=self._listen, daemon=True).start()
        self.request("initialize", {"protocolVersion": "2025-06-18"})

    def _listen(self):
        for line in self.process.stdout:
            reply = json.loads(line)
            with self.arrived:
                self.replies[reply["id"]] = reply
                self.arrived.notify_all()

    def notify(self, method, params):
        with self.lock:
            self.process.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method, "params": params}) + "\n")
            self.process.stdin.flush()

    def request(self, method, params, timeout=60):
        with self.lock:
            self.number += 1
            number = self.number
            message = {"jsonrpc": "2.0", "id": number, "method": method, "params": params}
            self.process.stdin.write(json.dumps(message) + "\n")
            self.process.stdin.flush()
        with self.arrived:
            if not self.arrived.wait_for(lambda: number in self.replies, timeout):
                raise TimeoutError(f"No reply to {method} {params}")
            return self.replies.pop(number)["result"]

    def call(self, tool, **arguments):
        """Returns (ok, content). JSON at the start of the text is decoded, the rest becomes "page"."""
        result = self.request("tools/call", {"name": tool, "arguments": arguments})
        texts = [part["text"] for part in result["content"] if part["type"] == "text"]
        images = [part for part in result["content"] if part["type"] == "image"]
        content = texts[0]
        if content.startswith("{"):
            content, end = json.JSONDecoder().raw_decode(content)
            content["page"] = texts[0][end:].strip()
        return not result.get("isError"), (images[0], content) if images else content

    def ok(self, tool, **arguments):
        success, content = self.call(tool, **arguments)
        if not success:
            raise AssertionError(f"{tool} {arguments} failed: {content}")
        return content

    def error(self, tool, **arguments):
        success, content = self.call(tool, **arguments)
        if success:
            raise AssertionError(f"{tool} {arguments} should have failed, got: {content}")
        return content

    def close(self):
        self.process.stdin.close()
        self.process.wait(10)
        self.process.stdout.close()


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve_pages():
    return serve_folder(ROOT / "tests/pages")


def serve_folder(folder):
    handler = functools.partial(QuietHandler, directory=folder)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


TIME_LIMIT = 80  # Seconds for one group of tests
SITE_PREF = "extensions.zenBridge.allowedSites"
SEND_PREF = "extensions.zenBridge.sendSites"


class ZenSession:
    """One Zen. With permanent=True the extension is installed as a user would install it, and stays there."""

    def __init__(self, allowed=(), permanent=False, prefs=None, language="en-US"):
        self.dir = Path(tempfile.mkdtemp(prefix="zen-bridge-test-"))
        home, profile, runtime = (self.dir / name for name in ("home", "profile", "run"))
        for path in (home, profile, runtime):
            path.mkdir(mode=0o700)
        env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_CONFIG")}
        env.update(HOME=str(home), XDG_RUNTIME_DIR=str(runtime), PYTHONDONTWRITEBYTECODE="1")
        env.pop("DBUS_SESSION_BUS_ADDRESS", None)  # Nothing from a test may appear on the desktop of the user.
        env["MOZ_REMOTE_ALLOW_SYSTEM_ACCESS"] = "1"  # Lets the tests press buttons in Zen's own dialogs.
        # Keep the display reachable for runs with a visible window.
        if display := os.environ.get("WAYLAND_DISPLAY"):
            env["WAYLAND_DISPLAY"] = str(Path(os.environ.get("XDG_RUNTIME_DIR", "/")) / display)
        subprocess.run(
            [sys.executable, ROOT / "install.py", "--host-only"], env=env, check=True, stdout=subprocess.DEVNULL
        )
        port = free_port()
        self.env, self.port, self.runtime, self.profile = env, port, runtime, profile
        self.prefs = {
            "zen.welcome-screen.seen": True,
            "extensions.experiments.enabled": True,
            "marionette.port": port,
            "security.dialog_enable_delay": 0,
            "intl.locale.requested": language,
            SITE_PREF: json.dumps(list(allowed)),
            SEND_PREF: json.dumps(list(allowed)),
            "network.protocol-handler.external.mailto": False,  # Would open a program, or ask which one.
            # Zen's hints for new users lie over the page and would take the clicks of the user.
            "zen.developer-mode.show-callout": False,
            "zen.site-data-panel.show-callout": False,
            **({"xpinstall.signatures.required": False} if permanent else {}),
            **(prefs or {}),
        }
        faulthandler.dump_traceback_later(TIME_LIMIT, exit=True)  # Shows where a test hangs.
        try:
            self.start()
            # Web page processes may only read extensions that lie in the profile, as installed ones do.
            xpi = profile / "extensions/zen-bridge.xpi"
            subprocess.run(
                [sys.executable, ROOT / "install.py", "--build", xpi], env=env, check=True, stdout=subprocess.DEVNULL
            )
            self.marionette.command("Addon:Install", {"path": str(xpi), "temporary": not permanent})
            self.wait_for_host()
            self.mcp = McpClient(env)
            self.call = self.mcp.call
        except BaseException:
            print((self.dir / "zen.log").read_text()[-3000:], file=sys.stderr)
            self.close()
            raise

    def start(self, remote=True):
        """With remote=False, Zen runs as it does for a user, without the test's remote control."""
        (self.profile / "user.js").write_text(
            "".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in self.prefs.items())
        )
        command = [ZEN, "--no-remote", *(["--marionette"] if remote else []), "--profile", str(self.profile)]
        if not os.environ.get("ZEN_VISIBLE"):
            command.append("--headless")
        self.log = open(self.dir / "zen.log", "a")
        self.process = subprocess.Popen(
            command, stdout=self.log, stderr=subprocess.STDOUT, env=self.env, preexec_fn=end_with_parent
        )
        if remote:
            self.marionette = Marionette(self.port)
            self.chrome = self.marionette.chrome

    def quit(self):
        """Quit like a user does. Zen saves a new extension shortly after it is installed."""
        self.marionette.command("Marionette:Quit", {"flags": ["eForceQuit"]})
        self.process.wait(10)
        self.log.close()

    def stop(self):
        self.process.terminate()
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.log.close()

    def sockets(self):
        return list(self.runtime.glob("zen-bridge/*.sock"))

    def wait_for_host(self):
        return wait_for(self.sockets, 15, "the native host")

    def ok(self, tool, **arguments):
        success, content = self.call(tool, **arguments)
        if not success:
            raise AssertionError(f"{tool} {arguments} failed: {content}")
        return content

    def error(self, tool, **arguments):
        success, content = self.call(tool, **arguments)
        if success:
            raise AssertionError(f"{tool} {arguments} should have failed, got: {content}")
        return content

    def another_agent(self):
        """A second Claude session with the same Zen."""
        return McpClient(self.env)

    def answer_next(self, *buttons, delay=0):
        """Press accept, cancel or extra1 in the next questions. Marionette runs no scripts while one is open."""
        wait_for(lambda: not self.is_asking(), 5, "the last question to close")
        self.chrome("""
            const { setInterval, clearInterval } = ChromeUtils.importESModule("resource://gre/modules/Timer.sys.mjs");
            const [buttons, delay] = arguments;
            let since = 0, last;
            const win = Services.wm.getMostRecentWindow("navigator:browser");
            win.testAnswered = null;
            const timer = setInterval(() => {
              const frame = win.gDialogBox?.dialog?.frameContentWindow;
              const dialog = frame?.document?.getElementById("commonDialog");
              const [button] = buttons;
              // Zen keeps the buttons disabled for a moment, so that nobody presses them by accident.
              if (dialog === last || dialog?.getButton?.(button)?.disabled !== false || !frame.document.getElementById("infoBody")?.textContent) {
                return;
              }
              since ||= Date.now();
              if (Date.now() - since < delay * 1000) {
                return;
              }
              last = dialog;
              since = 0;
              buttons.shift();
              if (!buttons.length) {
                clearInterval(timer);
              }
              win.testAnswered = frame.document.getElementById("infoBody").textContent;
              dialog.getButton(button).click();
            }, 50);
        """, buttons, delay)

    def user_clicks(self, tab, selector=None):
        """The user presses a key, or clicks an element. This goes through Zen's own window, not through the page."""
        place = selector and self.chrome("""
            const { extension } = WebExtensionPolicy.getByID("zen-bridge@claude-for-zen");
            const { bridge } = extension.apiManager.getAPI("zenBridge", extension);
            const { messageManager } = bridge.tabs.find(arguments[0]).linkedBrowser;
            return new Promise(resolve => {
              messageManager.addMessageListener("test:place", function listen({ data }) {
                messageManager.removeMessageListener("test:place", listen);
                resolve(data);
              });
              messageManager.loadFrameScript("data:,(" + encodeURIComponent(`selector => {
                const box = content.document.querySelector(selector).getBoundingClientRect();
                sendAsyncMessage("test:place", [box.x + box.width / 2, box.y + box.height / 2]);
              }`) + ")(" + encodeURIComponent(JSON.stringify(arguments[1])) + ")", false);
            });
        """, tab, selector)
        self.chrome("""
            const { extension } = WebExtensionPolicy.getByID("zen-bridge@claude-for-zen");
            const { bridge } = extension.apiManager.getAPI("zenBridge", extension);
            const tab = bridge.tabs.find(arguments[0]);
            const win = tab.documentGlobal;
            const before = win.gBrowser.selectedTab;
            win.gBrowser.selectedTab = tab;
            const tools = { window: win, parent: win, _EU_Ci: Ci, _EU_Cc: Cc };
            Services.scriptloader.loadSubScript("chrome://remote/content/external/EventUtils.js", tools);
            if (arguments[1]) {
              const area = tab.linkedBrowser.getBoundingClientRect();
              const [x, y] = [area.x + arguments[1][0], area.y + arguments[1][1]];
              let target = null;
              const note = event => (target = event.target);
              win.addEventListener("mousedown", note, { capture: true, mozSystemGroup: true });
              return (async () => {
                for (let i = 0; i < 40 && target !== tab.linkedBrowser; i++) {
                  await new Promise(resolve => win.setTimeout(resolve, 50));
                  tools.synthesizeMouseAtPoint(x, y, {}, win);
                }
                win.removeEventListener("mousedown", note, { capture: true, mozSystemGroup: true });
                if (target !== tab.linkedBrowser) {
                  throw new Error(`The click went to ${target?.localName}.${target?.className}`);
                }
              })();
            }
            tab.linkedBrowser.focus();
            tools.synthesizeKey("KEY_Shift", {}, win);
            win.gBrowser.selectedTab = before;
        """, tab, place)

    def in_page(self, tab, function):
        """Run a function in the page's process. It gets the page's window."""
        self.bridge("""
            const { messageManager } = bridge.tabs.find(arguments[0]).linkedBrowser;
            messageManager.loadFrameScript("data:,(" + encodeURIComponent(arguments[1]) + ")(content)", false);
        """, tab, function)
        time.sleep(0.2)

    def user_types(self, tab, selector, text):
        """The user puts the cursor into a field and types. This goes through Zen's own window."""
        self.in_page(tab, f"window => window.document.querySelector({json.dumps(selector)}).focus()")
        self.bridge("""
            const tab = bridge.tabs.find(arguments[0]);
            const win = tab.documentGlobal;
            win.gBrowser.selectedTab = tab;
            tab.linkedBrowser.focus();
            const tools = { window: win, parent: win, _EU_Ci: Ci, _EU_Cc: Cc };
            Services.scriptloader.loadSubScript("chrome://remote/content/external/EventUtils.js", tools);
            for (const key of arguments[1]) {
              tools.synthesizeKey(key, {}, win);
            }
        """, tab, text)
        time.sleep(0.3)

    def is_asking(self):
        return self.chrome("return !!window.gDialogBox?.isOpen")

    def call_and_answer(self, button, tool, **arguments):
        """Call a tool and press accept, cancel or extra1 in the question that Zen shows. Adds its text."""
        self.answer_next(button)
        success, content = self.call(tool, **arguments)
        text = wait_for(lambda: self.chrome("return window.testAnswered"), 5, f"a question, got {content}")
        return text, success, content

    def error_and_late_yes(self, tool, agent=None, **arguments):
        """Call a tool. The user agrees, but only when the call has already given up."""
        self.chrome("Services.prefs.setIntPref('extensions.zenBridge.answerSeconds', 1)")
        self.answer_next("accept", delay=2)
        message = (agent or self).error(tool, **arguments)
        time.sleep(2)
        self.chrome("Services.prefs.clearUserPref('extensions.zenBridge.answerSeconds')")
        return message

    def bridge(self, script, *args):
        """Run a script with the extension's Bridge object at hand."""
        return self.chrome(f"""
            const {{ extension }} = WebExtensionPolicy.getByID("zen-bridge@claude-for-zen");
            const {{ bridge, host }} = extension.apiManager.getAPI("zenBridge", extension);
            {script}
        """, *args)

    def menu(self, press=None):
        """Open the menu of Zen Bridge in a tab, press the button with this label, and return its lines."""
        return self.chrome("""
            const { extension } = WebExtensionPolicy.getByID("zen-bridge@claude-for-zen");
            const tab = gBrowser.addTab(extension.baseURI.resolve("popup/popup.html"), { triggeringPrincipal: extension.principal });
            const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
            const code = press => {
              const find = selector => [...content.document.querySelectorAll(selector)];
              const button = find("li button").find(entry => entry.getAttribute("aria-label") === press);
              button?.click();
              content.setTimeout(() => sendAsyncMessage("menu", { missing: !!press && !button, lines: find("li").map(item =>
                [...item.querySelectorAll(".name, .detail, button")].map(part => part.textContent).join(" | ")) }), 500);
            };
            return (async () => {
              try {
                await wait(700);
                const { messageManager } = tab.linkedBrowser;
                const reply = new Promise(resolve => messageManager.addMessageListener("menu", ({ data }) => resolve(data)));
                messageManager.loadFrameScript(`data:,(${encodeURIComponent(code)})(${encodeURIComponent(JSON.stringify(arguments[0]))})`, false);
                const { missing, lines } = await reply;
                return missing ? null : lines;
              } finally {
                gBrowser.removeTab(tab);
              }
            })();
        """, press)

    def forget(self, origin):
        self.bridge("bridge.sites.forget(arguments[0])", origin)

    def close(self):
        if hasattr(self, "mcp"):
            self.mcp.close()
        if hasattr(self, "process"):
            self.stop()
        errors = self.own_errors()
        shutil.rmtree(self.dir, ignore_errors=True)
        if errors:
            raise AssertionError("Zen Bridge did not catch these errors:\n" + "\n".join(errors))

    def own_errors(self):
        log = self.dir / "zen.log"
        lines = log.read_text(errors="replace").splitlines() if log.exists() else []
        return [line for line in lines if line.startswith("JavaScript error: resource://zen-bridge")]
