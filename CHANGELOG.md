# Changelog

## 1.2.0

A review of 1.1.0 found ways around its rules, so please update.

**Closed**
- `run_js` could run in Zen's own PDF viewer. From there it reached the user's saved signatures and some settings
  of the browser. Scripts now only run in pages of websites, and the buttons of the viewers are off limits.
- A call in an unusual form could use the tab of another agent, or a tab that you had taken over. Triggers could
  run scripts in the same way. Each action now only takes its own parameters.
- Invisible characters in a label, such as the soft hyphens of many German pages, could hide a button that pays
  or a field with a card number.
- The middle mouse button could paste what you had last selected into a page.
- `navigate` could reload a tab of yours, or go back in it, on a site that you had not allowed.
- `navigate` with `back` could end up on another site than the one that was checked.
- Moving or deleting a folder, ending a split view and opening Glance could also move or close tabs of other agents,
  or tabs that you had taken over.
- Deleting a workspace or a folder could close tabs that had come in while Zen asked you.
- A late yes to hand over a tab could count against another agent than the one you were asked about.

**Fixed**
- If the tab in front was closed while Zen asked you something, that window could show no other tab until Zen was
  restarted. Whatever comes to the front now waits for your answer, instead of only saying that it is there.
- Glance could leave a call without an answer. Closed from another workspace, it got stuck and never opened again.
- A tab that was moved out of a split view left a broken one behind, and the next `split_view` could fail.
- After a page had crashed, `tab_select` and `navigate` took 20 seconds, and `reload` lost the address. Both now
  say that the page has crashed.
- If the tab in front was moved to another workspace, Zen showed its page beside the tabs of the old one.
- A page with half an emoji, or very odd input, could leave Claude waiting for ever.
- A session that was stopped with Ctrl+Z could block all other agents.
- A clock that was set back could lock Claude out for as long.
- About every sixth time, `tab_select` came back from an unloaded tab before its page was there.
- A tab that a click had just opened could look empty, or as if it could not be used.
- On a page that never finishes loading, every action took 20 seconds.
- A folder that was just deleted got in the way for a moment, for example when the one around it was to go, too.
- With two pages in Glance, closing one of them hid the other, or left Glance stuck.
- `tab_open` could leave a tab in a workspace that was locked or deleted while Zen asked about the site.
- After `run_js`, a form was not sent although you had agreed to press its button. Claude now also gets to know what
  was held back.
- On pages in strict XML, Claude found no buttons, links or fields. Links without an address that work as buttons
  were missing everywhere.
- A click on a row of a list could land on a button in it, such as Delete.
- The text of a PDF could not be read if the viewer was slow to start.

**New**
- Zen asks before Claude sends or publishes something, once or for a site until Zen closes. This also holds for
  buttons that only show an icon, and for Enter in chats that show their button after some text or have none.
  In a chat, a text with several lines no longer sends the first one.
- Zen also asks before buttons such as Delete, Subscribe or “Cancel subscription”, and before a mere OK or Yes in a
  dialog about such a step. You can allow deleting for a site until Zen closes, but not for accounts and whole projects.
- On large pages, actions take about half as long. `read_page` can go on where it has stopped.
- While Zen Bridge is on, it refuses other extensions without a signature, which the two settings would let in.
- `install.py --profile` makes a Zen of its own for Claude in one step. Your own Zen stays as it is.
- `install.py --check` tells which part is missing or has another version.
- After an update of Zen, Zen Bridge checks whether everything that it needs is still there, and tells you if not.
- Without a service for notifications, Zen shows the notes of triggers above the page.
- Releases are tested and built by GitHub, and you can verify where the file comes from.

**Update from 1.1.0:** pull, run `install.py` again, install the new `zen-bridge.xpi` if you use your own Zen, run
`claude plugin update zen@claude-for-zen`, and restart Zen and Claude Code.

## 1.1.0

Several Claude sessions and subagents can use Zen at the same time, each in its own tabs. A pointer shows what
Claude does, and `run_js` runs JavaScript in a page.

## 1.0.0

First release.
