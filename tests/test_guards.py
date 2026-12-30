"""Attacks on the rules that protect money, accounts and secret fields. Most come from a review."""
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


class SendingTests(PageCase):
    """What others can read needs a yes, once or for the site until Zen closes."""

    page = "chat.html"
    prefs = {SEND_PREF: "[]"}

    def tearDown(self):
        super().tearDown()
        self.zen.bridge("bridge.sends.forget(arguments[0])", self.site)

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

    def test_trigger_cannot_open_a_frame(self):
        ref = self.ref('iframe "Inner"')
        trigger = self.zen.ok("trigger_create", name="x", tab=self.tab, when={"text": "Order"},
                              steps=[{"do": "click", "ref": ref}])["trigger"]
        self.zen.ok("wait_for", trigger=trigger, seconds=5)
        self.assertIn("does not allow", str(self.zen.ok("trigger_list")))
        self.assertFalse(self.zen.is_asking())


if __name__ == "__main__":
    unittest.main()
