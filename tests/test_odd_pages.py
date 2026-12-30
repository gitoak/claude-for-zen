"""Pages that are slow, broken, very large, or not HTML at all."""
import time
import unittest

import odd_pages
from harness import ZenSession, wait_for


class OddPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = odd_pages.serve()
        cls.site = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.zen = ZenSession(allowed=[cls.site])

    @classmethod
    def tearDownClass(cls):
        cls.zen.close()
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.start = time.time()

    def open(self, path):
        info = self.zen.ok("tab_open", url=self.site + path)
        self.addCleanup(self.zen.call, "tab_close", tabs=[info["id"]])
        return info["id"], info

    def text(self, tab):
        return self.zen.ok("page_text", tab=tab)

    def assertQuick(self, seconds=5):
        self.assertLess(time.time() - self.start, seconds)

    def test_files_that_zen_can_show(self):
        for path, expected in (("/doc.pdf", "Page 1 of 1\nText inside a PDF"), ("/data.json", "Jane"),
                               ("/note.txt", "second line"), ("/pic.svg", "Vector"), ("/feed.xml", "First entry"),
                               ("/pixel.gif", "(No text.)")):
            with self.subTest(path):
                tab, _ = self.open(path)
                self.assertIn(expected, self.text(tab))
                self.zen.ok("read_page", tab=tab)
                self.zen.ok("screenshot", tab=tab)

    def test_downloads_and_empty_answers(self):
        for path in ("/file.zip", "/empty"):
            _, info = self.open(path)
            self.assertIn("did not open a page", info["no_page"])
        tab, _ = self.open("/links")
        info = self.zen.ok("click", tab=tab, find="Get file")
        self.assertIn("did not open a page", info["no_page"])
        self.assertTrue(info["url"].endswith("/links"))
        self.assertQuick()

    def test_errors_of_the_server(self):
        for path, expected in (("/broken", "Server error"), ("/missing", "Not found"), ("/redirect", "Second page")):
            tab, _ = self.open(path)
            self.assertIn(expected, self.text(tab))

    def test_no_server(self):
        site = "http://127.0.0.1:9"
        self.zen.bridge("bridge.sites.allow?.(arguments[0])", site)
        _, success, info = self.zen.call_and_answer("extra1", "tab_open", url=site)
        self.assertTrue(success)
        self.assertIn("error page", info["failed"])
        self.assertIn("could not be loaded", self.zen.error("page_text", tab=info["id"]))
        self.zen.ok("tab_close", tabs=[info["id"]])

    def test_redirect_to_a_site_without_permission(self):
        tab, info = self.open("/other-site")
        self.assertIn("not allowed this site", info["page"])
        self.assertNotIn("Plain page", str(info))

    def test_dialogs_never_block_claude(self):
        tab, info = self.open("/alert")
        self.assertIn("dialog", info["dialog"])
        self.assertIn("dialog", self.zen.error("page_text", tab=tab))
        _, info = self.open("/login")
        self.assertIn("dialog", info["dialog"])
        tab, _ = self.open("/leave")
        self.zen.ok("type", tab=tab, find="Draft", text="abc")
        self.assertIn("dialog", self.zen.ok("navigate", tab=tab, to=self.site + "/plain")["dialog"])
        self.assertQuick(8)

    def test_slow_pages(self):
        tab, info = self.open("/slow")
        self.assertIn("Slow page", self.text(tab))
        tab, info = self.open("/endless")
        self.assertTrue(info["still_loading"])
        self.assertIn("Endless page", self.text(tab))
        self.assertQuick(8)

    def test_large_and_deep_pages(self):
        tab, info = self.open("/big")
        self.assertIn("more characters", info["page"])
        self.assertIn("Act 29999", self.zen.ok("read_page", tab=tab, query="Act 29999"))
        self.zen.ok("click", tab=tab, find="Act 29999")
        self.assertIn("Row 10582", self.zen.ok("page_text", tab=tab, offset=200000, max_chars=100))
        self.assertQuick(30)  # Usually 8 seconds. Slow computers need more.
        tab, _ = self.open("/deep")
        self.zen.ok("click", tab=tab, find="Deep button")

    def test_page_that_never_rests(self):
        tab, _ = self.open("/churn")
        self.zen.ok("click", tab=tab, find="Press me")
        self.assertEqual(self.zen.ok("navigate", tab=tab, to="reload")["title"], "Odd page")
        self.assertQuick(9)

    def test_new_tabs_stay_in_the_background(self):
        front = self.zen.chrome("return gBrowser.selectedTab.linkedBrowser.browserId")
        tab, _ = self.open("/links")
        for name in ("New tab", "Script tab"):
            info = self.zen.ok("click", tab=tab, find=name)
            [opened] = info["opened_tabs"]
            self.assertNotIn("selected", opened)
            self.assertIn("Second page", self.text(opened["id"]))
        self.assertEqual(self.zen.chrome("return gBrowser.selectedTab.linkedBrowser.browserId"), front)
        self.assertIn("popup", self.zen.ok("click", tab=tab, find="Popup"))
        self.zen.chrome("""
            for (const win of Services.wm.getEnumerator("navigator:browser")) { if (win !== window) win.close(); }
        """)

    def test_unusual_links(self):
        tab, _ = self.open("/links")
        self.assertEqual(self.zen.ok("click", tab=tab, find="Script link")["title"], "js ran")
        self.zen.ok("click", tab=tab, find="Data link")  # Zen itself blocks this.
        self.zen.ok("click", tab=tab, find="Mail")
        self.zen.ok("click", tab=tab, find="Vanish")
        self.assertEqual(self.zen.ok("click", tab=tab, find="Close me"), {"closed": tab, "page": ""})

    def test_view_changes_without_a_new_page(self):
        tab, _ = self.open("/app")
        self.zen.ok("click", tab=tab, find="Next view")
        info = self.zen.ok("wait_for", tab=tab, text="View two", seconds=3)
        self.assertTrue(info["url"].endswith("/app/two"))
        self.assertTrue(self.zen.ok("navigate", tab=tab, to="back")["url"].endswith("/app"))
        self.assertIn("cannot go forward", self.zen.error("navigate", tab=self.open("/plain")[0], to="forward"))

    def test_fields_with_limits(self):
        tab, _ = self.open("/react")
        info = self.zen.ok("type", tab=tab, find="Tracked", text="abcdefgh")
        self.assertIn("saw abcde true", info["page"])
        self.assertIn('value="new@example.com"', self.zen.ok(
            "type", tab=tab, find="Mail", text="new@example.com", replace=True)["page"])
        self.zen.ok("type", tab=tab, find="Count", text="42")
        for name in ("Locked", "Off"):
            self.assertIn("cannot be changed", self.zen.error("type", tab=tab, find=name, text="x"))
            self.assertIn("cannot be changed", self.zen.error("form_input", tab=tab, find=name, value="x"))
        self.assertIn("disabled", self.zen.error("click", tab=tab, find="Not yet"))

    def test_hidden_checkbox_and_scrolling(self):
        tab, _ = self.open("/custom")
        self.assertIn("Agree to news\" [d", self.zen.ok("read_page", tab=tab))
        self.assertIn(" checked", self.zen.ok("click", tab=tab, find="Agree to news")["page"])
        self.assertEqual(self.zen.ok("form_input", tab=tab, find="Agree to news", value=False)["value"], "not checked")
        self.assertIn("found", self.zen.ok("click", tab=tab, find="Far down")["page"])
        self.assertIn("bottom ok", self.zen.ok("click", tab=tab, find="At the bottom")["page"])

    def test_points_with_zoom(self):
        tab, _ = self.open("/zoom")
        for zoom in (1, 1.5, 0.67):
            self.zen.chrome("""
                const [zoom] = arguments;
                const tab = [...gBrowser.tabs].find(entry => entry.linkedBrowser.currentURI.spec.endsWith("/zoom"));
                ZoomManager.setZoomForBrowser(tab.linkedBrowser, zoom);
            """, zoom)
            self.zen.ok("navigate", tab=tab, to="reload")
            image, _ = self.zen.ok("screenshot", tab=tab)
            wide = self.zen.bridge("""
                const [number] = arguments;
                const global = bridge.tabs.find(number).linkedBrowser.browsingContext.currentWindowGlobal;
                return global.getActor("ZenBridgePage").sendQuery("viewport").then(reply => reply.value.width);
            """, tab)
            factor = min(1, 1280 / wide)
            self.zen.ok("click", tab=tab, x=350 * factor, y=120 * factor)
            self.assertIn("hit", self.text(tab), f"zoom {zoom}")


class FrozenPageTests(OddPageTests):
    """In a Zen of its own, because a page that hangs also stops other pages of its site."""

    def test_frozen_page(self):
        tab, _ = self.open("/links")
        self.assertIn("did not answer", self.zen.error("click", tab=tab, find="Freeze"))
        self.assertIn("workspaces", self.zen.ok("tabs_list"))
        self.zen.ok("tab_close", tabs=[tab])


for name in [name for name in dir(OddPageTests) if name.startswith("test_")]:
    setattr(FrozenPageTests, name, None)


if __name__ == "__main__":
    unittest.main()
