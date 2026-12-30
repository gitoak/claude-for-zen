const $ = id => document.getElementById(id);
const text = (key, ...values) => browser.i18n.getMessage(key, values);
const DECISIONS = { always: "decisionAlways", session: "decisionSession", deny: "decisionDeny" };

function row(title, detail, onRemove) {
  const item = document.createElement("li");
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
  remove.textContent = text("remove");
  remove.setAttribute("aria-label", text("removeEntry", title));
  remove.addEventListener("click", async () => {
    await onRemove();
    await render();
    (document.querySelector("li button") ?? $("allow")).focus();
  });
  item.append(info, remove);
  return item;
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
  $("empty").hidden = state.sites.length > 0;
  $("sites").replaceChildren(
    ...state.sites.map(({ origin, decision }) =>
      row(origin, text(DECISIONS[decision]), () => browser.zenBridge.forgetSite(origin))
    )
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
