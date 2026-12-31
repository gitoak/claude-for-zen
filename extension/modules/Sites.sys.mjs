/** Asks the user which sites Claude may use, and remembers the answers. */
import { setTimeout, clearTimeout } from "resource://gre/modules/Timer.sys.mjs";
import { ToolError } from "./Errors.sys.mjs";
import { ask as openInTurn } from "./Front.sys.mjs";

/** How long a call waits for the user. The question stays open after that, and the next call gets the answer. */
const answerTime = () => Services.prefs.getIntPref("extensions.zenBridge.answerSeconds", 150) * 1000;
const LATE_ANSWER = 120000;

const { prompt } = Services;
const BUTTON = { always: 0, deny: 1, session: 2 };

export class Sites {
  #session = new Map();
  #open = new Map();
  #unanswered = new Map();
  #text;
  #pref;
  #messages;

  /** `messages` is how the names of the texts in the question start. */
  constructor(text, { pref = "extensions.zenBridge.allowedSites", messages = "site" } = {}) {
    this.#text = text;
    this.#pref = pref;
    this.#messages = messages;
  }

  get #always() {
    try {
      const list = JSON.parse(Services.prefs.getStringPref(this.#pref, "[]"));
      return Array.isArray(list) ? list : [];
    } catch {
      return [];
    }
  }

  set #always(list) {
    Services.prefs.setStringPref(this.#pref, JSON.stringify([...new Set(list)].sort()));
  }

  list() {
    return [
      ...this.#always.map(origin => ({ origin, decision: "always" })),
      ...[...this.#session].map(([origin, decision]) => ({ origin, decision })),
    ];
  }

  isAllowed(origin) {
    return this.#session.get(origin) === "session" || (!this.isDenied(origin) && this.#always.includes(origin));
  }

  isDenied(origin) {
    return this.#session.get(origin) === "deny";
  }

  forget(origin) {
    this.#always = this.#always.filter(entry => entry !== origin);
    this.#session.delete(origin);
    this.#open.delete(origin); // An old answer that nobody has used yet must not allow it again.
  }

  allow(origin) {
    this.#session.set(origin, "session");
  }

  /** Returns "allowed", "denied" or "unanswered". Without `ask`, sites nobody has decided on count as denied. */
  async check(origin, win, ask) {
    if (this.isAllowed(origin)) {
      return "allowed";
    }
    if (this.isDenied(origin) || !ask) {
      return "denied";
    }
    return this.#once(origin, () => this.#ask(origin, win));
  }

  /** Shows the question for a site only once, even if several calls wait for the answer or one gave up waiting. */
  async #once(key, ask) {
    if (!this.#open.has(key)) {
      const question = ask();
      this.#open.set(key, question);
      const forget = () => this.#open.get(key) === question && this.#open.delete(key);
      question.then(() => setTimeout(forget, LATE_ANSWER), forget);
    }
    const answer = await withTimeout(this.#open.get(key), "unanswered");
    if (answer !== "unanswered") {
      this.#open.delete(key);
    }
    return answer;
  }

  async #ask(origin, win) {
    const button = await showDialog(win, {
      title: this.#text(`${this.#messages}Title`),
      text: this.#text(`${this.#messages}Text`, origin),
      buttons: [this.#text("siteAlways"), this.#text("siteDeny"), this.#text("siteSession")],
    });
    if (button === BUTTON.always) {
      this.#always = [...this.#always, origin];
      return "allowed";
    }
    this.#session.set(origin, button === BUTTON.session ? "session" : "deny");
    return button === BUTTON.session ? "allowed" : "denied";
  }

  /**
   * Asks before something that cannot be taken back. Throws if the user does not agree.
   * Each agreement counts for one call. `id` names exactly what the user agrees to, so that an answer
   * that comes too late can only be used for the same thing. Returns true if the user chose `always` instead of yes.
   */
  async confirm(win, id, text, { ask, agent, title = "confirmTitle", yes = "confirmYes", no = "confirmNo", always }) {
    if (!ask) {
      throw new ToolError("This needs the user's agreement, and a trigger cannot ask for it.");
    }
    if (agent) {
      id = `${agent.id} ${id}`; // An agreement never counts for another agent.
      text = `${text}\n\n${this.#text("askedBy", agent.name)}`;
    }
    const question = this.#unanswered.get(id) ??
      showDialog(win, { title: this.#text(title), text, buttons: [yes, no, ...(always ? [always] : [])].map(key => this.#text(key)) });
    this.#unanswered.delete(id);
    const button = await withTimeout(question, "unanswered");
    if (button === "unanswered") {
      this.#unanswered.set(id, question);
      const forget = () => this.#unanswered.get(id) === question && this.#unanswered.delete(id);
      question.then(() => setTimeout(forget, LATE_ANSWER), forget);
      throw new ToolError("Zen is asking the user. There is no answer yet. Tell the user, then try again.");
    }
    if (button !== 0 && !(always && button === 2)) {
      throw new ToolError("The user refused. Do not try this another way.");
    }
    return button === 2;
  }
}

/** The second button is the default and is also used when the user presses Escape. */
async function showDialog(win, { title, text, buttons }) {
  let flags = prompt.BUTTON_POS_1_DEFAULT | prompt.BUTTON_DELAY_ENABLE;
  buttons.forEach((_, i) => {
    flags |= prompt.BUTTON_TITLE_IS_STRING * prompt[`BUTTON_POS_${i}`];
  });
  win.getAttention();
  const result = await openInTurn(() => prompt.asyncConfirmEx(
    win.browsingContext,
    prompt.MODAL_TYPE_INTERNAL_WINDOW,
    title,
    text,
    flags,
    buttons[0],
    buttons[1],
    buttons[2] ?? null,
    null,
    false
  ));
  return result.get("buttonNumClicked");
}

function withTimeout(promise, fallback) {
  const { promise: late, resolve } = Promise.withResolvers();
  const timer = setTimeout(() => resolve(fallback), answerTime());
  return Promise.race([promise, late]).finally(() => clearTimeout(timer));
}
