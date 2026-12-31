#!/usr/bin/env python3
"""Install the helper program for Zen and build the extension. Linux only."""
import argparse
import json
import os
import re
import shutil
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MANIFEST = json.loads((ROOT / "extension/manifest.json").read_text())
EXTENSION_ID = MANIFEST["browser_specific_settings"]["gecko"]["id"]
HOST_NAME = "zen_bridge"
PROGRAM_NAMES = ("zen-browser", "zen", "zen-bin")
# Only for the profile that --profile makes. The user's own profile is never changed.
PROFILE_PREFS = {
    "xpinstall.signatures.required": False,
    "extensions.experiments.enabled": True,
    "extensions.autoDisableScopes": 14,  # Zen Bridge lies in the profile, so it is on from the first start.
    "zen.welcome-screen.seen": True,
}


def paths():
    home = Path.home()
    return (
        home / ".local/share/claude-for-zen/zen_bridge_host.py",
        home / f".mozilla/native-messaging-hosts/{HOST_NAME}.json",  # The only place where Zen looks
    )


def profile_paths():
    data = Path.home() / ".local/share"
    return data / "claude-for-zen/profile", data / "applications/zen-for-claude.desktop"


def write(path, content):
    """Never leaves half a file behind, and never writes through a link that somebody else has put there."""
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_name(f".{path.name}.{os.getpid()}")
    draft.write_bytes(content)
    draft.chmod(0o755 if content.startswith(b"#!") else 0o644)
    draft.replace(path)


def install_host():
    program, manifest = paths()
    write(program, (ROOT / "host/zen_bridge_host.py").read_bytes())
    write(manifest, json.dumps({
        "name": HOST_NAME,
        "description": "Connects the Zen Bridge extension with Claude Code",
        "path": str(program),
        "type": "stdio",
        "allowed_extensions": [EXTENSION_ID],
    }, indent=2).encode() + b"\n")
    print(f"Installed {program}\nInstalled {manifest}")


def build(target):
    """The same files always give the same bytes, so that everybody can compare a release with the source."""
    target.parent.mkdir(parents=True, exist_ok=True)
    source = ROOT / "extension"
    draft = target.with_name(f".{target.name}.{os.getpid()}")
    with zipfile.ZipFile(draft, "w") as archive:
        for file in sorted(source.rglob("*"), key=lambda file: file.relative_to(source).as_posix()):
            if file.is_file():
                info = zipfile.ZipInfo(file.relative_to(source).as_posix(), (2020, 1, 1, 0, 0, 0))
                info.external_attr = 0o644 << 16
                archive.writestr(info, file.read_bytes())  # Not compressed, because that differs between computers.
    draft.replace(target)
    print(f"Built {target}")


def with_prefs(path):
    """The settings for Zen Bridge come first, so that what the user has added to the file still counts."""
    start, end = "// Zen Bridge, written by install.py --profile", "// End of Zen Bridge"
    old = path.read_text() if path.exists() else ""
    own = re.sub(rf"{re.escape(start)}\n.*?{re.escape(end)}\n", "", old, flags=re.DOTALL)
    lines = [f"user_pref({json.dumps(name)}, {json.dumps(value)});" for name, value in PROFILE_PREFS.items()]
    return "\n".join([start, *lines, end, own])


def quoted(argument):
    """For the Exec line of a launcher, which has rules for quotes on top of those for all of its texts."""
    return '"' + re.sub(r'(["`$\\])', r"\\\1", str(argument)).replace("\\", "\\\\").replace("%", "%%") + '"'


def make_profile():
    """A Zen just for Claude, next to the user's own one."""
    zen = next(filter(None, map(shutil.which, PROGRAM_NAMES)), None)
    if not zen:
        sys.exit(f"Zen was not found. Looked for: {', '.join(PROGRAM_NAMES)}")
    install_host()
    profile, launcher = profile_paths()
    profile.mkdir(mode=0o700, parents=True, exist_ok=True)
    write(profile / "user.js", with_prefs(profile / "user.js").encode())
    build(profile / f"extensions/{EXTENSION_ID}.xpi")
    write(launcher, "\n".join([
        "[Desktop Entry]", "Type=Application", "Name=Zen for Claude", "Comment=A Zen of its own for Claude",
        f"Exec={quoted(zen)} --new-instance --name zen-for-claude --profile {quoted(profile)}",
        "Icon=zen-browser", "StartupWMClass=zen-for-claude", "Categories=Network;WebBrowser;", "",
    ]).encode())
    print(f"Installed {launcher}\n\nStart “Zen for Claude” from your applications. Your own Zen stays as it is.")


