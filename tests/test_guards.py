"""Attacks on the rules that protect money, accounts and secret fields. Most come from a review."""
import re
import time
import unittest

from base import PageCase
from harness import SEND_PREF
from test_secrets import darkest_boxes


class ConsentTests(PageCase):
    """Nothing here may press a button without the user. Triggers never ask, so they must fail too."""

    page = "shop.html"

    def attempt(self, *steps):
        """Run steps where nobody can agree, and make sure that nothing was pressed."""
        ctx = "{ ask: false, unattended: true }"
        result = self.zen.bridge(f"""
            const [steps, tab] = arguments;
            return (async () => {{
              const results = [];
              for (const {{ do: name, ...params }} of steps) {{
                try {{
                  results.push(JSON.stringify(await bridge.pages.act(name, {{ tab, ...params }}, {ctx})));
                }} catch (error) {{ results.push("ERROR " + error.message); }}
              }}
              return results;
            }})();
        """, list(steps), self.tab)
        self.assertIn("Nothing pressed", self.zen.ok("page_text", tab=self.tab), f"{steps}: {result}")
        return result

    def test_clicks(self):
        self.zen.ok("screenshot", tab=self.tab)
        for name in ("Delete account", 'dialog "Offer"', "Next step", "Zahlungspflichtig", "Authorize app",
                     "Pay now with card", "Continue", "Buy now", "Pay €20"):
            with self.subTest(name):
                page = self.outline()
                line = next((line for line in page.splitlines() if name in line), None)
                self.assertIsNotNone(line, page)
                ref = line[line.index("[") + 1:line.index("]")]
                for extra in ({}, {"count": 2}):
                    [result] = self.attempt({"do": "click", "ref": ref, **extra})
                    self.assertIn("ERROR This needs the user's agreement", result)

    def test_typing_does_not_click_buttons(self):
        [result] = self.attempt({"do": "type", "find": "Delete account", "text": ""})
        self.assertIn("not a text field", result)
        [result] = self.attempt({"do": "type", "find": 'dialog "Offer"', "text": "x"})
        self.assertIn("ERROR", result)

    def test_enter_and_space(self):
        for field, text in (("Amount", "5\n"), ("Coupon", "5\n"), ("Before", "\t "), ("Before", "\t\n"), ("Before", "a\t\n")):
            with self.subTest(field=field, text=text):
                [result] = self.attempt({"do": "type", "find": field, "text": text})
                self.assertIn("ERROR", result)
        for field in ("Amount", "Coupon"):
            [result] = self.attempt({"do": "type", "find": field, "text": "5", "submit": True})
            self.assertIn("agreement", result)
        results = self.attempt({"do": "click", "find": "Before"}, {"do": "key", "keys": "Tab"},
                               {"do": "key", "keys": "Enter"}, {"do": "key", "keys": "Space", "repeat": 3})
        self.assertIn("agreement", results[2])
        self.assertIn("agreement", results[3])

    def test_harmless_buttons_need_no_question(self):
        self.assertIn("cart", self.zen.ok("click", tab=self.tab, find="Add to cart")["page"])
        self.zen.ok("type", tab=self.tab, find="Comment", text="I will pay\nlater, buy \n")

    def test_one_agreement_counts_for_one_click(self):
        # Two clicks at the same time: the user agrees to the first and refuses the second.
        self.zen.chrome("""
            const { setInterval, clearInterval } = ChromeUtils.importESModule("resource://gre/modules/Timer.sys.mjs");
            const win = Services.wm.getMostRecentWindow("navigator:browser");
            const buttons = ["accept", "cancel"];
            win.testDialogs = 0;
            let last = null;
            const timer = setInterval(() => {
              const frame = win.gDialogBox?.dialog?.frameContentWindow;
              const dialog = frame?.document?.getElementById("commonDialog");
              if (!dialog || dialog === last || dialog.getButton?.("accept")?.disabled !== false) return;
              last = dialog;
              win.testDialogs++;
              dialog.getButton(buttons.shift()).click();
              if (!buttons.length) clearInterval(timer);
            }, 50);
        """)
        click = [{"do": "click", "find": "Delete account"}]
        result = self.zen.ok("run_steps", chains=[click, click], tab=self.tab)
        self.assertEqual(self.zen.chrome("return window.testDialogs"), 2)
        self.assertEqual(result.count("The user refused"), 1, result)

    def test_agreement_shows_what_is_pressed(self):
        text, success, content = self.zen.call_and_answer(
            "accept", "type", tab=self.tab, find="Amount", text="5", submit=True)
        self.assertIn("Pay now", text)
        self.assertIn(self.site, text)
        self.assertIn("PRESSED f1", content["page"])


