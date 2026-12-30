/** Takes requests from the native host and runs actions of a fixed list, one at a time or as a chain. */
import { setTimeout } from "resource://gre/modules/Timer.sys.mjs";
import { AddonGuard } from "./AddonGuard.sys.mjs";
import { Agents } from "./Agents.sys.mjs";
import { ToolError } from "./Errors.sys.mjs";
import { isNewZen, missingParts } from "./Health.sys.mjs";
import { Pages, parseUrl } from "./Pages.sys.mjs";
import { Sites } from "./Sites.sys.mjs";
import { Tabs } from "./Tabs.sys.mjs";
import { Triggers } from "./Triggers.sys.mjs";
import { Zen } from "./Zen.sys.mjs";
import { checkParams } from "./Params.sys.mjs";

const AlertNotification = Components.Constructor(
  "@mozilla.org/alert-notification;1", "nsIAlertNotification", "initWithObject"
);

const PAUSED_PREF = "extensions.zenBridge.paused";
const MAX_STEPS = 50;
/** Zen may get stuck in one change. The next one does not wait longer than this. */
const MAX_CHANGE = 10000;

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

/** Actions that work on one tab. In a chain they use the tab of the step before. */
const TAB_ACTIONS = new Set([
  "tab_select", "navigate", "read_page", "page_text", "screenshot", "click", "hover", "type", "key", "scroll",
  "form_input", "wait_for", "trigger_create", "run_js", "tab_request",
]);
/** While one of these works in a tab, no other call may change the same tab. */
const CHANGING = new Set(["navigate", "click", "hover", "type", "key", "scroll", "form_input", "run_js", "tab_close"]);
/** These change Zen's own structure in several steps, so they run one after the other. */
const ONE_AT_A_TIME = new Set([
  "workspace_create", "workspace_select", "workspace_edit", "folder_create", "folder_edit", "tabs_move", "split_view",
  "compact_mode",
]);
/** These show the user something else, so they wait while the user clicks or types. */
const COMES_TO_FRONT = {
  tab_select: () => true, workspace_select: () => true, split_view: () => true, glance: () => true,
  tab_open: ({ select }) => select === true, workspace_create: ({ select }) => select !== false,
};
/** Nobody can answer questions when a trigger runs, so these are left out. */
const NOT_IN_TRIGGERS = new Set([
  "workspace_delete", "folder_delete", "screenshot", "tabs_list", "trigger_create", "trigger_list", "trigger_delete",
  "run_js", "tab_request", "tab_release", "agents_list",
]);
/** Text that Claude wants to write must not be mistaken for a reference to a step. */
const LITERAL = new Set(["text", "value", "gone", "find", "query", "code", "reason"]);

export class Bridge {
  /** Calls of agents by the number that their session gave them, so that they can be cancelled. */
  #running = new Map();
  #paused = Services.prefs.getBoolPref(PAUSED_PREF, false);

