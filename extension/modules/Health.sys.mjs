/** Zen's own functions can change with any update. This tells which parts of Zen Bridge no longer fit. */
const VERSION_PREF = "extensions.zenBridge.zenVersion";

const PARTS = {
  "tabs and workspaces": {
    gZenWorkspaces: [
      "activeWorkspace", "allStoredTabs", "privateWindowOrDisabled", "promiseInitialized", "getWorkspaces", "isSpaceLocked",
      "changeWorkspaceWithID", "moveTabToWorkspace", "createAndSaveWorkspace", "removeWorkspace", "reorderWorkspace",
      "saveWorkspace", "workspaceElement", "getActiveWorkspace",
    ],
  },
  folders: { gZenFolders: ["createFolder"], gZenWorkspaces: ["allTabGroups"] },
  "split view": { gZenViewSplitter: ["splitTabs", "removeGroup"] },
  glance: { gZenGlanceManager: ["openGlance", "closeGlance", "fullyOpenGlance", "splitGlance", "getFocusedTab"] },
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

/** True once after Zen has been updated, and at the very first start. */
export function isNewZen() {
  const version = `${Services.appinfo.version} ${Services.appinfo.appBuildID}`;
  const isNew = Services.prefs.getStringPref(VERSION_PREF, "") !== version;
  Services.prefs.setStringPref(VERSION_PREF, version);
  return isNew;
}
