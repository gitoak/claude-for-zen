/** What is in front in Zen's window. Zen animates every change of that, and ignores it while a question lies over the window. */
import { oneAfterTheOther } from "./Turns.sys.mjs";

const QUESTION = "window-modal-open";

/** Whatever changes the tabs of a window, their places or what is in front, and every new question, goes through this. */
export const inTurn = oneAfterTheOther();

/** Whether a question lies over the window, or the next one is about to. */
export const isAsking = win => win.document.documentElement.hasAttribute(QUESTION) || !!win.gDialogBox?._queued?.length;

/** Opens a question, but not in the middle of a change, because Zen would stop halfway. Returns the answer. */
export async function ask(open) {
  let answer;
  await inTurn(async () => {
    answer = open();
  });
  return answer;
}

/**
 * When the tab in front closes, Zen selects another one. While a question is open it does not, and then goes on with
 * the closed tab for ever, so that the window is of no more use. This selects the other tab in time.
 */
export function onTabClose({ target: tab }) {
  const { gBrowser, gZenWorkspaces, document } = tab.documentGlobal;
  const root = document.documentElement;
  if (tab === gBrowser.selectedTab && root.hasAttribute(QUESTION)) {
    root.removeAttribute(QUESTION);
    gBrowser.selectedTab = gBrowser._findTabToBlurTo(tab) ?? gZenWorkspaces._emptyTab;
    root.setAttribute(QUESTION, true);
  }
}
