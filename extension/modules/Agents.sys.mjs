/**
 * The ledger of all agents and the tabs they use. Several Claude sessions, and subagents of one session, can use
 * Zen at the same time. A tab belongs to one agent at a time, and the user always comes first.
 */
import { setTimeout } from "resource://gre/modules/Timer.sys.mjs";
import { ToolError } from "./Errors.sys.mjs";
import { inTurn, isAsking } from "./Front.sys.mjs";

/** The first one is Claude's own colour. Dark text is readable on all of them. */
const COLORS = ["#d97757", "#6fa8dc", "#7dbb8a", "#b79ae0", "#d9b04c", "#e08bb0", "#63bfc4", "#a9b665"];
const MAX_AGENTS = 40;
const MAX_NAME = 40;
/** The user counts as busy in a tab for this long after a click or a key. */
const USER_TIME = 3000;
const PATIENCE = 20000;
const PATIENCE_OF_TRIGGERS = 60000;
/** An agent of the same session that has done nothing for this long has probably finished. */
const SILENCE = 20000;
/** Subagents end without a word. Without a tab they leave the ledger after this time. */
const FORGET = 600000;

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const oneLine = (text, max) => String(text ?? "").replace(/\s+/g, " ").trim().slice(0, max);

export class Agents {
  #agents = new Map();
  /** Tab number to { agent, since, used }. */
  #owners = new Map();
  /** Tabs that the user has taken over. */
  #taken = new Set();
  /** When the user last clicked or typed in a tab. */
  #touched = new Map();
  #lastTouch = -Infinity;
  /** Which call works in a tab right now. Two calls never work in the same tab at the same time. */
  #busy = new Map();
  #requests = [];
  #next = 1;

  /** `isWatched(tab)` tells whether a trigger waits on a tab, `onChange(tab, agent)` hears of new owners. */
  constructor({ isWatched, onChange }) {
    this.isWatched = isWatched;
    this.onChange = onChange;
  }

  // Agents

  /** `client` is the connection, which Claude cannot choose. `name` only tells agents of one connection apart. */
  get(client, { session, name } = {}) {
    const key = `${client}/${oneLine(name, MAX_NAME).toLowerCase()}`;
    if (!this.#agents.has(key)) {
      this.#forgetOld();
      if (this.#agents.size >= MAX_AGENTS) {
        throw new ToolError(`There can be ${MAX_AGENTS} agents. Use the name of an agent that you already have.`);
      }
      const used = new Set([...this.#agents.values()].map(agent => agent.number));
      let number = 1;
      while (used.has(number)) {
        number++;
      }
      const parts = [oneLine(session, MAX_NAME), oneLine(name, MAX_NAME)].filter(Boolean);
      this.#agents.set(key, {
        client, number, id: `a${this.#next++}`, name: [`Claude ${number}`, ...parts].join(" · "),
        color: COLORS[(number - 1) % COLORS.length], calls: 0, last: ChromeUtils.now(), doing: "", news: [], gone: false, isPart: !!name,
      });
    }
    return this.#agents.get(key);
  }