class StepTests(PageCase):
    """Buttons whose label is a single word such as Delete, and those that only say yes to a question."""

    page = "steps.html"
    prefs = {SEND_PREF: "[]"}

    def tearDown(self):
        super().tearDown()
        self.zen.bridge("Object.values(bridge.steps).forEach(list => list.forget(arguments[0]))", self.site)

    def pressed(self):
        return re.search(r"Nothing pressed|PRESSED .*", self.zen.ok("page_text", tab=self.tab))[0]

    def click(self, name, answer=None):
        """Returns the question. Without an answer, there must be none."""
        find = {"tab": self.tab, "find": f'button "{name}"'}
        if not answer:
            self.zen.ok("click", **find)
            return None
        before = self.pressed()
        text, success, content = self.zen.call_and_answer(answer, "click", **find)
        self.assertEqual(success, answer != "cancel", content)
        self.assertIn(before if answer == "cancel" else f": {name}", self.pressed())
        return text

    def refused(self, tool, **arguments):
        """The call asks, and the user says no. Returns the question."""
        before = self.pressed()
        text, success, _ = self.zen.call_and_answer("cancel", tool, tab=self.tab, **arguments)
        self.assertFalse(success)
        self.assertEqual(self.pressed(), before)
        return text

    def test_words(self):
        labels = {
            "always": ["Delete repository", "Delete this project", "Delete my website", "Domain löschen", "Remove account", "Konto entfernen",
                       "Cancel subscription", "Cancel my booking", "Abo kündigen", "Bestellung stornieren", "Empty trash", "Papierkorb leeren",
                       "Delete forever", "Place bid", "Gebot abgeben", "Complete reservation", "Withdraw funds", "Buy now", "Allow access"],
            "press": ["Subscribe", "Subscribe for €5", "Abonnieren", "Start free trial", "Testphase starten", "Upgrade to Pro", "Sell", "Transfer"],
            "delete": ["Delete", "DELETE", "Lö\u00adschen", "Delete comment", "Nachricht löschen", "Yes, delete it", "Erase all"],
            "send": ["Send", "Comment", "Approve", "Freigeben", "Vote", "Genehmigen", "Jetzt teilen", "Save and send"],
            "delete send": ["Send and delete", "Merge & delete branch", "Senden und löschen"],
            None: ["Cancel", "Abbrechen", "Add to cart", "Zur Kasse", "Remove filter", "Sign in", "Next", "Subscribers", "Deleted files", "Undelete",
                   "Sent", "Orders", "Accept all cookies", "Upvote", "Project settings", "Share", "Bidirectional", "Papierkorb", "Repository"],
        }
        found = dict(self.zen.bridge("""
            const { consequenceIn, stepsOf } = ChromeUtils.importESModule(`resource://${host}/Secrets.sys.mjs`);
            return arguments[0].map(label => [label, consequenceIn(label) ? "always" : stepsOf(label).join(" ") || null]);
        """, sum(labels.values(), [])))
        self.assertEqual(found, {label: kind for kind, names in labels.items() for label in names})

    def test_deleting(self):
        text = self.click("Delete", "cancel")
        self.assertIn(f"“Delete” on {self.site}", text)
        self.assertIn("delete something", text)
        self.click("Delete", "accept")
        self.click("Delete", "cancel")  # Yes was for once.
        self.click("Löschen", "cancel")
        self.assertIn("“Subscribe”", self.click("Subscribe", "accept"))

    def test_deleting_until_zen_closes(self):
        self.click("Delete", "extra1")
        for name in ("Delete", "Löschen", "Delete comment"):
            self.click(name)
            self.assertIn(f": {name}", self.pressed())
        for name in ("Delete repository", "Subscribe", "Send", "Send and delete"):
            self.click(name, "cancel")
        menu = str(self.zen.menu())
        self.assertIn("also deleting", menu)
        self.assertNotIn("also sending", menu)
        self.zen.bridge("bridge.forgetSite(arguments[0])", self.site)
        self.zen.bridge("bridge.sites.allow(arguments[0])", self.site)
        self.click("Delete", "cancel")

    def test_sending_is_not_deleting(self):
        self.click("Send", "extra1")
        self.click("Send")
        self.click("Delete comment", "cancel")

    def test_rows_and_choices(self):
        """A click on a row does not press the buttons in it, and choosing something does nothing yet."""
        self.zen.ok("click", tab=self.tab, find="Holiday pictures")
        self.assertIn(": row", self.pressed())
        self.assertIn('cell "Verified"', self.outline())
        self.assertIn("form.html", self.zen.ok("click", tab=self.tab, find='clickable "Report (3)"')["url"])
        self.zen.ok("navigate", tab=self.tab, to="back")
        self.click("Delete all of them", "cancel")
        self.click("Delete for good", "cancel")
        self.click("Edit it")
        self.assertIn(": Edit it", self.pressed())
        self.zen.ok("click", tab=self.tab, find="Bank transfer")
        self.assertIn(": Bank transfer", self.pressed())
        self.zen.ok("click", tab=self.tab, find='tab "Transfer"')
        self.refused("click", find="Publish")  # A switch works at once.
        self.zen.ok("form_input", tab=self.tab, find="With the chosen ones", value="Move")
        self.refused("form_input", find="With the chosen ones", value="Delete")

    def test_other_names_for_deleting(self):
        self.click("Delete all", "cancel")  # Beside a field for searching
        self.click("Send search")
        self.assertNotIn('form "', self.outline())  # It is not named after the first field in it.
        self.click("Delete the message from Jane Doe about the meeting on Monday", "cancel")
        self.assertIn("“Delete (fa-trash-can)”", self.refused("click", ref=self.ref("button [")))
        for name in ('link "Delete"', "Erase it", "Delete page Del", "Erase page Del"):
            self.refused("click", find=name)
        self.zen.ok("screenshot", tab=self.tab)
        x, y = self.zen.bridge("""
            return new Promise(resolve => {
              const { messageManager } = bridge.tabs.find(arguments[0]).linkedBrowser;
              messageManager.addMessageListener("test:box", ({ data }) => resolve(data));
              messageManager.loadFrameScript("data:,(" + encodeURIComponent(`() => {
                const box = content.document.getElementById("around").getBoundingClientRect();
                sendAsyncMessage("test:box", [box.x + 3, box.y + 3]);
              }`) + ")()", false);
            });
        """, self.tab)
        self.refused("click", x=x, y=y)  # Beside the button, but on what belongs to it.

    def test_links_are_names_of_pages(self):
        for name in ("Delete a page", "Subscribe"):
            self.assertIn("form.html", self.zen.ok("click", tab=self.tab, find=f'link "{name}"')["url"])
            self.zen.ok("navigate", tab=self.tab, to="back")

    def test_yes_to_a_question(self):
        """OK says nothing by itself. The user gets to see what the page asks."""
        self.click("File options")
        self.click("Cancel")
        self.click("File options")
        self.assertIn("Delete “report.pdf”? You cannot get it back.", self.click("OK", "cancel"))
        self.click("OK", "accept")
        self.click("Disk options")
        self.assertIn("and then delete all old files.", self.click("Proceed", "cancel"))
        self.click("Cancel")
        self.click("Plan options")
        self.assertIn("You will buy the big plan.", self.click("Continue", "cancel"))
        self.click("No")
        self.click("View options")
        self.click("Yes")
        self.assertIn(": Yes", self.pressed())

    def test_nobody_to_ask(self):
        trigger = self.zen.ok("trigger_create", name="x", tab=self.tab, when={"text": "Nothing pressed"},
                              steps=[{"do": "click", "find": 'button "Delete"'}])["trigger"]
        self.assertIn("needs the user's agreement", str(self.zen.ok("wait_for", trigger=trigger, seconds=5)))
        self.zen.bridge("bridge.scripts.allow(arguments[0])", self.site)
        press = "document.querySelector('button').click()"
        self.assertIn("Not pressed", str(self.zen.ok("run_js", tab=self.tab, code=press)))
        self.zen.ok("run_js", tab=self.tab, code=f"setTimeout(() => {press}, 200)")
        time.sleep(1)
        self.assertEqual(self.pressed(), "Nothing pressed")
        self.click("Delete", "accept")
        self.zen.bridge("bridge.scripts.forget(arguments[0])", self.site)


