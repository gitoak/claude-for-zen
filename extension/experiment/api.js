/* globals ExtensionAPI, Services, ChromeUtils, Ci */
"use strict";

const resources = Services.io
  .getProtocolHandler("resource")
  .QueryInterface(Ci.nsIResProtocolHandler);

this.zenBridge = class extends ExtensionAPI {
  onStartup() {
    // A new host name each time, because Gecko caches modules by address until it restarts.
    this.host = `zen-bridge-${Date.now().toString(36)}`;
    resources.setSubstitution(
      this.host,
      Services.io.newURI("modules/", null, this.extension.rootURI)
    );
    const { Bridge } = ChromeUtils.importESModule(`resource://${this.host}/Bridge.sys.mjs`);
    this.bridge = new Bridge(this.host, this.extension, (key, ...values) =>
      this.extension.localizeMessage(key, values)
    );
  }

  onShutdown(isAppShutdown) {
    if (isAppShutdown || !this.bridge) {
      return;
    }
    this.bridge.stop();
    resources.setSubstitution(this.host, null);
  }

  getAPI() {
    const { bridge } = this;
    return {
      zenBridge: {
        call: (method, params, who) => bridge.call(method, params, who),
        endSession: async client => bridge.agents.end(client),
        getState: async () => bridge.state,
        setPaused: async paused => bridge.setPaused(paused),
        forgetSite: async origin => bridge.forgetSite(origin),
        takeTab: async number => bridge.agents.take(number),
        giveTab: async number => bridge.agents.giveBack(number),
        allowAddon: id => bridge.allowAddon(id),
        removeTrigger: async id => void bridge.triggers.remove(id),
      },
    };
  }
};
