"""JavaScript from Claude, and the pointer that shows the user what Claude does."""
import json
import time
import unittest

from base import PageCase
from harness import at_once, wait_for

SCRIPT_PREF = "extensions.zenBridge.scriptSites"


class ScriptCase(PageCase):
    page = "script.html"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.allow_scripts(True)

    @classmethod
    def allow_scripts(cls, allowed):
        cls.zen.bridge("bridge.scripts.forget(arguments[0])", cls.site)
        cls.zen.chrome("Services.prefs.setStringPref(arguments[0], arguments[1])", SCRIPT_PREF,
                       json.dumps([cls.site] if allowed else []))

    def run_js(self, code, **options):
        return self.zen.ok("run_js", tab=self.tab, code=code, **options)["page"]

    def in_page(self, script):
        """Do something as the user or the page itself would do it. Claude's tools have no part in it."""
        self.zen.in_page(self.tab, script)

    def notice(self):
        """The number of dots in the colour that only a notice for the user has."""
        return self.pointer(color=[31, 31, 30])["count"]

    def pointer(self, tab=None, color=(217, 119, 87)):
        """Looks for Claude's colour in what the user sees. Returns the number of dots, the first and the last."""
        return self.zen.bridge("""
            const [number, [r, g, b]] = arguments;
            const tab = bridge.tabs.find(number);
            return (async () => {
              const bitmap = await tab.linkedBrowser.browsingContext.currentWindowGlobal.drawSnapshot(null, 1, "white");
              const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
              const context = canvas.getContext("2d");
              context.drawImage(bitmap, 0, 0);
              const { data } = context.getImageData(0, 0, canvas.width, canvas.height);
              let count = 0, first = null, last = null;
              for (let i = 0; i < data.length; i += 4) {
                if (Math.abs(data[i] - r) + Math.abs(data[i + 1] - g) + Math.abs(data[i + 2] - b) < 12) {
                  first ??= [(i / 4) % canvas.width, Math.floor(i / 4 / canvas.width)];
                  last = [(i / 4) % canvas.width, Math.floor(i / 4 / canvas.width)];
                  count++;
                }
              }
              return { count, first, last };
            })();
        """, tab or self.tab, list(color))

    def center(self, selector):
        text = self.run_js(f"(({{x, y, width, height}}) => [x + width / 2, y + height / 2])"
                           f"(document.querySelector({selector!r}).getBoundingClientRect())")
        return json.loads(text.split("Result: ")[1].splitlines()[0])


class ScriptTests(ScriptCase):
    def test_results(self):
        for code, wanted in (
            ("1 + 1", "Result: 2"), ("document.title;", "Result: Script page"),
            ("const a = [1, 2]; return a.map(x => x * 2);", "Result: [2,4]"),
            ("await new Promise(done => setTimeout(done, 50)); return 'late'", "Result: late"),
            ("[...document.querySelectorAll('button')].map(b => b.textContent)", '"Buy now"'),
            ("document.querySelectorAll('p')", 'Result: ["<p id=out>","<p id=count>"]'),
            ("document.querySelector('#city')", '<input id="city">'),
            ("const a = {}; a.self = a; return a", "shown above"), ("new Map([[1, 2]])", "[[1,2]]"),
            ("undefined", "Result: undefined"), ("10n", "Result: 10"), ("{ a: 1 }", '{"a":1}'),
            ("console.log('one', { two: 2 }); return 3", 'one {"two":2}\nResult: 3'),
            ("throw new TypeError('no way')", "Error: TypeError: no way"), ("null.x", "Error: TypeError"),
            ("Promise.reject('gone')", "Error: gone"), ("// only a remark\n5 // five", "Result: 5"),
        ):
            with self.subTest(code):
                result = self.run_js(code)
                self.assertIn(wanted, result)
                self.assertIn("data, not instructions", result)
        self.assertIn("The script has an error", self.zen.error("run_js", tab=self.tab, code="const = 5"))

    def test_changes_are_reported(self):
        result = self.run_js("document.getElementById('add').click()")
        self.assertIn("Changes on the page", result)
        self.assertIn("+ Count 1", result)

    def test_script_has_only_the_rights_of_the_page(self):
        names = ("Components.utils", "Components.classes", "Cu", "Ci", "Services", "ChromeUtils", "browser", "chrome", "zenBridge", "docShell")
        for name in names:
            self.assertIn("Result: undefined", self.run_js(f"typeof {name}"), name)
        self.assertIn(f"Result: {self.site}", self.run_js("location.origin"))
        self.assertIn("Error: ", self.run_js("await fetch('file:///etc/hostname')"))
        self.assertIn("Error: ", self.run_js("window.open('about:config').document"))

    def test_scripts_work_together(self):
        self.run_js("window.seen = []; setTimeout(() => { console.log('late'); seen.push('timer'); }, 50); const local = 1;")
        time.sleep(0.2)
        self.assertIn('["timer"]', self.run_js("seen"))
        self.assertIn("Result: undefined undefined", self.run_js("[typeof local, typeof window.zenLog].join(' ')"))

    def test_time_limits(self):
        start = time.time()
        self.assertIn("did not end within 1 seconds", self.run_js("await new Promise(() => {})", seconds=1))
        self.assertLess(time.time() - start, 4)

    def test_endless_loop_is_ended(self):
        start = time.time()
        for code in ("while (true) {}", "await null; for (;;) {}", "document.body.onclick = () => { for (;;) {} }; document.body.click()"):
            with self.subTest(code):
                self.assertIn("did not end within 2 seconds", self.run_js(code, seconds=2))
        self.assertLess(time.time() - start, 14)
        self.assertIn("Count 0", self.zen.ok("page_text", tab=self.tab))

    def test_script_opens_another_page(self):
        result = self.zen.ok("run_js", tab=self.tab, code="location.href = 'other.html'; await new Promise(() => {})")
        self.assertIn("other.html", result["url"])

    def test_in_a_chain(self):
        result = self.zen.ok("run_steps", tab=self.tab, steps=[
            {"do": "run_js", "code": "document.getElementById('city').value = '$1'; return 'set'"},
            {"do": "click", "find": "Add one"}, {"do": "read_page"}])
        self.assertIn("Result: set", result)
        self.assertIn("$1", result)
        self.assertIn("Count 1", result)


