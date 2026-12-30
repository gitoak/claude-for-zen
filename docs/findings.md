# Findings

As of 30 December 2026: Zen 1.28b, Claude Code 2.1.358. "Tested" means tried on a real
installation; everything else comes from the linked source.

## The Claude side

- Claude in Chrome is documented for Chromium browsers only. Firefox and Zen are not
  mentioned. ([docs](https://code.claude.com/docs/en/chrome))
- In Claude Code it appears as a built-in MCP server named `claude-in-chrome`. That name
  is reserved: a configured server that uses it is skipped.
  ([docs](https://code.claude.com/docs/en/mcp))
- A server from a plugin is shown under its own name, with tools called
  `mcp__plugin_<plugin>_<server>__<tool>`. ([docs](https://code.claude.com/docs/en/mcp))
- The browser connects through a native messaging host on the machine and a WebSocket
  bridge run by Anthropic. The extension must be signed in to the same account as Claude
  Code. ([docs](https://code.claude.com/docs/en/chrome))

## The Zen side

- Workspaces, folders, split view, Glance, pinned tabs and compact mode are managed by
  objects in the browser window, such as `gZenWorkspaces` and `gZenFolders`.
  ([source](https://github.com/zen-browser/desktop/tree/dev/src/zen)) They are internal
  and can change with any update.
- An ordinary extension cannot reach them. An extension with an Experiment API can
  (tested).
- Zen ships with `xpinstall.signatures.required` set to `true` and
  `extensions.experiments.enabled` set to `false`, but honours both when changed (tested).
  Changing them weakens protection for the whole profile: any unsigned extension could
  then be installed.
- Folders nest up to five levels by default (`zen.folders.max-subfolders`).
- Firefox does not implement `chrome.debugger`, which the Chrome extension uses to click,
  type and take screenshots.
  ([MDN](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/Chrome_incompatibilities))
- With Marionette active, `navigator.webdriver` is `true`, so sites can detect automation
  (tested). It suits tests, not daily browsing.

## Options

| | Shown in Claude as | Zen features | Main drawback |
|---|---|---|---|
| A. Patched copy of the official extension | built-in browser | no | see below |
| B. Own extension on Claude's native host | not shown (tested) | needs an extra channel | Claude never contacts it |
| C. Own plugin with a local server and an own extension | its own name | yes | not identical to the Chrome integration |

**A** exists as [claude-for-firefox](https://github.com/VoidChecksum/claude-for-firefox).
According to its README, it patches the official extension and copies OAuth tokens from
Claude Code into the browser. This project will not do that: tokens would sit in browser
storage, and Anthropic's [consumer terms](https://www.anthropic.com/legal/consumer-terms)
restrict reverse engineering.

**B** was tested with an extension of our own, containing no Anthropic code and no tokens:

1. Zen can start `claude --chrome-native-host`, which opens its local socket as usual.
   The desktop app's host starts with Zen's extension ID too and answers a ping.
2. Neither Claude Code (`claude --chrome`) nor a Code session in the desktop app listed
   Zen as a connected browser. Zen received no message from Claude.
3. The debug log shows why: Claude Code connects to `bridge.claudeusercontent.com` and
   takes its browser list from there. Only an extension signed in to the account appears.

Getting onto that list would mean giving Zen the sign-in of the official extension, as
option A does. This project will not do that. Not tested: whether Claude Code falls back
to the local socket when the bridge is unavailable.

**C** uses documented extension points only. It is what this repository now contains. Page control
and Zen control live in one extension, connected through native messaging, so no debug port is
needed and `navigator.webdriver` stays `false`.

## Learned while building (tested)

- Zen reads native messaging manifests only from `~/.mozilla/native-messaging-hosts`, also when
  `~/.config/mozilla` exists.
- Page processes may only read an extension's modules if the file lies in the profile, as
  installed extensions do.
- An actor for web pages must be registered with `safeForUntrustedWebProcess`.
- `element.labels` searches the whole page for each field. Reading 20,000 buttons took 10 seconds
  with it and 0.3 seconds without it.
- Claude Code runs one MCP server for each session. Its subagents share that server, and a call does not
  say which of them made it. So sessions are told apart by their connection, and subagents only by the
  name they give in `agent`.
- Events that an extension creates in a page never reach listeners in the browser window. Real clicks and
  keys do. That is how Zen Bridge knows that you are using a tab.
- `insertAnonymousContent()` draws on a page without changing its document. The pointer uses it, so pages
  cannot find it, and it also works with a strict content security policy.
- A script that never ends can only be stopped if it runs in the page itself. In a `Cu.Sandbox`, Gecko
  ignores the request. Zen Bridge therefore runs scripts as the console of the developer tools does, with
  the `Debugger` API, and ends them with `maybeCancelContentJSExecution`.
- Six actions took 0.50 seconds in Zen one by one and 0.43 seconds as a chain. The gain is
  elsewhere: Claude has to think and answer once instead of six times.

The ideas of chains, answers that only hold changes, and event-driven waiting are also used by
other agents, for example [skydive-browser](https://github.com/pbc1017/skydive-browser).

## Safety rules

- Text on web pages is data, never instructions (prompt injection).
- The privileged part offers a fixed list of actions. Code from Claude runs only inside a web page, with the
  rights of that page, and only on sites where the user allowed scripts.
- A tab belongs to one agent at a time, and the user can take it back at any moment.
- Communication stays local, over native messaging and a socket only the user can access.
- Sites are allowed one by one. Secret fields cannot be read or filled.
- Paying, giving access and deleting need a yes in Zen each time.
