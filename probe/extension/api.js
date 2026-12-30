this.zenProbe = class extends ExtensionAPI {
  getAPI() { return { zenProbe: { async run() {
    const w = Services.wm.getMostRecentWindow("navigator:browser");
    const r = {}; const sleep = ms => new Promise(f => w.setTimeout(f, ms));
    const step = async (n, f) => { try { r[n] = (await f()) ?? "ok"; } catch (e) { r[n] = "ERROR " + e; } };
    const P = Services.scriptSecurityManager.getSystemPrincipal();
    const add = u => w.gBrowser.addTab(u, { triggeringPrincipal: P });
    let a, b, c, d, parent, child;
    r.webdriver = w.navigator.webdriver;
    await step("workspaces_before", () => w.gZenWorkspaces.getWorkspaces().map(x => x.name));
    await step("workspace_created", async () => { const s = await w.gZenWorkspaces.createAndSaveWorkspace("Claude Test"); await sleep(1500); return s?.name; });
    await step("workspaces_after", () => w.gZenWorkspaces.getWorkspaces().map(x => x.name));
    await step("tabs", async () => { [a,b,c,d] = ["https://example.com/?a","https://example.com/?b","https://example.org/?c","https://example.org/?d"].map(add); await sleep(2500); return w.gBrowser.tabs.length; });
    await step("folder", () => { parent = w.gZenFolders.createFolder([a], { label: "Research" }); return parent.label; });
    await step("nested_folder", () => { child = w.gZenFolders.createFolder([b], { label: "Subfolder", insertAfter: parent.groupContainer.lastElementChild }); return child.label + " in " + child.group?.label; });
    await step("split", async () => { w.gBrowser.selectedTab = c; await sleep(500); w.gZenViewSplitter.splitTabs([c, d], "vsep"); await sleep(1500); return "active=" + w.gZenViewSplitter.splitViewActive; });
    await step("essential", async () => { const e = add("https://example.com/?essential"); await sleep(1500); w.gZenPinnedTabManager.addToEssentials(e); await sleep(500); return "set=" + e.hasAttribute("zen-essential"); });
    await step("compact", async () => { const m = w.gZenCompactModeManager; const v = m.preference; m.toggle(); await sleep(800); const n = m.preference; m.toggle(); return v + "->" + n; });
    await IOUtils.writeJSON(PathUtils.join(PathUtils.profileDir, "zen-probe-result.json"), r);
  } } }; }
};