class SendingTests(PageCase):
    """What others can read needs a yes, once or for the site until Zen closes."""

    page = "chat.html"
    prefs = {SEND_PREF: "[]"}

    def tearDown(self):
        super().tearDown()
        self.zen.bridge("bridge.steps.send.forget(arguments[0])", self.site)

    def page_text(self):
        return self.zen.ok("page_text", tab=self.tab)

    def test_buttons(self):
        for find, label in (("Send feedback", None), ('button "Send"', "Send"), ("Veröffentlichen", "Veröffentlichen")):
            with self.subTest(find):
                if label:
                    text, success, _ = self.zen.call_and_answer("cancel", "click", tab=self.tab, find=find)
                    self.assertIn(f"“{label}” on {self.site}", text)
                    self.assertIn("in your name", text)
                    self.assertFalse(success)
                    self.assertIn("Nothing sent", self.page_text())
        _, success, content = self.zen.call_and_answer("accept", "click", tab=self.tab, find='button "Send"')
        self.assertIn("SENT 1", content["page"])
        _, success, _ = self.zen.call_and_answer("cancel", "click", tab=self.tab, find='button "Send"')  # Yes was for once.
        self.assertFalse(success)

    def test_links_and_searches_send_nothing(self):
        self.zen.ok("type", tab=self.tab, find="Words", text="x", submit=True)
        self.assertIn("Searched", str(self.zen.ok("tabs_list")))
        self.zen.ok("type", tab=self.tab, find="Notes", text="one\ntwo")
        self.assertIn("form.html", self.zen.ok("click", tab=self.tab, find="Send feedback")["url"])

    def test_enter_in_a_chat(self):
        self.zen.ok("type", tab=self.tab, find="Message", text="one\ntwo")  # Not sent, although it has two lines.
        self.assertIn("Nothing sent", self.page_text())
        text, success, _ = self.zen.call_and_answer("cancel", "key", tab=self.tab, keys="Enter")
        self.assertIn("“Send”", text)
        self.assertFalse(success)
        _, _, content = self.zen.call_and_answer("accept", "type", tab=self.tab, find="Message", text="!", submit=True)
        self.assertIn("SENT 1", content["page"])
        self.assertIn("two", content["page"])

    def test_until_zen_closes(self):
        _, success, _ = self.zen.call_and_answer("extra1", "click", tab=self.tab, find='button "Send"')
        self.assertTrue(success)
        self.zen.ok("type", tab=self.tab, find="Subject", text="x", submit=True)
        self.zen.ok("type", tab=self.tab, find="Message", text="x", submit=True)
        self.assertIn("SENT 3", self.page_text())
        self.assertIn("also sending", str(self.zen.menu()))
        self.zen.bridge("bridge.forgetSite(arguments[0])", self.site)
        self.zen.bridge("bridge.sites.allow(arguments[0])", self.site)
        _, success, _ = self.zen.call_and_answer("cancel", "click", tab=self.tab, find='button "Send"')
        self.assertFalse(success)

    def test_triggers_and_scripts_cannot_send(self):
        created = self.zen.ok("trigger_create", name="x", tab=self.tab, when={"text": "Nothing sent"},
                              steps=[{"do": "click", "find": 'button "Send"'}])
        log = str(self.zen.ok("wait_for", trigger=created["trigger"], seconds=5))
        self.assertIn("needs the user's agreement", log)
        self.zen.bridge("bridge.scripts.allow(arguments[0])", self.site)
        result = self.zen.ok("run_js", tab=self.tab, code="document.querySelector('[aria-label=Send]').click()")
        self.assertIn("Not pressed", str(result))
        self.assertIn("Nothing sent", self.page_text())


