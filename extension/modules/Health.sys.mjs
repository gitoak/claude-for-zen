/** Zen's own functions can change with any update. This tells which parts of Zen Bridge no longer fit. */
const VERSION_PREF = "extensions.zenBridge.zenVersion";

const PARTS = {
  pages: { document: ["getConnectedShadowRoots"] },
  "tabs and workspaces": {
    gZenWorkspaces: [
      "activeWorkspace", "allStoredTabs", "privateWindowOrDisabled", "promiseInitialized", "getWorkspaces", "isSpaceLocked",
      "changeWorkspaceWithID", "moveTabToWorkspace", "createAndSaveWorkspace", "removeWorkspace", "reorderWorkspace",
      "saveWorkspace", "workspaceElement", "getActiveWorkspace", "lastSelectedWorkspaceTabs", "_emptyTab",
    ],
    gBrowser: ["_findTabToBlurTo", "zenHandleTabMove"],
  },
  folders: { gZenFolders: ["createFolder"], gZenWorkspaces: ["allTabGroups"] },
  "split view": { gZenViewSplitter: ["splitTabs", "removeGroup", "removeTabFromGroup", "_data", "MAX_TABS"] },
  glance: {
    gZenGlanceManager: [
      "openGlance", "manageTabClose", "fullyOpenGlance", "splitGlance", "getFocusedTab", "getTabOrGlanceParent", "fillOverlay",
    ],
  },
  essentials: { gZenPinnedTabManager: ["addToEssentials", "removeEssentials"] },
  "compact mode": { gZenCompactModeManager: ["preference"] },
};
/** Files of Gecko that are loaded only when they are needed. */
const FILES = {
  "clicks and keys": "chrome://remote/content/external/EventUtils.js",
  JavaScript: "moz-src:///devtools/platform/jsdebugger.sys.mjs",
};

/** Names what this Zen does not have, for example "folders (gZenFolders.createFolder)". */
export async function missingParts(win) {
  const missing = Object.entries(PARTS).flatMap(([part, objects]) => {
    const names = Object.entries(objects).flatMap(([object, members]) =>
      members.filter(member => !win[object] || !(member in win[object])).map(member => `${object}.${member}`));
    return names.length ? `${part} (${names.join(", ")})` : [];
  });
  const files = await Promise.all(Object.entries(FILES).map(async ([part, address]) => {
    const isThere = await fetch(address).then(reply => reply.ok, () => false);
    return isThere ? [] : `${part} (${address})`;
  }));
  return [...missing, ...files.flat()];
}

const versionOfZen = () => `${Services.appinfo.version} ${Services.appinfo.appBuildID}`;

/** True after an update of Zen, and at the very first start, until the check has worked once. */
export const isNewZen = () => Services.prefs.getStringPref(VERSION_PREF, "") !== versionOfZen();
export const rememberZen = () => Services.prefs.setStringPref(VERSION_PREF, versionOfZen());