def uninstall():
    program, manifest = paths()
    profile, launcher = profile_paths()
    for file in (manifest, program, launcher):
        if file.exists():
            file.unlink()
            print(f"Removed {file}")
    if profile.is_dir():
        print(f"Kept {profile}, because it holds the logins of Claude's Zen. Delete that folder if you do not need it.")
    if program.parent.is_dir() and not any(program.parent.iterdir()):
        program.parent.rmdir()


def check():
    """Prints what works and what does not. Returns the number of problems."""
    sys.path.insert(0, str(ROOT / "plugin/server"))
    sys.dont_write_bytecode = True
    import zen_mcp

    problems = 0

    def report(is_fine, good, bad):
        nonlocal problems
        problems += not is_fine
        print(f"{'ok     ' if is_fine else 'PROBLEM'} {good if is_fine else bad}")

    program, manifest = paths()
    is_same = program.is_file() and program.read_bytes() == (ROOT / "host/zen_bridge_host.py").read_bytes()
    report(is_same, "The helper program is installed.", "The helper program is missing or another version. Run install.py.")
    try:
        entry = json.loads(manifest.read_text())
        is_known = entry["path"] == str(program) and EXTENSION_ID in entry["allowed_extensions"]
    except (OSError, ValueError, KeyError, TypeError):
        is_known = False
    report(is_known, "Zen can find it.", f"{manifest} is missing or wrong. Run install.py.")
    answers = []
    end = time.monotonic() + 4  # Zen may have been started just now.
    while not answers and time.monotonic() < end:
        time.sleep(0.2)
        os.environ.pop("ZEN_BRIDGE_SOCKET", None)
        for path in zen_mcp.candidate_sockets():
            os.environ["ZEN_BRIDGE_SOCKET"] = str(path)
            try:
                answers.append(zen_mcp.Zen().ask("status", {}))
            except zen_mcp.ToolError as error:
                if "not connected" not in str(error):  # Otherwise it is only left over from a Zen that has crashed.
                    answers.append(error)
    for state in answers:
        if isinstance(state, zen_mcp.ToolError):
            report(False, "", f"Zen answers, but its extension is another version: {state}")
            continue
        version = state["extension"]
        report(version == MANIFEST["version"], f"Zen {state['zen']} (Gecko {state['gecko']}) is connected with Zen Bridge {version}.",
               f"Zen runs Zen Bridge {version}, but this folder has {MANIFEST['version']}. Install the new file and restart Zen.")
        report(not state["missing"], "Everything that Zen Bridge needs is there.",
               f"This Zen does not have: {', '.join(state['missing'])}. Look for a new version of Zen Bridge.")
        if state["paused"]:
            print("note    Access is paused. The Zen Bridge button in Zen turns it on again.")
    report(answers, "The connection works.", "No Zen with Zen Bridge is running. Start Zen, and see README.md for the extension.")
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--profile", action="store_true", help="make a Zen of its own for Claude, ready to start")
    group.add_argument("--check", action="store_true", help="tell what works and what does not")
    group.add_argument("--host-only", action="store_true", help="only install the helper program")
    group.add_argument("--build", metavar="FILE", type=Path, help="only build the extension")
    group.add_argument("--uninstall", action="store_true", help="remove what this program has installed")
    args = parser.parse_args()
    if sys.platform != "linux":
        sys.exit("This version only supports Linux.")
    if args.uninstall:
        return uninstall()
    if args.build:
        return build(args.build)
    if args.check:
        sys.exit(bool(check()))
    if args.profile:
        return make_profile()
    install_host()
    if not args.host_only:
        build(ROOT / "dist/zen-bridge.xpi")
        print("\nNext: install that file in Zen and the plugin in Claude Code, as README.md describes.")


if __name__ == "__main__":
    main()