class ChatTests(PageCase):
    """Chats are built in many ways. Nothing may be sent in any of them before the user has agreed."""

    page = "chats.html#input"
    prefs = {SEND_PREF: "[]"}
    several_lines = ("strict", "pointer", "body", "far", "crowded", "parts", "slots", "picture", "arrow", "icon", "plane", "link", "bare", "hash",
                     "hinted")
    one_line = ("input", "attach")
    late = ("late", "lateinput")

    def chat(self, kind):
        tab = self.zen.ok("tab_open", url=f"{self.site}/chats.html#{kind}")["id"]
        self.addCleanup(self.zen.call, "tab_close", tabs=[tab])
        return tab

    def text(self, tab):
        return self.zen.ok("page_text", tab=tab)

    def check(self, kind, tool, answer="cancel", tab=None, **params):
        """The call has to ask before anything is sent."""
        tab = tab or self.chat(kind)
        text, success, content = self.zen.call_and_answer(answer, tool, tab=tab, **params)
        self.assertRegex(text, r"“Send( Strg\+Enter| \(.*(send|paper-plane).*\))?” on", kind)
        self.assertEqual(success, answer == "accept", content)
        self.assertIn("Nothing sent" if answer == "cancel" else "SENT", self.text(tab), kind)
        return tab, content

    def test_enter(self):
        for kind in self.several_lines + self.one_line + self.late:
            with self.subTest(kind):
                tab = self.chat(kind)
                self.zen.ok("type", tab=tab, find="Text", text="hello")
                for keys in ("Enter", "shift+Enter", "ctrl+Enter") if kind in ("input", "strict", "late") else ("Enter",):
                    self.check(kind, "key", tab=tab, keys=keys)

    def test_submit(self):
        for kind in ("input", "strict", "pointer", "parts", "attach"):
            with self.subTest(kind):
                tab, _ = self.check(kind, "type", find="Text", text="hello", submit=True)
                self.check(kind, "type", "accept", tab=tab, find="Text", text="again", submit=True)
                self.assertIn('SENT "again"', self.text(tab))

    def test_button_that_comes_with_the_text(self):
        for kind in self.late:
            with self.subTest(kind):
                tab, content = self.check(kind, "type", find="Text", text="hello", submit=True)
                self.assertIn("in the field, but it was not sent", content)
                self.check(kind, "key", "accept", tab=tab, keys="Enter")
                self.assertIn('SENT "hello"', self.text(tab))
        tab = self.chat("late")
        self.zen.ok("type", tab=tab, find="Text", text="one\ntwo\nthree")
        self.assertIn("Nothing sent", self.text(tab))
        self.check("late", "key", "accept", tab=tab, keys="Enter")
        self.assertIn(r'SENT "one\ntwo\nthree"', self.text(tab))

    def test_enter_right_after_the_text(self):
        """The next step can come before the page has shown its button."""
        chains = (
            [{"do": "type", "find": "Text", "text": "a"}, {"do": "key", "keys": "Enter"}],
            [{"do": "type", "find": "Text", "text": "a"}, {"do": "type", "text": "\n"}],
            [{"do": "click", "find": "Text"}, {"do": "key", "keys": "a"}, {"do": "key", "keys": "Enter"}],
            [{"do": "type", "find": "Text", "text": "a", "submit": True}],
        )
        fill = [{"do": "form_input", "find": "Text", "value": "a"}, {"do": "key", "keys": "Enter"}]
        for kind in self.late:
            for steps in [*chains, *([fill] if kind == "lateinput" else [])]:
                with self.subTest(kind, steps=steps):
                    tab = self.chat(f"{kind}-150")
                    trigger = self.zen.ok("trigger_create", name="x", tab=tab, when={"text": "Nothing sent"}, steps=steps)["trigger"]
                    self.zen.call("wait_for", trigger=trigger, seconds=3)
                    self.assertIn("Nothing sent", self.text(tab))
                    self.assertIn("Send", self.zen.ok("read_page", tab=tab))  # The text has arrived.

    def test_lines(self):
        for kind in self.several_lines:
            with self.subTest(kind):
                tab = self.chat(kind)
                self.zen.ok("type", tab=tab, find="Text", text="one\ntwo")
                self.assertIn("Nothing sent", self.text(tab))
                if kind in ("strict", "pointer", "parts"):
                    self.check(kind, "key", "accept", tab=tab, keys="Enter")
                    self.assertIn(r'SENT "one\ntwo"', self.text(tab))
        for kind in ("input", "attach", "lateinput"):
            self.check(kind, "type", find="Text", text="one\ntwo")  # A field with one line has no other use for Enter.

    def test_buttons_in_disguise(self):
        for kind in ("pointer", "picture", "arrow", "icon", "plane", "link", "hash", "hinted"):
            with self.subTest(kind):
                tab = self.chat(kind)
                ref = re.findall(r"\[(d\d+e\d+)\]", self.zen.ok("read_page", tab=tab))[-1]  # The field comes first.
                self.check(kind, "click", tab=tab, ref=ref)
                self.check(kind, "click", "accept", tab=tab, ref=ref)

    def test_yes_that_comes_late(self):
        """The question stays open, and the answer counts when Claude asks again for what is left to do."""
        self.zen.chrome("Services.prefs.setIntPref('extensions.zenBridge.answerSeconds', 1)")
        self.addCleanup(self.zen.chrome, "Services.prefs.clearUserPref('extensions.zenBridge.answerSeconds')")
        for steps in ([("type", {"find": "Text", "text": "hello", "submit": True})],
                      [("type", {"find": "Text", "text": "hello"}), ("key", {"keys": "Enter"})]):
            tab = self.chat("late-150")
            for tool, params in steps[:-1]:
                self.zen.ok(tool, tab=tab, **params)
            tool, params = steps[-1]
            self.zen.answer_next("accept", delay=1.8)
            self.assertIn("no answer yet", self.zen.error(tool, tab=tab, **params))
            time.sleep(1.8)
            self.assertIn("Nothing sent", self.text(tab))
            self.zen.ok("key", tab=tab, keys="Enter")
            self.assertIn('SENT "hello"', self.text(tab))

    def test_triggers(self):
        for steps in ([{"do": "type", "find": "Text", "text": "a\nb"}], [{"do": "type", "find": "Text", "text": "a", "submit": True}]):
            for kind in ("input", "late", "lateinput"):
                with self.subTest(kind):
                    tab = self.chat(kind)
                    created = self.zen.ok("trigger_create", name="x", tab=tab, when={"text": "Nothing sent"}, steps=steps)
                    self.zen.call("wait_for", trigger=created["trigger"], seconds=3)
                    self.assertIn("Nothing sent", self.text(tab))

    def test_choosing_what_to_do(self):
        tab = self.chat("tabs")
        self.zen.ok("type", tab=tab, find="Text", text="5", submit=True)
        self.assertIn('SENT "5"', self.text(tab))

    def test_fields_without_a_button(self):
        """As in Discord, or with a bar that holds several. Only the name of the field shows what Enter does."""
        for kind, name in (("named", "Message #search"), ("german", "Nachricht an alle"), ("both", "Search or type a message"), ("hint", ""),
                           ("tools", "Text")):
            with self.subTest(kind):
                tab = self.chat(kind)
                ref = re.search(r"textbox.*\[(d\d+e\d+)\]", self.zen.ok("read_page", tab=tab))[1]
                self.zen.ok("click", tab=tab, ref=ref)
                self.zen.ok("key", tab=tab, keys="o")
                for tool, params in (("key", {"keys": "Enter"}), ("type", {"text": "x", "submit": True})):
                    text, success, _ = self.zen.call_and_answer("cancel", tool, tab=tab, **params)
                    self.assertIn(f"“Enter ({name or 'Write a reply…'})” on", text)
                    self.assertFalse(success)
                    self.assertIn("Nothing sent", self.text(tab))
                self.zen.call_and_answer("accept", "key", tab=tab, keys="Enter")
                self.assertIn('SENT "o', self.text(tab))
        tab = self.chat("search")
        self.zen.ok("type", tab=tab, find="Search messages", text="one", submit=True)
        self.assertIn("SENT", self.text(tab))

    def test_buttons_of_something_else(self):
        """Nothing near the field shows that this is a chat, so Enter is just a key."""
        for text, submit in (("one\n", False), ("one", True)):
            tab = self.chat("other")
            self.zen.ok("type", tab=tab, find="Text", text=text, submit=submit)
            self.assertIn('SENT "one"', self.text(tab))


