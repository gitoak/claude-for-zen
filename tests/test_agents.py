"""Several agents that use the same Zen at the same time."""
import json
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from base import PageCase
from harness import SITE_PREF, at_once, wait_for


class AgentCase(PageCase):
    page = "agents.html"
    prefs = {"dom.ipc.processCount.webIsolated": 1}  # All pages of a site share one process, the hardest case.

    def setUp(self):
        super().setUp()
        self.other = self.zen.another_agent()

    def tearDown(self):
        self.other.close()
        for tab in self.zen.bridge("return bridge.state.taken.map(tab => tab.id)"):
            self.give_back(tab)
        self.zen.bridge("bridge.triggers.active.forEach(trigger => bridge.triggers.remove(trigger.id))")
        wait_for(lambda: len(self.agents()) <= 1, 5, "the other agent to be gone")
        self.zen.call("tab_release")
        super().tearDown()

    def agents(self):
        return self.zen.bridge("return bridge.state.agents")

    def subagent_ends(self, name):
        """As if it had done nothing for a long time."""
        self.zen.call("tab_release", agent=name)
        self.zen.bridge("""
            const main = bridge.agents.ownerOf(arguments[0]);
            bridge.agents.get(main.client, { name: arguments[1] }).last = -1e9;
        """, self.tab, name)

    def take_over(self, tab):
        self.zen.bridge("bridge.agents.take(arguments[0])", tab)

    def give_back(self, tab):
        self.zen.bridge("bridge.agents.giveBack(arguments[0])", tab)

    def open(self, agent, page="agents.html"):
        return agent.ok("tab_open", url=f"{self.site}/{page}")["id"]


