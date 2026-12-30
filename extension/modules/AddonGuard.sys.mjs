/**
 * Zen Bridge has no signature from Mozilla, so the user had to turn off that check for the whole of Zen.
 * This keeps up the check for all other extensions, except those that the user allows by name.
 */
import { AddonManager } from "resource://gre/modules/AddonManager.sys.mjs";

const ALLOWED_PREF = "extensions.zenBridge.allowedAddons";
const TYPES = ["extension", "theme", "locale"];

const isSigned = addon =>
  !TYPES.includes(addon.type) || addon.signedState === undefined || addon.signedState > AddonManager.SIGNEDSTATE_MISSING;

export class AddonGuard {
  /** Name by id, of what was refused or switched off since Zen started. */
  #blocked = new Map();
  #own;
  #onBlocked;
  #listener = {
    /** Zen stops an installation if one listener returns false. */
    onInstallStarted: install => {
      const { addon } = install;
      // Only a file on this computer can replace Zen Bridge itself. A website could offer something else by its name.
      const isUpdate = addon.id === this.#own && install.sourceURI?.schemeIs("file");
      if (isUpdate || (addon.id !== this.#own && this.#isFine(addon))) {
        return true;
      }
      this.#note(addon);
      return false;
    },
    onEnabled: addon => this.#check(addon),
  };

  /** `onBlocked(name)` tells the user. */
  constructor(own, onBlocked) {
    this.#own = own;
    this.#onBlocked = onBlocked;
    AddonManager.addInstallListener(this.#listener);
    AddonManager.addAddonListener(this.#listener);
    this.ready = AddonManager.getAddonsByTypes(TYPES).then(addons => Promise.all(addons.map(addon => this.#check(addon))));
    this.ready.catch(console.error);
  }

  stop() {
    AddonManager.removeInstallListener(this.#listener);
    AddonManager.removeAddonListener(this.#listener);
  }

  get #allowed() {
    try {
      const list = JSON.parse(Services.prefs.getStringPref(ALLOWED_PREF, "[]"));
      return Array.isArray(list) ? list : [];
    } catch {
      return [];
    }
  }

  /** Extensions that developers load by hand only last until Zen closes. Zen always lets them do that. */
  #isFine(addon) {
    return isSigned(addon) || addon.isBuiltin || addon.isSystem || addon.temporarilyInstalled || this.#allowed.includes(addon.id);
  }

  #note(addon) {
    const isNew = !this.#blocked.has(addon.id);
    this.#blocked.set(addon.id, addon.name);
    if (isNew) {
      this.#onBlocked(addon.name);
    }
  }

  async #check(addon) {
    if (addon.id === this.#own || this.#isFine(addon) || !addon.isActive) {
      return;
    }
    await addon.disable();
    this.#note(addon);
  }

  list() {
    return [...this.#blocked].map(([id, name]) => ({ id, name }));
  }

  nameOf(id) {
    return this.#blocked.get(id);
  }

  /** The user trusts this one. Switches it on again if it was already there. */
  async allow(id) {
    Services.prefs.setStringPref(ALLOWED_PREF, JSON.stringify([...new Set([...this.#allowed, id])]));
    this.#blocked.delete(id);
    await (await AddonManager.getAddonByID(id))?.enable();
  }
}
