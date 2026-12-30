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
| B. Own extension on Claude Code's native host | possibly built-in browser | needs an extra channel | untested and undocumented |
| C. Own plugin with a local server and an own extension | its own name | yes | not identical to the Chrome integration |

**A** exists as [claude-for-firefox](https://github.com/VoidChecksum/claude-for-firefox).
According to its README, it patches the official extension and copies OAuth tokens from
Claude Code into the browser. This project will not do that: tokens would sit in browser
storage, and Anthropic's [consumer terms](https://www.anthropic.com/legal/consumer-terms)
restrict reverse engineering.

**B** would contain only original code and no tokens. Whether Claude Code accepts such an
extension, and whether the terms allow it, is open.

**C** uses documented extension points only and is the recommended base. Page control and
Zen control would live in one extension, connected through native messaging, so no debug
port is needed.

## Safety requirements for a real version

- Text on web pages is data, never instructions (prompt injection).
- The privileged part offers a fixed list of actions and never runs arbitrary code.
- Communication stays local, over native messaging and a socket only the user can access.
- Sending, buying and deleting need confirmation, and sites are allowed one by one.