class OwnershipTests(AgentCase):
    def test_a_tab_belongs_to_one_agent(self):
        for tool, arguments in (("page_text", {}), ("read_page", {}), ("screenshot", {}), ("tab_select", {}),
                                ("click", {"find": "Add one"}), ("type", {"find": "Text", "text": "x"}),
                                ("navigate", {"to": "reload"}), ("wait_for", {"text": "Count"}),
                                ("trigger_create", {"name": "x", "when": {"text": "Count"}, "steps": [{"do": "page_text"}]})):
            with self.subTest(tool):
                self.assertIn("belongs to another agent", self.other.error(tool, tab=self.tab, **arguments))
        for tool, arguments in (("tab_close", {}), ("tabs_move", {"pinned": True}), ("folder_create", {"name": "F"}),
                                ("split_view", {"layout": "none"}), ("tab_release", {})):
            with self.subTest(tool):
                self.assertRegex(self.other.error(tool, tabs=[self.tab], **arguments), "belongs to another agent|not yours")
        result = self.other.ok("run_steps", tab=self.tab, steps=[{"do": "click", "find": "Add one"}])
        self.assertIn("FAILED", result)
        self.assertNotIn("Add one\"", result)
        self.assertIn("Count 0", self.zen.ok("page_text", tab=self.tab))

    def test_chains_show_nothing_of_other_tabs(self):
        for steps in ([{"do": "tabs_list"}], [{"do": "agents_list"}, {"do": "page_text"}]):
            for reason in ("another agent", "the user"):
                with self.subTest(reason, steps=steps):
                    result = self.other.ok("run_steps", tab=self.tab, steps=steps)
                    self.assertNotRegex(result, "What you can use|Frame button|changed on the page")
                    self.take_over(self.tab)
            self.give_back(self.tab)
            self.zen.ok("page_text", tab=self.tab)

    def test_closing_asks_again_who_has_the_tab(self):
        tab = self.zen.bridge("return bridge.tabs.numberOf(gBrowser.addTrustedTab(arguments[0]))", f"{self.site}/other.html")
        self.zen.answer_next("accept", delay=2)

        def use():
            time.sleep(1.5)
            self.other.ok("page_text", tab=tab)
        (success, result), _ = at_once(lambda: self.zen.call("tab_close", tabs=[tab]), use)
        self.assertFalse(success, result)
        self.assertIn("belongs to another agent", result)
        self.other.ok("page_text", tab=tab)
        self.zen.bridge("gBrowser.removeTab(bridge.tabs.find(arguments[0]))", tab)

    def test_session_after_a_restart_of_the_helper(self):
        # The helper counts from 1 again, while a trigger still keeps an agent of the ended session.
        same, gone = self.zen.bridge("""
            const { agents } = bridge;
            const { isWatched } = agents;
            const tab = bridge.tabs.numberOf(gBrowser.selectedTab);
            agents.isWatched = () => true;
            try {
              const first = agents.get("test", {});
              agents.claim(tab, first);
              agents.end("test");
              const second = agents.get("test", {});
              return [first === second, second.gone];
            } finally {
              agents.isWatched = isWatched;
              agents.end("test");
            }
        """)
        self.assertFalse(same)
        self.assertFalse(gone)

    def test_user_takes_the_tab_while_zen_asks(self):
        self.zen.forget(self.site)
        try:
            self.zen.answer_next("extra1", delay=2)
            self.zen.bridge("setTimeout(tab => bridge.agents.take(tab), 1500, arguments[0])", self.tab)
            success, result = self.zen.call("page_text", tab=self.tab)
            self.assertFalse(success, result)
            self.assertIn("taken over", result)
        finally:
            self.zen.chrome("Services.prefs.setStringPref(...arguments)", SITE_PREF, json.dumps([self.site]))

    def test_same_site_in_two_tabs(self):
        mine, theirs = self.tab, self.open(self.other)
        self.assertNotEqual(mine, theirs)
        text = "The quick brown fox jumps over the lazy dog. " * 6
        steps = [{"do": "type", "find": "Text", "text": text}, *[{"do": "click", "find": "Add one"}] * 5]
        first, second = at_once(
            lambda: self.zen.ok("run_steps", tab=mine, steps=steps),
            lambda: self.other.ok("run_steps", tab=theirs, steps=[{**steps[0], "text": text.upper()}, *steps[1:]]))
        self.assertNotIn("FAILED", first + second)
        for agent, tab, wanted in ((self.zen, mine, text), (self.other, theirs, text.upper())):
            self.assertIn("Count 5", agent.ok("page_text", tab=tab))
            self.assertIn(wanted.strip()[:200], agent.ok("read_page", tab=tab, query="Text"))
        self.assertEqual(self.zen.bridge(
            "return bridge.tabs.find(arguments[0]).linkedBrowser.browsingContext.currentWindowGlobal.osPid === "
            "bridge.tabs.find(arguments[1]).linkedBrowser.browsingContext.currentWindowGlobal.osPid", mine, theirs), True,
            "This test is about two pages in one process.")

    def test_ledger(self):
        theirs = self.open(self.other)
        ledger = self.other.ok("agents_list")
        [me] = [agent for agent in ledger["agents"] if agent.get("you")]
        [first] = [agent for agent in ledger["agents"] if not agent.get("you")]
        self.assertEqual(ledger["you"], me["name"])
        self.assertEqual([tab["id"] for tab in me["tabs"]], [theirs])
        self.assertEqual([tab["id"] for tab in first["tabs"]], [self.tab])
        self.assertIn("tab_open", first["last"])
        tabs = str(self.other.ok("tabs_list"))
        self.assertIn(f"'used_by': '{first['name']}'", tabs)
        self.assertIn("'used_by': 'you'", tabs)
        colors = self.zen.bridge("""return arguments[0].map(id => {
            const tab = bridge.tabs.find(id);
            return [tab.getAttribute("zen-bridge-agent"), tab.style.getPropertyValue("--zen-bridge-color")];
        })""", [self.tab, theirs])
        self.assertEqual(colors, [[first["name"], "#d97757"], [me["name"], "#6fa8dc"]])

    def test_ledger_for_two_at_once(self):
        theirs = self.open(self.other)
        for _ in range(5):
            lists = at_once(lambda: self.zen.ok("tabs_list"), lambda: self.other.ok("tabs_list"))
            for listing, own in zip(lists, (self.tab, theirs)):
                tabs = [tab for space in listing["workspaces"] for tab in space.get("tabs", []) if tab.get("used_by") == "you"]
                self.assertEqual([tab["id"] for tab in tabs], [own])

    def test_tabs_are_free_after_the_session(self):
        third = self.zen.another_agent()
        tab = self.open(third)
        self.assertIn("belongs", self.zen.error("page_text", tab=tab))
        third.process.kill()
        third.process.wait()
        third.process.stdin.close()
        third.process.stdout.close()
        wait_for(lambda: len(self.agents()) == 1, 5, "the session to be gone")
        self.assertIn("Count 0", self.zen.ok("page_text", tab=tab))
        self.assertEqual(self.zen.ok("tab_close", tabs=[tab])["closed"], [tab])  # Claude opened it, so no question.

    def test_subagents_of_one_session(self):
        first = self.zen.ok("tab_open", url=f"{self.site}/{self.page}", agent="Shop search")["id"]
        self.assertIn("Shop search", self.zen.error("page_text", tab=first, agent="Mail"))
        self.assertIn("Shop search", self.zen.error("page_text", tab=first))
        self.assertIn("Count 0", self.zen.ok("page_text", tab=first, agent="shop  search"))
        self.zen.ok("tab_release", agent="Shop search")
        self.zen.ok("tab_close", tabs=[first])
        for name in ("Shop search", "Mail"):
            self.subagent_ends(name)

    def test_one_after_the_other_to_the_front(self):
        """If another tab comes to the front while Glance opens, Zen gets stuck."""
        others = [self.other.ok("tab_open", url=f"{self.site}/other.html")["id"] for _ in range(2)]
        self.zen.ok("tab_select", tab=self.tab)
        self.zen.chrome("""
            const { openGlance } = Object.getPrototypeOf(gZenGlanceManager);
            window.testOpening = 0;
            gZenGlanceManager.openGlance = async function (data) {
              window.testOpening = 1;
              const tab = await openGlance.call(this, data);
              await new Promise(resolve => setTimeout(resolve, 600));
              window.testOpening = 2;
              return tab;
            };
        """)
        self.addCleanup(self.zen.chrome, "delete gZenGlanceManager.openGlance")
        closed = self.zen.ok("tab_open", url=f"{self.site}/other.html")["id"]
        with ThreadPoolExecutor() as pool:
            glance = pool.submit(self.zen.ok, "glance", action="open", url=f"{self.site}/form.html")
            wait_for(lambda: self.zen.chrome("return window.testOpening") == 1, 5, "Glance to open")
            late = pool.submit(self.zen.error, "tab_select", tab=closed)
            time.sleep(0.2)
            self.zen.bridge("gBrowser.removeTab(bridge.tabs.find(arguments[0]))", closed)  # The user does that.
            for tool, params in (("tab_select", {"tab": others[0]}), ("tab_close", {"tabs": others[1:]})):
                self.other.ok(tool, **params)
                self.assertEqual(self.zen.chrome("return window.testOpening"), 2, tool)
            self.assertTrue(glance.result()["glance"])
            self.assertIn("no tab", late.result())
        self.zen.ok("tab_close", tabs=[glance.result()["id"]])
        self.other.ok("tab_close", tabs=others[:1])

    def test_opened_tabs_belong_to_the_opener(self):
        opened = self.zen.ok("click", tab=self.tab, find="New tab")["opened_tabs"][0]["id"]
        self.assertIn("belongs to another agent", self.other.error("page_text", tab=opened))
        self.zen.ok("tab_close", tabs=[opened])

    def test_two_want_a_free_tab(self):
        self.zen.ok("tab_release", tabs=[self.tab])
        results = at_once(*[lambda agent=agent: agent.call("page_text", tab=self.tab) for agent in (self.zen, self.other)])
        self.assertEqual(sorted(success for success, _ in results), [False, True])

    def test_denied_site_keeps_the_tab_free(self):
        self.zen.ok("tab_release", tabs=[self.tab])
        self.zen.forget(self.site)
        try:
            _, success, _ = self.zen.call_and_answer("cancel", "page_text", tab=self.tab)
            self.assertFalse(success)
            self.assertEqual(self.agents()[0]["tabs"], [])
        finally:
            self.zen.forget(self.site)
            self.zen.bridge("Services.prefs.setStringPref('extensions.zenBridge.allowedSites', arguments[0])", f'["{self.site}"]')

    def test_deleting_with_tabs_of_others(self):
        space = self.other.ok("workspace_create", name="Theirs", select=False)["workspace"]["id"]
        tab = self.other.ok("tab_open", url=f"{self.site}/{self.page}", workspace=space)["id"]
        folder = self.other.ok("folder_create", name="Their folder", tabs=[tab], workspace=space)["folder"]["id"]
        self.assertIn("belongs to another agent", self.zen.error("workspace_delete", workspace=space))
        self.assertIn("belongs to another agent", self.zen.error("folder_delete", folder=folder, close_tabs=True))
        self.other.ok("tab_release")
        _, success, content = self.zen.call_and_answer("accept", "workspace_delete", workspace=space)
        self.assertTrue(success, content)

    def test_folders_with_tabs_of_others(self):
        """Whoever moves or removes a folder does that with all that is in it."""
        tab = self.open(self.other)
        folder = self.zen.ok("folder_create", name="Shared")["folder"]["id"]
        self.zen.ok("folder_create", name="Outer")
        self.zen.ok("workspace_create", name="Far", select=False)
        self.other.ok("tabs_move", tabs=[tab], folder=folder)
        place = "const tab = bridge.tabs.find(arguments[0]); return [tab.group.id, tab.group.group?.label, tab.getAttribute('zen-workspace-id')]"
        before = self.zen.bridge(place, tab)
        for reason in ("belongs to another agent", "taken over"):
            for tool, params in (("folder_edit", {"workspace": "Far"}), ("folder_edit", {"parent": "Outer"}), ("folder_edit", {"parent": "none"}),
                                 ("folder_delete", {}), ("folder_delete", {"close_tabs": True})):
                with self.subTest(tool, reason=reason, **params):
                    self.assertIn(reason, self.zen.error(tool, folder=folder, **params))
                    self.assertEqual(self.zen.bridge(place, tab), before)
            self.take_over(tab)
        self.zen.ok("folder_edit", folder=folder, name="Still shared", collapsed=False)
        self.give_back(tab)
        self.zen.ok("folder_edit", folder=folder, parent="Outer")
        self.assertEqual(self.zen.bridge(place, tab)[1], "Outer")

    def test_split_view_with_a_tab_of_another(self):
        second = self.open(self.zen)
        self.zen.ok("split_view", tabs=[self.tab, second])
        self.zen.ok("tab_release", tabs=[second])
        self.other.ok("page_text", tab=second)
        for tool, params in (("split_view", {"layout": "none"}), ("tabs_move", {"pinned": True}), ("folder_create", {"name": "New"})):
            self.assertIn(f"Tab {second} belongs to another agent", self.zen.error(tool, tabs=[self.tab], **params))
        self.assertNotIn("New", str(self.zen.ok("tabs_list")))
        self.other.ok("tab_release", tabs=[second])
        self.zen.ok("split_view", tabs=[self.tab], layout="none")
        self.zen.ok("tab_close", tabs=[second])

    def test_glance_and_tabs_of_others(self):
        """Zen keeps the page in Glance and the one behind it together."""
        theirs, form = self.open(self.other), f"{self.site}/form.html"
        self.other.ok("tab_select", tab=theirs)
        self.assertIn("belongs to another agent", self.zen.error("glance", action="open", url=form))
        self.take_over(theirs)
        self.assertIn("taken over", self.zen.error("glance", action="open", url=form))
        self.give_back(theirs)
        glance = self.zen.ok("glance", action="open", url=form)["id"]
        for tool, params in (("tabs_move", {"pinned": True}), ("folder_create", {"name": "New"}), ("tab_close", {})):
            self.assertIn(f"Tab {glance} belongs to another agent", self.other.error(tool, tabs=[theirs], **params))
        self.zen.ok("glance", action="close")
        self.other.ok("tab_close", tabs=[theirs])

    def test_tab_changes_hands_while_a_call_waits(self):
        other = self.open(self.zen, "other.html")
        self.zen.ok("tab_select", tab=self.tab)
        self.zen.user_clicks(self.tab, "body")
        self.zen.bridge("setTimeout(tab => bridge.agents.take(tab), 1000, arguments[0])", other)
        self.assertIn("taken over", self.zen.error("tab_select", tab=other))
        self.assertEqual(self.zen.bridge("return bridge.tabs.numberOf(gBrowser.selectedTab)"), self.tab)
        self.give_back(other)
        self.zen.ok("tab_close", tabs=[other])

    def test_home_workspace_stays(self):
        first = self.other.ok("workspace_create", name="Other work")["workspace"]["id"]
        self.zen.ok("workspace_create", name="My work")
        tab = self.open(self.other)
        self.assertEqual(self.zen.bridge(
            "return bridge.tabs.find(arguments[0]).getAttribute('zen-workspace-id')", tab), first)


