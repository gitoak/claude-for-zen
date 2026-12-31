"""Zen's own features: workspaces, folders, essentials, split view, Glance and compact mode."""
import time
import unittest

from base import PageCase
from harness import at_once, wait_for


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

    def test_deleting_only_what_the_user_was_told(self):
        """Other tabs can come in while Zen asks. A late yes does not count for them either."""
        self.zen.ok("workspace_create", name="Full", select=False)
        folder = self.zen.ok("folder_create", name="Full folder", workspace="Full")["folder"]["id"]
        first = self.zen.ok("tab_open", url=f"{self.site}/form.html", workspace="Full")["id"]
        self.zen.ok("tabs_move", tabs=[first], folder=folder)
        come_in = f"""
            const add = () => {{
              const folder = gZenWorkspaces.allTabGroups.find(group => group.id === "{folder}");
              const tab = gBrowser.addTrustedTab("{self.site}/other.html");
              gZenWorkspaces.moveTabToWorkspace(tab, folder.getAttribute("zen-workspace-id"));
              gBrowser.pinTab(tab);
              folder.addTabs([tab]);
            }};
        """
        for count, tool, params in ((1, "workspace_delete", {"workspace": "Full"}), (3, "folder_delete", {"folder": folder, "close_tabs": True})):
            with self.subTest(tool):
                self.zen.answer_next("accept", delay=1)
                self.zen.bridge(f"{come_in} setTimeout(add, 700)")
                self.assertIn("More tabs have come in", self.zen.error(tool, **params))
                self.assertIn(f"({count})", self.zen.chrome("return testAnswered"))
                self.assertIn("no answer yet", self.zen.error_and_late_yes(tool, **params))
                self.zen.bridge(f"{come_in} add()")
                text, success, _ = self.zen.call_and_answer("cancel", tool, **params)
                self.assertFalse(success)
                self.assertIn(f"({count + 2})", text)
        self.assertIn("Full folder", str(self.zen.ok("tabs_list")))
        _, success, message = self.zen.call_and_answer("accept", "workspace_delete", workspace="Full")
        self.assertTrue(success, message)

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

    def test_folders_deleted_one_after_the_other(self):
        """Zen removes a folder with an animation, so the inner one is still there when the outer one is to go."""
        outer = self.zen.ok("folder_create", name="Outer", tabs=[self.tab])["folder"]["id"]
        inner = self.zen.ok("folder_create", name="Inner", parent=outer)["folder"]["id"]
        for folder in (inner, outer):
            self.assertEqual(self.zen.ok("folder_delete", folder=folder)["tabs"], "kept")
        self.assertNotIn("Outer", str(self.zen.ok("tabs_list")))
        self.assertIn(self.tab, self.ids(self.space(self.home)["pinned"]))

    def test_something_in_front_that_never_ends(self):
        """The next one only waits for a while."""
        self.zen.bridge("ChromeUtils.importESModule(`resource://${host}/Front.sys.mjs`).inTurn(() => new Promise(() => {}))")
        self.zen.ok("tab_select", tab=self.tab)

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

    def test_tabs_leave_their_split_view(self):
        """Zen does not notice that by itself, and would go on with a view that has lost a tab."""
        [first, second, third] = self.open(3)
        self.make_space("Other", select=False)
        folder = self.zen.ok("folder_create", name="Reading")["folder"]["id"]
        views = "return gZenViewSplitter._data.map(group => group.tabs.map(tab => tab.group?.hasAttribute('split-view-group') && bridge.tabs.numberOf(tab)))"
        for tool, target in (("tabs_move", {"folder": folder}), ("tabs_move", {"pinned": False}), ("tabs_move", {"workspace": "Other"}),
                             ("tabs_move", {"essentials": True}), ("folder_create", {"name": "New"})):
            with self.subTest(tool=tool, target=target):
                self.zen.ok("tabs_move", tabs=[first], workspace=self.home)
                self.zen.ok("tabs_move", tabs=[first], pinned=False)
                self.zen.ok("split_view", tabs=[first, second])
                self.assertEqual(self.zen.bridge(views), [[first, second]])
                self.zen.ok(tool, tabs=[first], **target)
                self.assertEqual(self.zen.bridge(views), [])
                self.assertIn(second, self.ids(self.space(self.home)["tabs"]), "The other one was moved, too.")
        self.zen.ok("split_view", tabs=[second, third])
        self.zen.ok("split_view", tabs=[third, self.tab])  # Exactly these two, and nothing else.
        self.assertEqual(self.zen.bridge(views), [[third, self.tab]])
        self.zen.ok("tab_close", tabs=[first, second, third])
        self.zen.ok("folder_delete", folder="New")
        self.zen.ok("folder_delete", folder=folder)

    def test_split_view_of_pinned_tabs(self):
        """Zen shows a copy of the pinned one, which stays where it is."""
        [pinned, other] = self.open(2)
        self.zen.ok("tabs_move", tabs=[pinned], pinned=True)
        shown = self.zen.ok("split_view", tabs=[pinned, other])["split_view"]
        [copy] = [tab for tab in shown if tab != other]
        self.assertNotEqual(copy, pinned)
        self.assertIn(pinned, self.ids(self.space(self.home)["pinned"]))
        self.assertIn("Back to the form", self.zen.ok("page_text", tab=copy))
        self.zen.ok("tab_close", tabs=[copy, pinned, other])  # Without a question, because Claude has opened all of them.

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


