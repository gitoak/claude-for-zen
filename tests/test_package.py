"""Things that have to agree with each other before a release."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "plugin/server"))
import tools  # noqa: E402
import zen_mcp  # noqa: E402


class PackageTests(unittest.TestCase):
    def read(self, path):
        return (ROOT / path).read_text()

    def test_versions(self):
        versions = {json.loads(self.read(path))["version"]
                    for path in ("extension/manifest.json", "plugin/.claude-plugin/plugin.json")}
        self.assertEqual(versions, {zen_mcp.VERSION})

    def test_every_tool_has_an_action_and_known_parameters(self):
        bridge, params = self.read("extension/modules/Bridge.sys.mjs"), self.read("extension/modules/Params.sys.mjs")
        for tool in tools.TOOLS:
            self.assertRegex(bridge, rf"\n    {tool['name']}: ")
            names = set(tool["inputSchema"]["properties"]) - {"agent"}  # The MCP server handles that one.
            for name in names:
                self.assertRegex(params, rf"\b{name}: ", f"{tool['name']}.{name}")
            taken = re.search(rf"\b{tool['name']}: \"([^\"]*)\"", params)
            self.assertEqual(set(taken[1].split()), names, tool["name"])

    def test_changelog(self):
        self.assertIn(f"\n## {zen_mcp.VERSION}\n", self.read("CHANGELOG.md"))

    def test_github_runs_every_test(self):
        parts = re.findall(r"^ +- (test_.+)$", self.read(".github/workflows/tests.yml"), re.MULTILINE)
        for path in (ROOT / "tests").glob("test_*.py"):
            runs = [part for part in parts if any(word in path.stem for word in part.split())]
            self.assertEqual(len(runs), 1, path.name)

    def test_no_duration_depends_on_the_clock(self):
        """Somebody can set the clock of the computer back. Only triggers end at a time of day."""
        for path in (ROOT / "extension/modules").glob("*.mjs"):
            if path.name != "Triggers.sys.mjs":
                lines = [line for line in path.read_text().splitlines() if "Date.now()" in line and "toLocaleTimeString" not in line]
                self.assertEqual(lines, [], path.name)

    def test_translations(self):
        english, german = (json.loads(self.read(f"extension/_locales/{language}/messages.json")) for language in ("en", "de"))
        self.assertEqual(english.keys(), german.keys())
        used = set(re.findall(r'(?:#text|\btext)\("(\w+)"', "".join(
            path.read_text() for path in (ROOT / "extension").rglob("*.mjs"))))
        self.assertLessEqual(used, english.keys())

    def test_build(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "zen-bridge.xpi"
            subprocess.run([sys.executable, ROOT / "install.py", "--build", target], check=True, stdout=subprocess.DEVNULL)
            with zipfile.ZipFile(target) as archive:
                names = archive.namelist()
        self.assertIn("manifest.json", names)
        self.assertFalse([name for name in names if "__" in name or name.startswith((".", "/"))])


if __name__ == "__main__":
    unittest.main()