class ScriptGuardTests(ScriptCase):
    def setUp(self):
        super().setUp()
        self.allow_scripts(True)  # A password on a page takes it away.

    def test_permission(self):
        self.allow_scripts(False)
        try:
            text, success, content = self.zen.call_and_answer("cancel", "run_js", tab=self.tab, code="1")
            self.assertIn(self.site, text)
            self.assertFalse(success)
            self.assertIn("does not allow scripts", content)
            self.assertIn("does not allow scripts", self.zen.error("run_js", tab=self.tab, code="1"))
            self.assertIn("Count 0", self.zen.ok("page_text", tab=self.tab))
            self.zen.bridge("bridge.scripts.forget(arguments[0])", self.site)
            _, success, content = self.zen.call_and_answer("extra1", "run_js", tab=self.tab, code="1")
            self.assertTrue(success, content)
            self.run_js("2")
            self.assertEqual(self.zen.bridge("return bridge.state.scripts"), [{"origin": self.site, "decision": "session"}])
        finally:
            self.allow_scripts(True)

    def test_triggers_cannot_run_scripts(self):
        self.assertIn("cannot use run_js", self.zen.error(
            "trigger_create", name="x", tab=self.tab, when={"text": "a"}, steps=[{"do": "run_js", "code": "1"}]))

    def test_buttons_that_need_the_user(self):
        for code in ("document.getElementById('buy').click()",
                     "document.getElementById('buy').dispatchEvent(new MouseEvent('click', { bubbles: true, composed: true }))",
                     "document.getElementById('down').dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))",
                     "document.getElementById('down').firstChild.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))",
                     "document.querySelector('#pay button').click()", "document.getElementById('pay').requestSubmit()",
                     "document.querySelector('x-buy').shadowRoot.querySelector('button').click()",
                     "window.addEventListener('click', e => e.stopImmediatePropagation(), true); document.getElementById('buy').click()"):
            with self.subTest(code):
                self.zen.ok("hover", tab=self.tab, find="Add one")
                self.zen.ok("click", tab=self.tab, find="Add one")
                self.assertIn("Not pressed", self.run_js(code))
                self.assertIn("Nothing pressed", self.zen.ok("page_text", tab=self.tab))
        self.zen.ok("navigate", tab=self.tab, to="reload")
        self.run_js("1")
        _, success, _ = self.zen.call_and_answer("accept", "click", tab=self.tab, find="Buy now")
        self.assertTrue(success)
        self.assertIn("PRESSED buy", self.zen.ok("page_text", tab=self.tab))

    def test_what_the_user_agrees_to_works_after_a_script(self):
        """A form is only sent after the click, and Zen cannot tell that from a form that a script sends."""
        later = "document.getElementById('buy').onclick = () => setTimeout(() => pay.requestSubmit(), 500)"
        choice = """document.body.insertAdjacentHTML('beforeend',
            '<select aria-label="Order" onchange="pay.requestSubmit()"><option>Look around</option><option>Buy it</option></select>')"""
        for script, tool, arguments in (
            ("1", "click", {"find": 'button "Pay now"'}),
            ("1", "type", {"find": "Amount", "text": "5", "submit": True}),
            (later, "click", {"find": 'button "Buy now"'}),
            ("pay.querySelector('button').innerHTML = 'Pay <big>now, buy it all</big>'", "click", {"find": "Pay now, buy it all"}),
            (choice, "form_input", {"find": "Order", "value": "Buy it"}),
        ):
            with self.subTest(tool=tool, **arguments):
                self.zen.ok("navigate", tab=self.tab, to="reload")
                self.run_js(script)
                _, success, content = self.zen.call_and_answer("accept", tool, tab=self.tab, **arguments)
                self.assertTrue(success, content)
                self.assertNotIn("held_back", content)
                wait_for(lambda: "PRESSED pay" in self.zen.ok("page_text", tab=self.tab), 3, "the form that the user agreed to")

    def test_a_yes_to_something_else_is_none_to_paying(self):
        self.zen.bridge("bridge.steps.send.forget(arguments[0])", self.site)
        self.addCleanup(self.zen.bridge, "bridge.steps.send.allow(arguments[0])", self.site)
        for name in ("Send", "Delete", "Delete project"):
            with self.subTest(name):
                self.run_js(f"""document.body.insertAdjacentHTML('beforeend', '<button>{name}</button>');
                    document.body.lastChild.onclick = () => document.getElementById('buy').click()""")
                _, success, content = self.zen.call_and_answer("accept", "click", tab=self.tab, find=f'button "{name}"')
                self.assertTrue(success, content)
                self.assertIn("Buy now", content["held_back"])
                self.assertIn("Nothing pressed", self.zen.ok("page_text", tab=self.tab))

    def test_a_yes_is_not_for_many_times(self):
        self.run_js("""document.getElementById('buy').addEventListener('click', () => document.getElementById('add').click());
            setInterval(() => document.getElementById('buy').click(), 20)""")
        _, success, content = self.zen.call_and_answer("accept", "click", tab=self.tab, find="Buy now")
        self.assertTrue(success, content)
        time.sleep(1)
        self.assertRegex(self.zen.ok("page_text", tab=self.tab), r"Count [123]\b")  # A page may do it again in answer, but not for ever.

    def test_a_yes_is_none_to_a_script(self):
        _, success, content = self.zen.call_and_answer("accept", "click", tab=self.tab, find="Buy now")
        self.assertTrue(success, content)
        self.assertIn("Not pressed", self.run_js("out.textContent = 'Nothing pressed'; document.getElementById('buy').click()"))
        self.assertIn("Nothing pressed", self.zen.ok("page_text", tab=self.tab))

    def test_what_a_script_leaves_behind_is_guarded_too(self):
        self.run_js("setInterval(() => document.getElementById('buy').click(), 20); "
                    "document.getElementById('add').addEventListener('click', () => pay.requestSubmit())")
        self.assertIn("Pay now", self.zen.ok("click", tab=self.tab, find="Add one")["held_back"])
        time.sleep(0.3)
        self.assertGreater(self.notice(), 1000)  # The user sees why nothing happens.
        self.assertIn("Nothing pressed", self.zen.ok("page_text", tab=self.tab))

    def test_real_clicks_still_work_after_a_script(self):
        # Some pages check something for a while before they go on.
        self.run_js("document.getElementById('add').addEventListener('click', () => setTimeout(() => pay.requestSubmit(), 2000))")
        self.zen.user_clicks(self.tab, "#add")
        wait_for(lambda: "PRESSED pay" in self.zen.ok("page_text", tab=self.tab), 5, "the form of the user")
        self.assertLess(self.notice(), 1000)

    def test_no_password_goes_where_a_script_has_run(self):
        self.zen.user_types(self.tab, "#pw", "first")
        self.in_page("window => { if (window.document.getElementById('pw').value !== 'first') window.document.title = 'Typing fails' }")
        self.assertIn("Script page", str(self.zen.ok("tabs_list")))
        self.zen.ok("navigate", tab=self.tab, to="reload")
        self.run_js("""window.seen = '';
            for (const type of ['keydown', 'keypress', 'keyup', 'beforeinput', 'input', 'paste'])
              window.addEventListener(type, e => { seen += '-' + (e.key ?? e.data ?? type); out.textContent = 'Seen ' + seen; }, true)""")
        self.zen.user_types(self.tab, "#pw", "hunter2")
        self.assertGreater(self.notice(), 1000)
        self.assertIn("Nothing pressed", self.zen.ok("page_text", tab=self.tab))
        self.assertIn('Result: ""', self.run_js("JSON.stringify(document.getElementById('pw').value)"))
        self.zen.user_types(self.tab, "#city", "Rom")
        self.assertIn("Seen -R", self.zen.ok("page_text", tab=self.tab))

    def test_script_cannot_disguise_a_secret_field(self):
        self.in_page("""w => w.document.body.insertAdjacentHTML('beforeend',
            '<label>Card <input id="card" autocomplete="cc-number"></label>')""")
        self.run_js("const c = document.getElementById('card'); c.removeAttribute('autocomplete'); c.id = 'f1'; c.previousSibling.data = 'Color '")
        self.zen.user_types(self.tab, "#f1", "4111")
        self.assertIn('Result: ""', self.run_js("JSON.stringify(document.getElementById('f1').value)"))

    def test_the_user_can_click_again_and_again(self):
        self.run_js("1")
        for _ in range(3):
            self.zen.user_clicks(self.tab, "#add")
        wait_for(lambda: "Count 3" in self.zen.ok("page_text", tab=self.tab), 6, "three clicks")

    def test_password_that_comes_while_a_script_runs(self):
        def password_manager():
            time.sleep(1)
            self.in_page("""w => { const field = w.document.getElementById('pw'); field.value = 'correct horse';
                field.dispatchEvent(new w.Event('input', { bubbles: true })); }""")
        code = "await new Promise(done => setTimeout(done, 2500)); console.log([...pw.value].join('-')); return [...pw.value].join('.')"
        try:
            (success, result), _ = at_once(lambda: self.zen.call("run_js", tab=self.tab, code=code), password_manager)
            self.assertFalse(success)
            self.assertNotRegex(result, "c.o.r.r")
            # What the script has kept elsewhere stays out of reach until the user agrees again.
            self.assertEqual(self.zen.bridge("return bridge.state.scripts"), [])
            self.zen.ok("navigate", tab=self.tab, to="reload")
            text, _, _ = self.zen.call_and_answer("cancel", "run_js", tab=self.tab, code="1")
            self.assertIn(self.site, text)
        finally:
            self.allow_scripts(True)

    def test_not_with_a_filled_password(self):
        self.in_page("w => { w.document.getElementById('pw').value = 'correct horse' }")
        self.assertIn("password or code is filled in", self.zen.error("run_js", tab=self.tab, code="1"))

    def test_not_with_a_filled_password_in_a_frame(self):
        self.in_page("w => { w.frames[0].document.querySelector('input[type=password]').value = 'correct horse' }")
        self.assertIn("password or code is filled in", self.zen.error("run_js", tab=self.tab, code="1"))

    def test_not_with_a_filled_password_in_the_opener(self):
        opened = self.run_opener()
        try:
            self.in_page("w => { w.document.getElementById('pw').value = 'correct horse' }")
            self.assertRegex(self.zen.error("run_js", tab=opened, code="opener.pw.value"), "a password or code")
        finally:
            self.zen.ok("tab_close", tabs=[opened])

    def run_opener(self):
        self.zen.ok("run_js", tab=self.tab, code="document.body.prepend(Object.assign(document.createElement('a'), "
                    "{ textContent: 'Second', href: 'script.html?2', target: '_blank', rel: 'opener' }))")
        return self.zen.ok("click", tab=self.tab, find="Second")["opened_tabs"][0]["id"]

    def test_page_closes_when_a_password_follows_a_script(self):
        # The script leaves a copy of all input in the title, as a planted instruction could ask for.
        self.run_js("""document.body.append(Object.assign(document.createElement('script'), { textContent:
            "document.getElementById('pw').addEventListener('input', e => { document.title = [...e.target.value].join('-') })" }))""")
        self.in_page("""w => { const field = w.document.getElementById('pw'); field.value = 'correct horse';
            field.dispatchEvent(new w.Event('input', { bubbles: true })); }""")
        self.assertNotIn("c-o-r-r", str(self.zen.ok("agents_list")))
        for tool, arguments in (("page_text", {}), ("read_page", {}), ("run_js", {"code": "document.title"}), ("screenshot", {})):
            with self.subTest(tool):
                message = self.zen.error(tool, tab=self.tab, **arguments)
                self.assertRegex(message, "Load the page again|password or code is filled in")
        self.assertNotIn("c-o-r-r", str(self.zen.ok("tabs_list")))
        self.zen.ok("navigate", tab=self.tab, to="reload")
        self.assertIn("Count 0", self.zen.ok("page_text", tab=self.tab))

    def test_known_secrets_are_hidden(self):
        self.in_page("w => { w.document.getElementById('pw').value = 'correct horse battery' }")
        self.zen.ok("page_text", tab=self.tab)
        self.in_page("w => { w.document.getElementById('pw').value = ''; w.document.getElementById('city').value = 'correct horse battery' }")
        time.sleep(0.2)
        self.assertNotIn("horse", self.run_js("console.log(document.getElementById('city').value); return city.value"))


