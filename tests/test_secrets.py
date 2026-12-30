"""Passwords, codes and card data must never reach Claude."""
import time
import unittest

from base import PageCase

SECRETS = ("hunter2", "987654", "DE00123456789", "banana", "ghp_", "topsecret")


def darkest_boxes(zen, image, tab):
    """The brightest value inside of each area that has to be black."""
    return zen.bridge("""
        const [data, number] = arguments;
        return (async () => {
          const image = new Image();
          image.src = "data:image/jpeg;base64," + data;
          await image.decode();
          const canvas = new OffscreenCanvas(image.width, image.height);
          const context = canvas.getContext("2d");
          context.drawImage(image, 0, 0);
          const global = bridge.tabs.find(number).linkedBrowser.browsingContext.currentWindowGlobal;
          const { boxes, frames } = (await global.getActor("ZenBridgePage").sendQuery("secrets")).value;
          return [...boxes, ...frames].filter(box => box.width > 8 && box.height > 8 && box.y + box.height < image.height)
            .map(({ x, y, width, height }) => Math.max(
              ...context.getImageData(x + 3, y + 3, width - 6, height - 6).data.filter((_, i) => i % 4 < 3)));
        })();
    """, image["data"], tab)


class SecretTests(PageCase):
    page = "login.html"

    def assertClean(self, text):
        for secret in SECRETS:
            self.assertNotIn(secret, str(text))

    def test_nothing_secret_in_any_text(self):
        self.assertClean(self.opened)
        page = self.outline()
        self.assertClean(page)
        self.assertEqual(page.count("secret filled"), 5, page)
        self.assertIn("[hidden key]", page)
        self.assertIn('link "Reset link"', page)
        self.assertClean(self.zen.ok("page_text", tab=self.tab))
        self.assertClean(self.zen.ok("type", tab=self.tab, find="User", text="me"))
        self.assertClean(self.zen.ok("tabs_list"))

    def test_fields_cannot_be_changed(self):
        for find in ("Password", "Shown password", "Security code", "IBAN", "Recovery phrase"):
            for tool, extra in (("type", {"text": "x"}), ("form_input", {"value": "x"})):
                self.assertIn("themselves", self.zen.error(tool, tab=self.tab, find=find, **extra), find)

    def test_keys_do_not_reach_secret_fields(self):
        self.zen.ok("click", tab=self.tab, find="Shown password")
        for keys in ("a", "Backspace", "ctrl+a"):
            self.assertIn("themselves", self.zen.error("key", tab=self.tab, keys=keys))
        self.zen.ok("key", tab=self.tab, keys="Tab")

    def test_clipboard_is_closed(self):
        self.zen.chrome("""
            Cc["@mozilla.org/widget/clipboardhelper;1"].getService(Ci.nsIClipboardHelper).copyString("from-clipboard");
        """)
        self.zen.ok("click", tab=self.tab, find="User")
        for keys in ("ctrl+v", "ctrl+shift+v", "shift+Insert", "ctrl+c", "ctrl+x", "meta+v", "ctrl+Insert"):
            self.assertIn("clipboard", self.zen.error("key", tab=self.tab, keys=keys), keys)
        self.assertNotIn("from-clipboard", self.outline())

    def test_screenshot_is_blacked_out(self):
        image, _ = self.zen.ok("screenshot", tab=self.tab)
        boxes = darkest_boxes(self.zen, image, self.tab)
        self.assertEqual(len(boxes), 6)  # Five fields and the key in the text
        self.assertLess(max(boxes), 40, "a secret is not black")

    def test_user_can_sign_in_without_claude_seeing_the_password(self):
        self.assertEqual(self.zen.ok("click", tab=self.tab, find="Sign in")["title"], "signed in")

    def test_password_repeated_by_the_page(self):
        self.assertClean(self.zen.ok("click", tab=self.tab, find="Repeat it"))
        self.assertIn("You typed [hidden]", self.zen.ok("page_text", tab=self.tab))
        self.assertIn("You typed [hidden]", self.outline())
        self.assertClean(self.zen.ok("wait_for", tab=self.tab, text="You typed"))
        # Looking for a guess must not confirm it.
        self.assertFalse(self.zen.ok("wait_for", tab=self.tab, text="hunter2-secret", seconds=0.2)["met"])
        self.assertIn("Nothing", self.outline(query="hunter2"))

    def test_phrase_over_several_lines(self):
        tab = self.zen.ok("tab_open", url=f"{self.site}/phrase.html")["id"]
        try:
            self.zen.ok("click", tab=tab, find="Later")
            # Without the first line: the port in the address can contain any of the short values.
            texts = [self.zen.ok(tool, tab=tab).split("\n", 1)[1] for tool in ("page_text", "read_page")]
            for word in ("apple", "banana", "cherry", "damson", "elder", "oak", "417"):
                for text in texts:
                    self.assertNotIn(word, text)
                self.assertFalse(self.zen.ok("wait_for", tab=tab, text=word, seconds=0.1)["met"], word)
            self.assertIn("Around it", texts[0])
            self.assertIn("Copyright 2028", self.zen.ok("page_text", tab=tab))
            self.zen.ok("click", tab=tab, find="Show it")
            self.assertIn("You typed [hidden]", self.zen.ok("page_text", tab=tab))
            self.assertIn("Nothing on the page", self.zen.error("click", tab=tab, find="API key"))
            for find in ("Letter", "Seed phrase", "Month"):
                self.assertIn("themselves", self.zen.error("type", tab=tab, find=find, text="x"), find)
            self.assertIn("themselves", self.zen.error("form_input", tab=tab, find="Month", value="01"))
            self.zen.ok("click", tab=tab, find="Seed phrase", count=3)
            for keys in ("Enter", "Delete", "Backspace", "a"):
                self.assertIn("themselves", self.zen.error("key", tab=tab, keys=keys))
            page = self.zen.ok("read_page", tab=tab).split("\n", 1)[1]
            for word in ("inner-secret", "area-secret", "shadow-secret", "07"):
                self.assertNotIn(word, page)
            self.assertIn("Nothing on the page", self.zen.error("click", tab=tab, find="shadow-secret"))
            self.zen.ok("click", tab=tab, find="Title later")
            time.sleep(0.6)
            self.assertNotIn("title-secret", str(self.zen.ok("tabs_list")))
            info = self.zen.ok("click", tab=tab, find="Put it in the title")
            self.assertEqual(info["title"], "[hidden]")
            self.assertNotIn("title-secret", str(self.zen.ok("tabs_list")))
        finally:
            self.zen.ok("tab_close", tabs=[tab])

    def test_password_typed_into_a_component_later(self):
        tab = self.zen.ok("tab_open", url=f"{self.site}/component.html")["id"]
        try:
            self.assertIn("Nothing yet", self.zen.ok("page_text", tab=tab))
            time.sleep(2)
            self.assertIn("You typed [hidden]", self.zen.ok("page_text", tab=tab))
        finally:
            self.zen.ok("tab_close", tabs=[tab])

    def test_password_managers_and_logins_in_addresses(self):
        for url in ("https://vault.bitwarden.com/", "https://my.1password.com/x", "https://pass.proton.me/",
                    "https://passwords.google.com/"):
            self.assertIn("password manager", self.zen.error("tab_open", url=url))
            self.assertIn("password manager", self.zen.error("navigate", tab=self.tab, to=url))
        self.assertIn("password in them", self.zen.error("tab_open", url="http://user:pw@127.0.0.1/"))

    def test_log_holds_no_page_content(self):
        self.outline()
        log = (self.zen.dir / "zen.log").read_text()
        self.assertClean(log)


if __name__ == "__main__":
    unittest.main()
