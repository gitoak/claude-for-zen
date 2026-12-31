"""What is in front in Zen's window: when tabs move or close, and while the user has a question to answer."""
import time
import unittest

from base import PageCase
from harness import at_once

IN_TURN = "ChromeUtils.importESModule(`resource://${host}/Front.sys.mjs`).inTurn"
STATE = """
    const tab = gBrowser.selectedTab;
    const space = tab.getAttribute("zen-workspace-id");
    return {
      tab: bridge.tabs.numberOf(tab),
      open: tab.isConnected && !!tab.linkedBrowser,
      shown: gBrowser.tabpanels.selectedPanel === tab.linkedBrowser?.closest(".browserSidebarContainer"),
      space: gZenWorkspaces.getActiveWorkspace().name,
      fits: !space || space === gZenWorkspaces.activeWorkspace,
      asking: document.documentElement.hasAttribute("window-modal-open"),
    };
"""


class FrontCase(PageCase):
    page = "other.html"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.home = next(w["name"] for w in cls.zen.ok("tabs_list")["workspaces"] if w.get("selected"))
        cls.zen.ok("workspace_create", name="Other", select=False)
        cls.zen.ok("workspace_create", name="Kept", select=False)
        cls.zen.ok("folder_create", name="There", workspace="Other")

    def setUp(self):
        super().setUp()
        self.agent = self.zen.another_agent()

    def tearDown(self):
        self.agent.close()
        self.zen.ok("workspace_select", workspace=self.home)
        super().tearDown()

    def open(self, **options):
        tab = self.zen.ok("tab_open", url=f"{self.site}/fields.html", **options)["id"]
        self.addCleanup(self.zen.call, "tab_close", tabs=[tab])
        return tab

    def assertInFront(self, tab, space=None):
        """The tab is in front, its page is what the user sees, and its workspace is the one beside it."""
        state = self.zen.bridge(STATE)
        self.assertEqual(state, {"tab": tab, "open": True, "shown": True, "space": space or self.home, "fits": True, "asking": False})

    def while_asking(self, *calls, seconds=1.2):
        """Runs these while the user has a question of another agent to answer. They say no after a while."""
        self.zen.answer_next("cancel", delay=seconds)
        refused, *results = at_once(
            lambda: self.agent.error("workspace_delete", workspace="Kept"),
            *(lambda call=call: time.sleep(0.6) or call() for call in calls),
        )
        self.assertIn("refused", refused)
        return results


class MovingTests(FrontCase):
    def test_zen_goes_along_with_the_tab_in_front(self):
        """Otherwise the user sees a page of one workspace beside the tabs of another."""
        self.zen.ok("folder_create", name="Here")
        last = self.open(workspace="Other")
        self.zen.ok("tab_select", tab=last)
        for tool, params in (("tabs_move", {"tabs": [self.tab], "workspace": "Other"}), ("tabs_move", {"tabs": [self.tab], "folder": "There"}),
                             ("folder_create", {"name": "New", "workspace": "Other", "tabs": [self.tab]}), ("folder_edit", {"folder": "Here", "workspace": "Other"})):
            with self.subTest(tool=tool, params=params):
                self.zen.ok("workspace_select", workspace=self.home)
                self.zen.ok("tabs_move", tabs=[self.tab], **({"folder": "Here"} if tool == "folder_edit" else {"workspace": self.home}))
                self.zen.ok("tab_select", tab=self.tab)
                self.assertInFront(self.tab)
                self.zen.ok(tool, **params)
                self.assertInFront(self.tab, "Other")
                self.zen.ok("tab_select", tab=last)

    def test_zen_refuses(self):
        """For example while the user prints a page."""
        self.zen.ok("tab_select", tab=self.tab)
        other = self.open()
        self.zen.chrome("gNavToolbox.collapsed = true")
        try:
            self.assertIn("did not bring this tab to the front", self.zen.error("tab_select", tab=other))
        finally:
            self.zen.chrome("gNavToolbox.collapsed = false")
        self.zen.ok("tab_select", tab=other)
        self.assertInFront(other)

    def test_zen_stays_if_other_tabs_move(self):
        self.zen.ok("tab_select", tab=self.tab)
        self.zen.ok("tabs_move", tabs=[self.open()], workspace="Other")
        self.assertInFront(self.tab)
        self.zen.ok("workspace_create", name="Bare")  # Its empty tab is in front.
        self.zen.ok("folder_create", name="Far", workspace=self.home)
        self.assertEqual(self.zen.bridge(STATE)["space"], "Bare")
        self.zen.call_and_answer("accept", "workspace_delete", workspace="Bare")
        self.zen.ok("tabs_move", tabs=[self.tab], essentials=True)  # These are the same in every workspace.
        self.zen.ok("workspace_select", workspace="Other")
        self.zen.ok("tab_select", tab=self.tab)
        self.zen.ok("folder_create", name="Empty", workspace=self.home)
        self.assertInFront(self.tab, "Other")


