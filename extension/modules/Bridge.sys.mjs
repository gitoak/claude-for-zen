/** Takes requests from the native host and runs actions of a fixed list, one at a time or as a chain. */
import { ToolError } from "./Errors.sys.mjs";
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

/** Actions that work on one tab. In a chain they use the tab of the step before. */
const TAB_ACTIONS = new Set([
  "tab_select", "navigate", "read_page", "page_text", "screenshot", "click", "hover", "type", "key", "scroll",
  "form_input", "wait_for", "trigger_create",
]);
/** Nobody can answer questions when a trigger runs, so these are left out. */
const NOT_IN_TRIGGERS = new Set([
  "workspace_delete", "folder_delete", "screenshot", "tabs_list", "trigger_create", "trigger_list", "trigger_delete",
]);
/** Text that Claude wants to write must not be mistaken for a reference to a step. */
const LITERAL = new Set(["text", "value", "gone", "find", "query"]);

export class Bridge {
  #paused = Services.prefs.getBoolPref(PAUSED_PREF, false);

  /** Every action that can be asked for. Nothing else is reachable. */
  #actions = {
    tabs_list: async () => {
      await this.pages.checkTitles();
      return this.zen.overview();
    },
    tab_open: (params, ctx) => this.pages.open(params, ctx, this.zen),
    tab_close: (params, ctx) => this.zen.tabClose(params, ctx),
    tab_select: params => this.pages.select(params),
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
    trigger_list: () => this.triggers.list(),
    trigger_delete: ({ trigger }) => this.triggers.remove(trigger),
    tabs_move: params => this.zen.tabsMove(params),
    workspace_create: params => this.zen.workspaceCreate(params),
    workspace_select: params => this.zen.workspaceSelect(params),
    workspace_edit: params => this.zen.workspaceEdit(params),
    workspace_delete: (params, ctx) => this.zen.workspaceDelete(params, ctx),
    folder_create: params => this.zen.folderCreate(params),
    folder_edit: params => this.zen.folderEdit(params),
    folder_delete: (params, ctx) => this.zen.folderDelete(params, ctx),
    split_view: params => this.zen.splitView(params),
    glance: (params, ctx) => this.#glance(params, ctx),
    compact_mode: params => this.zen.compactMode(params),
    notify: params => this.#notify(params),
  };

  constructor(host, text) {
    this.text = text;
    this.tabs = new Tabs();
    this.sites = new Sites(text);
    this.zen = new Zen({ tabs: this.tabs, sites: this.sites, text });
    this.pages = new Pages({ host, tabs: this.tabs, sites: this.sites, text });
    this.triggers = new Triggers({
      pages: this.pages,
      runSteps: (params, ctx) => this.#runSteps(params, ctx),
      isPaused: () => this.#paused,
    });
  }

  stop() {
    this.triggers.stop();
    this.pages.stop();
  }

  get state() {
    return { paused: this.#paused, sites: this.sites.list(), triggers: this.triggers.summary() };
  }

  setPaused(paused) {
    this.#paused = paused;
    Services.prefs.setBoolPref(PAUSED_PREF, paused);
  }

  /** Returns { result } or { error }. */
  async call(method, params) {
    try {
      const result = format(await this.#perform(method, params, { ask: true }));
      return { result: this.#withNews(result) };
    } catch (error) {
      return { error: explain(error) };
    }
  }

  async #perform(method, params, ctx) {
    if (!Object.hasOwn(this.#actions, method)) {
      throw new ToolError(
        `Zen does not know the action ${method}. The Zen Bridge extension may be older than the plugin. Ask the user to update it.`
      );
    }
    if (this.#paused) {
      throw new ToolError("The user has paused access to Zen. They can resume it with the Zen Bridge button in Zen.");
    }
    checkParams(params);
    if (TAB_ACTIONS.has(method) && params.tab === undefined && params.trigger === undefined) {
      throw new ToolError("Give the tab.");
    }
    return this.#actions[method](params, ctx);
  }

  #withNews(result) {
    const news = this.triggers.takeNews();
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
    lists.forEach(list => this.#checkSteps(list, ctx));
    if (lists.flat().length > MAX_STEPS) {
      throw new ToolError(`A call can have ${MAX_STEPS} steps.`);
    }
    const results = await Promise.all(lists.map(list => this.#chain(list, tab, ctx)));
    const text = results.map((result, i) => (chains ? `Chain ${i + 1}\n${result.text}` : result.text)).join("\n\n");
    const images = results.flatMap(result => result.images);
    return images.length ? { text, images } : text;
  }

  #checkSteps(steps, ctx) {
    if (!Array.isArray(steps) || !steps.length) {
      throw new ToolError("A chain needs at least one step.");
    }
    for (const step of steps) {
      if (typeof step !== "object" || !step || !Object.hasOwn(this.#actions, step.do) || step.do === "run_steps") {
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
      lines.push("", await this.#pageNews(current));
    }
    return { text: lines.join("\n"), images };
  }

  async #pageNews(number) {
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
      return this.triggers.next(trigger, seconds);
    }
    return this.pages.waitFor(params, ctx, () => this.#paused);
  }

  async #createTrigger(params, ctx) {
    this.#checkSteps(params.steps, Triggers.context);
    const { url, text, gone, changed } = params.when;
    checkParams({ ...params.when });
    if (Object.keys(params.when).length !== [url, text, gone, changed].filter(entry => entry !== undefined).length) {
      throw new ToolError("when can only hold text, gone, url and changed.");
    }
    params.steps.forEach(({ do: _, ...given }) => checkParams(fill(given, null)));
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

  /** Only for steps, mainly those of triggers. */
  #notify({ text }) {
    const alert = new AlertNotification({ title: this.text("name"), text: (text ?? "").slice(0, 300) });
    Cc["@mozilla.org/alerts-service;1"].getService(Ci.nsIAlertsService).showAlert(alert);
    return { notified: true };
  }

  async #glance({ action, url }, ctx) {
    if (action !== "open") {
      return this.zen.glanceAction(action);
    }
    const uri = parseUrl(url);
    await this.pages.allow(uri, await this.tabs.mainWindow(), ctx);
    const tab = await this.zen.glanceOpen(uri);
    this.tabs.markOwn(tab);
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
  const version = `Zen ${Services.appinfo.version}, Gecko ${Services.appinfo.platformVersion}`;
  return `Something inside Zen did not work as expected (${error.message ?? error}). ` +
    `The Zen Bridge extension may not fit this version (${version}). Tell the user.`;
}
