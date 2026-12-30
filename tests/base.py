"""Shared set-up for tests that work on local pages."""
import re
import unittest

from harness import ZenSession, serve_pages


class PageCase(unittest.TestCase):
    page = "form.html"
    prefs = None

    @classmethod
    def setUpClass(cls):
        cls.server = serve_pages()
        port = cls.server.server_address[1]
        cls.site, cls.other_site = f"http://127.0.0.1:{port}", f"http://localhost:{port}"
        cls.zen = ZenSession(allowed=[cls.site], prefs=cls.prefs)

    @classmethod
    def tearDownClass(cls):
        cls.zen.close()
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.opened = self.zen.ok("tab_open", url=f"{self.site}/{self.page}")
        self.tab = self.opened["id"]

    def tearDown(self):
        self.zen.call("tab_close", tabs=[self.tab])

    def outline(self, **options):
        return self.zen.ok("read_page", tab=self.tab, **options)

    def ref(self, text):
        for line in self.outline().splitlines():
            if text in line and (found := re.search(r"\[(d\d+e\d+)\]", line)):
                return found[1]
        self.fail(f"No ref for {text!r} in:\n{self.outline()}")