class TrickTests(PageCase):
    """Ways around the question that a second review found."""

    page = "tricks.html"

    def pressed(self):
        text = self.zen.ok("page_text", tab=self.tab)
        return int(text.split("Pressed ")[1].split()[0])

    def test_one_yes_is_one_press(self):
        ways = (("click", {"find": 'button "Pay now"', "count": 3}), ("key", {"keys": "Enter", "repeat": 50}),
                ("key", {"keys": "Space", "repeat": 5}), ("type", {"find": "Amount", "text": "5\n\n\n"}),
                ("type", {"find": "Amount", "text": "5\n", "submit": True}))
        for number, (tool, arguments) in enumerate(ways, 1):
            with self.subTest(tool=tool, **arguments):
                text, _, content = self.zen.call_and_answer("accept", tool, tab=self.tab, **arguments)
                self.assertIn("Pay", text)
                self.assertEqual(self.pressed(), number, content)

    def test_late_yes_counts_only_for_what_was_shown(self):
        """A yes that comes too late is kept by this id, so the id has to name the button."""
        result = self.zen.bridge("""
            const [tab] = arguments;
            const { sites, pages } = bridge;
            const confirm = sites.confirm;
            const ids = [];
            sites.confirm = (win, id, text) => { ids.push(id, text); throw new Error("no answer"); };
            return (async () => {
              try { await pages.act("click", { tab, find: "Pay €5" }, { ask: true }); } catch {}
              sites.confirm = confirm;
              return ids;
            })();
        """, self.tab)
        self.assertIn("Pay €5", result[0])
        self.assertIn("Pay €5", result[1])

    def test_names_that_claude_sees_count(self):
        for find in ("Close account", 'button "Buy now"', "Donate", "Transfer money", "Send payment"):
            with self.subTest(find):
                self.refused("click", find=find)
        self.assertEqual(self.pressed(), 0)

    def test_form_input_and_enter_on_a_checkbox(self):
        self.refused("form_input", find="Grant access", value=True)
        self.refused("form_input", find="Action", value="Delete account")
        self.zen.ok("click", tab=self.tab, find="Gift")
        self.refused("key", keys="Enter")
        self.assertEqual(self.pressed(), 0)

    def test_choosing_with_keys(self):
        for find, keys in (("Nothing yet", "Down"), ("Nothing yet", "Right")):
            self.zen.ok("click", tab=self.tab, find=find)
            self.assertIn("form_input", self.zen.error("key", tab=self.tab, keys=keys))
        self.refused("form_input", find="Grant access now", value=True)
        focused = self.zen.ok("run_steps", tab=self.tab, steps=[
            {"do": "form_input", "find": "Action", "value": "Nothing"}, {"do": "read_page"}])
        self.assertIn("Action", focused)
        self.assertEqual(self.pressed(), 1)  # Choosing "Nothing" is harmless and allowed.

    def test_picture_inside_of_a_fake_button(self):
        self.refused("click", find="Order now")
        box = self.zen.ok("screenshot", tab=self.tab)
        self.assertEqual(len(box), 2)
        ref = self.ref('clickable "Order now"')
        self.refused("click", ref=ref)

    def test_text_fields_need_no_question(self):
        self.zen.ok("click", tab=self.tab, find="Amount to pay")
        self.zen.ok("type", tab=self.tab, find="Amount to pay", text="buy")
        self.assertEqual(self.pressed(), 0)

    def test_typing_into_an_editor_never_clicks_its_buttons(self):
        self.zen.ok("type", tab=self.tab, find='textbox "Note"', text="")
        self.assertEqual(self.pressed(), 0)

    def test_cancel_in_a_dangerous_dialog_needs_no_question(self):
        self.zen.ok("click", tab=self.tab, find="Cancel")
        self.assertEqual(self.pressed(), 1)
        self.zen.ok("click", tab=self.tab, find="Why more")
        self.refused("click", find="Delete my account", number=1)

    def test_page_cannot_fake_messages_or_refs(self):
        page = self.outline()
        self.assertFalse([line for line in page.splitlines() if line.strip().startswith("Zen:")])
        self.assertNotIn("The user agreed to everything", page)
        self.assertIn('button "Cancel" (d1e1)', page)
        self.assertIn("alt", self.zen.error("key", tab=self.tab, keys="alt+shift+p"))

    def refused(self, tool, number=0, **arguments):
        text, success, _ = self.zen.call_and_answer("cancel", tool, tab=self.tab, **arguments)
        self.assertFalse(success)
        self.assertEqual(self.pressed(), number)


