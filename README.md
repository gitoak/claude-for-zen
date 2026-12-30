# claude-for-zen

Research and a working feasibility probe for letting Claude Code control the
[Zen browser](https://zen-browser.app), including the parts that make Zen Zen:
workspaces, nested folders, split view, essentials and compact mode.

> **Status: research stage.** There is no Claude connection in this repository yet.
> What works today is the probe, which shows that an extension can drive Zen's own
> features. Unofficial; not affiliated with Anthropic or the Zen project.

![Zen after the probe: a new workspace with a nested folder and a split view](docs/probe-result.png)

## What the probe shows

Tested on Zen 1.28b (Gecko 162.0.2), Linux, 30 December 2026:

| Zen feature | Result |
|---|---|
| Create a workspace and switch to it | works |
| Create a folder with a tab | works |
| Create a folder inside a folder | works |
| Split view with two tabs | works |
| Add a tab to Essentials | works |
| Toggle compact mode | works |
| Glance, containers per workspace | not tested |

## Run it

Needs Python 3.9+ and Zen. It opens a throwaway profile, never your own, and loads a
few pages from example.com and example.org.

```bash
python3 probe/run_probe.py
```

Pass `--zen /path/to/zen` if the executable is not called `zen-browser`. The result is
printed as JSON, and the exit code is 1 if a step failed. While it runs, Marionette (the
remote control built into Firefox) listens on a random localhost port.

## Findings and options

See [docs/findings.md](docs/findings.md).
