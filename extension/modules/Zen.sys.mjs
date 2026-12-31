/** Zen's own features: workspaces, folders, essentials, split view, Glance and compact mode. */
import { setTimeout } from "resource://gre/modules/Timer.sys.mjs";
import { ToolError } from "./Errors.sys.mjs";
import { inTurn } from "./Front.sys.mjs";
import { Glance, isInGlance, withGlance } from "./Glance.sys.mjs";
import { containerName } from "./Tabs.sys.mjs";
import { inTime } from "./Turns.sys.mjs";

const MAX_ANIMATION = 3000;
const LAYOUTS = { columns: "vsep", rows: "hsep", grid: "grid" };
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
/** Even an empty folder has a hidden tab. Without it, Zen is just removing the folder, which takes a moment. */
const isFolder = element => !!element?.isZenFolder && element.tabs.length > 0;
const isSplit = element => !!element?.hasAttribute?.("split-view-group");

export class Zen {
  constructor({ tabs, sites, agents, text }) {
    this.tabs = tabs;
    this.sites = sites;
    this.agents = agents;
    this.text = text;
    this.glance = new Glance({ tabs, agents });
  }

  /** The workspace that an agent works in. It stays the same if the user or another agent switches to another one. */
  home(win, { agent }) {
    const spaces = win.gZenWorkspaces;
    const own = spaces.getWorkspaces().find(space => space.uuid === agent?.workspace && !this.tabs.isLocked(win, space.uuid));
    const space = own ?? spaces.getActiveWorkspace();
    if (this.tabs.isLocked(win, space?.uuid)) {
      throw new ToolError("The current workspace is locked. Name another workspace, or ask the user to unlock it in Zen.");
    }
    if (agent) {
      agent.workspace = space?.uuid;
    }
    return space;
  }

