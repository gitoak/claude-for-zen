/** Watches pages and runs prepared steps as soon as something happens, without waiting for Claude. */
import { setTimeout } from "resource://gre/modules/Timer.sys.mjs";
import { ToolError } from "./Errors.sys.mjs";

const MAX_ACTIVE = 10; // For each agent
const MAX_KEPT = 100;
const MAX_RUNS = 100;
const MIN_PAUSE = 1000;
const LOG_CHARS = 3000;

/** Nobody may be there when a trigger runs, so it never asks questions. */
const UNATTENDED = { ask: false, unattended: true };
/** Watching a page neither marks its tab nor keeps it awake. */
const WATCHING = { ...UNATTENDED, quiet: true, watching: true };

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

export class Triggers {
  #all = new Map();
  #next = 1;

  static context = UNATTENDED;

  constructor({ pages, agents, runSteps, isPaused }) {
    this.pages = pages;
    this.agents = agents;
    this.runSteps = runSteps;
    this.isPaused = isPaused;
  }

  get active() {
    return [...this.#all.values()].filter(trigger => trigger.state === "waiting");
  }

  async create({ name, tab, when, steps, repeat = false, minutes = 60, reload_minutes: reload }, ctx) {
    if (this.active.filter(trigger => trigger.agent === ctx.agent).length >= MAX_ACTIVE) {
      throw new ToolError(`You can have ${MAX_ACTIVE} active triggers. Delete one first.`);
    }
    if (when.changed !== undefined && reload !== undefined) {
      throw new ToolError("changed needs an element that stays. Use text or gone together with reload_minutes.");
    }
    if (["text", "gone", "url", "changed"].every(condition => when[condition] === undefined)) {
      throw new ToolError("when needs at least one of text, gone, url and changed.");
    }
    await this.pages.page(tab, ctx); // Asks for the site now, while the user is there.
    const trigger = {
      id: `t${this.#next++}`, name, tab, when, steps, repeat, reload, agent: ctx.agent,
      state: "waiting", runs: 0, log: [], end: Date.now() + minutes * 60000,
    };
    this.#all.set(trigger.id, trigger);
    for (const id of [...this.#all.keys()].slice(0, -MAX_KEPT)) {
      if (this.#all.get(id).state !== "waiting") {
        this.#all.delete(id);
      }
    }
    this.#watch(trigger).catch(error => {
      if (!(error instanceof ToolError)) {
        console.error(error);
      }
      this.#finish(trigger, "failed", error.message);
    });
    return { trigger: trigger.id, waiting_until: time(trigger.end) };
  }