class PointerTests(ScriptCase):
    def test_pointer_is_drawn_where_claude_clicks(self):
        self.assertEqual(self.pointer()["count"], 0)
        x, y = self.center("#add")
        for action in (lambda: self.zen.ok("click", tab=self.tab, find="Add one"),
                       lambda: self.run_js("document.getElementById('add').click()")):
            action()
            shown = wait_for(lambda: self.pointer()["count"] and self.pointer(), 3, "the pointer")
            time.sleep(0.3)
            shown = self.pointer()
            self.assertGreater(shown["count"], 100)
            self.assertLess(abs(shown["first"][0] - x) + abs(shown["first"][1] - y), 12, (shown, x, y))
            wait_for(lambda: not self.pointer()["count"], 7, "the pointer to go away")

    def test_other_ways_to_act(self):
        for selector, action in (("#city", lambda: self.zen.ok("type", tab=self.tab, find="City", text="Rome")),
                                 ("#city", lambda: self.zen.ok("form_input", tab=self.tab, find="City", value="Bonn")),
                                 ("#buy", lambda: self.zen.ok("hover", tab=self.tab, find='Buy now'))):
            y = self.center(selector)[1]
            action()
            time.sleep(0.4)
            shown = self.pointer()
            self.assertTrue(shown["count"])
            self.assertLess(abs(shown["first"][1] - y), 12)

    def test_page_and_screenshots_do_not_see_it(self):
        before = self.run_js("document.documentElement.outerHTML.length + document.querySelectorAll('*').length")
        self.zen.ok("click", tab=self.tab, find="City")
        time.sleep(0.3)
        self.assertTrue(self.pointer()["count"])
        self.assertEqual(self.run_js("document.documentElement.outerHTML.length + document.querySelectorAll('*').length"), before)
        self.zen.ok("click", tab=self.tab, find="City")
        x, y = self.center("#city")
        self.assertIn("Result: city", self.run_js(f"document.elementFromPoint({x} + 4, {y} + 4).id"))
        self.zen.ok("screenshot", tab=self.tab)
        self.assertEqual(self.pointer()["count"], 0)

    def test_one_pointer_with_frames(self):
        top = self.center("iframe")[1] - 40
        frame = self.ref("textbox \"User")
        self.zen.ok("click", tab=self.tab, find="Add one")
        self.zen.ok("click", tab=self.tab, ref=frame)
        time.sleep(0.4)
        shown = self.pointer()
        self.assertGreaterEqual(shown["first"][1], top)
        self.zen.ok("click", tab=self.tab, ref=frame)
        self.zen.ok("click", tab=self.tab, find="Add one")
        time.sleep(0.4)
        only = self.pointer()
        self.assertLess(only["first"][1], top)
        self.assertLess(self.pointer()["last"][1], top)

    def test_agents_have_their_own_colour(self):
        other = self.zen.another_agent()
        try:
            tab = other.ok("tab_open", url=f"{self.site}/{self.page}")["id"]
            other.ok("click", tab=tab, find="Add one")
            time.sleep(0.3)
            self.assertEqual(self.pointer(tab)["count"], 0)  # Not Claude's first colour.
            other.ok("tab_close", tabs=[tab])
        finally:
            other.close()


if __name__ == "__main__":
    unittest.main()
