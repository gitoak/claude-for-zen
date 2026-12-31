/** Glance shows a page over another one. Zen keeps the two as a pair, which must not be torn apart. */
import { setTimeout } from "resource://gre/modules/Timer.sys.mjs";
import { ToolError } from "./Errors.sys.mjs";
import { inTime } from "./Turns.sys.mjs";

const MAX_ANIMATION = 3000;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const isOpen = tab => tab.isConnected && !tab.closing;

export const isInGlance = tab => tab.hasAttribute("zen-glance-tab");

/** These tabs, and before each one the page that lies over it. Zen closes that one with it. */
export const withGlance = tabs => [...new Set(tabs.flatMap(tab => (tab.glanceTab ? [tab.glanceTab, tab] : [tab])))];

export class Glance {
  constructor({ tabs, agents }) {
    this.tabs = tabs;
    this.agents = agents;
  }

  async open(url, { agent, call }) {
    const win = await this.tabs.mainWindow();
    const { gBrowser, gZenGlanceManager: glance } = win;
    return this.agents.toFront(win, call, async () => {
      await this.#untilClosed(glance);
      const behind = gBrowser.selectedTab;
      if (!this.tabs.isUsable(behind)) {
        throw new ToolError("Glance needs an open page behind it. Select a tab first.");
      }
      this.agents.check(this.tabs.numberOf(behind), agent); // The two then belong together.
      if (glance.getFocusedTab(1)) {
        throw new ToolError("Glance is already open. Close it first.");
      }
      const area = win.windowUtils.getBoundsWithoutFlushing(gBrowser.tabpanels);
      const opening = inTime(glance.openGlance({
        url: url.spec,
        clientX: area.width / 2,
        clientY: area.height / 2,
        width: 10,
        height: 10,
        triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal(),
      })).then(tab => ({ tab }));
      let result;
      while (!result) {
        result = await Promise.race([opening, sleep(50)]);
        const { glanceTab } = behind;
        if (!result && glanceTab && ![behind, glanceTab].includes(gBrowser.selectedTab)) {
          // The user has gone to another tab. Zen never finishes then, but the page is there and waits over the one behind it.
          result = { tab: glanceTab };
        }
      }
      if (!result.tab) {
        throw new ToolError("Zen did not open Glance.");
      }
      return result.tab;
    });
  }

  async change(action, { agent, call }) {
    const win = await this.tabs.mainWindow();
    return this.agents.toFront(win, call, async () => {
      const glance = win.gZenGlanceManager;
      await this.#untilClosed(glance);
      const tab = glance.getFocusedTab(1);
      if (!tab) {
        throw new ToolError("Glance is not open.");
      }
      const number = this.tabs.numberOf(tab);
      this.agents.check(number, agent);
      if (action === "close") {
        await this.close(tab);
        if (isOpen(tab)) {
          throw new ToolError("Glance is still open. The page may be asking the user.");
        }
        return { glance: "closed" };
      }
      await inTime(action === "split" ? glance.splitGlance() : glance.fullyOpenGlance());
      return { glance: action === "split" ? "split" : "expanded", tab: number };
    });
  }

  /** Closes a page in Glance, whether it is in front or not. The page behind it stays. */
  async close(tab) {
    const { gBrowser, gZenGlanceManager: glance } = tab.documentGlobal;
    await this.#untilClosed(glance);
    if (!isOpen(tab)) {
      return;
    }
    if (gBrowser.tabs.length > 1) {
      glance.fillOverlay(tab.linkedBrowser); // Otherwise Zen would hide the page that was last shown in Glance instead of this one.
      glance.manageTabClose(tab);
      await this.#untilClosed(glance);
      if (tab.closing) {
        gBrowser.removeTab(tab, { animate: false }); // Ends the animation. Otherwise its page stays if the one behind it is closed now.
      }
      return;
    }
    // From a workspace with a single tab, Zen stops halfway and can never open or close Glance again. So the pair is parted here.
    const behind = glance.getTabOrGlanceParent(tab);
    [behind, tab].forEach(part => part.removeAttribute("glance-id"));
    tab.removeAttribute("zen-glance-tab");
    behind.linkedBrowser?.closest(".browserSidebarContainer")?.removeAttribute("style"); // Zen has dimmed it.
    gBrowser.removeTab(tab, { animate: false });
  }

  /** Zen closes Glance with an animation. Until that has ended, it takes nothing else. */
  async #untilClosed(glance) {
    const end = ChromeUtils.now() + MAX_ANIMATION;
    while (glance.closingGlance && ChromeUtils.now() < end) {
      await sleep(20);
    }
  }
}