class RequestTests(AgentCase):
    def test_free_tab(self):
        self.zen.ok("tab_release", tabs=[self.tab])
        self.assertTrue(self.other.ok("tab_request", tab=self.tab, reason="reading")["granted"])
        self.assertIn("Count 0", self.other.ok("page_text", tab=self.tab))

    def test_owner_is_told_and_releases(self):
        def owner():
            wait_for(lambda: "asks for tab" in str(self.zen.ok("agents_list")), 5, "the request")
            self.zen.ok("tab_release", tabs=[self.tab])
        reply, _ = at_once(lambda: self.other.ok("tab_request", tab=self.tab, reason="I need its form", seconds=10), owner)
        self.assertTrue(reply["granted"])
        self.assertIn("belongs", self.zen.error("page_text", tab=self.tab))

    def test_released_tab_is_kept_for_the_one_who_asked(self):
        def owner():
            wait_for(lambda: self.agents()[-1]["asks"], 5, "the request")
            self.zen.ok("tab_release", tabs=[self.tab])
            return self.zen.call("page_text", tab=self.tab)
        reply, (success, text) = at_once(lambda: self.other.ok("tab_request", tab=self.tab, reason="x", seconds=10), owner)
        self.assertTrue(reply["granted"])
        self.assertFalse(success, text)

    def test_owner_still_works(self):
        def owner():
            for _ in range(8):
                self.zen.ok("page_text", tab=self.tab)
                time.sleep(0.3)
        reply, _ = at_once(lambda: self.other.ok("tab_request", tab=self.tab, reason="x", seconds=2), owner)
        self.assertFalse(reply["granted"])
        self.assertIn("still works", reply["why"])

    def test_user_decides_when_the_owner_is_silent(self):
        self.zen.answer_next("cancel")
        self.assertIn("refused", self.other.error("tab_request", tab=self.tab, reason="Finish the order", seconds=1))
        text = self.zen.chrome("return window.testAnswered")
        for part in ("Work page", "Claude 1", "Claude 2", "Finish the order"):
            self.assertIn(part, text)
        self.assertIn("Count 0", self.zen.ok("page_text", tab=self.tab))
        self.zen.answer_next("accept")
        self.assertTrue(self.other.ok("tab_request", tab=self.tab, reason="x", seconds=1)["granted"])
        self.assertIn("now belongs to Claude 2", self.zen.error("page_text", tab=self.tab))

    def test_late_yes_counts_only_against_the_same_owner(self):
        ask = {"tab": self.tab, "reason": "x", "seconds": 1}
        self.assertIn("no answer yet", self.zen.error_and_late_yes("tab_request", agent=self.other, **ask))
        self.zen.ok("tab_release", tabs=[self.tab])
        third = self.zen.another_agent()
        try:
            third.ok("page_text", tab=self.tab)
            self.zen.answer_next("cancel")
            self.assertIn("refused", self.other.error("tab_request", **ask))
            self.assertIn("Claude 3", self.zen.chrome("return testAnswered"))
        finally:
            third.close()

    def test_session_gets_the_tab_of_its_finished_subagent(self):
        tab = self.zen.ok("tab_open", url=f"{self.site}/{self.page}", agent="Finished")["id"]
        self.assertFalse(self.zen.ok("tab_request", tab=tab, reason="x", seconds=1)["granted"])
        self.zen.bridge("bridge.agents.ownerOf(arguments[0]).last -= 30000", tab)
        self.assertTrue(self.zen.ok("tab_request", tab=tab, reason="x", seconds=1)["granted"])
        self.zen.ok("tab_close", tabs=[tab])
        self.subagent_ends("Finished")


