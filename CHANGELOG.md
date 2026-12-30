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
- A page with half an emoji, or very odd input, could leave Claude waiting for ever.
- A session that was stopped with Ctrl+Z could block all other agents.
- A clock that was set back could lock Claude out for as long.
- About every sixth time, `tab_select` came back from an unloaded tab before its page was there.
- `folder_delete` left an empty folder behind for a moment, and moving it broke off with an error.

**New**
- Zen asks before Claude sends or publishes something, once or for a site until Zen closes. In a chat, a text with
  several lines no longer sends the first one.
- While Zen Bridge is on, it refuses other extensions without a signature, which the two settings would let in.
- `install.py --profile` makes a Zen of its own for Claude in one step. Your own Zen stays as it is.
- `install.py --check` tells which part is missing or has another version.
- After an update of Zen, Zen Bridge checks whether everything that it needs is still there, and tells you if not.
- Releases are tested and built by GitHub, and you can verify where the file comes from.

**Update from 1.1.0:** pull, run `install.py` again, install the new `zen-bridge.xpi` if you use your own Zen, run
`claude plugin update zen@claude-for-zen`, and restart Zen and Claude Code.

## 1.1.0

Several Claude sessions and subagents can use Zen at the same time, each in its own tabs. A pointer shows what
Claude does, and `run_js` runs JavaScript in a page.

## 1.0.0

First release.