class GlanceTests(PageCase):
    """Zen keeps a page in Glance and the one behind it as a pair, and gets stuck if that is torn apart."""

    page = "other.html"

    def setUp(self):
        super().setUp()
        self.home = next(w["name"] for w in self.zen.ok("tabs_list")["workspaces"] if w.get("selected"))
        self.zen.ok("workspace_create", name="Single", select=False)  # It only has the empty tab that every workspace has.

    def tearDown(self):
        self.zen.ok("workspace_select", workspace=self.home)
        super().tearDown()
        self.zen.call_and_answer("accept", "workspace_delete", workspace="Single")

    def glance_over(self, tab):
        self.zen.ok("tab_select", tab=tab)
        return self.zen.ok("glance", action="open", url=f"{self.site}/form.html")["id"]

    def assertWorks(self):
        glance = self.glance_over(self.tab)
        self.zen.ok("glance", action="close")
        self.assertIn("no tab", self.zen.error("page_text", tab=glance))

    def pages(self):
        return self.zen.chrome("return gBrowser.tabpanels.querySelectorAll('browser').length")

    def look(self, tab):
        """Zen dims the page behind, and nobody can click there."""
        return self.zen.bridge("""
            const box = bridge.tabs.find(arguments[0]).linkedBrowser.closest(".browserSidebarContainer");
            return { opacity: getComputedStyle(box).display === "none" ? "hidden" : getComputedStyle(box).opacity, inert: !!box.inert };
        """, tab)

    def test_closing_the_pair(self):
        before = self.pages()
        for in_front in ("glance", "tab", "workspace"):
            for closed in ("glance", "behind", "both"):
                with self.subTest(in_front=in_front, closed=closed):
                    behind = self.zen.ok("tab_open", url=f"{self.site}/fields.html")["id"]
                    glance = self.glance_over(behind)
                    if in_front == "tab":
                        self.zen.ok("tab_select", tab=self.tab)
                    elif in_front == "workspace":
                        self.zen.ok("workspace_select", workspace="Single")
                    tabs = {"glance": [glance], "behind": [behind], "both": [behind, glance]}[closed]
                    gone = [glance] if closed == "glance" else [glance, behind]
                    self.assertEqual(self.zen.ok("tab_close", tabs=tabs)["closed"], gone)
                    if closed == "glance":
                        self.zen.ok("tab_select", tab=behind)
                        self.assertEqual(self.look(behind), {"opacity": "1", "inert": False})
                        self.zen.ok("tab_close", tabs=[behind])
                    self.assertEqual(self.pages(), before, "A page that nobody sees is still there.")
        self.assertWorks()

    def test_deleting_what_is_around_it(self):
        folder = self.zen.ok("folder_create", name="Reading")["folder"]["id"]
        self.zen.ok("workspace_create", name="Reading", select=False)
        for target, tool, params in (({"folder": folder}, "folder_delete", {"folder": folder, "close_tabs": True}),
                                     ({"workspace": "Reading"}, "workspace_delete", {"workspace": "Reading"})):
            behind = self.zen.ok("tab_open", url=f"{self.site}/fields.html")["id"]
            self.zen.ok("tabs_move", tabs=[behind], **target)
            glance = self.glance_over(behind)
            self.zen.ok("workspace_select", workspace="Single")
            _, success, message = self.zen.call_and_answer("accept", tool, **params)
            self.assertTrue(success, message)
            self.assertIn("no tab", self.zen.error("page_text", tab=glance))
            self.assertWorks()

    def test_user_opens_it_while_the_workspace_goes(self):
        behind = self.zen.ok("tab_open", url=f"{self.site}/fields.html")["id"]
        self.zen.ok("workspace_create", name="Reading")
        self.zen.ok("tabs_move", tabs=[behind], workspace="Reading")
        self.zen.ok("tab_select", tab=behind)
        self.zen.chrome("""
            const { changeWorkspaceWithID } = Object.getPrototypeOf(gZenWorkspaces);
            const [url] = arguments;
            gZenWorkspaces.changeWorkspaceWithID = async function (...values) {
              delete gZenWorkspaces.changeWorkspaceWithID;
              await gZenGlanceManager.openGlance({
                url, clientX: 50, clientY: 50, width: 10, height: 10, triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal(),
              });
              return changeWorkspaceWithID.apply(this, values);
            };
        """, f"{self.site}/form.html")
        self.addCleanup(self.zen.chrome, "delete gZenWorkspaces.changeWorkspaceWithID")
        _, success, message = self.zen.call_and_answer("accept", "workspace_delete", workspace="Reading")
        self.assertFalse(success)
        self.assertIn("More tabs have come in", message)
        self.assertEqual(self.zen.chrome("return gZenWorkspaces.allStoredTabs.filter(tab => tab.hasAttribute('zen-glance-tab')).length"), 1)
        _, success, message = self.zen.call_and_answer("accept", "workspace_delete", workspace="Reading")
        self.assertTrue(success, message)
        self.assertWorks()

    def test_two_at_once(self):
        """Zen itself only knows the page that it has shown last, and would hide that one, whichever is to be closed."""
        for last in ("in front", "in the background", "closed"):
            with self.subTest(last=last):
                other = self.zen.ok("tab_open", url=f"{self.site}/fields.html")["id"]
                first, second = self.glance_over(other), self.glance_over(self.tab)
                if last == "in the background":
                    self.zen.ok("workspace_select", workspace="Single")
                elif last == "closed":
                    self.zen.ok("tab_close", tabs=[second])
                self.assertEqual(self.zen.ok("tab_close", tabs=[first])["closed"], [first])
                self.assertEqual(self.look(other), {"opacity": "1", "inert": False})
                if last != "closed":
                    self.zen.ok("tab_select", tab=second)
                    self.assertEqual(self.look(second), {"opacity": "1", "inert": False})
                    self.assertTrue(self.look(self.tab)["inert"])
                    self.zen.ok("glance", action="close")
                self.zen.ok("tab_close", tabs=[other])
                self.assertWorks()

    def test_going_to_the_page_behind(self):
        """Zen then shows Glance over it."""
        other = self.zen.ok("tab_open", url=f"{self.site}/fields.html")["id"]
        glance = self.glance_over(self.tab)
        for before in (glance, other):
            self.zen.ok("tab_select", tab=before)
            self.zen.ok("tab_select", tab=self.tab)
            self.assertTrue(self.zen.ok("tab_select", tab=glance)["selected"])
        self.zen.ok("tab_close", tabs=[other])

    def test_moving_only_the_page_in_front(self):
        glance = self.glance_over(self.tab)
        other = self.zen.ok("tab_open", url=f"{self.site}/fields.html")["id"]
        self.addCleanup(self.zen.call, "tab_close", tabs=[other])
        for tool, params in (("tabs_move", {"tabs": [glance], "workspace": "Single"}), ("tabs_move", {"tabs": [glance], "pinned": True}),
                             ("split_view", {"tabs": [glance, other]}), ("folder_create", {"name": "New", "tabs": [glance]})):
            self.assertIn("lies in Glance", self.zen.error(tool, **params))
        self.assertNotIn("'New'", str(self.zen.ok("tabs_list")))
        self.zen.ok("tabs_move", tabs=[self.tab], workspace="Single")  # The page behind takes it along.
        [space] = [w for w in self.zen.ok("tabs_list")["workspaces"] if w["name"] == "Single"]
        self.assertLessEqual({self.tab, glance}, {tab["id"] for tab in space["tabs"]})
        self.zen.ok("tab_select", tab=glance)
        self.zen.ok("glance", action="expand")
        self.zen.ok("tabs_move", tabs=[glance], workspace=self.home)
        self.zen.ok("tab_close", tabs=[glance])

    def test_user_goes_to_another_tab_meanwhile(self):
        """Zen then never finishes. The page waits over the one behind it."""
        other = self.zen.ok("tab_open", url=f"{self.site}/fields.html")["id"]
        self.zen.ok("tab_select", tab=self.tab)
        leave = "const tab = bridge.tabs.find(arguments[0]); setTimeout(() => { gBrowser.selectedTab = tab; }, 250)"
        start = time.time()
        glance, _ = at_once(
            lambda: self.zen.ok("glance", action="open", url=f"{self.site}/form.html"),
            lambda: self.zen.bridge(leave, other),
        )
        self.assertLess(time.time() - start, 4)
        self.assertTrue(glance["glance"] and glance["opened_by_claude"] and "selected" not in glance, glance)
        self.assertIn("Order form", self.zen.ok("page_text", tab=glance["id"]))
        self.zen.ok("tab_close", tabs=[other, self.tab])
        self.assertIn("no tab", self.zen.error("page_text", tab=glance["id"]))

    def test_user_stays_on_the_page_in_front(self):
        """As if the page had asked whether to leave it, and the user had said no."""
        glance = self.glance_over(self.tab)
        browser = "[...gBrowser.tabs].find(tab => tab.hasAttribute('zen-glance-tab')).linkedBrowser"
        self.zen.chrome(f"window.testAsked = 0; {browser}.permitUnload = () => ({{ permitUnload: !++window.testAsked }})")
        self.assertIn(f"Still open: {glance}, {self.tab}", self.zen.error("tab_close", tabs=[self.tab]))
        self.assertEqual(self.zen.chrome("return window.testAsked"), 1)
        self.assertIn("still open", self.zen.error("glance", action="close"))
        self.zen.chrome(f"delete {browser}.permitUnload")
        self.zen.ok("glance", action="close")

    def test_zen_never_comes_back(self):
        """A page that crashes during an animation is enough for that."""
        self.zen.ok("tab_select", tab=self.tab)
        self.zen.chrome("gZenGlanceManager.openGlance = () => new Promise(() => {})")
        try:
            self.assertIn("has not finished", self.zen.error("glance", action="open", url=f"{self.site}/form.html"))
        finally:
            self.zen.chrome("delete gZenGlanceManager.openGlance")
        self.assertWorks()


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