class UserTests(AgentCase):
    def test_claude_waits_for_the_user(self):
        self.zen.user_clicks(self.tab)
        start = time.time()
        text = self.zen.ok("page_text", tab=self.tab)
        self.assertLess(time.time() - start, 1.5)  # Reading disturbs nobody.
        self.assertIn("Count 0", text)
        self.assertIn("The user has clicked or typed in tab", text)
        self.zen.ok("click", tab=self.tab, find="Add one")
        self.assertGreater(time.time() - start, 2)
        self.assertNotIn("The user has", str(self.zen.ok("click", tab=self.tab, find="Add one")))

    def test_other_tabs_go_on(self):
        theirs = self.open(self.other)
        self.zen.user_clicks(self.tab)
        start = time.time()
        self.other.ok("click", tab=theirs, find="Add one")
        self.assertLess(time.time() - start, 2)

    def test_nothing_comes_to_the_front_while_the_user_types(self):
        theirs = self.open(self.other)
        self.zen.user_clicks(self.tab)
        start = time.time()
        self.other.ok("tab_select", tab=theirs)
        self.assertGreater(time.time() - start, 2)

    def test_user_takes_over(self):
        self.take_over(self.tab)
        self.assertIn("The user has taken over", self.zen.error("page_text", tab=self.tab))
        self.assertIn("The user has taken over", self.zen.error("click", tab=self.tab, find="Add one"))
        self.assertIn(str(self.tab), str(self.other.ok("agents_list")["taken_by_user"]))
        self.zen.answer_next("cancel")
        self.assertIn("refused", self.zen.error("tab_request", tab=self.tab, reason="One more click"))
        self.assertIn("One more click", self.zen.chrome("return window.testAnswered"))
        self.zen.answer_next("accept")
        self.assertTrue(self.zen.ok("tab_request", tab=self.tab, reason="x")["granted"])
        self.assertIn("Count 1", self.zen.ok("click", tab=self.tab, find="Add one")["page"])
        self.take_over(self.tab)
        self.give_back(self.tab)
        self.assertIn("Count 1", self.zen.ok("page_text", tab=self.tab))

    def test_two_questions_at_once(self):
        theirs = self.open(self.other)
        self.zen.chrome("""
            const { setInterval, clearInterval } = ChromeUtils.importESModule("resource://gre/modules/Timer.sys.mjs");
            const win = Services.wm.getMostRecentWindow("navigator:browser");
            win.testTexts = [];
            let last = null;
            const timer = setInterval(() => {
              const frame = win.gDialogBox?.dialog?.frameContentWindow;
              const dialog = frame?.document?.getElementById("commonDialog");
              if (!dialog || dialog === last || dialog.getButton?.("accept")?.disabled !== false) return;
              last = dialog;
              const text = frame.document.getElementById("infoBody").textContent;
              win.testTexts.push(text);
              dialog.getButton(text.includes("Claude 1") ? "accept" : "cancel").click();
              if (win.testTexts.length === 2) clearInterval(timer);
            }, 50);
        """)
        first, second = at_once(lambda: self.zen.call("click", tab=self.tab, find="Pay now"),
                                lambda: self.other.call("click", tab=theirs, find="Pay now"))
        self.assertEqual(len(self.zen.chrome("return window.testTexts")), 2)
        self.assertEqual((first[0], second[0]), (True, False), (first, second))
        self.assertIn("Paid", self.zen.ok("page_text", tab=self.tab))
        self.assertIn("Count 0", self.other.ok("page_text", tab=theirs))


