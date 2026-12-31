"""Chains, waiting, changes and triggers."""
import time
import unittest

from base import PageCase


class ChainTests(PageCase):
    page = "live.html"

    def test_new_page_comes_with_its_elements(self):
        self.assertIn('button "Add one"', self.opened["page"])

    def test_actions_return_only_changes(self):
        report = self.zen.ok("click", tab=self.tab, find="Add one")["page"]
        self.assertIn("+ Count 1", report)
        self.assertIn("- Count 0", report)
        self.assertNotIn("Load data", report)
        self.assertIn("Loaded by fetch", self.zen.ok("click", tab=self.tab, find="Load data")["page"])

    def test_find(self):
        self.assertIn("2 elements match", self.zen.error("click", tab=self.tab, find="Same"))
        self.assertIn("Nothing on the page", self.zen.error("click", tab=self.tab, find="Not there"))
        self.zen.ok("click", tab=self.tab, find='button "Add one"')
        self.assertIn("clickable", self.outline(query="Fancy box"))
        self.zen.ok("click", tab=self.tab, find="Fancy box")

    def test_own_menus_open_but_not_zens(self):
        self.assertIn("menu true", self.zen.ok("click", tab=self.tab, find="Menu area", button="right")["page"])
        state = self.zen.chrome("return document.getElementById('contentAreaContextMenu').state")
        self.assertEqual(state, "closed")

    def test_chain(self):
        result = self.zen.ok("run_steps", steps=[
            {"do": "tab_open", "url": f"{self.site}/live.html"},
            {"do": "click", "find": "Reveal"},
            {"do": "click", "find": "Late button"},
            {"do": "click", "find": "Start slow"},
            {"do": "wait_for", "text": "status ready"},
            {"do": "tab_open", "url": f"{self.site}/form.html"},
            {"do": "type", "find": "Name", "text": "$1", "submit": True},
            {"do": "tab_close", "tabs": ["$1", "$6"]},
        ])
        self.assertNotIn("FAILED", result)
        self.assertEqual(result.count("\n8 tab_close"), 1, result)

    def test_chain_stops_at_the_first_error(self):
        result = self.zen.ok("run_steps", tab=self.tab, steps=[
            {"do": "click", "find": "Add one"},
            {"do": "wait_for", "text": "never", "seconds": 0.2},
            {"do": "click", "find": "Add one"},
        ])
        self.assertIn("2 wait_for FAILED", result)
        self.assertIn("1 more step was not run", result)
        self.assertIn("+ Count 1", result)
        self.assertIn("Count 1", self.zen.ok("page_text", tab=self.tab))

    def test_chains_run_at_the_same_time(self):
        wait = [{"do": "tab_open", "url": f"{self.site}/live.html"}, {"do": "click", "find": "Start slow"},
                {"do": "wait_for", "text": "never", "seconds": 1.5}]
        start = time.time()
        result = self.zen.ok("run_steps", chains=[wait, wait, wait])
        self.assertLess(time.time() - start, 4)
        self.assertEqual(result.count("wait_for FAILED"), 3)

    def test_chain_checks_its_steps(self):
        for step in ({"do": "run_steps", "steps": []}, {"do": "constructor"}, {"no": 1}, 5):
            self.assertIn("cannot be a step", self.zen.error("run_steps", steps=[step]))
        self.assertIn("Unknown parameter", self.zen.ok("run_steps", tab=self.tab, steps=[{"do": "click", "js": "1"}]))
        self.assertIn("themselves", self.zen.ok("run_steps", steps=[
            {"do": "tab_open", "url": f"{self.site}/login.html"}, {"do": "type", "find": "Password", "text": "x"}]))

    def test_chain_cannot_skip_the_site_question(self):
        text, success, result = self.zen.call_and_answer("cancel", "run_steps", steps=[
            {"do": "navigate", "to": f"{self.other_site}/other.html"}, {"do": "page_text"}], tab=self.tab)
        self.assertIn(self.other_site, text)
        self.assertIn("does not allow", result)
        self.assertNotIn("Back to the form", result)
        self.zen.forget(self.other_site)

    def test_wait(self):
        self.zen.ok("click", tab=self.tab, find="Start slow")
        start = time.time()
        self.assertTrue(self.zen.ok("wait_for", tab=self.tab, text="Status ready")["met"])
        self.assertLess(time.time() - start, 1)
        self.assertFalse(self.zen.ok("wait_for", tab=self.tab, gone="Status ready", seconds=0.3)["met"])
        self.assertIn("at least one", self.zen.error("wait_for", tab=self.tab))

    def test_paying_needs_the_user(self):
        text, success, content = self.zen.call_and_answer("cancel", "click", tab=self.tab, find="Buy now")
        self.assertIn("Buy now", text)
        self.assertFalse(success)
        self.assertIn("refused", content)
        self.assertIn("Nothing yet", self.zen.ok("page_text", tab=self.tab))
        _, success, content = self.zen.call_and_answer("accept", "click", tab=self.tab, find="Buy now")
        self.assertIn("bought 1", content["page"])
        # The agreement counts once.
        _, success, _ = self.zen.call_and_answer("cancel", "click", tab=self.tab, find="Buy now")
        self.assertFalse(success)

    def test_page_dialog_is_reported_at_once(self):
        start = time.time()
        self.assertIn("dialog", self.zen.error("click", tab=self.tab, find="Ask me"))
        self.assertLess(time.time() - start, 3)
        self.zen.chrome("""
            for (const tab of gBrowser.tabs) {
              gBrowser.getTabDialogBox(tab.linkedBrowser).getContentDialogManager().abortDialogs();
              gBrowser.getTabDialogBox(tab.linkedBrowser).getTabDialogManager().abortDialogs();
            }
        """)