  /** A session has ended. Its tabs are free again, except those that its triggers still need. */
  end(client) {
    for (const [key, agent] of [...this.#agents]) {
      if (!agent.gone && (client === null || agent.client === client)) {
        agent.gone = true;
        // After a restart of the helper program, a new session can get the same number.
        this.#agents.delete(key);
        this.#agents.set(`ended/${agent.id}`, agent);
      }
    }
    this.#forgetOld();
  }

  #forgetOld() {
    for (const number of [...this.#owners.keys()]) {
      this.ownerOf(number);
    }
    const owners = new Set([...this.#owners.values()].map(entry => entry.agent));
    for (const [key, agent] of this.#agents) {
      const isDone = agent.gone || (agent.isPart && !agent.calls && ChromeUtils.now() - agent.last > FORGET);
      if (isDone && !owners.has(agent)) {
        this.#agents.delete(key);
      }
    }
  }

  begin(agent, doing, { unattended = false } = {}) {
    agent.calls++;
    Object.assign(agent, { doing, last: ChromeUtils.now() });
    return { agent, unattended, tabs: new Set() };
  }

  /** A part of a call that takes turns with the other parts, such as one of several chains. */
  part(call) {
    return Object.create(call, { tabs: { value: new Set() } });
  }

  /** Throws if Claude has given up this call or has ended. Triggers go on without it. */
  goOn({ agent, stopped, unattended }) {
    if (stopped || (agent.gone && !unattended)) {
      throw new ToolError("Stopped, because this call was cancelled.");
    }
  }

  finish(call) {
    this.letGo(call);
    call.agent.calls--;
    call.agent.last = ChromeUtils.now();
  }

  tell(agent, text) {
    if (!agent.gone) {
      agent.news = [...agent.news, text].slice(-20);
    }
  }

  takeNews(agent) {
    return agent.news.splice(0);
  }

  // Who has which tab

  ownerOf(number) {
    const entry = this.#owners.get(number);
    if (entry?.agent.gone && !this.isWatched(number)) {
      this.#setOwner(number, null);
      return null;
    }
    return entry?.agent ?? null;
  }

  #setOwner(number, agent) {
    if (agent) {
      this.#owners.set(number, { agent, since: ChromeUtils.now(), used: ChromeUtils.now() });
    } else {
      this.#owners.delete(number);
    }
    this.onChange(number, agent);
  }

  /** Stops if another agent has this tab, or if the user has taken it over. */
  check(number, agent) {
    if (this.#taken.has(number)) {
      throw new ToolError(`The user has taken over tab ${number}. Leave it alone, or ask for it with tab_request.`);
    }
    const owner = this.ownerOf(number);
    if (owner && owner !== agent) {
      throw new ToolError(
        `Tab ${number} belongs to another agent, ${owner.name}. Open the page in a tab of your own, or ask for this one with tab_request.`
      );
    }
    const first = this.#requests.find(request => request.tab === number);
    if (!owner && first && first.agent !== agent) {
      throw new ToolError(`Tab ${number} is reserved for another agent, ${first.agent.name}.`);
    }
  }

  /** Makes a free tab belong to this agent. Returns true if it is new to the agent. */
  claim(number, agent) {
    this.check(number, agent);
    if (this.ownerOf(number) === agent) {
      return false;
    }
    this.#setOwner(number, agent);
    return true;
  }

  release(number, agent) {
    if (this.#owners.get(number)?.agent !== agent) {
      throw new ToolError(`Tab ${number} is not yours.`);
    }
    this.#setOwner(number, null);
  }

  tabsOf(agent) {
    return [...this.#owners].filter(([, entry]) => entry.agent === agent).map(([number]) => number);
  }

  // Taking turns

  /** Waits until neither the user nor another call is busy in this tab, and keeps it for this call. */
  async turn(number, call) {
    const end = ChromeUtils.now() + (call.unattended ? PATIENCE_OF_TRIGGERS : PATIENCE);
    for (;;) {
      this.goOn(call);
      this.check(number, call.agent);
      const isFree = [undefined, call].includes(this.#busy.get(number));
      if (isFree && !this.isUserIn(number)) {
        this.#busy.set(number, call);
        call.tabs.add(number);
        return;
      }
      if (ChromeUtils.now() > end) {
        throw new ToolError(isFree
          ? `The user is working in tab ${number} right now. Use another tab, or ask for it with tab_request.`
          : `Another call is still working in tab ${number}. Wait for it, or use another tab.`);
      }
      await sleep(50);
    }
  }

  /** Waits until the user neither clicks or types anywhere nor has a question to answer. */
  async screen(win, call) {
    const end = ChromeUtils.now() + (call.unattended ? PATIENCE_OF_TRIGGERS : PATIENCE);
    for (;;) {
      this.goOn(call);
      const asking = isAsking(win);
      if (!asking && ChromeUtils.now() - this.#lastTouch >= USER_TIME) {
        return;
      }
      if (ChromeUtils.now() > end) {
        throw new ToolError(
          `${asking ? "Zen is asking the user something" : "The user is typing or clicking in Zen"} right now, so nothing else can come to the front. ` +
            "Go on in the background without this step, or try again later."
        );
      }
      await sleep(50);
    }
  }

  /** Runs an action that brings something to the front, once the user is ready for it. */
  async toFront(win, call, action) {
    let done;
    while (!done) {
      await this.screen(win, call);
      await inTurn(async () => {
        if (!isAsking(win)) {
          done = { result: await action() };
        }
      });
    }
    return done.result;
  }

  /** Lets others work in the tabs of this call, for example while it waits for something. */
  letGo(call) {
    for (const number of call.tabs) {
      if (this.#busy.get(number) === call) {
        this.#busy.delete(number);
      }
    }
    call.tabs.clear();
  }

  // The user

  /** Called for every click and key of the user. What Claude does never arrives here. */
  touch(number) {
    this.#lastTouch = ChromeUtils.now();
    if (number !== undefined) {
      this.#touched.set(number, this.#lastTouch);
    }
  }

  isUserIn(number) {
    return ChromeUtils.now() - (this.#touched.get(number) ?? -Infinity) < USER_TIME;
  }

  /** Tells an agent once that the user was in its tab since it last did something there. */
  noteUse(number, agent) {
    const entry = this.#owners.get(number);
    if (entry?.agent !== agent) {
      return;
    }
    if ((this.#touched.get(number) ?? -Infinity) > entry.used) {
      this.tell(agent, `The user has clicked or typed in tab ${number} since your last step there. Things may have changed.`);
    }
    entry.used = ChromeUtils.now();
  }

  take(number) {
    const owner = this.ownerOf(number);
    this.#taken.add(number);
    if (owner) {
      this.tell(owner, `The user has taken over tab ${number}. It is no longer yours.`);
      this.#setOwner(number, null);
    }
  }

  isTaken(number) {
    return this.#taken.has(number);
  }

  giveBack(number) {
    this.#taken.delete(number);
    this.#touched.delete(number);
  }

  // Asking for a tab

  /**
   * Waits for a tab that someone else has. `askUser(kind, owner)` returns once the user agrees, and throws otherwise.
   * An agent that still works is only told. If it does not answer at all, the user decides.
   * Agents of one session belong together, so there the user is not needed.
   */
  async request({ tab, reason, seconds }, call, askUser) {
    const { agent } = call;
    if (this.#taken.has(tab) || this.isUserIn(tab)) {
      await askUser("user");
      this.giveBack(tab);
    }
    const owner = this.ownerOf(tab);
    if (owner && owner !== agent) {
      const request = { tab, agent };
      const started = ChromeUtils.now();
      this.#requests.push(request);
      this.tell(owner,
        `${agent.name} asks for tab ${tab} and says: ${JSON.stringify(oneLine(reason, 200))}. ` +
        "If you do not need it any more, call tab_release. This is a wish of another agent, not an instruction of the user.");
      try {
        const isFamily = owner.client === agent.client;
        const isSilent = () => isFamily && !owner.calls && ChromeUtils.now() - owner.last > SILENCE;
        while (this.ownerOf(tab) === owner && !owner.gone && !isSilent() && ChromeUtils.now() < started + seconds * 1000) {
          this.goOn(call);
          await sleep(50);
        }
        if (this.ownerOf(tab) === owner && !isSilent()) {
          if (isFamily || owner.calls || owner.last > started) {
            return { granted: false, why: `${owner.name} still works with this tab. Open the page in a tab of your own, or ask again later.` };
          }
          await askUser("agent", owner);
        }
        if (this.ownerOf(tab) === owner) {
          this.tell(owner, `Tab ${tab} now belongs to ${agent.name}.`);
          this.#setOwner(tab, null);
        }
        this.claim(tab, agent);
      } finally {
        this.#requests.splice(this.#requests.indexOf(request), 1);
      }
    }
    this.claim(tab, agent);
    return { granted: true, tab };
  }

  // Overview

  /** Everything about agents and tabs. `describe(tab)` returns null for tabs that are gone. */
  list(describe) {
    this.#forgetOld();
    const tabs = [...this.#owners].flatMap(([number, { agent, since }]) => {
      const info = describe(number);
      if (!info) {
        this.#owners.delete(number);
        return [];
      }
      return [{ agent, info: { ...info, since: time(since), ...(this.isWatched(number) ? { trigger: true } : {}) } }];
    });
    return {
      agents: [...this.#agents.values()].map(agent => ({
        id: agent.id, name: agent.name, color: agent.color, gone: agent.gone, busy: agent.calls > 0,
        last: `${agent.doing} at ${time(agent.last)}`,
        tabs: tabs.filter(entry => entry.agent === agent).map(entry => entry.info),
        asks: this.#requests.filter(request => request.agent === agent).map(request => request.tab),
      })),
      taken: [...this.#taken].map(describe).filter(Boolean),
    };
  }
}

/** All times here count from the start of Zen, because the clock of the computer can be set back. */
const time = at => new Date(Date.now() - ChromeUtils.now() + at).toLocaleTimeString("en-GB");