class TurnTests(AgentCase):
    def test_chains_do_not_mix_in_one_tab(self):
        def chain(letter):
            return [{"do": "form_input", "find": "Text", "value": ""}, {"do": "type", "find": "Text", "text": letter * 60},
                    {"do": "read_page", "query": "Text"}]
        results = at_once(*[lambda letter=letter: self.zen.ok("run_steps", tab=self.tab, steps=chain(letter)) for letter in "abc"])
        for letter, result in zip("abc", results):
            self.assertIn(f'value="{letter * 60}"', result.replace("value: ", "value="))

    def test_waiting_does_not_block_others(self):
        def helper():
            wait_for(lambda: "Count 1" in self.zen.ok("page_text", tab=self.tab), 5, "the first step")
            self.zen.ok("click", tab=self.tab, find="Start")
        start = time.time()
        result, _ = at_once(lambda: self.zen.ok("run_steps", tab=self.tab, steps=[
            {"do": "click", "find": "Add one"}, {"do": "wait_for", "text": "Ready", "seconds": 12}]), helper)
        self.assertNotIn("FAILED", result)
        self.assertLess(time.time() - start, 8)

    def test_waiting_ends_when_the_user_takes_over(self):
        def user():
            time.sleep(0.7)
            self.take_over(self.tab)
            self.zen.in_page(self.tab, "window => { window.document.body.append('Balance 9999') }")
        (success, result), _ = at_once(lambda: self.zen.call("wait_for", tab=self.tab, text="Balance", seconds=6), user)
        self.assertFalse(success, result)
        self.assertIn("taken over", result)
        self.assertNotIn("9999", result)

    def test_trigger_rests_while_the_user_has_the_tab(self):
        trigger = self.zen.ok("trigger_create", tab=self.tab, name="Rest", when={"text": "Balance"},
                              steps=[{"do": "click", "find": "Add one"}])["trigger"]
        self.take_over(self.tab)
        self.zen.in_page(self.tab, "window => { window.document.body.append('Balance 9999') }")
        self.assertFalse(self.zen.ok("wait_for", trigger=trigger, seconds=3)["met"])
        self.give_back(self.tab)
        self.assertTrue(self.zen.ok("wait_for", trigger=trigger, seconds=6)["met"])
        self.assertIn("Count 1", self.zen.ok("page_text", tab=self.tab))

    def test_trigger_and_chain_in_one_tab(self):
        start = time.time()
        result = self.zen.ok("run_steps", tab=self.tab, steps=[
            {"do": "trigger_create", "name": "x", "when": {"text": "Ready"}, "steps": [{"do": "click", "find": "Add one"}]},
            {"do": "click", "find": "Start"}, {"do": "wait_for", "trigger": "$1", "seconds": 10}, {"do": "page_text"}])
        self.assertIn("Count 1", result)
        self.assertLess(time.time() - start, 8)

    def test_news_of_a_trigger_reach_only_its_agent(self):
        trigger = self.zen.ok("trigger_create", name="mine", tab=self.tab, when={"text": "Count 0"},
                              steps=[{"do": "click", "find": "Add one"}])["trigger"]
        time.sleep(1.5)
        self.assertNotIn("ran at", str(self.other.ok("agents_list")))
        self.assertIn("another agent", self.other.error("trigger_delete", trigger=trigger))
        self.assertIn("another agent", self.other.error("wait_for", trigger=trigger, seconds=1))
        self.assertNotIn("log", self.other.ok("trigger_list")["triggers"][-1])
        self.assertIn("ran at", str(self.zen.ok("agents_list")))

    def test_trigger_keeps_the_tab_after_the_session(self):
        third = self.zen.another_agent()
        tab = self.open(third)
        third.ok("trigger_create", name="later", tab=tab, when={"text": "Ready"}, steps=[{"do": "click", "find": "Add one"}])
        third.close()
        time.sleep(0.3)
        self.assertIn("belongs to another agent", self.zen.error("page_text", tab=tab))
        self.zen.bridge("""const { currentWindowGlobal: page } = bridge.tabs.find(arguments[0]).linkedBrowser.browsingContext;
            return page.getActor("ZenBridgePage").sendQuery("find", { find: "Start", doc: 999 }).then(({ value }) =>
              page.getActor("ZenBridgePage").sendQuery("click", { ref: value.matches[0].ref })).then(() => 1)""", tab)
        wait_for(lambda: not self.zen.bridge("return bridge.triggers.active.length"), 8, "the trigger")
        self.assertIn("Count 1", self.zen.ok("page_text", tab=tab))
        self.zen.ok("tab_close", tabs=[tab])

    def test_menu(self):
        own = "Work page | " + self.site
        lines = self.zen.menu()
        self.assertIn("Claude 1", lines[0])
        self.assertIn("Tabs: 1", lines[0])
        self.assertTrue(any(line.startswith(own) and line.endswith("Take over") for line in lines), lines)
        lines = self.zen.menu("Take over Work page")
        self.assertEqual(lines[0], "Work page | Taken over by you | Give back")
        self.assertIn("user", self.zen.error("click", tab=self.tab, find="Add one"))
        lines = self.zen.menu("Give back Work page")
        self.assertFalse(any("Give back" in line for line in lines), lines)
        self.zen.ok("click", tab=self.tab, find="Add one")

    def cancel_all(self):
        number = self.zen.mcp.number
        for request in range(number - 40, number + 1):
            self.zen.mcp.notify("notifications/cancelled", {"requestId": request})

    def test_cancelled_call_stops(self):
        steps = [{"do": "click", "find": "Add one"}, {"do": "wait_for", "text": "Never", "seconds": 20}, {"do": "click", "find": "Add one"}]

        def cancel():
            wait_for(lambda: "Count 1" in self.zen.ok("page_text", tab=self.tab), 5, "the first step")
            self.cancel_all()
        start = time.time()
        result, _ = at_once(lambda: self.zen.call("run_steps", tab=self.tab, steps=steps), cancel)
        self.assertLess(time.time() - start, 8)
        self.assertIn("not run", result[1])
        self.assertIn("Count 1", self.zen.ok("page_text", tab=self.tab))

    def test_cancelled_call_does_nothing_later(self):
        self.zen.bridge("bridge.agents.touch(arguments[0])", self.tab)  # The click now waits for the user.

        def cancel():
            time.sleep(0.7)
            self.cancel_all()
        (success, result), _ = at_once(lambda: self.zen.call("click", tab=self.tab, find="Add one"), cancel)
        self.assertFalse(success)
        self.assertIn("cancelled", result)
        time.sleep(3)
        self.assertIn("Count 0", self.zen.ok("page_text", tab=self.tab))

    def test_many_agents(self):
        names = [f"Agent {i}" for i in range(8)]

        def work(name):
            tab = self.zen.ok("tab_open", url=f"{self.site}/{self.page}", agent=name)["id"]
            steps = [{"do": "type", "find": "Text", "text": name}, *[{"do": "click", "find": "Add one"}] * 3, {"do": "read_page"}]
            result = self.zen.ok("run_steps", tab=tab, steps=steps, agent=name)
            self.zen.ok("tab_close", tabs=[tab], agent=name)
            return result
        start = time.time()
        for name, result in zip(names, at_once(*[lambda name=name: work(name) for name in names])):
            self.assertIn("Count 3", result)
            self.assertIn(f'"{name}"', result)
        self.assertLess(time.time() - start, 20)
        for name in names:
            self.subagent_ends(name)


if __name__ == "__main__":
    unittest.main()
