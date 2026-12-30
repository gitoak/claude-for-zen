"""Zen's own features: workspaces, folders, essentials, split view, Glance and compact mode."""
import unittest

from base import PageCase
from harness import wait_for


class ZenTests(PageCase):
    page = "other.html"

    def setUp(self):
        self.home = next(w["name"] for w in self.zen.ok("tabs_list")["workspaces"] if w.get("selected"))
        super().setUp()

    def tearDown(self):
        super().tearDown()
        self.zen.ok("workspace_select", workspace=self.home)

    def open(self, count=1, **options):
        return [self.zen.ok("tab_open", url=f"{self.site}/other.html?{i}", **options)["id"] for i in range(count)]

    def space(self, name):
        return next((w for w in self.zen.ok("tabs_list")["workspaces"] if w["name"] == name), None)

    def make_space(self, name, **options):
        self.zen.ok("workspace_create", name=name, **options)
        self.addCleanup(self.zen.call_and_answer, "accept", "workspace_delete", workspace=name)
        return self.space(name)

    def ids(self, items):
        return [item["id"] for item in items if "url" in item]

    def test_workspaces(self):
        space = self.make_space("Work", icon="💼", select=False)
        self.assertEqual(space["icon"], "💼")
        self.assertNotIn("selected", space)
        self.zen.ok("workspace_select", workspace="work")
        self.assertTrue(self.space("Work")["selected"])
        self.zen.ok("workspace_edit", workspace="Work", name="Play", position=1)
        self.assertEqual(self.zen.ok("tabs_list")["workspaces"][0]["name"], "Play")
        self.zen.ok("workspace_edit", workspace="Play", name="Work", icon="🎲")
        self.assertEqual(self.space("Work")["icon"], "🎲")
        self.assertIn("no workspace", self.zen.error("workspace_select", workspace="Nowhere"))

    def test_deleting_a_workspace_needs_the_user(self):
        self.zen.ok("workspace_create", name="Gone")
        self.open(workspace="Gone")
        text, success, content = self.zen.call_and_answer("cancel", "workspace_delete", workspace="Gone")
        self.assertIn("Gone", text)
        self.assertFalse(success)
        self.assertIsNotNone(self.space("Gone"))
        _, success, content = self.zen.call_and_answer("accept", "workspace_delete", workspace="Gone")
        self.assertTrue(success, content)
        self.assertIsNone(self.space("Gone"))
        self.assertIn("last workspace", self.zen.error("workspace_delete", workspace=self.home))

    def test_tabs_move_between_workspaces(self):
        self.make_space("Other", select=False)
        self.zen.ok("tabs_move", tabs=[self.tab], workspace="Other")
        self.assertIn(self.tab, self.ids(self.space("Other")["tabs"]))
        # Pages in another workspace can still be used.
        self.assertIn("Back to the form", self.zen.ok("page_text", tab=self.tab))
        self.zen.ok("click", tab=self.tab, find="Back to the form")
        self.zen.ok("tabs_move", tabs=[self.tab], workspace=self.home)

    def test_nested_folders(self):
        a, b = self.open(2)
        self.zen.ok("folder_create", name="Outer", tabs=[a])
        inner = self.zen.ok("folder_create", name="Inner", parent="Outer", tabs=[b])["folder"]
        self.assertEqual(inner["parent"], "Outer")
        [outer] = [item for item in self.space(self.home)["pinned"] if item.get("folder") == "Outer"]
        self.assertIn(a, self.ids(outer["items"]))
        [nested] = [item for item in outer["items"] if "folder" in item]
        self.assertEqual((nested["folder"], self.ids(nested["items"])), ("Inner", [b]))

        self.zen.ok("folder_edit", folder="Inner", name="Deep", collapsed=True)
        self.assertIn("into itself", self.zen.error("folder_edit", folder="Outer", parent="Deep"))
        moved = self.zen.ok("folder_edit", folder="Deep", parent="none")["folder"]
        self.assertNotIn("parent", moved)
        self.assertEqual(self.zen.ok("folder_edit", folder="Deep", parent="Outer")["folder"]["parent"], "Outer")
        self.assertIn("other folders", self.zen.error("folder_delete", folder="Outer"))

        self.assertEqual(self.zen.ok("folder_delete", folder="Deep")["tabs"], "kept")
        # Zen takes a moment to remove it. Until then it must not get in the way.
        self.assertIn("no folder", self.zen.error("folder_edit", folder=inner["id"], parent="none"))
        self.assertNotIn("Deep", str(self.zen.ok("tabs_list")))
        self.assertIn("Outer", str(self.zen.ok("tabs_list")))
        text, success, content = self.zen.call_and_answer("accept", "folder_delete", folder="Outer", close_tabs=True)
        self.assertIn("Outer", text)
        self.assertTrue(success, content)
        self.assertIn("no tab", self.zen.error("page_text", tab=a))
        self.zen.call("tab_close", tabs=[b])

    def test_folder_depth_and_other_workspace(self):
        self.make_space("Folders", select=False)
        parent = {}
        for level in range(1, 6):
            self.zen.ok("folder_create", name=f"L{level}", workspace="Folders") if not parent else \
                self.zen.ok("folder_create", name=f"L{level}", **parent)
            parent = {"parent": f"L{level}"}
        self.assertIn("too deep", self.zen.error("folder_create", name="L6", parent="L5"))
        self.zen.ok("folder_edit", folder="L1", workspace=self.home)
        self.assertIn("L5", str(self.space(self.home)["pinned"]))
        self.assertNotIn("L5", str(self.space("Folders")))
        self.zen.ok("tabs_move", tabs=[self.tab], folder="L5")
        self.assertIn(str(self.tab), str(self.space(self.home)["pinned"]))
        self.zen.ok("folder_edit", folder="L1", workspace="Folders")

    def test_essentials_and_pinned(self):
        self.zen.ok("tabs_move", tabs=[self.tab], essentials=True)
        self.assertIn(self.tab, self.ids(self.zen.ok("tabs_list")["essentials"]))
        self.assertIn("cannot be split", self.zen.error("split_view", tabs=[self.tab, *self.open()]))
        self.zen.ok("tabs_move", tabs=[self.tab], pinned=True)
        self.assertIn(self.tab, self.ids(self.space(self.home)["pinned"]))
        self.zen.ok("tabs_move", tabs=[self.tab], pinned=False)
        self.assertIn(self.tab, self.ids(self.space(self.home)["tabs"]))
        self.assertIn("exactly one", self.zen.error("tabs_move", tabs=[self.tab], pinned=True, essentials=True))

    def test_split_view(self):
        tabs = [self.tab, *self.open(2)]
        for layout in ("grid", "columns", "rows"):
            self.zen.ok("split_view", tabs=tabs, layout=layout)
            [split] = [item for item in self.space(self.home)["tabs"] if "split_view" in item]
            self.assertEqual(sorted(self.ids(split["split_view"])), sorted(tabs))
            self.zen.ok("split_view", tabs=[tabs[0]], layout="none")
            self.assertNotIn("split_view", str(self.space(self.home)))
        self.assertIn("2 to 4", self.zen.error("split_view", tabs=[self.tab]))
        self.zen.ok("tab_close", tabs=tabs[1:])

    def test_split_view_in_one_chain(self):
        page = {"do": "tab_open", "url": f"{self.site}/other.html"}
        result = self.zen.ok("run_steps", steps=[
            {"do": "workspace_create", "name": "Chain"}, page, page,
            {"do": "folder_create", "name": "Papers"},
            {"do": "split_view", "tabs": ["$2", "$3"]},
            {"do": "split_view", "tabs": ["$2"], "layout": "none"},
            {"do": "tabs_move", "tabs": ["$2"], "folder": "$4"}])
        self.assertNotIn("FAILED", result)
        self.assertIn("Papers", str(self.space("Chain")["pinned"]))
        self.zen.call_and_answer("accept", "workspace_delete", workspace="Chain")

    def test_glance(self):
        self.zen.ok("tab_select", tab=self.tab)
        glance = self.zen.ok("glance", action="open", url=f"{self.site}/form.html")
        self.assertTrue(glance["glance"])
        self.assertIn("Order form", self.zen.ok("page_text", tab=glance["id"]))
        self.assertIn("already open", self.zen.error("glance", action="open", url=self.site))
        self.zen.ok("glance", action="close")
        self.assertIn("not open", self.zen.error("glance", action="close"))
        glance = self.zen.ok("glance", action="open", url=f"{self.site}/form.html")
        self.zen.ok("glance", action="expand")
        self.assertIn("Order form", self.zen.ok("page_text", tab=glance["id"]))
        self.zen.ok("tab_close", tabs=[glance["id"]])

    def test_compact_mode(self):
        for enabled in (True, False):
            self.zen.ok("compact_mode", enabled=enabled)
            self.assertEqual(self.zen.ok("tabs_list")["compact_mode"], enabled)