  list(agent) {
    this.#all.forEach(trigger => trigger.agent === agent && this.#forgetNews(trigger));
    return {
      triggers: [...this.#all.values()].map(({ id, name, tab, when, state, runs, log, end, agent: owner }) => ({
        id, name, tab, when, state, runs, ...(state === "waiting" ? { waiting_until: time(end) } : {}),
        // What the triggers of an ended session have found is for the user's next session.
        ...(owner === agent || owner.gone ? { log } : {}), ...(owner === agent ? {} : { agent: owner.name }),
      })),
    };
  }

  summary() {
    return this.active.map(({ id, name, runs }) => ({ id, name, runs }));
  }

  /** Without an agent, the user removes the trigger. */
  remove(id, agent) {
    const trigger = this.#get(id, agent);
    if (trigger.state === "waiting") {
      trigger.state = "deleted";
    }
    this.#all.delete(id);
    return { deleted: id };
  }

  stop() {
    this.active.forEach(trigger => (trigger.state = "deleted"));
  }

  /** Waits until a trigger has run again, or has ended. */
  async next(id, seconds, { agent, call }) {
    const trigger = this.#get(id, agent);
    const runs = trigger.reported ?? 0;
    const end = ChromeUtils.now() + seconds * 1000;
    while (trigger.runs === runs && trigger.state === "waiting" && ChromeUtils.now() < end && !call.stopped) {
      await sleep(50);
    }
    trigger.reported = trigger.runs;
    this.#forgetNews(trigger);
    return { met: trigger.runs > runs, state: trigger.state, log: trigger.log.slice(-3) };
  }

  #get(id, agent) {
    const trigger = this.#all.get(id);
    if (!trigger) {
      throw new ToolError(`There is no trigger ${id}.`);
    }
    if (agent && trigger.agent !== agent && !trigger.agent.gone) {
      throw new ToolError(`This trigger belongs to another agent, ${trigger.agent.name}.`);
    }
    return trigger;
  }

  #finish(trigger, state, reason) {
    if (trigger.state !== "waiting") {
      return;
    }
    trigger.state = state;
    if (reason) {
      trigger.log.push({ at: time(), result: reason });
      this.#tell(trigger, `ended: ${reason}`);
    }
  }

  #tell({ id, name, agent }, text) {
    this.agents.tell(agent, `Trigger ${id} (${name}) ${text}`);
  }

  #forgetNews({ id, agent }) {
    agent.news = agent.news.filter(text => !text.startsWith(`Trigger ${id} `));
  }

  /** Runs something for a trigger as a call of the agent that made it. */
  async #asCall(trigger, doing, action) {
    const call = this.agents.begin(trigger.agent, doing, { unattended: true });
    try {
      return await action({ ...UNATTENDED, agent: trigger.agent, call });
    } finally {
      this.agents.finish(call);
    }
  }

  async #watch(trigger) {
    while (trigger.state === "waiting" && Date.now() < trigger.end) {
      if (this.isPaused() || this.agents.isTaken(trigger.tab)) {
        await sleep(MIN_PAUSE);
        continue;
      }
      if (!(await this.#wait(trigger, trigger.when))) {
        continue;
      }
      const result = await this.#asCall(trigger, `trigger ${trigger.id}`, ctx =>
        this.runSteps({ steps: trigger.steps, tab: trigger.tab }, ctx));
      const text = typeof result === "string" ? result : result.text;
      trigger.runs++;
      trigger.log = [...trigger.log, { at: time(), result: text.slice(0, LOG_CHARS) }].slice(-10);
      this.#tell(trigger, `ran at ${time()}. See trigger_list.`);
      if (!trigger.repeat || trigger.runs >= MAX_RUNS) {
        this.#finish(trigger, "done");
        return;
      }
      await sleep(MIN_PAUSE);
      await this.#rearm(trigger);
    }
    this.#finish(trigger, "expired", "The time was up.");
  }

  /** While the user has taken over the tab, a trigger sees nothing of it and goes on later. */
  async #look(trigger, when, seconds, isStopped) {
    try {
      return (await this.pages.waitFor({ tab: trigger.tab, ...when, seconds }, { ...WATCHING, agent: trigger.agent }, isStopped)).met;
    } catch (error) {
      if (this.agents.isTaken(trigger.tab)) {
        return false;
      }
      throw error;
    }
  }

  /** Waits a while for the condition. Loads the page again first if that was asked for. */
  async #wait(trigger, when) {
    const isStopped = () => trigger.state !== "waiting" || this.isPaused() || this.agents.isTaken(trigger.tab) || Date.now() > trigger.end;
    const seconds = trigger.reload ? trigger.reload * 60 : 60;
    let left = seconds;
    while (left > 0 && !isStopped()) {
      const slice = Math.min(60, left);
      if (await this.#look(trigger, when, slice, isStopped)) {
        return true;
      }
      left -= slice;
    }
    if (trigger.reload && !isStopped()) {
      await this.#asCall(trigger, `trigger ${trigger.id}`, async ({ call }) => {
        await this.agents.turn(trigger.tab, call);
        await this.pages.navigate({ tab: trigger.tab, to: "reload" }, WATCHING);
      });
    }
    return false;
  }

  /** A text that simply stays on the page must not start the steps again and again. */
  async #rearm(trigger) {
    const { text, gone, url } = trigger.when;
    if (text === undefined && gone === undefined) {
      if (url === undefined) {
        return;
      }
      while (trigger.state === "waiting" && Date.now() < trigger.end) {
        if (!this.agents.isTaken(trigger.tab) && !(await this.#look(trigger, { url }, 0.05))) {
          return;
        }
        await sleep(MIN_PAUSE);
      }
      return;
    }
    const opposite = text !== undefined ? { gone: text } : { text: gone };
    while (trigger.state === "waiting" && Date.now() < trigger.end && !(await this.#wait(trigger, opposite))) {
      await sleep(50);
    }
  }
}

const time = (at = Date.now()) => new Date(at).toLocaleTimeString("en-GB");