  /** Every action that can be asked for. Nothing else is reachable. */
  #actions = {
    tabs_list: async (_, ctx) => {
      await this.pages.checkTitles();
      const usedBy = tab => {
        const owner = this.agents.ownerOf(this.tabs.numberOf(tab));
        return owner && (owner === ctx.agent ? "you" : owner.name);
      };
      return { you: ctx.agent.name, ...(await this.zen.overview(usedBy)) };
    },
    agents_list: async (_, ctx) => {
      await this.pages.checkTitles();
      return this.#listAgents(ctx);
    },
    tab_request: (params, ctx) => this.#requestTab(params, ctx),
    tab_release: ({ tabs }, ctx) => {
      const released = tabs ?? this.agents.tabsOf(ctx.agent);
      released.forEach(number => this.agents.release(number, ctx.agent));
      return { released };
    },
    run_js: (params, ctx) => this.pages.runScript(params, ctx),
    tab_open: (params, ctx) => this.pages.open(params, ctx, this.zen),
    tab_close: (params, ctx) => this.zen.tabClose(params, ctx),
    tab_select: (params, ctx) => this.pages.select(params, ctx),
    navigate: (params, ctx) => this.pages.navigate(params, ctx),
    read_page: (params, ctx) => this.pages.read(params, ctx),
    page_text: (params, ctx) => this.pages.readText(params, ctx),
    screenshot: (params, ctx) => this.pages.screenshot(params, ctx),
    click: (params, ctx) => this.pages.act("click", params, ctx),
    hover: (params, ctx) => this.pages.act("hover", params, ctx),
    type: (params, ctx) => this.pages.act("type", params, ctx),
    key: (params, ctx) => this.pages.act("key", params, ctx),
    scroll: (params, ctx) => this.pages.act("scroll", params, ctx),
    form_input: (params, ctx) => this.pages.act("set", params, ctx),
    wait_for: (params, ctx) => this.#waitFor(params, ctx),
    run_steps: (params, ctx) => this.#runSteps(params, ctx),
    trigger_create: (params, ctx) => this.#createTrigger(params, ctx),
    trigger_list: (_, ctx) => this.triggers.list(ctx.agent),
    trigger_delete: ({ trigger }, ctx) => this.triggers.remove(trigger, ctx.agent),
    tabs_move: params => this.zen.tabsMove(params),
    workspace_create: (params, ctx) => this.zen.workspaceCreate(params, ctx),
    workspace_select: (params, ctx) => this.zen.workspaceSelect(params, ctx),
    workspace_edit: params => this.zen.workspaceEdit(params),
    workspace_delete: (params, ctx) => this.zen.workspaceDelete(params, ctx),
    folder_create: (params, ctx) => this.zen.folderCreate(params, ctx),
    folder_edit: params => this.zen.folderEdit(params),
    folder_delete: (params, ctx) => this.zen.folderDelete(params, ctx),
    split_view: params => this.zen.splitView(params),
    glance: (params, ctx) => this.#glance(params, ctx),
    compact_mode: params => this.zen.compactMode(params),
    notify: params => this.#notify(params),
  };

  constructor(host, { id, version }, text) {
    this.text = text;
    this.version = version;
    this.addons = new AddonGuard(id, name => this.#notify({ text: text("addonBlocked", oneLine(name)) }));
    this.tabs = new Tabs();
    this.sites = new Sites(text);
    this.scripts = new Sites(text, { pref: "extensions.zenBridge.scriptSites", messages: "script" });
    this.agents = new Agents({
      isWatched: number => this.triggers.active.some(trigger => trigger.tab === number),
      onChange: (number, agent) => this.pages.mark(number, agent),
    });
    this.sends = new Sites(text, { pref: "extensions.zenBridge.sendSites" });
    const parts = { tabs: this.tabs, sites: this.sites, scripts: this.scripts, sends: this.sends, agents: this.agents, text };
    this.zen = new Zen(parts);
    this.pages = new Pages({ host, ...parts });
    this.triggers = new Triggers({
      pages: this.pages,
      agents: this.agents,
      runSteps: (params, ctx) => this.#runSteps(params, ctx),
      isPaused: () => this.#paused,
    });
    if (isNewZen()) {
      this.#checkZen().then(missing => {
        if (missing.length) {
          this.#notify({ text: text("zenChanged", missing.join(", ")) });
        }
      }).catch(console.error);
    }
  }

  /** What this version of Zen does not have. Known since the last check. */
  static missing = [];

  async #checkZen() {
    Bridge.missing = await missingParts(await this.tabs.mainWindow());
    return Bridge.missing;
  }

  /** For install.py --check. This says nothing about pages or tabs. */
  async #status() {
    const { version, platformVersion } = Services.appinfo;
    return {
      extension: this.version, zen: version, gecko: platformVersion, paused: this.#paused, missing: await this.#checkZen(),
      agents: this.agents.list(() => null).agents.length,
    };
  }

  stop() {
    this.addons.stop();
    this.triggers.stop();
    this.pages.stop();
  }

  get state() {
    const { agents, taken } = this.agents.list(number => this.#describe(number));
    return {
      paused: this.#paused, sites: this.sites.list(), scripts: this.scripts.list(), sends: this.sends.list(), triggers: this.triggers.summary(),
      agents, taken, blocked: this.addons.list(),
    };
  }

  /** Only the menu of Zen Bridge calls this, never Claude. */
  async allowAddon(id) {
    const name = this.addons.nameOf(id);
    const win = await this.tabs.mainWindow();
    const options = { ask: true, title: "addonTitle", yes: "addonYes", no: "addonNo" };
    try {
      await this.sites.confirm(win, `addon ${id}`, this.text("addonText", oneLine(name ?? id), id), options);
    } catch (error) {
      if (error instanceof ToolError) {
        return;
      }
      throw error;
    }
    await this.addons.allow(id);
  }

  forgetSite(origin) {
    this.sites.forget(origin);
    this.scripts.forget(origin);
    this.sends.forget(origin);
  }

  #describe(number) {
    try {
      return this.tabs.describe(this.tabs.find(number));
    } catch {
      return null;
    }
  }

  setPaused(paused) {
    this.#paused = paused;
    Services.prefs.setBoolPref(PAUSED_PREF, paused);
  }

  /** Returns { result } or { error }. `who` comes from the host program and tells which agent is calling. */
  async call(method, params, { client, agent: names } = {}) {
    if (client === undefined) {
      return { error: "The helper program is older than the Zen Bridge extension. Ask the user to run install.py again and to restart Zen." };
    }
    if (method === "status") {
      return this.#status().then(result => ({ result }), error => ({ error: explain(error) }));
    }
    const id = `${client}/${names?.call}`;
    if (method === "cancel") {
      const running = this.#running.get(`${client}/${params.call}`);
      return { result: { cancelled: !!(running && (running.stopped = true)) } };
    }
    let call;
    try {
      this.pages.watchUser();
      const agent = this.agents.get(client, names ?? {});
      call = this.agents.begin(agent, method);
      this.#running.set(id, call);
      const result = format(await this.#perform(method, params, { ask: true, agent, call }));
      return { result: this.#withNews(result, agent) };
    } catch (error) {
      return { error: call ? this.#withNews(explain(error), call.agent) : explain(error) };
    } finally {
      if (call) {
        this.#running.delete(id);
        this.agents.finish(call);
      }
    }
  }

  /** Only text counts as a name. A list with one name would pass for it here, but not in the rules for that action. */
  #isAction(name) {
    return typeof name === "string" && Object.hasOwn(this.#actions, name);
  }

  async #perform(method, params, ctx) {
    if (!this.#isAction(method)) {
      throw new ToolError(
        `Zen does not know the action ${String(method).slice(0, 100)}. The Zen Bridge extension may be older than the plugin. Ask the user to update it.`
      );
    }
    if (this.#paused) {
      throw new ToolError("The user has paused access to Zen. They can resume it with the Zen Bridge button in Zen.");
    }
    checkParams(method, params);
    if (TAB_ACTIONS.has(method) && params.tab === undefined && params.trigger === undefined) {
      throw new ToolError("Give the tab.");
    }
    this.agents.goOn(ctx.call);
    if (COMES_TO_FRONT[method]?.(params)) {
      await this.agents.screen(ctx.call);
    }
    if (ONE_AT_A_TIME.has(method)) {
      (params.tabs ?? []).forEach(number => this.agents.check(number, ctx.agent));
      const before = Promise.race([this.#lastChange.catch(() => {}), sleep(MAX_CHANGE)]);
      const change = before.then(() => this.#actions[method](params, ctx));
      this.#lastChange = change;
      return change;
    }
    return this.#inTabs(method, params, ctx, () => this.#actions[method](params, ctx));
  }

  /** Makes sure that the tabs of an action belong to its agent, and that nobody else works in them meanwhile. */
  async #inTabs(method, params, ctx, action) {
    const { agents } = this;
    if (method === "tab_request" || (method === "wait_for" && params.trigger !== undefined)) {
      return action();
    }
    if (method === "tab_close") {
      for (const number of params.tabs ?? []) {
        this.tabs.find(number);
        await agents.turn(number, ctx.call);
      }
      return action();
    }
    if (!TAB_ACTIONS.has(method)) {
      return action();
    }
    const number = this.tabs.numberOf(this.tabs.find(params.tab));
    const isNew = agents.claim(number, ctx.agent);
    try {
      if (CHANGING.has(method)) {
        await agents.turn(number, ctx.call);
      } else if (method === "wait_for") {
        agents.letGo(ctx.call); // Waiting is for others to act, for example a trigger.
      }
      agents.noteUse(number, ctx.agent);
      return await action();
    } catch (error) {
      if (isNew && agents.ownerOf(number) === ctx.agent) {
        agents.release(number, ctx.agent); // For example because the user does not allow the site.
      }
      throw error;
    } finally {
      agents.noteUse(number, ctx.agent);
    }
  }

  #lastChange = Promise.resolve();

  #withNews(result, agent) {
    const news = this.agents.takeNews(agent);
    if (!news.length) {
      return result;
    }
    return typeof result === "string"
      ? `${result}\n\n${news.join("\n")}`
      : { ...result, text: `${result.text}\n\n${news.join("\n")}` };
  }

  // Chains

  /** Runs steps one after the other and stops at the first one that fails. */
  async #runSteps({ steps, chains, tab }, ctx) {
    if ((steps === undefined) === (chains === undefined)) {
      throw new ToolError("Give either steps or chains.");
    }
    const lists = chains ?? [steps];
    if (!lists.length) {
      throw new ToolError("Give at least one chain.");
    }
    lists.forEach(list => this.#checkSteps(list, ctx));
    if (lists.flat().length > MAX_STEPS) {
      throw new ToolError(`A call can have ${MAX_STEPS} steps.`);
    }
    const results = await Promise.all(lists.map(async list => {
      const call = this.agents.part(ctx.call); // Chains can wait for each other when they need the same tab.
      try {
        return await this.#chain(list, tab, { ...ctx, call });
      } finally {
        this.agents.letGo(call);
      }
    }));
    const text = results.map((result, i) => (chains ? `Chain ${i + 1}\n${result.text}` : result.text)).join("\n\n");
    const images = results.flatMap(result => result.images);
    return images.length ? { text, images } : text;
  }

  #checkSteps(steps, ctx) {
    if (!Array.isArray(steps) || !steps.length) {
      throw new ToolError("A chain needs at least one step.");
    }
    for (const step of steps) {
      if (typeof step !== "object" || !step || !this.#isAction(step.do) || step.do === "run_steps") {
        throw new ToolError(`This cannot be a step: ${JSON.stringify(step)?.slice(0, 200)}`);
      }
      if (ctx.unattended && NOT_IN_TRIGGERS.has(step.do)) {
        throw new ToolError(`A trigger cannot use ${step.do}.`);
      }
    }
  }

  async #chain(steps, tab, ctx) {
    const lines = [];
    const images = [];
    const ids = [];
    let current = tab;
    let failed = false;
    for (const [index, { do: name, ...given }] of steps.entries()) {
      try {
        const params = fill(given, ids);
        if (TAB_ACTIONS.has(name) && params.trigger === undefined) {
          params.tab ??= current;
        }
        // Several pages in a row can load at the same time.
        const hurry = name === "tab_open" && steps[index + 1]?.do === "tab_open";
        const result = await this.#perform(name, params, { ...ctx, quiet: true, hurry });
        const id = result?.id ?? result?.workspace?.id ?? result?.folder?.id ?? result?.trigger;
        ids.push(id);
        current = name === "tab_close" ? undefined : (TAB_ACTIONS.has(name) ? params.tab ?? current : Number.isInteger(id) ? id : current);
        if (result?.image) {
          images.push(result.image);
        }
        if (name === "wait_for" && !result.met) {
          throw new ToolError("This did not happen in time.");
        }
        const shown = typeof result === "string" ? `\n${result}` : ` ${result.image ? result.text : format(result)}`;
        lines.push(`${index + 1} ${name}:${shown}`);
      } catch (error) {
        const left = steps.length - index - 1;
        lines.push(`${index + 1} ${name} FAILED: ${explain(error)}`);
        if (left) {
          lines.push(`Stopped here. ${left} more ${left === 1 ? "step was" : "steps were"} not run.`);
        }
        failed = true;
        break;
      }
    }
    const last = steps.at(-1).do;
    if (current !== undefined && !ctx.unattended && (failed || !["read_page", "page_text", "screenshot"].includes(last))) {
      lines.push("", await this.#pageNews(current, ctx));
    }
    return { text: lines.join("\n"), images };
  }

  async #pageNews(number, { agent }) {
    if (this.agents.ownerOf(number) !== agent) {
      return ""; // Released, or it never belonged to this agent.
    }
    try {
      const tab = this.tabs.find(number);
      return tab.linkedPanel && !tab.hasAttribute("pending") ? `Tab ${number}: ${await this.pages.news(tab)}` : "";
    } catch (error) {
      return explain(error);
    }
  }

  // Waiting and triggers

  async #waitFor(params, ctx) {
    const { trigger, seconds = 15 } = params;
    if (trigger !== undefined) {
      this.agents.letGo(ctx.call); // The trigger may need the tab that this chain works in.
      return this.triggers.next(trigger, seconds, ctx);
    }
    return this.pages.waitFor(params, ctx, () => this.#paused || ctx.call.stopped);
  }

  async #createTrigger(params, ctx) {
    this.#checkSteps(params.steps, Triggers.context);
    checkParams("when", params.when);
    params.steps.forEach(({ do: name, ...given }) => checkParams(name, fill(given, null)));
    // Ask for all sites now, while the user is there.
    const win = await this.tabs.mainWindow();
    for (const step of params.steps) {
      const address = step.url ?? (["back", "forward", "reload"].includes(step.to) ? undefined : step.to);
      if (address !== undefined && step.do !== "wait_for") {
        await this.pages.allow(parseUrl(address), win, ctx);
      }
    }
    return this.triggers.create(params, ctx);
  }

  // Agents

  #listAgents(ctx) {
    const { agents, taken } = this.agents.list(number => this.#describe(number));
    return {
      you: ctx.agent.name,
      agents: agents.map(({ color: _, gone, busy, asks, ...agent }) => ({
        ...agent,
        ...(agent.id === ctx.agent.id ? { you: true } : {}),
        ...(gone ? { ended: true } : {}),
        ...(busy && agent.id !== ctx.agent.id ? { working: true } : {}),
        ...(asks.length ? { asks_for: asks } : {}),
      })),
      ...(taken.length ? { taken_by_user: taken.map(tab => tab.id) } : {}),
    };
  }

  async #requestTab({ tab: number, reason, seconds = 30 }, ctx) {
    const tab = this.tabs.find(number);
    const askUser = (kind, owner) => {
      const texts = kind === "user"
        ? this.text("requestUser", tab.label.slice(0, 80), oneLine(reason))
        : this.text("requestAgent", tab.label.slice(0, 80), owner.name, ctx.agent.name, oneLine(reason));
      return this.sites.confirm(tab.documentGlobal, `request ${kind} ${number}`, texts, {
        ...ctx, title: "requestTitle", yes: "requestYes", no: "requestNo",
      });
    };
    return this.agents.request({ tab: number, reason, seconds }, ctx.call, askUser);
  }

  /** Only for steps, mainly those of triggers. */
  #notify({ text }) {
    const alert = new AlertNotification({ title: this.text("name"), text: (text ?? "").slice(0, 300) });
    Cc["@mozilla.org/alerts-service;1"].getService(Ci.nsIAlertsService).showAlert(alert);
    return { notified: true };
  }

  async #glance({ action, url }, ctx) {
    if (action !== "open") {
      return this.zen.glanceAction(action, ctx);
    }
    const uri = parseUrl(url);
    await this.pages.allow(uri, await this.tabs.mainWindow(), ctx);
    const tab = await this.zen.glanceOpen(uri);
    this.pages.take(tab, ctx);
    return this.tabs.describe(tab);
  }
}

