/** Finds and describes tabs. Leaves out private windows and locked workspaces. */
import { ToolError } from "./Errors.sys.mjs";
import { redact } from "./Secrets.sys.mjs";
import { inTime } from "./Turns.sys.mjs";

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  BrowserWindowTracker: "resource:///modules/BrowserWindowTracker.sys.mjs",
  ContextualIdentityService: 
    "moz-src:///toolkit/components/contextualidentity/ContextualIdentityService.sys.mjs",
  PrivateBrowsingUtils: "resource://gre/modules/PrivateBrowsingUtils.sys.mjs",
});

export class Tabs {
  #numbers = new Map();
  #loose = new WeakMap();
  #next = 1;
  /** Titles in which a page repeats something secret. */
  #secretTitles = new WeakMap();
  /** Tabs that Claude opened. Closing one of these needs no question. */
  #own = new Set();

  /** Usable windows, the most recently used one first. */
  windows() {
    return lazy.BrowserWindowTracker.orderedWindows.filter(
      win =>
        !win.closed &&
        win.gZenWorkspaces &&
        !win.gZenWorkspaces.privateWindowOrDisabled &&
        !win.gZenVerticalTabsManager?.hidesTabsToolbar &&
        !lazy.PrivateBrowsingUtils.isWindowPrivate(win)
    );
  }

  async mainWindow() {
    const [win] = this.windows();
    if (!win) {
      throw new ToolError("No usable Zen window is open. Private windows are not available.");
    }
    await inTime(win.gZenWorkspaces.promiseInitialized);
    return win;
  }

  isLocked(win, workspaceId) {
    return !!workspaceId && !!win.gZenWorkspaces.isSpaceLocked(workspaceId);
  }

  isUsable(tab) {
    const win = tab.documentGlobal;
    return (
      !tab.closing &&
      !tab.hasAttribute("zen-empty-tab") &&
      !this.isLocked(win, tab.getAttribute("zen-workspace-id"))
    );
  }

  /** Synced windows show the same tab more than once. Those copies share an id, which new tabs get late. */
  numberOf(tab) {
    const number = this.#loose.get(tab) ?? this.#numbers.get(tab.id) ?? this.#next++;
    this.#loose.set(tab, number);
    if (tab.id && !this.#numbers.has(tab.id)) {
      this.#numbers.set(tab.id, number);
    }
    return number;
  }

  find(number) {
    if (!Number.isInteger(number)) {
      throw new ToolError("A tab id must be a whole number from tabs_list.");
    }
    const matches = this.windows()
      .flatMap(win => [...win.gZenWorkspaces.allStoredTabs])
      .filter(tab => this.isUsable(tab) && this.numberOf(tab) === number);
    const tab = matches.find(match => !match.hasAttribute("pending")) ?? matches[0];
    if (!tab) {
      throw new ToolError(`There is no tab ${number}. Call tabs_list for the current tabs.`);
    }
    return tab;
  }

  findAll(numbers) {
    if (!Array.isArray(numbers) || !numbers.length) {
      throw new ToolError("Give at least one tab id.");
    }
    const tabs = [...new Set(numbers.map(number => this.find(number)))];
    if (new Set(tabs.map(tab => tab.documentGlobal)).size > 1) {
      throw new ToolError("The tabs are in different windows. Handle one window at a time.");
    }
    return tabs;
  }

  hideTitle(browser, title) {
    this.#secretTitles.set(browser, title);
  }

  markOwn(tab) {
    this.#own.add(this.numberOf(tab));
  }

  isOwn(tab) {
    return this.#own.has(this.numberOf(tab));
  }

  describe(tab) {
    const info = {
      id: this.numberOf(tab),
      title: this.#secretTitles.get(tab.linkedBrowser) === tab.label ? "[hidden]" : displayTitle(tab.label),
      url: displayUrl(tab.linkedBrowser?.currentURI),
    };
    const flags = {
      selected: tab.selected,
      unloaded: tab.hasAttribute("pending"),
      still_loading: tab.linkedPanel && tab.linkedBrowser.webProgress?.isLoadingDocument, // Asking an unloaded tab would load it.
      opened_by_claude: this.isOwn(tab),
      glance: tab.hasAttribute("zen-glance-tab"),
    };
    for (const [name, value] of Object.entries(flags)) {
      if (value) {
        info[name] = true;
      }
    }
    const container = containerName(tab.userContextId);
    if (container) {
      info.container = container;
    }
    return info;
  }

  containers() {
    return lazy.ContextualIdentityService.getPublicIdentities().map(identity =>
      lazy.ContextualIdentityService.getUserContextLabel(identity.userContextId)
    );
  }

  /** Returns the number of a container given by name. */
  containerId(name) {
    if (name.trim().toLowerCase() === "none") {
      return 0;
    }
    const identity = lazy.ContextualIdentityService.getPublicIdentities().find(
      entry => containerName(entry.userContextId).toLowerCase() === name.trim().toLowerCase()
    );
    if (!identity) {
      throw new ToolError(`There is no container "${name}". Available: ${this.containers().join(", ") || "none"}`);
    }
    return identity.userContextId;
  }
}

export function containerName(id) {
  return id ? lazy.ContextualIdentityService.getUserContextLabel(id) : "";
}

/** While a page loads, its title is the whole address. */
const displayTitle = title => redact(title.replace(/^(\S+?)[?#]\S+$/, "$1?…").slice(0, 200));

/** Query and fragment can hold tokens or search terms, so they are not shown. */
export function displayUrl(uri) {
  if (!uri) {
    return "";
  }
  if (uri.schemeIs("http") || uri.schemeIs("https")) {
    return uri.prePath.replace(/\/\/[^/@]*@/, "//") + uri.filePath + (uri.query ? "?…" : "");
  }
  return uri.schemeIs("about") ? uri.spec : `${uri.scheme}:…`;
}