class PrivacyTests(PageCase):
    page = "other.html"

    def foreign_tab(self, script="gBrowser.addTrustedTab(arguments[0])"):
        """A tab that Claude did not open."""
        before = str(self.zen.ok("tabs_list"))
        self.zen.chrome(script, f"{self.site}/form.html?private=1")
        return before

    def test_closing_a_tab_of_the_user(self):
        self.foreign_tab()
        self.assertNotIn("private=1", str(self.zen.ok("tabs_list")))
        wait_for(lambda: "Form page" in str(self.zen.ok("tabs_list")), 10, "the page")
        tabs = [t for w in self.zen.ok("tabs_list")["workspaces"] for t in w["tabs"]]
        [mine] = [t["id"] for t in tabs if not t.get("opened_by_claude") and "form.html" in t["url"]]
        self.assertNotIn("private=1", str(tabs))
        text, success, content = self.zen.call_and_answer("cancel", "tab_close", tabs=[mine, self.tab])
        self.assertIn("Form page", text)
        self.assertFalse(success)
        self.zen.ok("page_text", tab=mine)
        _, success, _ = self.zen.call_and_answer("accept", "tab_close", tabs=[mine])
        self.assertTrue(success)
        self.assertIn("no tab", self.zen.error("page_text", tab=mine))

    def test_locked_workspace(self):
        self.zen.ok("workspace_create", name="Safe", select=False)
        [tab] = [self.zen.ok("tab_open", url=f"{self.site}/form.html", workspace="Safe")["id"]]
        self.zen.chrome("""
            const space = gZenWorkspaces.getWorkspaces().find(entry => entry.name === "Safe");
            window.realIsLocked = gZenWorkspaces.isSpaceLocked;
            gZenWorkspaces.isSpaceLocked = id => id === space.uuid;
        """)
        try:
            listing = str(self.zen.ok("tabs_list"))
            self.assertIn("'locked': True", listing)
            self.assertNotIn("Form page", listing)
            self.assertIn("no tab", self.zen.error("page_text", tab=tab))
            self.assertIn("locked", self.zen.error("workspace_select", workspace="Safe"))
            self.assertIn("locked", self.zen.error("workspace_delete", workspace="Safe"))
            self.assertIn("locked", self.zen.error("tab_open", url=self.site, workspace="Safe"))
        finally:
            self.zen.chrome("delete gZenWorkspaces.isSpaceLocked")

    def test_private_window(self):
        listing = self.foreign_tab("""
            return new Promise(resolve => {
              const win = OpenBrowserWindow({ private: true });
              win.addEventListener("load", () => {
                win.gBrowser.addTrustedTab(arguments[0]);
                win.setTimeout(() => resolve(true), 800);
              }, { once: true });
            });
        """)
        try:
            self.assertEqual(str(self.zen.ok("tabs_list")).count("form.html"), listing.count("form.html"))
        finally:
            self.zen.chrome("""
                for (const win of Services.wm.getEnumerator("navigator:browser")) {
                  if (win !== window && win.gPrivateBrowsingUI?.privateWindow !== false) win.close();
                }
            """)

    def test_containers(self):
        self.zen.chrome("""
            ChromeUtils.importESModule("moz-src:///toolkit/components/contextualidentity/ContextualIdentityService.sys.mjs")
              .ContextualIdentityService.create("Testbox", "circle", "blue");
        """)
        self.assertIn("Testbox", self.zen.ok("tabs_list")["containers"])
        tab = self.zen.ok("tab_open", url=f"{self.site}/other.html", container="testbox")
        self.assertEqual(tab["container"], "Testbox")
        self.assertIn("no container", self.zen.error("tab_open", url=self.site, container="nope"))
        self.zen.ok("tab_close", tabs=[tab["id"]])


if __name__ == "__main__":
    unittest.main()