/** Replaces "$2" with the id of the tab, workspace or folder that step 2 opened or created. */
function fill(params, ids) {
  const replace = value => {
    if (Array.isArray(value)) {
      return value.map(replace);
    }
    const [, number] = (typeof value === "string" && /^\$(\d+)$/.exec(value)) || [];
    if (!number || !ids) {
      return number ? undefined : value;
    }
    if (ids[number - 1] === undefined) {
      throw new ToolError(`Step ${number} has no id that ${value} could stand for.`);
    }
    return ids[number - 1];
  };
  return Object.fromEntries(
    Object.entries(params)
      .map(([key, value]) => [key, LITERAL.has(key) ? value : replace(value)])
      .filter(([, value]) => value !== undefined)
      .map(([key, value]) => [key, Array.isArray(value) ? value.filter(entry => entry !== undefined) : value])
  );
}

const oneLine = text => text.replace(/\s+/g, " ").trim().slice(0, 200);

/** Zen's own facts as JSON, followed by text from the page, if there is any. */
function format(result) {
  if (typeof result === "string" || result.image || result.images) {
    return result;
  }
  const { page, ...info } = result;
  return JSON.stringify(info) + (page ? `\n\n${page}` : "");
}

function explain(error) {
  if (error instanceof ToolError) {
    return error.message;
  }
  console.error(error);
  const missing = Bridge.missing.length ? ` It does not have: ${Bridge.missing.join(", ")}.` : "";
  const version = `Zen ${Services.appinfo.version}, Gecko ${Services.appinfo.platformVersion}`;
  return `Something inside Zen did not work as expected (${error.message ?? error}). ` +
    `The Zen Bridge extension may not fit this version (${version}).${missing} Tell the user.`;
}
