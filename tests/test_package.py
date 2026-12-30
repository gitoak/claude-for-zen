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
            for name in set(tool["inputSchema"]["properties"]) - {"agent"}:  # The MCP server handles that one.
                self.assertRegex(params, rf"\b{name}: ", f"{tool['name']}.{name}")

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