  /** Stops if another agent uses one of these tabs, or a page that lies over one in Glance. */
  #checkFree(tabs, { agent }) {
    withGlance(tabs).forEach(tab => this.agents.check(this.tabs.numberOf(tab), agent));
  }

  #tabsIn(win, folder) {
    return win.gZenWorkspaces.allStoredTabs.filter(tab => folder.contains(tab) && !tab.hasAttribute("zen-empty-tab"));
  }

  /**
   * Asks the user before all these tabs are closed. Returns a function for the last moment before that. It stops if
   * others have come in since then, or if somebody else uses one by now.
   */
  async #confirmClosing(win, id, find, ctx, ask) {
    const agreed = find();
    this.#checkFree(agreed, ctx);
    const text = ask(String(agreed.length));
    if (text) {
      await this.sites.confirm(win, `${id} ${agreed.map(tab => this.tabs.numberOf(tab))}`, text, ctx);
    }
    return () => {
      const tabs = find();
      if (tabs.some(tab => !agreed.includes(tab))) {
        throw new ToolError("More tabs have come in since the user was asked, so nothing was deleted. Try again. Zen then asks about all of them.");
      }
      this.#checkFree(tabs, ctx);
      return tabs;
    };
  }

  /** The tabs with these numbers, if this agent can give them another place. That changes the split view they are in. */
  #movable(numbers, ctx) {
    const tabs = this.tabs.findAll(numbers);
    const views = tabs[0].documentGlobal.gZenViewSplitter._data;
    this.#checkFree(tabs, ctx);
    this.#checkFree(views.filter(view => view.tabs.some(tab => tabs.includes(tab))).flatMap(view => view.tabs), ctx);
    const tab = tabs.find(isInGlance);
    if (tab) {
      throw new ToolError(
        `Tab ${this.tabs.numberOf(tab)} lies in Glance, over another page. Make it a tab of its own first: ` +
          "tab_select, then glance with the action expand."
      );
    }
    return tabs;
  }

  #describeTab(tab, usedBy) {
    const user = usedBy(tab);
    return { ...this.tabs.describe(tab), ...(user ? { used_by: user } : {}) };
  }

  // Overview

  async overview(usedBy) {
    const main = await this.tabs.mainWindow();
    const view = { usedBy, seen: new Set() };
    const windows = this.tabs.windows().map(win => this.#describeWindow(win, view));
    const [first, ...others] = windows;
    const more = others.filter(entry => entry.essentials.length || entry.workspaces.some(w => w.tabs?.length || w.pinned?.length));
    return {
      ...first,
      compact_mode: main.gZenCompactModeManager.preference,
      containers: this.tabs.containers(),
      ...(more.length ? { other_windows: more } : {}),
    };
  }

  #describeWindow(win, view) {
    const spaces = win.gZenWorkspaces;
    const essentials = [...win.document.querySelectorAll("#zen-essentials .zen-workspace-tabs-section")]
      .flatMap(section => this.#describeItems(win, section.children, view));
    const workspaces = spaces.getWorkspaces().map(space => {
      const info = { id: space.uuid, name: space.name };
      if (space.icon) {
        info.icon = space.icon;
      }
      if (space.uuid === spaces.activeWorkspace) {
        info.selected = true;
      }
      if (space.containerTabId) {
        info.container = containerName(space.containerTabId);
      }
      if (this.tabs.isLocked(win, space.uuid)) {
        return { ...info, locked: true };
      }
      const element = spaces.workspaceElement(space.uuid);
      if (element) {
        info.pinned = this.#describeItems(win, element.pinnedTabsContainer.children, view);
        info.tabs = this.#describeItems(win, element.tabsContainer.children, view);
      }
      return info;
    });
    return { workspaces, essentials };
  }

  #describeItems(win, children, view) {
    const items = [];
    for (const child of children) {
      if (win.gBrowser.isTab(child)) {
        const number = this.tabs.numberOf(child);
        if (this.tabs.isUsable(child) && !view.seen.has(number)) {
          view.seen.add(number);
          items.push(this.#describeTab(child, view.usedBy));
          const glance = child.querySelector(".tabbrowser-tab[zen-glance-tab]");
          if (glance) {
            items.push(this.#describeTab(glance, view.usedBy));
          }
        }
      } else if (isFolder(child)) {
        items.push({
          folder: child.label,
          id: child.id,
          ...(child.collapsed ? { collapsed: true } : {}),
          items: this.#describeItems(win, child.allItems, view),
        });
      } else if (isSplit(child)) {
        const tabs = this.#describeItems(win, child.tabs, view);
        if (tabs.length) {
          items.push({ split_view: tabs });
        }
      } else if (win.gBrowser.isTabGroup(child) && child.tabs.length) {
        items.push({ group: child.label, items: this.#describeItems(win, child.tabs, view) });
      }
    }
    return items;
  }

  // Finding things

  workspace(win, wanted) {
    const spaces = win.gZenWorkspaces.getWorkspaces();
    const text = String(wanted).trim();
    const matches = spaces.filter(space => space.uuid === text);
    if (!matches.length) {
      matches.push(...spaces.filter(space => space.name.trim().toLowerCase() === text.toLowerCase()));
    }
    if (matches.length !== 1) {
      throw new ToolError(
        matches.length
          ? `Several workspaces are called "${text}". Use the id from tabs_list.`
          : `There is no workspace "${text}". Available: ${spaces.map(space => space.name).join(", ")}`
      );
    }
    if (this.tabs.isLocked(win, matches[0].uuid)) {
      throw new ToolError("This workspace is locked. Ask the user to unlock it in Zen.");
    }
    return matches[0];
  }

  #folders(win) {
    return win.gZenWorkspaces.allTabGroups.filter(
      group => isFolder(group) && !this.tabs.isLocked(win, group.getAttribute("zen-workspace-id"))
    );
  }

  folder(win, wanted) {
    const folders = this.#folders(win);
    const text = String(wanted).trim();
    const matches = folders.filter(folder => folder.id === text);
    if (!matches.length) {
      matches.push(...folders.filter(folder => folder.label.trim().toLowerCase() === text.toLowerCase()));
    }
    if (matches.length !== 1) {
      throw new ToolError(
        matches.length
          ? `Several folders are called "${text}". Use the id from tabs_list.`
          : `There is no folder "${text}".`
      );
    }
    return matches[0];
  }

  #level(folder) {
    let level = 0;
    for (let parent = folder.group; parent; parent = parent.group) {
      level++;
    }
    return level;
  }

  /** Levels of folders below and including this one. */
  #height(folder) {
    return 1 + Math.max(0, ...folder.allItems.filter(isFolder).map(child => this.#height(child)));
  }

  #checkDepth(parent, height) {
    const limit = Services.prefs.getIntPref("zen.folders.max-subfolders", 5);
    if (this.#level(parent) + 1 + height > limit) {
      throw new ToolError(`Zen allows ${limit} levels of folders. This would be too deep.`);
    }
  }

  // Workspaces

  async workspaceCreate({ name, icon, container, select = true }, { agent, call }) {
    const win = await this.tabs.mainWindow();
    const label = cleanName(name);
    const containerId = container ? this.tabs.containerId(container) : 0;
    const create = () => inTime(win.gZenWorkspaces.createAndSaveWorkspace(label, icon || undefined, !select, containerId));
    const space = await (select ? this.agents.toFront(win, call, create) : inTurn(create));
    if (!space) {
      throw new ToolError("Zen did not create the workspace.");
    }
    if (select && agent) {
      agent.workspace = space.uuid;
    }
    return { workspace: { id: space.uuid, name: space.name } };
  }

  async workspaceSelect({ workspace }, { agent, call }) {
    const win = await this.tabs.mainWindow();
    return this.agents.toFront(win, call, async () => {
      const space = this.workspace(win, workspace);
      await inTime(win.gZenWorkspaces.changeWorkspaceWithID(space.uuid));
      if (agent) {
        agent.workspace = space.uuid;
      }
      return { selected: space.name };
    });
  }

  async workspaceEdit({ workspace, name, icon, container, position }) {
    const win = await this.tabs.mainWindow();
    const spaces = win.gZenWorkspaces;
    return inTurn(async () => {
      const space = this.workspace(win, workspace);
      if (position !== undefined && (position < 1 || position > spaces.getWorkspaces().length)) {
        throw new ToolError(`The position must be between 1 and ${spaces.getWorkspaces().length}.`);
      }
      if (name !== undefined) {
        space.name = cleanName(name);
      }
      if (icon !== undefined) {
        space.icon = icon;
      }
      if (container !== undefined) {
        space.containerTabId = this.tabs.containerId(container);
      }
      spaces.saveWorkspace(space);
      if (position !== undefined) {
        await inTime(spaces.reorderWorkspace(space.uuid, position - 1));
      }
      return { workspace: { id: space.uuid, name: space.name } };
    });
  }

  async workspaceDelete({ workspace }, ctx) {
    const win = await this.tabs.mainWindow();
    const spaces = win.gZenWorkspaces;
    const space = this.workspace(win, workspace);
    if (spaces.getWorkspaces().length < 2) {
      throw new ToolError("The last workspace cannot be deleted.");
    }
    const inside = () => spaces.allStoredTabs.filter(
      tab => tab.getAttribute("zen-workspace-id") === space.uuid && !tab.hasAttribute("zen-empty-tab")
    );
    const check = await this.#confirmClosing(win, `workspace ${space.uuid}`, inside, ctx, count => this.text("confirmWorkspace", space.name, count));
    const remove = async () => {
      check();
      if (space.uuid === spaces.activeWorkspace) {
        const next = spaces.getWorkspaces().find(
          entry => entry.uuid !== space.uuid && !this.tabs.isLocked(win, entry.uuid)
        );
        if (!next) {
          throw new ToolError("All other workspaces are locked.");
        }
        await inTime(spaces.changeWorkspaceWithID(next.uuid));
      }
      await this.#closeGlances(check());
      check(); // Until here, the user could still open a page there.
      await Promise.race([spaces.removeWorkspace(space.uuid), sleep(3000)]);
    };
    await (space.uuid === spaces.activeWorkspace ? this.agents.toFront(win, ctx.call, remove) : inTurn(remove));
    return { deleted: space.name };
  }

  // Folders

  async folderCreate({ name, parent, workspace, tabs = [] }, ctx) {
    const label = cleanName(name);
    const main = await this.tabs.mainWindow();
    return inTurn(async () => {
      const items = tabs.length ? this.#movable(tabs, ctx) : [];
      const win = items[0]?.documentGlobal ?? main;
      const options = { label };
      if (parent !== undefined) {
        const outer = this.folder(win, parent);
        this.#checkDepth(outer, 1);
        outer.collapsed = false;
        options.insertAfter = outer.groupContainer.lastElementChild;
        options.workspaceId = outer.getAttribute("zen-workspace-id");
      } else if (workspace !== undefined) {
        options.workspaceId = this.workspace(win, workspace).uuid;
      } else {
        options.workspaceId = this.home(win, ctx).uuid;
      }
      const folder = win.gZenFolders.createFolder([], options);
      this.#putInFolder(win, items, folder);
      await this.#follow(win);
      return { folder: { id: folder.id, name: folder.label, parent: folder.group?.label } };
    });
  }

  async folderEdit({ folder: wanted, name, collapsed, parent, workspace }, ctx) {
    if (parent !== undefined && workspace !== undefined) {
      throw new ToolError("Give either parent or workspace, not both.");
    }
    const win = await this.tabs.mainWindow();
    return inTurn(async () => {
      const folder = this.folder(win, wanted);
      if (parent !== undefined || workspace !== undefined) {
        this.#checkFree(this.#tabsIn(win, folder), ctx); // They move with it.
      }
      if (name !== undefined) {
        folder.name = cleanName(name);
        folder.dispatchEvent(new win.CustomEvent("ZenFolderRenamed", { bubbles: true }));
      }
      if (parent !== undefined && parent !== "none") {
        const outer = this.folder(win, parent);
        if (outer === folder || folder.contains(outer)) {
          throw new ToolError("A folder cannot be moved into itself.");
        }
        this.#checkDepth(outer, this.#height(folder));
        outer.collapsed = false;
        this.#moveFolder(win, folder, outer.getAttribute("zen-workspace-id"), () =>
          outer.groupContainer.append(folder)
        );
      } else if (parent === "none" || workspace !== undefined) {
        const id = workspace !== undefined
          ? this.workspace(win, workspace).uuid
          : folder.getAttribute("zen-workspace-id");
        const pinned = win.gZenWorkspaces.workspaceElement(id).pinnedTabsContainer;
        this.#moveFolder(win, folder, id, () => pinned.insertBefore(folder, pinned.lastChild));
      }
      if (collapsed !== undefined) {
        folder.collapsed = collapsed;
      }
      await this.#follow(win);
      return { folder: { id: folder.id, name: folder.label, parent: folder.group?.label } };
    });
  }

  /** If the tab in front now lies in another workspace, Zen goes there with it, as it does when the user moves a tab. */
  async #follow(win) {
    const { gBrowser, gZenWorkspaces: spaces } = win;
    const front = win.gZenGlanceManager.getTabOrGlanceParent(gBrowser.selectedTab);
    const space = front.getAttribute("zen-workspace-id");
    if (space && space !== spaces.activeWorkspace) { // Essentials have none.
      spaces.lastSelectedWorkspaceTabs[space] = front;
      await inTime(spaces.changeWorkspaceWithID(space));
    }
  }

  #moveFolder(win, folder, workspaceId, move) {
    win.gBrowser.zenHandleTabMove(folder, move);
    for (const element of [folder, ...folder.allItemsRecursive]) {
      element.setAttribute("zen-workspace-id", workspaceId);
    }
    win.gBrowser.tabContainer._invalidateCachedTabs();
    folder.dispatchEvent(new win.CustomEvent("ZenFolderChangedWorkspace", { bubbles: true }));
  }

  async folderDelete({ folder: wanted, close_tabs: closeTabs = false }, ctx) {
    const win = await this.tabs.mainWindow();
    const folder = this.folder(win, wanted);
    const name = folder.label;
    if (!closeTabs) {
      return inTurn(async () => {
        if (folder.allItems.some(isFolder)) {
          throw new ToolError("This folder contains other folders. Move or delete those first.");
        }
        this.#checkFree(this.#tabsIn(win, folder), ctx);
        const end = ChromeUtils.now() + MAX_ANIMATION;
        while (folder.allItems.some(item => item.isZenFolder) && ChromeUtils.now() < end) {
          await sleep(20); // Folders that were just deleted are still there for a moment, and Zen would trip over them.
        }
        await inTime(folder.unpackTabs());
        return { removed: name, tabs: "kept" };
      });
    }
    const inside = () => this.#tabsIn(win, folder);
    const check = await this.#confirmClosing(win, `folder ${folder.id}`, inside, ctx, count => count !== "0" && this.text("confirmFolder", name, count));
    await inTurn(async () => {
      await this.#closeGlances(check());
      check();
      await inTime(folder.delete());
    });
    return { removed: name, tabs: "closed" };
  }

  /** Zen does not notice if a tab is taken out of a split view. It would go on with a view that has lost a part. */
  #leaveSplitView(win, tabs) {
    for (const tab of tabs) {
      win.gZenViewSplitter.removeTabFromGroup(tab, undefined, { forUnsplit: true });
    }
  }

  #putInFolder(win, items, folder) {
    const space = folder.getAttribute("zen-workspace-id");
    this.#leaveSplitView(win, items);
    for (const tab of items) {
      if (tab.hasAttribute("zen-essential")) {
        win.gZenPinnedTabManager.removeEssentials(tab, false);
      }
      if (tab.getAttribute("zen-workspace-id") !== space) {
        win.gBrowser.ungroupTab(tab);
        win.gZenWorkspaces.moveTabToWorkspace(tab, space);
      }
      win.gBrowser.pinTab(tab);
      folder.addTabs([isSplit(tab.group) ? tab.group : tab]);
    }
  }

  // Tabs

  tabsMove({ tabs, folder, workspace, essentials, pinned }, ctx) {
    const targets = [folder, workspace, essentials, pinned].filter(target => target !== undefined);
    if (targets.length !== 1 || essentials === false) {
      throw new ToolError("Give exactly one target: folder, workspace, essentials: true or pinned.");
    }
    return inTurn(async () => {
      const items = this.#movable(tabs, ctx);
      const win = items[0].documentGlobal;
      this.#moveTabs(win, items, { folder, workspace, essentials, pinned });
      await this.#follow(win);
      return { moved: items.map(tab => this.tabs.numberOf(tab)) };
    });
  }

  #moveTabs(win, items, { folder, workspace, essentials, pinned }) {
    if (folder !== undefined) {
      this.#putInFolder(win, items, this.folder(win, folder));
    } else if (workspace !== undefined) {
      const space = this.workspace(win, workspace);
      this.#leaveSplitView(win, items);
      for (const tab of items) {
        this.#release(win, tab);
        win.gZenWorkspaces.moveTabToWorkspace(tab, space.uuid);
      }
    } else if (essentials) {
      this.#leaveSplitView(win, items);
      const rejected = items.filter(tab => !win.gZenPinnedTabManager.addToEssentials(tab));
      if (rejected.length) {
        throw new ToolError(
          `Zen did not add ${rejected.map(tab => this.tabs.numberOf(tab)).join(", ")} to the essentials. ` +
            "They may be full, or the tab uses another container."
        );
      }
    } else {
      this.#leaveSplitView(win, items);
      for (const tab of items) {
        this.#release(win, tab);
        win.gBrowser[pinned ? "pinTab" : "unpinTab"](tab);
      }
    }
  }

  /** Takes a tab out of the essentials and out of its folder. */
  #release(win, tab) {
    if (tab.hasAttribute("zen-essential")) {
      win.gZenPinnedTabManager.removeEssentials(tab, false);
    }
    while (isFolder(tab.group)) {
      win.gBrowser.ungroupTab(tab);
    }
  }

  async #closeGlances(tabs) {
    for (const tab of tabs.filter(isInGlance)) {
      await this.glance.close(tab);
    }
  }

  async tabClose({ tabs }, ctx) {
    const items = withGlance(this.tabs.findAll(tabs));
    const foreign = items.filter(tab => !this.tabs.isOwn(tab));
    const win = items[0].documentGlobal;
    if (foreign.length) {
      const names = foreign.slice(0, 8).map(tab => `• ${tab.label.slice(0, 80)}`);
      if (foreign.length > names.length) {
        names.push("…");
      }
      await this.sites.confirm(win, `tabs ${foreign.map(tab => this.tabs.numberOf(tab))}`, this.text("confirmTabs", String(foreign.length), names.join("\n")), ctx);
    }
    await inTurn(async () => {
      this.#checkFree(items, ctx); // Another agent may have started to use one of them meanwhile.
      await this.#closeGlances(items);
      for (const tab of items) {
        if (!tab.closing && tab.isConnected && !isInGlance(tab) && !tab.glanceTab) {
          win.gBrowser.removeTab(tab, { animate: false });
        }
      }
      await sleep(100);
    });
    const open = items.filter(tab => tab.isConnected && !tab.closing);
    if (open.length) {
      throw new ToolError(`Still open: ${open.map(tab => this.tabs.numberOf(tab)).join(", ")}. The page may be asking the user.`);
    }
    return { closed: items.map(tab => this.tabs.numberOf(tab)) };
  }

  // Views

  async splitView({ tabs, layout = "columns" }, ctx) {
    const win = this.#movable(tabs, ctx)[0].documentGlobal;
    const splitter = win.gZenViewSplitter;
    if (layout === "none") {
      return inTurn(async () => {
        const [tab] = this.#movable(tabs, ctx);
        const index = splitter._data.findIndex(group => group.tabs.includes(tab));
        if (index < 0) {
          throw new ToolError("This tab is not in a split view.");
        }
        splitter.removeGroup(index);
        return { split_view: "ended" };
      });
    }
    if (!LAYOUTS[layout]) {
      throw new ToolError(`Unknown layout: ${layout}`);
    }
    return this.agents.toFront(win, ctx.call, async () => {
      const items = this.#movable(tabs, ctx);
      if (items.length < 2 || items.length > splitter.MAX_TABS) {
        throw new ToolError(`A split view needs 2 to ${splitter.MAX_TABS} tabs.`);
      }
      if (items.some(tab => tab.hasAttribute("zen-essential"))) {
        throw new ToolError("Essentials cannot be split.");
      }
      const spaces = new Set(items.map(tab => tab.getAttribute("zen-workspace-id")));
      if (spaces.size > 1) {
        throw new ToolError("The tabs are in different workspaces. Move them to one first.");
      }
      const [space] = spaces;
      if (space && space !== win.gZenWorkspaces.activeWorkspace) {
        await inTime(win.gZenWorkspaces.changeWorkspaceWithID(space));
        this.tabs.findAll(tabs); // The user may have closed one meanwhile.
      }
      this.#leaveSplitView(win, items);
      win.gBrowser.selectedTab = items[0];
      const group = splitter.splitTabs(items, LAYOUTS[layout]);
      if (!group) {
        throw new ToolError("Zen did not split these tabs.");
      }
      // If only some of the tabs are pinned, Zen leaves those in their place and shows copies of them.
      for (const copy of group.tabs.filter(tab => !items.includes(tab))) {
        this.tabs.markOwn(copy);
        this.agents.claim(this.tabs.numberOf(copy), ctx.agent);
      }
      return { split_view: group.tabs.map(tab => this.tabs.numberOf(tab)), layout };
    });
  }

  async compactMode({ enabled }) {
    const win = await this.tabs.mainWindow();
    const manager = win.gZenCompactModeManager;
    return inTurn(async () => {
      if (manager.preference !== enabled) {
        manager.preference = enabled;
        await sleep(600);
      }
      if (manager.preference !== enabled) {
        throw new ToolError("Zen did not change compact mode. Try again in a moment.");
      }
      return { compact_mode: enabled };
    });
  }
}

function cleanName(name) {
  const text = String(name).replace(/\s+/g, " ").trim().slice(0, 100);
  if (!text) {
    throw new ToolError("The name must not be empty.");
  }
  return text;
}
