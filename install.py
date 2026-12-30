#!/usr/bin/env python3
"""Install the helper program for Zen and build the extension. Linux only."""
import argparse
import json
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXTENSION_ID = json.loads((ROOT / "extension/manifest.json").read_text())["browser_specific_settings"]["gecko"]["id"]
HOST_NAME = "zen_bridge"


def paths():
    home = Path.home()
    return (
        home / ".local/share/claude-for-zen/zen_bridge_host.py",
        home / f".mozilla/native-messaging-hosts/{HOST_NAME}.json",  # The only place where Zen looks
    )


def install_host():
    program, manifest = paths()
    program.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "host/zen_bridge_host.py", program)
    program.chmod(0o755)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({
        "name": HOST_NAME,
        "description": "Connects the Zen Bridge extension with Claude Code",
        "path": str(program),
        "type": "stdio",
        "allowed_extensions": [EXTENSION_ID],
    }, indent=2) + "\n")
    print(f"Installed {program}\nInstalled {manifest}")


def build(target):
    target.parent.mkdir(parents=True, exist_ok=True)
    source = ROOT / "extension"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in sorted(source.rglob("*")):
            if file.is_file():
                archive.write(file, file.relative_to(source))
    print(f"Built {target}")


def uninstall():
    program, manifest = paths()
    for file in (manifest, program):
        if file.exists():
            file.unlink()
            print(f"Removed {file}")
    if program.parent.is_dir() and not any(program.parent.iterdir()):
        program.parent.rmdir()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--host-only", action="store_true", help="only install the helper program")
    group.add_argument("--build", metavar="FILE", type=Path, help="only build the extension")
    group.add_argument("--uninstall", action="store_true", help="remove the helper program")
    args = parser.parse_args()
    if sys.platform != "linux":
        sys.exit("This version only supports Linux.")
    if args.uninstall:
        return uninstall()
    if args.build:
        return build(args.build)
    install_host()
    if not args.host_only:
        build(ROOT / "dist/zen-bridge.xpi")
        print("\nNext: install that file in Zen and the plugin in Claude Code, as README.md describes.")


if __name__ == "__main__":
    main()
