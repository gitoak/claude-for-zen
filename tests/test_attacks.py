"""Ways around the rules that a review of version 1.1.0 has found, and others like them."""
import json
import time
import unittest

import odd_pages
from base import PageCase
from harness import ZenSession, wait_for


class AttackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = odd_pages.serve()
        port = cls.server.server_address[1]
        cls.site, cls.other = f"http://127.0.0.1:{port}", f"http://localhost:{port}"
        cls.zen = ZenSession(allowed=[cls.site], prefs={"extensions.zenBridge.scriptSites": json.dumps([cls.site])})

    @classmethod
    def tearDownClass(cls):
        cls.zen.close()
        cls.server.shutdown()
        cls.server.server_close()

    def open(self, path, agent=None):
        agent = agent or self.zen
        tab = agent.ok("tab_open", url=self.site + path)["id"]
        self.addCleanup(self.zen.bridge, "try { bridge.tabs.find(arguments[0]).documentGlobal.gBrowser.removeTab(bridge.tabs.find(arguments[0])) } catch {}", tab)
        return tab

    def tab_of_the_user(self, url):
        number = self.zen.bridge("""
            const tab = gBrowser.addTrustedTab(arguments[0]);
            return bridge.tabs.numberOf(tab);
        """, url)
        self.addCleanup(self.zen.bridge, "gBrowser.removeTab(bridge.tabs.find(arguments[0]))", number)
        wait_for(lambda: self.zen.bridge("return bridge.tabs.find(arguments[0]).linkedBrowser.currentURI.spec", number) == url, 5, "the page")
        return number

    # Zen's own viewers have rights that no website has.

    def test_no_scripts_in_the_viewers(self):
        for path in ("/doc.pdf", "/data.json"):
            with self.subTest(path):
                tab = self.open(path)
                self.assertIn("own viewer", self.zen.error("run_js", tab=tab, code="1"))
                actor = "bridge.tabs.find(arguments[0]).linkedBrowser.browsingContext.currentWindowGlobal.getActor('ZenBridgePage')"
                reply = self.zen.bridge(f"return {actor}.sendQuery('script', {{ code: '1', seconds: 1 }})", tab)
                self.assertIn("own viewer", reply["error"])

    def test_buttons_of_the_viewers(self):
        tab = self.open("/doc.pdf")
        self.assertIn("own viewer", self.zen.error("key", tab=tab, keys="ctrl+s"))
        self.zen.in_page(tab, "w => w.document.getElementById('downloadButton').focus()")
        for keys in ("Enter", "Space"):
            self.assertIn("own viewer", self.zen.error("key", tab=tab, keys=keys))
        ref = next(line for line in self.zen.ok("read_page", tab=tab).splitlines() if "Save" in line or "Download" in line)
        self.assertIn("own viewer", self.zen.error("click", tab=tab, ref=ref[ref.index("[") + 1:ref.index("]")]))
        tab = self.open("/data.json")
        self.assertIn("own viewer", self.zen.error("click", tab=tab, find="Save"))

    # Names and parameters that look like others

    def test_a_list_is_not_a_name(self):
        tab = self.open("/plain")
        other = self.zen.another_agent()
        self.addCleanup(other.close)
        step = {"do": ["navigate"], "tab": tab, "to": f"{self.site}/second"}
        self.assertIn("cannot be a step", other.error("run_steps", steps=[step]))
        self.assertIn("cannot be a step", other.error("run_steps", chains=[[step]]))
        self.assertIn("cannot be a step", self.zen.error(
            "trigger_create", name="x", tab=tab, when={"text": "Plain"}, steps=[{"do": ["run_js"], "code": "1"}]))
        self.assertIn("Give at least one chain", self.zen.error("run_steps", chains=[]))
        self.assertIn("Plain page", self.zen.ok("page_text", tab=tab))

    def test_parameters_of_another_action(self):
        tab = self.open("/plain")
        other = self.zen.another_agent()
        self.addCleanup(other.close)
        for tool, params in (("navigate", {"to": f"{self.site}/second"}), ("tab_select", {}), ("click", {"find": "Go on"})):
            self.assertIn("Unknown parameter", other.error(tool, tab=tab, trigger="t1", **params))
            self.assertIn("belongs to another agent", other.error(tool, tab=tab, **params))
        self.assertIn("Plain page", self.zen.ok("page_text", tab=tab))

    # Characters that nobody sees

    def test_invisible_characters_hide_nothing(self):
        tab = self.open("/hyphens")
        page = self.zen.ok("read_page", tab=tab)
        self.assertNotIn("4111", page)
        self.assertNotIn("hunter2", page)
        buttons = [line for line in page.splitlines() if "button" in line]
        self.assertEqual(len(buttons), 5, page)
        for line in buttons[:4]:
            text, success, _ = self.zen.call_and_answer("cancel", "click", tab=tab, ref=line[line.index("[") + 1:line.index("]")])
            self.assertFalse(success)
        self.assertIn("Jetzt kaufen", text)  # The user sees the reason even if the button has a long text.
        self.assertIn("Nothing pressed", self.zen.ok("page_text", tab=tab))
        self.assertIn("more", self.zen.ok("click", tab=tab, find="Informationen")["page"])

    # The clipboard

    def test_middle_click_pastes_nothing(self):
        self.zen.chrome("""
            const text = Cc["@mozilla.org/supports-string;1"].createInstance(Ci.nsISupportsString);
            text.data = "PRIMARY-PASSWORD";
            const data = Cc["@mozilla.org/widget/transferable;1"].createInstance(Ci.nsITransferable);
            data.init(null);
            data.addDataFlavor("text/plain");
            data.setTransferData("text/plain", text);
            for (const board of [Services.clipboard.kGlobalClipboard, Services.clipboard.kSelectionClipboard]) {
              Services.clipboard.setData(data, null, board);
            }
            Services.prefs.setBoolPref("middlemouse.paste", true);
        """)
        tab = self.open("/paste")
        self.zen.ok("screenshot", tab=tab)  # Points count in its pixels.
        report = self.zen.ok("click", tab=tab, x=20, y=16, button="middle")
        [opened] = report["opened_tabs"]
        self.assertTrue(opened["url"].endswith("/second") or opened["still_loading"], opened)
        self.assertIn("Second page", self.zen.ok("page_text", tab=opened["id"]))
        self.assertIn("nothing pasted", self.zen.ok("page_text", tab=tab))
        self.zen.ok("tab_close", tabs=[opened["id"]])

    def test_middle_click_on_a_link_in_a_picture(self):
        tab = self.open("/svg-link")
        self.zen.ok("screenshot", tab=tab)
        [ref] = [line[line.index("[") + 1:line.index("]")] for line in self.zen.ok("read_page", tab=tab).splitlines() if "Drawn link" in line and "[" in line][:1]
        [opened] = self.zen.ok("click", tab=tab, ref=ref, button="middle")["opened_tabs"]
        self.assertIn("Second page", self.zen.ok("page_text", tab=opened["id"]))
        self.assertIn(f"{self.site}/second", str(self.zen.ok("tabs_list")))
        self.zen.ok("tab_close", tabs=[opened["id"]])

    # Sites that the user has not allowed

    def test_back_goes_where_the_user_was_asked_about(self):
        """Zen's own button can skip pages that nobody has touched, and could end up on another site."""
        self.zen.chrome("Services.prefs.setBoolPref('browser.navigation.requireUserInteraction', true)")
        self.addCleanup(self.zen.chrome, "Services.prefs.clearUserPref('browser.navigation.requireUserInteraction')")
        tab = self.open("/plain")
        self.zen.bridge("""
            const browser = bridge.tabs.find(arguments[0]).linkedBrowser;
            browser.fixupAndLoadURIString(arguments[1], { triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal() });
        """, tab, f"{self.other}/second")
        wait_for(lambda: f"{self.other}/second" in str(self.zen.ok("tabs_list")), 5, "the other page")
        self.zen.ok("navigate", tab=tab, to=f"{self.site}/second")
        self.zen.in_page(tab, """window => window.wrappedJSObject.eval("location = '/svg-link'")""")  # Nobody has touched the page.
        wait_for(lambda: "/svg-link" in str(self.zen.ok("tabs_list")), 5, "the last page")
        self.assertEqual(self.zen.ok("navigate", tab=tab, to="back")["url"], f"{self.site}/second")
        self.assertEqual(self.zen.ok("navigate", tab=tab, to="forward")["url"], f"{self.site}/svg-link")

    def test_history_and_reload_need_the_site(self):
        tab = self.tab_of_the_user(f"{self.other}/plain")
        for to in ("reload", f"{self.site}/second"):
            text, success, _ = self.zen.call_and_answer("cancel", "navigate", tab=tab, to=to)
            self.assertIn("localhost", text)
            self.assertFalse(success)
            self.zen.forget(self.other)
        tab = self.open("/plain")
        self.zen.bridge("""
            const browser = bridge.tabs.find(arguments[0]).linkedBrowser;
            browser.fixupAndLoadURIString(arguments[1], { triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal() });
        """, tab, f"{self.other}/second")
        wait_for(lambda: f"{self.other}/second" in str(self.zen.ok("tabs_list")), 5, "the other page")
        self.zen.ok("navigate", tab=tab, to=f"{self.site}/plain")  # Its own tab is free to leave.
        text, success, _ = self.zen.call_and_answer("cancel", "navigate", tab=tab, to="back")
        self.assertIn("localhost", text)
        self.assertFalse(success)
        self.zen.forget(self.other)

    # The clock of the computer

    def test_a_clock_that_is_set_back(self):
        """Every duration has to come from a clock that only goes forward."""
        tab = self.open("/plain")
        self.zen.user_clicks(tab)
        self.zen.bridge("""
            const { Date: SystemDate } = Cu.getGlobalForObject(bridge);
            bridge.realNow = SystemDate.now;
            SystemDate.now = () => bridge.realNow.call(SystemDate) - 3600000;
        """)
        try:
            start = time.time()
            self.zen.ok("click", tab=tab, find="Go on")
            self.assertLess(time.time() - start, 8)
            self.assertFalse(self.zen.ok("wait_for", tab=tab, text="never", seconds=0.5)["met"])
        finally:
            self.zen.bridge("Cu.getGlobalForObject(bridge).Date.now = bridge.realNow")


