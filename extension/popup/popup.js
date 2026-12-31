const $ = id => document.getElementById(id);
const text = (key, ...values) => browser.i18n.getMessage(key, values);
const DECISIONS = { always: "decisionAlways", session: "decisionSession", deny: "decisionDeny" };

function row(title, detail, onRemove, { action = "remove", color } = {}) {
  const item = document.createElement("li");
  if (color) {
    item.className = "agent-tab";
    item.style.setProperty("--agent", color);
  }
  const info = document.createElement("div");
  const name = document.createElement("div");
  name.className = "name";
  name.textContent = title;
  const note = document.createElement("p");
  note.className = "detail";
  note.textContent = detail;
  info.append(name, note);
  const remove = document.createElement("button");
  remove.type = "button";
  remove.textContent = text(action);
  remove.setAttribute("aria-label", text(`${action}Entry`, title));
  remove.addEventListener("click", async () => {
    await onRemove();
    await render();
    (document.querySelector("li button") ?? $("allow")).focus();
  });
  item.append(info, remove);
  return item;
}

/** An agent with its tabs. The user can take over each of them. */
function agentRows({ name, color, tabs, busy, gone }) {
  const head = document.createElement("li");
  head.className = "agent";
  head.style.setProperty("--agent", color);
  const info = document.createElement("div");
  const title = document.createElement("div");
  title.className = "name";
  title.textContent = name;
  const note = document.createElement("p");
  note.className = "detail";
  note.textContent = text(gone ? "agentWaits" : busy ? "agentBusy" : "agentTabs", String(tabs.length));
  info.append(title, note);
  head.append(info);
  return [head, ...tabs.map(tab =>
    row(tab.title, tab.url, () => browser.zenBridge.takeTab(tab.id), { action: "take", color }))];
}

async function render() {
  const [state, connection] = await Promise.all([
    browser.zenBridge.getState(),
    browser.runtime.sendMessage("connection"),
  ]);
  const key = !connection.connected ? "stateDisconnected" : state.paused ? "statePaused" : "stateConnected";
  $("state").textContent = text(key);
  $("help").hidden = connection.connected;
  $("help").textContent = text("stateDisconnectedHelp");
  $("allow").checked = !state.paused;
  // A frame can have a permission of its own, although the user was never asked about its site.
  const origins = [...new Set([...state.sites, ...state.scripts, ...state.sends, ...state.deletes].map(({ origin }) => origin))];
  $("empty").hidden = origins.length > 0;
  $("sites").replaceChildren(
    ...origins.map(origin => {
      const has = list => list.some(entry => entry.origin === origin && entry.decision !== "deny");
      const site = state.sites.find(entry => entry.origin === origin);
      let detail = text(site ? DECISIONS[site.decision] : "decisionFrame");
      detail = has(state.scripts) ? text("scriptsToo", detail) : detail;
      detail = has(state.sends) ? text("sendsToo", detail) : detail;
      detail = has(state.deletes) ? text("deletesToo", detail) : detail;
      return row(origin, detail, () => browser.zenBridge.forgetSite(origin));
    })
  );
  $("agent-section").hidden = !state.agents.length && !state.taken.length;
  $("agents").replaceChildren(
    ...state.taken.map(tab =>
      row(tab.title, text("takenByYou"), () => browser.zenBridge.giveTab(tab.id), { action: "giveBack" })),
    ...state.agents.flatMap(agentRows)
  );
  $("addon-section").hidden = !state.blocked.length;
  $("addons").replaceChildren(
    ...state.blocked.map(({ id, name }) => row(name, id, () => browser.zenBridge.allowAddon(id), { action: "trust" }))
  );
  $("trigger-section").hidden = !state.triggers.length;
  $("triggers").replaceChildren(
    ...state.triggers.map(({ id, name, runs }) =>
      row(name, text("triggerRuns", String(runs)), () => browser.zenBridge.removeTrigger(id))
    )
  );
}

document.documentElement.lang = browser.i18n.getUILanguage();
for (const element of document.querySelectorAll("[data-text]")) {
  element.textContent = text(element.dataset.text);
}
$("allow").addEventListener("change", async event => {
  await browser.zenBridge.setPaused(!event.target.checked);
  await render();
});
render();
