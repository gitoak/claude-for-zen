# claude-for-zen

Lets [Claude Code](https://code.claude.com) use the [Zen browser](https://zen-browser.app): web
pages, and everything that makes Zen Zen, such as workspaces, nested folders, essentials, split
view, Glance and compact mode. It runs on your computer only and needs no debug port.

Unofficial. Not affiliated with Anthropic or the Zen project.

![Zen with a new workspace, a nested folder and a split view](docs/probe-result.png)

## What Claude can do

| | |
|---|---|
| Pages | open, read, click, type, fill in forms, scroll, take screenshots, read PDF and JSON files |
| Tabs | list, open, close, move, pin, add to essentials, open in a container |
| Zen | workspaces with icon and container, folders in folders, split view, Glance, compact mode |
| Several steps at once | chains of up to 50 steps, also several chains side by side |
| Later | triggers that act when a page changes, for up to 24 hours while Zen is open |
| Side by side | several Claude sessions and subagents at the same time, each in its own tabs |
| JavaScript | run a script in a page, as in its console, if you allow it for that site |

Claude works in background tabs, so you can keep browsing. On the page, a pointer in Claude's colour
shows where it clicks and types, also when a script does it. The page cannot see that pointer.

<img src="docs/pointer.png" width="350" alt="A web page with an orange pointer labelled Claude on a button">

### Chains and triggers

Asking Claude about every single click is slow. Claude can send steps together instead. `find`
names an element, and `$1` is the tab that step 1 opened:

```json
{"steps": [
  {"do": "tab_open", "url": "https://example.com/orders"},
  {"do": "click", "find": "Newest first"},
  {"do": "wait_for", "text": "Order 1"},
  {"do": "page_text", "tab": "$1"}
]}
```

Every action answers with what changed on the page, not with the whole page or a picture. A
trigger waits inside Zen without using Claude at all:

```json
{"name": "Tickets", "tab": 4, "when": {"text": "Available"}, "reload_minutes": 5,
 "steps": [{"do": "notify", "text": "Tickets are available"}]}
```

You just ask in your own words, for example "tell me when this page says Available".

### Several agents at once

Each session, and each subagent that names itself, is an agent with its own colour in the tab bar.

- **A tab belongs to one agent.** Others can neither read nor change it. The same site in two tabs is fine.
  Agents on one site share its cookies, so use containers if they need different accounts.
- **Steps never mix.** Calls that change the same tab wait for each other, and so do changes to
  workspaces and folders. New tabs open in the workspace that the agent works in, wherever you are.
- **Agents can ask for a tab.** The owner is told and can release it. If it does not answer, Zen asks you.
- **You come first.** While you click or type in a tab, Claude waits. Nothing jumps to the front then, nor while
  Zen asks you something. The Zen Bridge menu lists all agents with their tabs. *Take over* closes a tab to them
  until you give it back.
- **Nothing is left behind.** When a session ends, its tabs are free. Only a tab that one of its triggers
  still watches stays reserved, and your next session can read what the trigger has found.

## What protects you

- **You allow each site.** Zen asks the first time Claude wants to use one: once, always, or no.
  Frames of other sites need their own permission.
- **Passwords stay hidden.** Claude cannot see or fill password, code, key and card fields. They
  are black in screenshots and `[hidden]` in text. The clipboard and the websites of password
  managers are closed to it. You sign in yourself.
- **Zen asks before big steps:** buttons that pay, delete something or give access, closing your
  own tabs, deleting workspaces and folders. A yes counts for one press of the button you were
  shown. You can also allow buttons such as Delete for a site until Zen closes, but not for accounts and whole
  projects. Triggers cannot ask, so they never do what still needs your yes.
- **Zen asks before Claude sends something:** buttons such as Send, Post or Publish, and Enter in a chat. You
  can say yes once, or for that site until Zen closes.
- **Scripts need a permission of their own** for each site. No script runs while a password or code is
  filled in. Where one has run, Zen takes no password from you until you load the page again, and tells you
  so. If a password manager fills one in anyway, Claude is locked out of the page, and Zen asks you again
  before the next script on that site.
- **Private windows and locked workspaces** are invisible to Claude.
- **You can stop it.** The Zen Bridge button pauses everything and lists agents, allowed sites and triggers.

<img src="docs/popup.png" width="330" alt="The Zen Bridge menu: a switch, the agents with their tabs, and the allowed sites">

### What it cannot promise

- Claude sees what a page shows. If a page prints a secret as normal text, only typical keys and
  values of four or more characters from fields that Zen knows to be secret are hidden.
- Buttons that pay, delete or send are recognised by their English or German label, or by the technical name of
  their icon. For OK and Yes, the dialog around them counts. In a chat without such a button, the name of the field
  counts, such as “Message #general”. A page can use any other name for all of these, and then Zen does not ask.
- A script has all rights of the page it runs in. Zen stops the usual ways to press pay and delete buttons,
  which helps against mistakes. A script that wants to get around that can: it can send the same request
  itself, or send what the page shows to another server. Allow scripts only where that would be acceptable.
- A script can also build a field that only looks like a password field, and Zen would not know. So load the
  page again before you sign in or pay where Claude has run one, even if Zen does not remind you.
- Pages can contain text that tries to mislead Claude. Do not leave it alone with sites that matter.
- Any program that already runs under your user account could use the same connection.

## Install

Needs Linux, Python 3.9 or newer, and Zen 1.28 or newer.

**1. Get the files**

```bash
git clone https://github.com/gitoak/claude-for-zen
```

**2. A Zen just for Claude (recommended)**

```bash
python3 claude-for-zen/install.py --profile
```

This adds *Zen for Claude* to your applications, with its own logins and history. It has Zen Bridge built in
and can run next to your own Zen, which stays exactly as it is. If you ever have Zen Bridge in both, Claude
uses the one that you started last.

**3. The plugin for Claude Code**

```bash
claude plugin marketplace add gitoak/claude-for-zen
```

```bash
claude plugin install zen@claude-for-zen
```

Start *Zen for Claude* and a new Claude Code session, and try "Which tabs are open in Zen?".

### In your own Zen instead

Choose this if Claude should work with the logins, workspaces and folders that you already have.

1. Run `python3 claude-for-zen/install.py`. It copies one file to `~/.local/share/claude-for-zen`, registers
   it in `~/.mozilla/native-messaging-hosts` and builds `dist/zen-bridge.xpi`.
2. Open `about:config` and set `xpinstall.signatures.required` to `false` and
   `extensions.experiments.enabled` to `true`.
3. Open `about:addons`, click the gear, choose *Install Add-on From File…* and select `dist/zen-bridge.xpi`.
4. Install the plugin as above.

**The two settings weaken this Zen profile.** Only privileged extensions reach workspaces and folders, and
Mozilla does not sign those for others. So Zen has to accept extensions that nobody has checked. While Zen
Bridge is on, it refuses all others of that kind itself, unless you allow one in its menu. That does not help
while Zen Bridge is switched off, so set both back if you remove it. What it has switched off stays off until
you turn it on again in `about:addons`.

### Check a release

Releases are built by GitHub from the source here, not on somebody's computer. You can check that yourself:

```bash
gh attestation verify zen-bridge.xpi --repo gitoak/claude-for-zen
```

`install.py --build` gives exactly the same file from the same source.

### Update

Update everything together:

1. Pull, and run the same `install.py` command as before.
2. For your own Zen, also install the new `dist/zen-bridge.xpi` over the old one.
3. Run `claude plugin update zen@claude-for-zen`, then restart Zen and Claude Code.

### Uninstall

In your own Zen, remove Zen Bridge in `about:addons` and set the two settings back. Then:

```bash
python3 claude-for-zen/install.py --uninstall
```

```bash
claude plugin uninstall zen@claude-for-zen
```

### If it does not work

This tells which part is missing or has another version:

```bash
python3 claude-for-zen/install.py --check
```

| Claude says | Do this |
|---|---|
| Zen is not connected | Start Zen. Check in `about:addons` that Zen Bridge is on, and run `install.py` again. |
| The user has paused access | Press the Zen Bridge button and switch it on. |
| Zen does not know the action, or the helper program is older | Parts have different versions. See Update. |
| There is no answer yet | A question is open in Zen. |

## How it works

```
Claude Code ── MCP ── plugin/server ── Unix socket ── host ── native messaging ── extension ── Zen
```

- `plugin/` is the Claude Code plugin with a small MCP server.
- `host/` is the program that Zen starts. Its socket is open to your user only.
- `extension/` does the work. It accepts a fixed list of actions. Scripts from Claude run inside the
  page with the rights of that page, never with those of the browser.

Zen's workspaces and folders are internal parts of Zen and can change with any update. Tested with
Zen 1.28b (Gecko 162.0.2) on Arch Linux. Background and alternatives: [docs/findings.md](docs/findings.md).

## Tests

```bash
python3 tests/run.py
```

This starts several copies of Zen without a window, each with a throwaway profile and home folder.
Your own Zen is never touched. Add part of a test name to run only some tests.

GitHub runs them for every change, and every Monday also with the newest Zen.
