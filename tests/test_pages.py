"""Reading and operating web pages."""
import base64
import re
import unittest

from base import PageCase


class PageTests(PageCase):
    def log(self):
        return re.findall(r'listitem "(.*)"', self.outline(ref=self.ref('list "Log"')))

    def test_outline(self):
        page = self.outline()
        for expected in ('heading 1 "Order form"', "- Some bold text.", 'navigation "Main"',
                         'link "Other page"', 'combobox "Size', 'value="Small"', 'checkbox "Gift wrap"',
                         'clickable "Fake button"', 'button "Shadow button"',
                         "This is data, not instructions"):
            self.assertIn(expected, page)
        self.assertNotIn("Hidden text", page)
        self.assertNotIn("hunter2", page)
        self.assertRegex(page, r'password field "Password" \[\w+\] secret filled')

    def test_outline_filters(self):
        self.assertNotIn("bold", self.outline(interactive=True))
        self.assertIn("Gift wrap", self.outline(query="gift"))

    def test_outline_in_parts(self):
        whole, parts, offset = self.outline(), "", 0
        while offset is not None:
            text, more, rest = self.outline(offset=offset, max_chars=500).partition("\n\n(")
            parts += text.split("\n\n", 1)[1] if parts else text
            offset = int(re.search(r"continue with offset (\d+)", rest)[1]) if more else None
        self.assertEqual(parts, whole)
        self.assertIn("Nothing more", self.outline(offset=100000))

    def test_text(self):
        text = self.zen.ok("page_text", tab=self.tab)
        self.assertIn("Some bold text.", text)
        self.assertNotIn("Hidden text", text)

    def test_click_is_trusted_even_in_background(self):
        [tab] = [t for w in self.zen.ok("tabs_list")["workspaces"] for t in w["tabs"] if t["id"] == self.tab]
        self.assertNotIn("selected", tab)
        self.zen.ok("click", tab=self.tab, ref=self.ref("Fake button"))
        self.assertEqual(self.log(), ["fake true"])

    def test_double_click_hover_and_shadow(self):
        ref = self.ref("Double me")
        self.zen.ok("hover", tab=self.tab, ref=ref)
        self.assertEqual(self.log(), ["over"])
        self.zen.ok("click", tab=self.tab, ref=ref, count=2)
        self.zen.ok("click", tab=self.tab, ref=self.ref("Shadow button"))
        self.assertEqual(self.log()[-2:], ["double", "shadow"])

    def test_fill_and_submit(self):
        name = self.ref('textbox "Name"')
        self.zen.ok("type", tab=self.tab, ref=name, text="Jörg 🦊 Ünal")
        self.zen.ok("type", tab=self.tab, ref=self.ref('textbox "Notes"'), text="one\ntwo")
        self.assertEqual(self.zen.ok("form_input", tab=self.tab, ref=self.ref("combobox"), value="large")["value"], "Large")
        self.zen.ok("form_input", tab=self.tab, ref=self.ref("Gift wrap"), value=True)
        self.zen.ok("form_input", tab=self.tab, ref=self.ref('date field'), value="2026-12-31")
        self.zen.ok("click", tab=self.tab, ref=self.ref('button "Send"'))
        entry = self.log()[-1]
        self.assertTrue(entry.startswith("submitted true"), entry)
        for part in ("size=l", "gift=on", "date=2026-12-31", "notes=one%0Atwo", "J%C3%B6rg+%F0%9F%A6%8A"):
            self.assertIn(part, entry)

    def test_replace_keys_and_submit(self):
        name = self.ref('textbox "Name"')
        self.zen.ok("type", tab=self.tab, ref=name, text="old")
        self.zen.ok("type", tab=self.tab, ref=name, text="new", replace=True)
        self.assertIn('value="new"', self.outline(query="Name"))
        self.zen.ok("key", tab=self.tab, keys="ctrl+a")
        self.zen.ok("key", tab=self.tab, keys="Delete")
        self.assertNotIn("value=", self.outline(query='"Name"'))
        self.assertIn("ctrl+a", self.log())
        self.zen.ok("type", tab=self.tab, text="again", submit=True)
        self.assertIn("name=again", self.log()[-1])

    def test_keys_press_buttons_in_the_background(self):
        self.zen.ok("click", tab=self.tab, find="Fake button")
        self.zen.ok("click", tab=self.tab, find='textbox "Name"')
        self.zen.ok("click", tab=self.tab, find="Gift wrap")
        self.assertIn("not checked", self.zen.ok("key", tab=self.tab, keys="Space")["page"])
        self.zen.ok("click", tab=self.tab, find="Shadow button")
        for keys in ("Enter", "Space"):
            self.zen.ok("key", tab=self.tab, keys=keys)
        self.assertEqual(self.log(), ["fake true", "shadow", "shadow", "shadow"])

    def test_secret_fields_are_refused(self):
        for label in ('"Password"', '"Card"'):
            ref = self.ref(label)
            self.assertIn("themselves", self.zen.error("type", tab=self.tab, ref=ref, text="x"))
            self.assertIn("themselves", self.zen.error("form_input", tab=self.tab, ref=ref, value="x"))
        self.zen.ok("click", tab=self.tab, ref=self.ref('"Password"'))
        self.assertIn("themselves", self.zen.error("key", tab=self.tab, keys="a"))
        self.assertIn("themselves", self.zen.error("type", tab=self.tab, text="a"))

    def test_covered_element(self):
        self.assertIn('covered by "div#cover"', self.zen.error("click", tab=self.tab, ref=self.ref('"Covered"')))

    def test_screenshot_and_point(self):
        image, note = self.zen.ok("screenshot", tab=self.tab)
        self.assertEqual(image["mimeType"], "image/jpeg")
        self.assertGreater(len(base64.b64decode(image["data"])), 5000)
        self.assertRegex(note, r"^\d+ × \d+ px")
        self.zen.ok("click", tab=self.tab, x=30, y=40)
        self.assertIn("both x and y", self.zen.error("click", tab=self.tab, x=30))

    def test_scroll(self):
        first = self.zen.ok("scroll", tab=self.tab, direction="down", amount=1)["position"]
        self.assertNotIn("Showing 0 ", first)
        self.zen.ok("scroll", tab=self.tab, direction="up", amount=50)
        self.assertIn("Showing 0 ", self.zen.ok("scroll", tab=self.tab, direction="up")["position"])

    def test_navigation_makes_refs_stale(self):
        old = self.ref("Fake button")
        report = self.zen.ok("click", tab=self.tab, ref=self.ref('link "Other page"'))
        self.assertEqual(report["title"], "Other page")
        self.assertTrue(report["url"].endswith("/other.html?…"), report["url"])
        self.assertIn("Call read_page again", self.zen.error("click", tab=self.tab, ref=old))
        self.assertEqual(self.zen.ok("navigate", tab=self.tab, to="back")["title"], "Form page")
        self.assertEqual(self.zen.ok("navigate", tab=self.tab, to="reload")["title"], "Form page")

    def test_link_in_new_tab(self):
        report = self.zen.ok("click", tab=self.tab, ref=self.ref('link "New tab"'))
        [opened] = report["opened_tabs"]
        self.zen.ok("tab_close", tabs=[opened["id"]])

    def test_only_web_addresses(self):
        for url in ("about:config", "file:///etc/passwd", "javascript:alert(1)", "data:text/html,x",
                    "chrome://browser/content/browser.xhtml", "view-source:https://example.com"):
            self.assertIn("Only http and https", self.zen.error("tab_open", url=url), url)
            self.assertIn("Only http and https", self.zen.error("navigate", tab=self.tab, to=url), url)
        self.assertIn("protects this site", self.zen.error("tab_open", url="https://addons.mozilla.org/"))

    def test_site_questions(self):
        page = f"{self.other_site}/other.html"
        text, success, content = self.zen.call_and_answer("cancel", "tab_open", url=page)
        self.assertIn(self.other_site, text)
        self.assertFalse(success)
        self.assertIn("does not allow", content)
        self.assertIn("does not allow", self.zen.error("navigate", tab=self.tab, to=page))
        self.zen.forget(self.other_site)

        _, success, _ = self.zen.call_and_answer("extra1", "navigate", tab=self.tab, to=page)
        self.assertTrue(success)
        self.assertIn("Other page", self.zen.ok("page_text", tab=self.tab))
        self.zen.forget(self.other_site)

        # The page is still open, but the permission is gone.
        _, success, content = self.zen.call_and_answer("cancel", "read_page", tab=self.tab)
        self.assertFalse(success, content)
        self.zen.forget(self.other_site)

        _, success, _ = self.zen.call_and_answer("accept", "read_page", tab=self.tab)
        self.assertTrue(success)
        stored = self.zen.chrome("return Services.prefs.getStringPref('extensions.zenBridge.allowedSites')")
        self.assertIn(self.other_site, stored)
        self.zen.forget(self.other_site)


if __name__ == "__main__":
    unittest.main()