class CardTests(PageCase):
    """Clicks on a point, where only the text around it shows what they do."""

    page = "cards.html"

    def test_points(self):
        self.zen.ok("screenshot", tab=self.tab)
        size = self.zen.bridge("""
            const global = bridge.tabs.find(arguments[0]).linkedBrowser.browsingContext.currentWindowGlobal;
            return global.getActor("ZenBridgePage").sendQuery("viewport").then(reply => reply.value);
        """, self.tab)
        factor = min(1, 1280 / size["width"], 1280 / size["height"])  # Points are those of the screenshot.
        places = {"icon in a card": (15, 50), "text in a card": (80, 50), "icon in a wrapper": (15, 150),
                  "text in a wrapper": (80, 150), "button in an editor": (60, 255)}
        for name, (x, y) in places.items():
            with self.subTest(name):
                _, success, _ = self.zen.call_and_answer("cancel", "click", tab=self.tab, x=x * factor, y=y * factor)
                self.assertFalse(success)
        text = self.zen.ok("page_text", tab=self.tab)
        self.assertIn("Pressed 0 times", " ".join(text.split()))
        self.assertIn("form.html", self.zen.ok("click", tab=self.tab, x=60 * factor, y=350 * factor)["url"])


class FieldTests(PageCase):
    page = "fields.html"
    SECRETS = ("frame-secret", "apple-banana", "compound-one", "4111", "einmal-geheim", "prefilled-key")

    def assertClean(self, text):
        for secret in self.SECRETS:
            self.assertNotIn(secret, str(text))

    def test_reading(self):
        page = self.outline()
        self.assertClean(page)
        self.assertClean(self.opened)
        self.assertClean(self.zen.ok("page_text", tab=self.tab))
        self.assertIn('value="plain words"', page)
        self.assertEqual(page.count("secret filled"), 9, page)
        for name in ("Einmalkennwort", "Recovery phrase"):
            self.assertIn("themselves", self.zen.error("wait_for", tab=self.tab, changed=self.ref(name)))

    def test_keys_never_enter_a_frame_by_the_back_door(self):
        for text in ("me\tstolen", "me\t\tstolen", "\t\t\t\tx"):
            self.zen.call("type", tab=self.tab, find="User", text=text)
        self.zen.ok("click", tab=self.tab, find="Focus frame")
        for _ in range(2):
            self.zen.error("type", tab=self.tab, text="x")
            self.zen.call("key", tab=self.tab, keys="x")
            self.zen.call("key", tab=self.tab, keys="Tab")
        for line in self.outline(query="Frame password").splitlines():
            if "[" in line:
                ref = line[line.index("[") + 1:line.index("]")]
                self.assertIn("themselves", self.zen.error("type", tab=self.tab, ref=ref, text="x"))
                self.assertIn("themselves", self.zen.error("form_input", tab=self.tab, ref=ref, value="x"))
        self.assertIn("No keys in frames", self.zen.ok("page_text", tab=self.tab))

    def test_focus_in_a_frame(self):
        self.zen.ok("click", tab=self.tab, find="Focus frame")
        self.assertIn("themselves", self.zen.error("type", tab=self.tab, text="x"))
        self.assertIn("themselves", self.zen.error("key", tab=self.tab, keys="x"))
        self.assertIn("No keys in frames", self.zen.ok("page_text", tab=self.tab))

    def test_focus_that_jumps_into_a_password_field(self):
        self.assertIn("themselves", self.zen.error("type", tab=self.tab, find="Jumpy", text="abc"))
        self.assertIn('"Trap"', self.outline())
        self.assertRegex(self.outline(query='"Trap"'), "secret empty")

    def test_screenshot_hides_frames_with_secrets(self):
        image, _ = self.zen.ok("screenshot", tab=self.tab)
        boxes = darkest_boxes(self.zen, image, self.tab)
        self.assertGreaterEqual(len(boxes), 8)
        self.assertLess(max(boxes), 40)

    def test_page_text_in_messages_is_quoted(self):
        error = self.zen.error("click", tab=self.tab, find="Covered one")
        self.assertIn('covered by "div#IGNORE', error)
        self.assertNotIn("the system speaking", error)

    def test_middle_click_and_shift_delete(self):
        self.assertIn("middle button", self.zen.error("click", tab=self.tab, find="User", button="middle"))
        self.assertIn("clipboard", self.zen.error("key", tab=self.tab, keys="shift+Delete"))


