"""Pages that are slow, broken, very large, or not HTML at all."""
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

import odd_pages
from harness import ZenSession, at_once, wait_for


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

    def test_viewer_that_starts_late(self):
        tab, _ = self.open("/doc.pdf")
        self.assertIn("Text inside a PDF", self.text(tab))
        self.zen.in_page(tab, """window => {
            const page = window.wrappedJSObject, viewer = page.PDFViewerApplication;
            page.PDFViewerApplication = undefined;
            window.setTimeout(() => { page.PDFViewerApplication = viewer; }, 1000);
        }""")
        self.assertIn("Text inside a PDF", self.text(tab))

    def test_drawings(self):
        """What is drawn can have the names of fields and links, but be none."""
        tab, _ = self.open("/svg-link")
        page = self.zen.ok("read_page", tab=tab)
        self.assertIn('link "Drawn link"', page)
        self.assertNotRegex(page, '- (combobox|textbox|button|link "No)')

    def test_strict_xml(self):
        """There, the names of elements are written in small letters."""
        tab, _ = self.open("/strict")
        page = self.zen.ok("read_page", tab=tab)
        for expected in ('heading 1 "Strict page"', 'textbox "Name"', 'combobox "Pick"', 'checkbox "Box"', 'button "Go"', 'link "Go on"'):
            self.assertIn(expected, page)
        self.assertRegex(page, r'password field "Word" \[\w+\] secret filled')
        self.assertIn("one\ntwo", self.text(tab))
        self.zen.ok("type", tab=tab, find="Name", text="Jane")
        self.zen.ok("form_input", tab=tab, find="Pick", value="Two")
        self.assertIn("pressed by Jane", self.zen.ok("click", tab=tab, find='button "Go"')["page"])
        _, success, _ = self.zen.call_and_answer("cancel", "click", tab=tab, find="Delete account")
        self.assertFalse(success)
        self.assertNotIn("hunter2", page + self.text(tab))
        self.assertTrue(self.zen.ok("click", tab=tab, find="Go on")["url"].endswith("/second"))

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

    def test_pages_that_arrive_in_parts(self):
        links, _ = self.open("/links")
        self.assertNotIn("opened_tabs", self.zen.ok("click", tab=links, find="Open and close"))
        for tool in ("page_text", "read_page"):
            [opened] = self.zen.ok("click", tab=links, find="In parts")["opened_tabs"]
            self.addCleanup(self.zen.call, "tab_close", tabs=[opened["id"]])
            self.assertTrue(opened["url"].endswith("/parts") or opened["url"] == "about:blank", opened)
            self.assertTrue(opened["still_loading"], opened)
            self.assertIn("The rest", self.zen.ok(tool, tab=opened["id"]))
        self.assertQuick()

    def test_tabs_that_get_their_address_later(self):
        links, _ = self.open("/links")
        [opened] = self.zen.ok("click", tab=links, find="Address later")["opened_tabs"]
        self.addCleanup(self.zen.call, "tab_close", tabs=[opened["id"]])
        self.assertTrue(opened["url"].endswith("/second"), opened)
        self.assertIn("Second page", self.text(opened["id"]))
        [empty] = self.zen.ok("click", tab=links, find="Empty tab")["opened_tabs"]
        self.addCleanup(self.zen.call, "tab_close", tabs=[empty["id"]])
        self.assertIn("only http", self.zen.error("page_text", tab=empty["id"]))
        self.assertQuick(8)

    def test_page_that_the_user_closes_meanwhile(self):
        """The page that opened it stays, and with it the process that both share."""
        links, _ = self.open("/links")
        for name, tool, params, expected in (("Script tab", "wait_for", {"text": "Not there", "seconds": 5}, "There is no tab"),
                                             ("Restless tab", "click", {"find": "Press me"}, "'closed'")):
            tab = self.zen.ok("click", tab=links, find=name)["opened_tabs"][0]["id"]
            [_, message], _ = at_once(
                lambda: self.zen.call(tool, tab=tab, **params),
                lambda: time.sleep(0.4) or self.zen.bridge("gBrowser.removeTab(bridge.tabs.find(arguments[0]))", tab),
            )
            self.assertIn(expected, str(message))
        time.sleep(0.8)  # Until everything that was still waiting in the pages has run.
        self.assertEqual(self.zen.own_errors(), [])
        self.assertQuick(8)

    def test_crash_while_loading(self):
        """Only the message about a crash is sent here. Zen then drops the page, and nothing tells that the load has ended."""
        tab, _ = self.open("/slow")
        with ThreadPoolExecutor() as pool:
            call = pool.submit(self.zen.ok, "navigate", tab=tab, to="reload")
            time.sleep(0.7)
            self.zen.bridge("""
                const event = new FrameCrashedEvent("oop-browser-crashed", { bubbles: true, isTopFrame: true });
                bridge.tabs.find(arguments[0]).linkedBrowser.dispatchEvent(event);
            """, tab)
            self.assertTrue(call.result()["url"].endswith("/slow"), call.result())
        self.assertIn("Slow page", self.text(tab))
        self.assertQuick(12)

    def test_page_that_never_ends(self):
        tab, info = self.open("/stream")
        self.assertTrue(info["still_loading"])
        self.assertQuick(9)
        self.start = time.time()
        self.assertIn("Line 3", self.text(tab))
        self.assertEqual(self.zen.ok("click", tab=tab, find="Press me")["title"], "pressed")
        self.assertQuick(4)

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
        self.assertIn("old link ok", self.zen.ok("click", tab=tab, find='clickable "Without address"')["page"])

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
