"""Zen Bridge turns off the check for signatures. For all other extensions it has to keep that check up itself."""
import json
import time
import unittest
import zipfile

from harness import ZenSession, serve_folder, wait_for

OTHER = "other@example.test"
ALLOWED = "extensions.zenBridge.allowedAddons"


class AddonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.zen = ZenSession(permanent=True)

    @classmethod
    def tearDownClass(cls):
        cls.zen.close()

    def build(self, name, id=OTHER, version="1.0"):
        path = self.zen.dir / f"{name}.xpi"
        manifest = {"manifest_version": 2, "name": name, "version": version,
                    "browser_specific_settings": {"gecko": {"id": id}}}
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("manifest.json", json.dumps(manifest))
        return path

    def install(self, path, source=None):
        """Install a file as Zen's own pages do, and return how it ended."""
        return self.zen.chrome("""
            const [path, source] = arguments;
            const file = Cc["@mozilla.org/file/local;1"].createInstance(Ci.nsIFile);
            file.initWithPath(path);
            return (async () => {
              const install = source
                ? await AddonManager.getInstallForURL(source, { telemetryInfo: { source: "test" } })
                : await AddonManager.getInstallForFile(file);
              const ended = new Promise(resolve => install.addListener({
                onInstallEnded: () => resolve("installed"), onInstallCancelled: () => resolve("refused"),
                onInstallFailed: () => resolve("failed"), onDownloadFailed: () => resolve("download failed"),
              }));
              install.install();
              return ended;
            })();
        """, str(path), source)

    def install_from_web(self, path):
        server = serve_folder(self.zen.dir)
        try:
            self.zen.chrome("Services.prefs.setBoolPref('extensions.install.requireSecureOrigin', false)")
            return self.install(path, f"http://127.0.0.1:{server.server_address[1]}/{path.name}")
        finally:
            server.shutdown()
            server.server_close()

    def is_active(self, id=OTHER):
        return self.zen.chrome("return AddonManager.getAddonByID(arguments[0]).then(addon => addon?.isActive ?? null)", id)

    def answer(self, button):
        self.zen.answer_next(button)
        self.zen.menu(press="Allow Sneaky")
        time.sleep(1.5)  # Marionette can do nothing while the question is open.
        self.assertIn(OTHER, self.zen.chrome("return window.testAnswered") or "")

    def test_other_extensions_need_a_signature(self):
        path = self.build("Sneaky")
        self.assertEqual(self.install(path), "refused")
        self.assertIsNone(self.is_active())
        self.assertIn(f"Sneaky | {OTHER} | Allow…", self.zen.menu())
        self.answer("cancel")
        self.assertEqual(self.install(path), "refused")
        self.answer("accept")
        wait_for(lambda: OTHER in self.zen.chrome("return Services.prefs.getStringPref(arguments[0], '')", ALLOWED), 5, "the answer")
        self.assertEqual(self.install(path), "installed")
        self.assertTrue(self.is_active())
        self.assertNotIn("Sneaky", str(self.zen.menu()))

        # That was about this file. A website could offer something else by the same name.
        self.assertEqual(self.install_from_web(self.build("Sneaky2", version="2.0")), "refused")

        # Something that came into the profile in another way is switched off at the next start.
        self.zen.chrome("Services.prefs.clearUserPref(arguments[0])", ALLOWED)
        self.zen.quit()
        self.zen.start()
        self.zen.wait_for_host()
        wait_for(lambda: self.is_active() is False, 5, "the extension to be switched off")
        self.assertIn("Sneaky", str(self.zen.menu()))
        self.zen.chrome("AddonManager.getAddonByID(arguments[0]).then(addon => addon.enable())", OTHER)
        wait_for(lambda: self.is_active() is False, 5, "the extension to be switched off again")
        self.zen.chrome("return AddonManager.getAddonByID(arguments[0]).then(addon => addon.uninstall())", OTHER)

    def test_an_error_does_not_let_it_in(self):
        """Zen installs an extension if the check breaks off with an error."""
        self.zen.chrome("gNotificationBox.appendNotification = () => { throw new Error('broken') }")
        self.assertEqual(self.install(self.build("Broken")), "refused")
        self.assertIn("Broken", str(self.zen.menu()))

    def test_nothing_else_can_pass_for_zen_bridge(self):
        own = "zen-bridge@claude-for-zen"
        path = self.build("Zen Bridge", own, "99.0")
        self.assertEqual(self.install_from_web(path), "refused")
        version = self.zen.chrome("return AddonManager.getAddonByID(arguments[0]).then(addon => addon.version)", own)
        self.assertNotEqual(version, "99.0")
        self.assertIn("workspaces", self.zen.ok("tabs_list"))


if __name__ == "__main__":
    unittest.main()