class TriggerTests(PageCase):
    page = "live.html"

    def create(self, **options):
        return self.zen.ok("trigger_create", **{"name": "test", "tab": self.tab, "steps": [
            {"do": "click", "find": "Add one"}, {"do": "notify", "text": "done"}], **options})["trigger"]

    def state(self, trigger):
        return next(t for t in self.zen.ok("trigger_list")["triggers"] if t["id"] == trigger)

    def test_trigger_runs_alone(self):
        trigger = self.create(when={"text": "Status ready"})
        self.assertEqual(self.state(trigger)["runs"], 0)
        self.zen.ok("click", tab=self.tab, find="Start slow")
        reply = self.zen.ok("wait_for", trigger=trigger, seconds=5)
        self.assertTrue(reply["met"])
        state = self.state(trigger)
        self.assertEqual((state["state"], state["runs"]), ("done", 1))
        self.assertNotIn("FAILED", state["log"][0]["result"])
        self.assertIn("Count 1", self.zen.ok("page_text", tab=self.tab))

    def test_notes_without_a_service_for_notifications(self):
        """As in all tests, because they run without the desktop. Then Zen shows the note itself."""
        for i in range(5):
            self.assertNotIn("FAILED", self.zen.ok("run_steps", steps=[{"do": "notify", "text": f"Note {i} <b>x</b>"}]))
        labels = self.zen.chrome("return gNotificationBox.allNotifications.map(entry => entry.messageText?.textContent ?? entry.message)")
        self.assertEqual(len(labels), 3, labels)
        self.assertIn("Zen Bridge: Note 4 <b>x</b>", labels[0])
        self.zen.chrome("gNotificationBox.removeAllNotifications(true)")

    def test_trigger_inside_a_chain(self):
        result = self.zen.ok("run_steps", tab=self.tab, steps=[
            {"do": "trigger_create", "name": "x", "when": {"text": "Status ready"},
             "steps": [{"do": "click", "find": "Add one"}]},
            {"do": "click", "find": "Start slow"},
            {"do": "wait_for", "trigger": "$1"},
            {"do": "page_text"}])
        self.assertNotIn("FAILED", result)
        self.assertIn("Count 1", result)
        self.assertIn("cannot use", self.zen.error("trigger_create", name="x", tab=self.tab, when={"text": "a"},
                                                   steps=[{"do": "trigger_create"}]))

    def test_news_reach_claude(self):
        self.create(when={"text": "Status waiting"})
        time.sleep(1)
        self.assertIn("ran at", str(self.zen.ok("page_text", tab=self.tab)))
        self.assertNotIn("ran at", str(self.zen.ok("page_text", tab=self.tab)))

    def test_repeat_waits_until_it_happens_again(self):
        trigger = self.create(when={"text": "Status ready"}, repeat=True)
        for runs in (1, 2):
            self.zen.ok("click", tab=self.tab, find="Start slow")
            self.assertTrue(self.zen.ok("wait_for", trigger=trigger, seconds=6)["met"])
            time.sleep(1.3)
            self.assertEqual(self.state(trigger)["runs"], runs)
            self.zen.ok("click", tab=self.tab, find="Reset status")
            time.sleep(0.4)
        self.zen.ok("trigger_delete", trigger=trigger)
        self.assertEqual(self.zen.bridge("return bridge.state.triggers.length"), 0)

    def test_changed(self):
        self.outline()
        count = self.ref('button "Add one"')
        trigger = self.create(when={"changed": count}, steps=[{"do": "click", "find": "Reveal"}])
        self.zen.ok("click", tab=self.tab, find="Start slow")
        self.assertEqual(self.state(trigger)["runs"], 0)
        self.zen.ok("trigger_delete", trigger=trigger)

    def test_triggers_never_ask(self):
        trigger = self.create(when={"text": "Status waiting"}, steps=[{"do": "click", "find": "Buy now"}])
        self.zen.ok("wait_for", trigger=trigger, seconds=5)
        self.assertIn("cannot ask", self.state(trigger)["log"][0]["result"])
        self.assertFalse(self.zen.is_asking())
        self.assertIn("cannot use", self.zen.error(
            "trigger_create", name="x", tab=self.tab, when={"text": "a"}, steps=[{"do": "workspace_delete"}]))

    def test_sites_are_asked_for_when_the_trigger_is_made(self):
        _, success, content = self.zen.call_and_answer(
            "cancel", "trigger_create", name="x", tab=self.tab, when={"text": "a"},
            steps=[{"do": "tab_open", "url": self.other_site}])
        self.assertFalse(success)
        self.assertIn("does not allow", content)
        self.zen.forget(self.other_site)

    def test_pause_and_lost_permission_stop_triggers(self):
        trigger = self.create(when={"text": "Status ready"})
        self.zen.bridge("bridge.setPaused(true)")
        self.assertIn("paused", self.zen.error("tabs_list"))
        self.zen.bridge("bridge.setPaused(false)")
        self.assertEqual(self.state(trigger)["runs"], 0)
        self.zen.forget(self.site)
        try:
            self.assertEqual(self.zen.ok("wait_for", trigger=trigger, seconds=5)["state"], "failed")
        finally:
            self.zen.bridge("""
                Services.prefs.setStringPref("extensions.zenBridge.allowedSites", JSON.stringify([arguments[0]]))
            """, self.site)


if __name__ == "__main__":
    unittest.main()
