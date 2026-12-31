"""The installer: a Zen of its own for Claude, the check, and builds that can be compared."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from harness import ROOT, ZEN, McpClient, ZenSession, end_with_parent, wait_for


def install(*arguments, env, root=ROOT):
    return subprocess.run([sys.executable, "-B", root / "install.py", *arguments], env=env, capture_output=True, text=True, timeout=30)


class CheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.zen = ZenSession(permanent=True)

    @classmethod
    def tearDownClass(cls):
        cls.zen.close()

    def test_check(self):
        result = install("--check", env=self.zen.env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("PROBLEM", result.stdout)
        self.assertIn("Everything that Zen Bridge needs is there", result.stdout)

        program = Path(self.zen.env["HOME"]) / ".local/share/claude-for-zen/zen_bridge_host.py"
        current = program.read_bytes()
        program.write_bytes(current + b"\n")
        try:
            result = install("--check", env=self.zen.env)
        finally:
            program.write_bytes(current)
        self.assertEqual(result.returncode, 1)
        self.assertIn("PROBLEM The helper program is missing or another version", result.stdout)

    def test_an_update_of_zen_that_takes_something_away(self):
        self.zen.chrome("""
            window.testParts = [gZenFolders, gZenGlanceManager];
            Object.defineProperty(window, "gZenFolders", { value: undefined, configurable: true });
        """)
        try:
            result = install("--check", env=self.zen.env)
            self.assertIn("folders (gZenFolders.createFolder)", result.stdout)
            self.assertEqual(result.returncode, 1)
            self.assertIn("workspaces", self.zen.ok("tabs_list"))  # The rest goes on.
            error = self.zen.error("folder_create", name="x")
            self.assertIn("does not have: folders", error)
        finally:
            self.zen.chrome("Object.defineProperty(window, 'gZenFolders', { value: testParts[0], configurable: true })")
        self.assertNotIn("PROBLEM", install("--check", env=self.zen.env).stdout)

    def test_the_check_after_an_update_is_not_lost(self):
        pref = "extensions.zenBridge.zenVersion"
        self.zen.chrome("Services.prefs.setStringPref(arguments[0], 'old')", pref)
        self.zen.chrome("""
            const id = "zen-bridge@claude-for-zen";
            window.testInitialized = gZenWorkspaces.promiseInitialized;
            return (async () => {
              const addon = await AddonManager.getAddonByID(id);
              await addon.disable();
              await addon.enable();
            })();
        """)
        wait_for(lambda: self.zen.chrome("return Services.prefs.getStringPref(arguments[0])", pref) != "old", 10, "the check")
        self.zen.wait_for_host()


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="zen-bridge-test-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        for name in ("home", "run"):
            (self.dir / name).mkdir(mode=0o700)
        self.env = {name: value for name, value in os.environ.items() if not name.startswith("XDG_")}
        self.env.pop("DBUS_SESSION_BUS_ADDRESS", None)
        self.env.update(HOME=str(self.dir / "home"), XDG_RUNTIME_DIR=str(self.dir / "run"), PYTHONDONTWRITEBYTECODE="1")

    def start(self):
        profile = self.dir / "home/.local/share/claude-for-zen/profile"
        process = subprocess.Popen([ZEN, "--no-remote", "--headless", "--profile", str(profile)], env=self.env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, preexec_fn=end_with_parent)
        self.addCleanup(process.wait, 10)
        self.addCleanup(process.kill)
        wait_for(lambda: list((self.dir / "run").glob("zen-bridge/*.sock")), 20, "the connection")
        return process

    def test_a_zen_of_its_own(self):
        result = install("--check", env=self.env)
        self.assertEqual(result.returncode, 1)
        self.assertIn("No Zen with Zen Bridge is running", result.stdout)
        result = install("--profile", env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        launcher = (self.dir / "home/.local/share/applications/zen-for-claude.desktop").read_text()
        self.assertIn(f'--profile "{self.dir}/home/.local/share/claude-for-zen/profile"', launcher)
        self.assertFalse((self.dir / "home/.zen").exists())  # The user's own profiles stay as they are.
        process = self.start()
        client = McpClient(self.env)
        self.addCleanup(client.close)
        self.assertIn("workspaces", client.ok("tabs_list"))
        self.assertEqual(install("--check", env=self.env).returncode, 0)

        # A second run brings a new version, and Zen takes it at the next start. What the user has added stays.
        process.terminate()
        process.wait(10)
        settings = self.dir / "home/.local/share/claude-for-zen/profile/user.js"
        settings.write_text(settings.read_text() + 'user_pref("test.own", "kept");\n')
        copy = self.dir / "copy"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "docs", "tests", ".*"))
        manifest = copy / "extension/manifest.json"
        manifest.write_text(manifest.read_text().replace(f'"version": "{json.loads(manifest.read_text())["version"]}"', '"version": "9.9.9"'))
        time.sleep(1.1)
        self.assertEqual(install("--profile", env=self.env, root=copy).returncode, 0)
        self.assertEqual(settings.read_text().count("test.own"), 1)
        self.assertEqual(settings.read_text().count("xpinstall.signatures.required"), 1)
        self.start()
        result = install("--check", env=self.env, root=copy)
        self.assertIn("Zen Bridge 9.9.9", result.stdout)
        self.assertEqual(result.returncode, 0, result.stdout)

        result = install("--uninstall", env=self.env)
        self.assertIn("Kept", result.stdout)
        self.assertFalse((self.dir / "home/.mozilla/native-messaging-hosts/zen_bridge.json").exists())

    def test_odd_names_of_folders(self):
        home = self.dir / 'a $HOME "b" `c` 100% d\\e'
        home.mkdir()
        result = install("--profile", env={**self.env, "HOME": str(home)})
        self.assertEqual(result.returncode, 0, result.stderr)
        launcher = home / ".local/share/applications/zen-for-claude.desktop"
        [line] = [line for line in launcher.read_text().splitlines() if line.startswith("Exec=")]
        # Read it as desktops do: first the rules for all texts, then those for quotes.
        text = line.replace("\\\\", "\\").replace("%%", "%")
        path = re.sub(r"\\(.)", r"\1", text.split(' --profile "')[1].removesuffix('"'))
        self.assertEqual(path, str(home / ".local/share/claude-for-zen/profile"))
        if validate := shutil.which("desktop-file-validate"):
            self.assertEqual(subprocess.run([validate, launcher], capture_output=True, text=True).stdout, "")

    def test_the_same_source_gives_the_same_file(self):
        copy = self.dir / "copy"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", ".*"), copy_function=shutil.copyfile)  # New dates
        first, second = self.dir / "a.xpi", self.dir / "b.xpi"
        install("--build", str(first), env=self.env)
        install("--build", str(second), env=self.env, root=copy)
        self.assertEqual(first.read_bytes(), second.read_bytes())


if __name__ == "__main__":
    unittest.main()
