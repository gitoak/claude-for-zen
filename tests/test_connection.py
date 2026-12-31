"""Installing, restarting, losing and finding the connection, and more than one window or client."""
import json
import os
import signal
import socket
import time
import unittest
from pathlib import Path

from harness import McpClient, ZenSession, serve_pages, wait_for


class ConnectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = serve_pages()
        cls.site = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.page = f"{cls.site}/form.html"
        cls.zen = ZenSession(allowed=[cls.site], permanent=True)

    @classmethod
    def tearDownClass(cls):
        cls.zen.close()
        cls.server.shutdown()
        cls.server.server_close()

    def test_survives_a_restart_of_zen(self):
        self.zen.quit()
        success, message = self.zen.call("tabs_list")
        self.assertFalse(success)
        self.assertIn("Zen is not connected", message)
        self.assertEqual(self.zen.sockets(), [])
        self.zen.start()  # Nothing is installed again.
        self.zen.wait_for_host()
        tab = self.zen.ok("tab_open", url=self.page)["id"]  # The same MCP server, and the site is still allowed.
        self.assertIn("Order form", self.zen.ok("page_text", tab=tab))
        self.zen.ok("tab_close", tabs=[tab])

    def test_as_a_user_runs_it(self):
        """No remote control at all: only the installed extension, the helper program and the MCP server."""
        self.zen.quit()
        self.zen.start(remote=False)
        self.zen.wait_for_host()
        tab = self.zen.ok("tab_open", url=f"{self.site}/robot.html")["id"]
        self.assertIn("webdriver: false", self.zen.ok("page_text", tab=tab))
        self.assertIn("clicked true", self.zen.ok("click", tab=tab, find="Press")["page"])
        space = self.zen.ok("workspace_create", name="Daily")["workspace"]["id"]
        folder = self.zen.ok("folder_create", name="Outer", tabs=[tab], workspace=space)["folder"]["id"]
        self.zen.ok("folder_create", name="Inner", parent=folder)
        self.assertIn("Inner", str(self.zen.ok("tabs_list")))
        self.zen.stop()
        self.zen.start()
        self.zen.wait_for_host()

    def test_helper_program_comes_back(self):
        [path] = self.zen.sockets()
        os.kill(int(path.stem), signal.SIGKILL)
        wait_for(lambda: [entry for entry in self.zen.sockets() if entry != path], 10, "a new native host")
        self.assertIn("workspaces", self.zen.ok("tabs_list"))
        self.assertEqual(len(self.zen.sockets()), 1)  # The old socket is cleaned up.

    def test_helper_program_from_an_older_version(self):
        program = Path(self.zen.env["HOME"]) / ".local/share/claude-for-zen/zen_bridge_host.py"
        current = program.read_text()
        self.assertIn('"client": client_number, ', current)

        def restart(text):
            program.write_text(text)
            [path] = self.zen.sockets()
            os.kill(int(path.stem), signal.SIGKILL)
            wait_for(lambda: [entry for entry in self.zen.sockets() if entry != path], 10, "a new native host")
        try:
            restart(current.replace('"client": client_number, ', ""))
            self.assertIn("run install.py again", self.zen.error("tabs_list"))
        finally:
            restart(current)
        self.assertIn("workspaces", self.zen.ok("tabs_list"))

    def test_two_clients_at_the_same_time(self):
        other = McpClient(self.zen.env)
        try:
            tabs = [client("tab_open", url=self.page)[1]["id"] for client in (self.zen.call, other.call)]
            self.assertNotEqual(*tabs)
            for client, tab in ((self.zen.mcp, tabs[0]), (other, tabs[1])):
                self.assertIn("Order form", client.ok("page_text", tab=tab))
        finally:
            other.close()
        self.zen.ok("tab_close", tabs=tabs)

    def test_bad_input_on_the_socket(self):
        [path] = self.zen.sockets()
        for data in (b"no json\n", b"[]\n", b'{"id":1}\n', b'{"id":1,"method":"toString"}\n',
                     b'{"id":1,"method":"tabs_list","params":[1]}\n', b"x" * 1_100_000, b"\xff\xfe\n"):
            with socket.socket(socket.AF_UNIX) as conn:
                conn.settimeout(2)
                conn.connect(str(path))
                try:
                    conn.sendall(data)
                    reply = conn.recv(1000)
                except (TimeoutError, OSError):
                    reply = b""
                if reply:
                    self.assertIn("error", json.loads(reply))
        self.assertIn("workspaces", self.zen.ok("tabs_list"))

    def test_broken_characters_and_broken_input_do_not_cost_an_answer(self):
        tab = self.zen.ok("tab_open", url=self.page)["id"]
        self.zen.in_page(tab, "w => { w.document.querySelector('h1').textContent = 'Half \\ud83d emoji'; }")
        self.assertRegex(self.zen.ok("page_text", tab=tab), "Half . emoji")
        self.assertIn("There is no folder", self.zen.error("folder_edit", folder="\ud800"))
        stdin = self.zen.mcp.process.stdin
        for line in (b"[" * 200000, b'{"\xff\xfe', b"[]", b"null", b'{"id": 1}'):
            stdin.buffer.write(line + b"\n")
        stdin.buffer.flush()
        self.assertIn("workspaces", self.zen.ok("tabs_list"))
        self.zen.ok("tab_close", tabs=[tab])

    def test_deep_input_on_the_socket_only_ends_its_own_connection(self):
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(str(self.zen.sockets()[0]))
            client.sendall(b"[" * 200000 + b"\n" + b'{"id": 1, "method": "tabs_list"}\n')
            client.settimeout(5)
            self.assertIn(b"workspaces", client.recv(100000))
        self.assertIn("workspaces", self.zen.ok("tabs_list"))

    def test_a_session_that_does_not_read_blocks_nobody(self):
        """As after Ctrl+Z in a terminal."""
        with socket.socket(socket.AF_UNIX) as stuck:
            stuck.connect(str(self.zen.sockets()[0]))
            stuck.settimeout(10)

            def send(number, method, **params):
                stuck.sendall(json.dumps({"id": number, "method": method, "params": params}).encode() + b"\n")
            send(1, "tab_open", url=self.page)
            tab = json.JSONDecoder().raw_decode(json.loads(stuck.recv(100000))["result"])[0]["id"]
            self.zen.in_page(tab, "w => { w.document.body.textContent = 'long text '.repeat(19000); }")
            for number in range(2, 14):
                send(number, "page_text", tab=tab, max_chars=200000)
            time.sleep(2)
            start = time.time()
            self.assertIn("workspaces", self.zen.ok("tabs_list"))
            self.assertLess(time.time() - start, 3)
        self.zen.call("tab_close", tabs=[tab])

    def test_very_long_text(self):
        tab = self.zen.ok("tab_open", url=self.page)["id"]
        info = self.zen.ok("form_input", tab=tab, find="Notes", value="a long text " * 15000)
        self.assertLess(len(str(info)), 2000)  # Claude does not get all of it back.
        start = time.time()
        self.zen.ok("type", tab=tab, find="Name", text="n" * 5000)
        self.assertLess(time.time() - start, 12)
        self.assertIn("use form_input", self.zen.error("type", tab=tab, find="Name", text="n" * 5001))
        self.assertIn("too long", self.zen.error("form_input", tab=tab, find="Notes", value="x" * 300_000))
        self.assertFalse(self.zen.call("form_input", tab=tab, find="Notes", value="x" * 1_200_000)[0])
        self.assertIn("workspaces", self.zen.ok("tabs_list"))
        self.zen.ok("tab_close", tabs=[tab])

    def test_extension_can_be_switched_off_and_on(self):
        switch = """
            const [on] = arguments;
            const { AddonManager } = ChromeUtils.importESModule("resource://gre/modules/AddonManager.sys.mjs");
            return AddonManager.getAddonByID("zen-bridge@claude-for-zen").then(addon => on ? addon.enable() : addon.disable()).then(() => true);
        """
        self.zen.chrome(switch, False)
        wait_for(lambda: not self.zen.sockets(), 5, "the native host to end")
        self.assertIn("not connected", self.zen.error("tabs_list"))
        self.zen.chrome(switch, True)
        self.zen.wait_for_host()
        tab = self.zen.ok("tab_open", url=self.page)["id"]
        self.assertIn("Order form", self.zen.ok("page_text", tab=tab))
        self.zen.ok("tab_close", tabs=[tab])

    def test_unloaded_and_crashed_tabs(self):
        tab = self.zen.ok("tab_open", url=self.page)["id"]
        find = "const tab = bridge.tabs.find(arguments[0]);"
        unload = f"{find} return gBrowser.prepareDiscardBrowser(tab).then(() => gBrowser.discardBrowser(tab, true))"
        for _ in range(12):  # Now and then, Zen starts to load the page only a moment later.
            self.zen.bridge(unload, tab)
            self.zen.ok("tab_select", tab=tab)
            self.assertIn("Order form", self.zen.ok("page_text", tab=tab))
            self.zen.ok("tab_close", tabs=[tab])
            tab = self.zen.ok("tab_open", url=self.page)["id"]
        self.zen.bridge(unload, tab)
        [entry] = [t for w in self.zen.ok("tabs_list")["workspaces"] for t in w["tabs"] if t["id"] == tab]
        self.assertTrue(entry["unloaded"])
        self.assertFalse(self.zen.bridge(f"{find} return !!tab.linkedPanel", tab), "The list has loaded the tab.")
        self.assertIn("tab_select", self.zen.error("page_text", tab=tab))
        self.zen.ok("tab_select", tab=tab)
        self.assertIn("Order form", self.zen.ok("page_text", tab=tab))
        pid = self.zen.bridge(f"{find} return tab.linkedBrowser.browsingContext.currentWindowGlobal.osPid", tab)
        os.kill(pid, signal.SIGKILL)
        wait_for(lambda: "has crashed" in str(self.zen.call("page_text", tab=tab)), 5, "the page to crash")
        self.assertIn("has crashed", self.zen.ok("tab_select", tab=tab)["failed"])
        self.assertIn("has crashed", self.zen.error("page_text", tab=tab))
        self.assertIn("workspaces", self.zen.ok("tabs_list"))
        self.zen.ok("navigate", tab=tab, to=self.page)
        self.assertIn("Order form", self.zen.ok("page_text", tab=tab))
        self.zen.ok("tab_close", tabs=[tab])

    def test_unloaded_tab_that_another_agent_covers(self):
        """Zen only loads a tab that is in front. If something else comes to the front first, that never happens."""
        for times, is_there, has_crashed in ((1, True, False), (9, False, False), (9, False, True)):
            tab = self.zen.ok("tab_open", url=self.page)["id"]
            self.zen.bridge("""
                const [number, times, hasCrashed] = arguments;
                const tab = bridge.tabs.find(number);
                const { bringToFront } = Object.getPrototypeOf(bridge.pages);
                let left = times;
                bridge.pages.bringToFront = (...args) => (left-- > 0 ? Promise.resolve() : bringToFront.apply(bridge.pages, args));
                if (hasCrashed) { // Only the message about it, after which Zen unloads the tab in another way.
                  tab.linkedBrowser.dispatchEvent(new FrameCrashedEvent("oop-browser-crashed", { bubbles: true, isTopFrame: true }));
                  return null;
                }
                return gBrowser.prepareDiscardBrowser(tab).then(() => gBrowser.discardBrowser(tab, true));
            """, tab, times, has_crashed)
            start = time.time()
            entry = self.zen.ok("tab_select", tab=tab)
            self.assertLess(time.time() - start, 5)
            self.zen.bridge("delete bridge.pages.bringToFront")
            self.assertEqual("unloaded" not in entry, is_there, entry)
            self.assertEqual(self.zen.call("page_text", tab=tab)[0], is_there)
            self.zen.ok("tab_close", tabs=[tab])

    def test_second_window(self):
        self.zen.chrome("OpenBrowserWindow()")
        wait_for(lambda: self.zen.bridge("return bridge.tabs.windows().length") == 2, 10, "the second window")
        tab = self.zen.ok("tab_open", url=self.page)["id"]
        self.assertIn("Order form", self.zen.ok("page_text", tab=tab))
        listed = [t["id"] for w in self.zen.ok("tabs_list")["workspaces"] for t in w["tabs"]]
        self.assertEqual(listed.count(tab), 1)
        self.zen.ok("click", tab=tab, find="Send")
        self.zen.ok("tab_close", tabs=[tab])
        self.zen.chrome("""
            const others = [...Services.wm.getEnumerator("navigator:browser")].filter(win => win !== window);
            others.forEach(win => win.close());
        """)
        wait_for(lambda: self.zen.bridge("return bridge.tabs.windows().length") == 1, 10, "the window to close")
        self.assertIn("workspaces", self.zen.ok("tabs_list"))


class StartTests(unittest.TestCase):
    """What happens with the settings that Zen has by default."""

    def test_unsigned_extension_is_refused_without_the_settings(self):
        with self.assertRaises((RuntimeError, TimeoutError)):
            ZenSession(permanent=True, prefs={"xpinstall.signatures.required": True}).close()

    def test_german(self):
        zen = ZenSession(language="de")
        try:
            text = zen.bridge('return bridge.text("confirmClickTitle")')
            self.assertRegex(text, "[A-Za-zÄÖÜäöüß ]{8,}")
            self.assertIn("workspaces", zen.ok("tabs_list"))
        finally:
            zen.close()


if __name__ == "__main__":
    unittest.main()