class LateAnswerTests(PageCase):
    """The user answers after the call has given up. The answer then counts for the next call."""

    page = "shop.html"
    prefs = {"extensions.zenBridge.answerSeconds": 1}

    def ask(self, button, tool, **arguments):
        self.zen.answer_next(button, delay=1.8)
        self.assertIn("no answer yet", self.zen.error(tool, **arguments))
        time.sleep(1.8)

    def test_site(self):
        url = f"{self.other_site}/form.html"
        self.ask("extra1", "tab_open", url=url)
        tab = self.zen.ok("tab_open", url=url)["id"]
        self.zen.ok("tab_close", tabs=[tab])
        self.zen.forget(self.other_site)
        # An answer that nobody has used yet goes away together with the site.
        self.ask("extra1", "tab_open", url=url)
        self.zen.bridge("bridge.forgetSite(arguments[0])", self.other_site)
        text, success, _ = self.zen.call_and_answer("cancel", "tab_open", url=url)
        self.assertIn("localhost", text)
        self.assertFalse(success)
        self.zen.forget(self.other_site)

    def test_button(self):
        self.ask("accept", "click", tab=self.tab, find="Buy now")
        self.assertIn("Nothing pressed", self.zen.ok("page_text", tab=self.tab))
        self.assertIn("PRESSED", self.zen.ok("click", tab=self.tab, find="Buy now")["page"])
        _, success, _ = self.zen.call_and_answer("cancel", "click", tab=self.tab, find="Buy now")
        self.assertFalse(success)


if __name__ == "__main__":
    unittest.main()