class QuestionTests(FrontCase):
    """While a question lies over the window, Zen ignores every change of what is in front, without an error."""

    def test_what_comes_to_the_front_waits(self):
        other = self.open()
        form = f"{self.site}/form.html"
        for tool, params, space in (("tab_select", {"tab": other}, None), ("tab_open", {"url": form, "select": True}, None), ("workspace_select", {"workspace": "Other"}, "Other"),
                                    ("split_view", {"tabs": [other, self.tab]}, None), ("glance", {"action": "open", "url": form}, None), ("workspace_create", {"name": "New"}, "New")):
            with self.subTest(tool=tool):
                self.zen.ok("tab_select", tab=self.tab)
                [result] = self.while_asking(lambda: self.zen.ok(tool, **params))
                state = self.zen.bridge(STATE)
                self.assertInFront(result.get("id") or (state["tab"] if space else other), space)
                if "id" in result:
                    self.assertTrue(result["selected"])
                    if result["id"] != other:
                        self.zen.ok("tab_close", tabs=[result["id"]])
        self.zen.call_and_answer("accept", "workspace_delete", workspace="New")

    def test_the_tab_in_front_closes(self):
        """Zen then goes on with the closed tab for ever, and the window is of no more use."""
        for closes in ("tab", "page itself", "glance", "tab behind glance", "part of a split view", "tab of another workspace", "tab after a change of the workspace"):
            with self.subTest(closes=closes):
                front = closing = self.open()
                self.zen.ok("tab_select", tab=front)
                if "glance" in closes:
                    glance = self.zen.ok("glance", action="open", url=f"{self.site}/form.html")["id"]
                    closing = glance if closes == "glance" else front
                elif closes == "part of a split view":
                    self.zen.ok("split_view", tabs=[front, self.tab])
                elif closes == "tab of another workspace":
                    self.zen.bridge("gZenWorkspaces.moveTabToWorkspace(gBrowser.selectedTab, gZenWorkspaces.getWorkspaces().find(space => space.name === 'Other').uuid)")
                elif closes == "tab after a change of the workspace":
                    self.zen.bridge("setTimeout(() => gZenWorkspaces.changeWorkspaceWithID(gZenWorkspaces.getWorkspaces().find(space => space.name === 'Other').uuid), 300)")
                if closes == "page itself":
                    self.zen.bridge("setTimeout(tab => gBrowser.removeTab(tab), 900, gBrowser.selectedTab)")
                    self.while_asking()
                else:
                    after = self.open()
                    [[result, _, is_asking]] = self.while_asking(
                        lambda: (self.zen.ok("tab_close", tabs=[closing]), self.zen.ok("tab_select", tab=after), self.zen.is_asking()))
                    self.assertIn(closing, result["closed"])
                    self.assertFalse(is_asking, "The question no longer holds up others.")
                state = self.zen.bridge(STATE)
                self.assertTrue(state["open"] and state["shown"], state)
                self.assertNotEqual(state["tab"], closing)
                self.zen.ok("tab_select", tab=self.tab)
                self.assertInFront(self.tab)

    def test_agreed_while_the_next_question_opens(self):
        """The user agrees to delete the workspace in front. The next question is there before that has begun."""
        self.zen.ok("workspace_create", name="Old", select=False)
        old = [self.zen.ok("tab_open", url=f"{self.site}/form.html", workspace="Old")["id"] for _ in range(2)]
        for tab in (self.tab, *old):
            self.zen.ok("tab_select", tab=tab)
        self.zen.bridge(f"setTimeout(() => {IN_TURN}(() => new Promise(resolve => setTimeout(resolve, 1500))), 700)")
        self.zen.answer_next("accept", "cancel", delay=1)
        deleted, kept = at_once(
            lambda: self.zen.ok("workspace_delete", workspace="Old"),
            lambda: time.sleep(0.5) or self.agent.error("workspace_delete", workspace="Kept"),
        )
        self.assertEqual(deleted["deleted"], "Old")
        self.assertIn("refused", kept)
        self.assertInFront(self.tab)

    def test_between_two_questions(self):
        there = self.open(workspace="Other")
        third = self.zen.another_agent()
        self.addCleanup(third.close)
        self.zen.ok("tab_select", tab=self.tab)
        self.zen.chrome("""
            window.testNext = gDialogBox._openNextDialog;
            gDialogBox._openNextDialog = () => setTimeout(() => testNext.call(gDialogBox), 120);  // Like on a slow computer
        """)
        self.addCleanup(self.zen.chrome, "gDialogBox._openNextDialog = testNext")
        self.zen.answer_next("cancel", "cancel", delay=0.7)
        *refused, result = at_once(
            *(lambda agent=agent: agent.error("workspace_delete", workspace="Kept") for agent in (self.agent, third)),
            lambda: time.sleep(0.6) or self.zen.ok("tab_select", tab=there),
        )
        self.assertTrue(all("refused" in answer for answer in refused), refused)
        self.assertTrue(result["selected"])
        self.assertInFront(there, "Other")

    def test_a_question_waits_for_a_change(self):
        """Zen would stop halfway. What was already waiting then waits for the answer, too."""
        other = self.open()
        self.zen.ok("tab_select", tab=self.tab)
        self.zen.bridge(f"""
            window.testAsked = false;
            {IN_TURN}(async () => {{
              for (let i = 0; i < 30; i++) {{
                await new Promise(resolve => setTimeout(resolve, 50));
                window.testAsked ||= document.documentElement.hasAttribute("window-modal-open");
              }}
            }});
        """)
        [result] = self.while_asking(lambda: self.zen.ok("tab_select", tab=other))
        self.assertFalse(self.zen.chrome("return window.testAsked"), "The question came in the middle of a change.")
        self.assertTrue(result["selected"])
        self.assertInFront(other)


    def test_the_workspace_goes_while_zen_asks(self):
        count = "return gBrowser.tabs.length"
        before = self.zen.chrome(count)
        space = "gZenWorkspaces.getWorkspaces().find(space => space.name === 'Short').uuid"
        self.zen.ok("workspace_create", name="Short", select=False)
        for change, message in ((f"const id = {space}; gZenWorkspaces.isSpaceLocked = other => other === id", "locked"),
                                (f"gZenWorkspaces.removeWorkspace({space})", 'no workspace "Short"')):
            with self.subTest(message):
                self.addCleanup(self.zen.chrome, "delete gZenWorkspaces.isSpaceLocked")
                self.zen.forget(self.site)
                self.zen.answer_next("extra1", delay=1.2)
                self.zen.chrome(f"setTimeout(() => {{ {change} }}, 700)")
                self.assertIn(message, self.zen.error("tab_open", url=f"{self.site}/form.html", workspace="Short"))
                self.zen.chrome("delete gZenWorkspaces.isSpaceLocked")
        self.assertEqual(self.zen.chrome(count), before)

    def test_a_new_tab_waits_for_a_change(self):
        """For example until a workspace is gone, together with all tabs in it."""
        self.zen.bridge(f"""
            window.testCounts = [];
            {IN_TURN}(async () => {{
              testCounts.push(gBrowser.tabs.length);
              await new Promise(resolve => setTimeout(resolve, 1200));
              testCounts.push(gBrowser.tabs.length);
            }});
        """)
        self.open()
        counts = self.zen.chrome("return testCounts")
        self.assertEqual(counts[0], counts[1])

    def test_a_long_queue_is_no_hang(self):
        """Only something that is stuck itself is given up, not what waits behind others."""
        log = self.zen.bridge("""
            const inTurn = ChromeUtils.importESModule(`resource://${host}/Turns.sys.mjs`).oneAfterTheOther(500);
            const log = [];
            const run = (name, time) => inTurn(async () => {
              log.push(`${name} starts`);
              await new Promise(resolve => setTimeout(resolve, time));
              log.push(`${name} ends`);
            });
            return Promise.all([run("a", 300), run("b", 300), run("c", 300), run("stuck", 1500), run("d", 100)]).then(() => log);
        """)
        self.assertEqual(log, ["a starts", "a ends", "b starts", "b ends", "c starts", "c ends", "stuck starts", "d starts", "d ends", "stuck ends"])


class UnansweredTests(FrontCase):
    def test_no_answer(self):
        self.zen.ok("tab_select", tab=self.tab)
        count = "return gBrowser.tabs.length"
        before = self.zen.chrome(count)
        other = self.zen.another_agent()
        self.addCleanup(other.close)
        messages = self.while_asking(
            lambda: self.zen.error("tab_open", url=f"{self.site}/form.html", select=True),
            lambda: other.error("workspace_select", workspace="Other"),
            lambda: self.zen.ok("page_text", tab=self.tab),  # In the background, everything goes on.
            seconds=22,
        )
        for message in messages[:2]:
            self.assertIn("Zen is asking the user something right now", message)
        self.assertEqual(self.zen.chrome(count), before)
        self.assertInFront(self.tab)


if __name__ == "__main__":
    unittest.main()