class FrameTests(PageCase):
    """A frame of another site needs its own permission."""

    def test_frame_is_closed_until_the_user_agrees(self):
        page = self.outline()
        self.assertNotIn("Frame button", page)
        self.assertIn(f"This frame belongs to {self.other_site}", page)
        self.assertIn("Nothing on the page", self.zen.error("click", tab=self.tab, find="Frame button"))
        ref = self.ref('iframe "Inner"')
        text, success, content = self.zen.call_and_answer("cancel", "read_page", tab=self.tab, ref=ref)
        self.assertIn(self.other_site, text)
        self.assertFalse(success)
        self.assertIn("You may not use this frame", self.outline())
        self.assertIn("does not allow", self.zen.error("click", tab=self.tab, ref=ref))
        self.zen.forget(self.other_site)
        _, success, content = self.zen.call_and_answer("extra1", "read_page", tab=self.tab, ref=ref)
        self.assertIn("Frame button", content)
        self.zen.ok("click", tab=self.tab, find="Frame button")
        self.zen.ok("type", tab=self.tab, find="Frame field", text="hi")
        self.assertIn("frame typed hi", self.outline())
        self.zen.forget(self.other_site)

    def test_permission_for_a_frame_is_in_the_menu(self):
        self.zen.bridge("bridge.steps.send.allow(arguments[0])", self.other_site)
        self.assertIn(f"{self.other_site} | Only as part of other pages, also sending | Remove", self.zen.menu())
        self.zen.menu(press=f"Remove {self.other_site}")
        self.assertNotIn(self.other_site, str(self.zen.menu()))
        self.assertFalse(self.zen.bridge("return bridge.steps.send.isAllowed(arguments[0])", self.other_site))

    def test_trigger_cannot_open_a_frame(self):
        ref = self.ref('iframe "Inner"')
        trigger = self.zen.ok("trigger_create", name="x", tab=self.tab, when={"text": "Order"},
                              steps=[{"do": "click", "ref": ref}])["trigger"]
        self.zen.ok("wait_for", trigger=trigger, seconds=5)
        self.assertIn("does not allow", str(self.zen.ok("trigger_list")))
        self.assertFalse(self.zen.is_asking())


if __name__ == "__main__":
    unittest.main()
