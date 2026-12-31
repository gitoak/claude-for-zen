/**
 * Runs in the page's process. Reads a page and sends it real mouse and key events.
 * It only accepts the messages listed in #answer. Code from Claude runs with the rights of the page, never more.
 */
import { setTimeout, clearTimeout } from "resource://gre/modules/Timer.sys.mjs";
import { Cursor } from "./Cursor.sys.mjs";
import {
  SECRET_MESSAGE, consequenceIn, contentOf, forgetLabels, isMessageName, isSearchName, isSecret, isYes, labelsOf, markSecret, redact, stepsOf,
} from "./Secrets.sys.mjs";

const MAX_NAME = 120;
const MAX_VALUE = 200;
const MAX_BUTTON = 5000;
const MAX_ELEMENTS = 100000;
const MAX_PDF_PAGES = 200;
const PDF_TIME = 5000;
const PDF_VIEWER = "resource://pdf.js";
/** The viewers have rights that no website has. */
const NOT_IN_VIEWER = "Scripts cannot run in Zen's own viewer for PDF and JSON files. page_text reads the whole file.";
const MIN_SECRET = 4;
const MAX_SECRETS = 500;

const INPUT_ROLES = {
  button: "button", submit: "button", reset: "button", image: "button", checkbox: "checkbox",
  radio: "radio", range: "slider", number: "spinbutton", search: "searchbox", file: "file field",
  password: "password field", color: "color field", date: "date field", time: "time field",
  month: "month field", week: "week field", "datetime-local": "date and time field",
};
const TAG_ROLES = {
  BUTTON: "button", SELECT: "combobox", TEXTAREA: "textbox", SUMMARY: "button", OPTION: "option",
  IMG: "image", H1: "heading", H2: "heading", H3: "heading", H4: "heading", H5: "heading",
  H6: "heading", UL: "list", OL: "list", LI: "listitem", TABLE: "table", TR: "row", TD: "cell",
  TH: "columnheader", NAV: "navigation", MAIN: "main", HEADER: "header", FOOTER: "footer",
  ASIDE: "complementary", FORM: "form", DIALOG: "dialog", IFRAME: "iframe", FRAME: "iframe",
  VIDEO: "video", AUDIO: "audio",
};
const INTERACTIVE_ROLES = new Set([
  "button", "link", "checkbox", "radio", "slider", "spinbutton", "searchbox", "textbox", "combobox",
  "listbox", "option", "menuitem", "menuitemcheckbox", "menuitemradio", "switch", "tab", "treeitem",
  "file field", "password field", "color field", "date field", "time field", "month field",
  "week field", "date and time field", "clickable", "video", "audio",
]);
const REGION_ROLES = new Set([
  "dialog", "alertdialog", "form", "table", "grid", "list", "navigation", "main", "region", "menu",
  "iframe", "image",
]);
const SKIPPED_TAGS = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "HEAD", "META", "LINK"]);
/** Their inner parts belong to Gecko. Those of a password field hold the password as text. */
const NATIVE_FIELDS = new Set(["INPUT", "TEXTAREA", "SELECT", "VIDEO", "AUDIO", "IMG"]);
/** Elements that can be disabled or required. */
const FIELD_TAGS = new Set(["INPUT", "TEXTAREA", "SELECT", "BUTTON", "OPTION", "OPTGROUP", "FIELDSET"]);
const CLICK_TARGETS = ["button", "a", "summary", "select", "[onclick]", "input:is([type=button], [type=submit], [type=reset])",
  "input:is([type=image], [type=checkbox], [type=radio])", "[role^=menuitem]",
  ...["button", "link", "option", "tab", "switch", "checkbox", "radio", "treeitem"].map(role => `[role=${role}]`)].join(", ");
/** Other clickable elements count as a button only if they hold little text. */
const MAX_BUTTON_TEXT = 60;
/** Links are often headlines. Only short ones can be a button in disguise. */
const MAX_LINK_TEXT = 40;
/** A row of a list with some buttons in it. What holds more text is no button of its own. */
const MAX_ROW = 500;
/** An entry of a menu is one button, whatever is in it. */
const MENU_ITEM = "[role^=menuitem]";
/** Buttons in their own right, also inside of something else that can be clicked. */
const CONTROLS = ["button, input, select, summary", MENU_ITEM,
  ...["button", "option", "tab", "switch", "checkbox", "radio", "treeitem"].map(role => `[role=${role}]`)].join(", ");
/** What only chooses something. A switch works at once, so it is none of them. */
const CHOICES = "input:is([type=checkbox], [type=radio]):not([role=switch]), [role=checkbox], [role=radio], [role=tab], [role=treeitem]";
const DIALOGS = "dialog, [role=dialog], [role=alertdialog]";
/** Longer dialogs are more than a question that a button can answer. */
const MAX_QUESTION = 300;
/** How much the user gets to read of what they are asked about. */
const MAX_REASON = 400;
/** How far around a text field its button for sending can be, and how many elements are looked at, in all and in each part. */
const COMPOSER_LEVELS = 10;
const MAX_COMPOSER = 1500;
const MAX_PART = 300;
/** Next to a field that lies directly in the page, the rest of the page has nothing to do with it. */
const NEAR = 3;
/** Many chats show their button for sending only when there is some text. They get this long before Enter is pressed. */
const SHOW_BUTTON = 300;
/** Events that a script can send by itself to press something. */
const PRESS_EVENTS = [
  "click", "mousedown", "mouseup", "pointerdown", "pointerup", "touchstart", "touchend", "submit",
];
const GUARDED_EVENTS = [...PRESS_EVENTS, "keydown"];
/** Events that carry what the user puts into a field. */
const TYPING_EVENTS = [
  "keydown", "keypress", "keyup", "beforeinput", "input", "paste", "drop", "compositionstart", "compositionupdate", "compositionend",
];
const GUARD_OPTIONS = { capture: true, wantUntrusted: true };
/** For this long after a real click, what the page does counts as its answer to that click. Shorter while a script runs. */
const REACTION_TIME = 10000;
const REACTION_TIME_IN_SCRIPT = 1000;
/** How often a page may do by itself what the user has agreed to. Some check a form first, and then send it again. */
const MAX_ANSWERS = 2;
const TAINTED =
  "A script of yours has run on this page, and now there is a password or code on it. Load the page again with navigate, then go on without a script.";
const MAX_LOGS = 100;
const QUIET_TIME = 60;
/** Some pages arrive bit by bit and never end. This long after their start, they are used as they are. */
const MAX_PARSE = 6000;
const MAX_SETTLE = 2000;
const KEY_NAMES = {
  enter: "Enter", return: "Enter", esc: "Escape", escape: "Escape", tab: "Tab", space: " ",
  backspace: "Backspace", delete: "Delete", del: "Delete", insert: "Insert", home: "Home", end: "End",
  pageup: "PageUp", pagedown: "PageDown", up: "ArrowUp", down: "ArrowDown", left: "ArrowLeft",
  right: "ArrowRight", arrowup: "ArrowUp", arrowdown: "ArrowDown", arrowleft: "ArrowLeft",
  arrowright: "ArrowRight",
};
const MODIFIERS = {
  ctrl: "ctrlKey", control: "ctrlKey", shift: "shiftKey", alt: "altKey", meta: "metaKey",
  cmd: "metaKey", super: "metaKey",
};
const BUTTONS = { left: 0, middle: 1, right: 2 };

class PageError extends Error {}
const LOCKED_FIELD = "This field cannot be changed.";

/** Thrown before something that the user has to agree to. */
class ConsentNeeded extends Error {
  /** `kind` is "send" or "delete" for steps that the user can allow for the whole site, and "press" for all others. */
  constructor({ label, kind }) {
    super(`This would press ${JSON.stringify(label)}. Do that as a step of its own, with click or key, so that the user can decide.`);
    Object.assign(this, { label, kind });
  }
}

/**
 * What was in secret fields of this site. Pages sometimes repeat a password or code in their text.
 * This never leaves the page's own process, which knows these values anyway.
 */
const secretValues = new Set();

function rememberSecret(field) {
  if (field.localName === "select") {
    return; // Its options are years and months, which are on many pages.
  }
  const text = contentOf(field);
  // Text on the page can have other line breaks than the field.
  const forms = [text, field.innerText ?? "", ...text.split("\n"), ...(field.innerText ?? "").split("\n")];
  for (const value of forms.flatMap(form => [form, clean(form)])) {
    if (value.length >= MIN_SECRET) {
      secretValues.add(value);
    }
  }
  while (secretValues.size > MAX_SECRETS) {
    secretValues.delete(secretValues.values().next().value);
  }
}

/** Takes keys and everything that was in a secret field out of a text. */
function hide(text) {
  for (const value of [...secretValues].sort((a, b) => b.length - a.length)) {
    text = text.replaceAll(value, "[hidden]").replaceAll(encodeURIComponent(value), "[hidden]");
  }
  // A page must not be able to print something that looks like a ref.
  return redact(text).replace(/\[(d\d+e\d+)\]/g, "($1)");
}

/** One line without characters that nobody can see, such as the hyphens that only show at the end of a line. */
const clean = text => text.replace(/[\u00ad\u200b\u2060\ufeff]/g, "").replace(/\s+/g, " ").trim();

/** Text for Claude: one line, without secrets. */
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const squash = text => hide(clean(text));
const shorten = (text, max) => (text.length > max ? `${text.slice(0, max)}…` : text);

export class ZenBridgePageChild extends JSWindowActorChild {
  #refs = new Map();
  #refOf = new WeakMap();
  #nextRef = 1;
  #eventUtils = null;
  #known = new Set();
  /** Whether this request has already done something. Then it cannot simply be started again. */
  #hasActed = false;
  /** Fields for messages, with their names. */
  #messageFields = new WeakMap();
  /** When Claude last changed the text of a field. */
  #typedAt = -Infinity;
  /** What the user has agreed to. Used up by the first button that it is needed for. */
  #agreed = null;
  /** The kinds of steps that the user has allowed on this site, see ConsentNeeded. */
  #allowed = [];
  #cursor = new Cursor();
  /** Name and colour for the pointer, as given with the request. */
  #look = {};
  /** Set as soon as Claude has run a script here, or in a document that can reach this one. */
  #guard = null;
  #guardTyping = null;
  #outside = null;
  /** What to tell the user on the page, in their language. */
  #notices = {};
  /** Buttons that were not pressed because the user has to agree first. */
  #stopped = new Set();
  /** Whether something secret was typed after a script had run. */
  #sawSecret = false;
  #hasScript = false;
  #isActing = false;
  /** When the user last clicked or pressed a key here. */
  #lastReal = -Infinity;
  /** What the user has agreed to last: the label, kind and element, when that was, and how often the page did it since then. */
  #lastAgreed = null;
  #isGone = false;

  async receiveMessage(message) {
    const reply = await this.#answer(message);
    if (this.#isGone) {
      return reply; // The page was left or closed meanwhile, so nobody gets this.
    }
    const { title } = this.document;
    const isSecretTitle = title && (hide(title) !== title || (this.#guard && this.#sawSecret));
    return isSecretTitle ? { ...reply, secretTitle: title.trim() } : reply;
  }

  didDestroy() {
    this.#isGone = true;
    this.#cursor.stop();
    if (this.#guard) {
      GUARDED_EVENTS.forEach(type => this.#outside.removeEventListener(type, this.#guard, GUARD_OPTIONS));
      TYPING_EVENTS.forEach(type => this.#outside.removeEventListener(type, this.#guardTyping, GUARD_OPTIONS));
    }
  }

  async #answer({ name, data }) {
    try {
      forgetLabels();
      this.#rememberSecrets();
      this.#hasActed = false;
      this.#agreed = data?.agreed ?? null;
      this.#look = data?.look ?? this.#look;
      this.#allowed = data?.allowed ?? this.#allowed;
      // A script could have left something behind that notes what the user types.
      if (this.#guard && this.#hasSecret()) {
        this.#close();
      }
      if (this.#guard && this.#sawSecret && !["settle", "viewport"].includes(name)) {
        throw new PageError(TAINTED);
      }
      this.#isActing = ["click", "hover", "type", "key", "set"].includes(name);
      if (this.#isActing) {
        this.#known = new Set(this.#requests());
      }
      switch (name) {
        case "read": return { value: this.#read(data) };
        case "text": return { value: hide((await this.#pdfText()) ?? this.#textOf(this.#root)) };
        case "find": return { value: this.#find(data) };
        case "settle": return { value: await this.#settle() };
        case "wait": return { value: await this.#wait(data) };
        case "frameOf": return { value: { frame: frameOf(this.#element(data.ref)) } };
        case "secrets": return { value: this.#secrets() };
        case "viewport": return { value: this.#viewport() };
        case "click": return { value: this.#click(data) };
        case "hover": return { value: this.#hover(data) };
        case "type": return { value: this.#type(data) };
        case "key": return { value: this.#key(data) };
        case "scroll": return { value: this.#scroll(data) };
        case "set": return { value: this.#set(data) };
        case "hasSecret": return { value: this.#hasSecret() };
        case "hidePointer": return { value: this.#cursor.hide() };
        case "expectScript": return { value: this.#expectScript(data) };
        case "script": return { value: await this.#script(data) };
        default: return { error: `Unknown page action: ${name}` };
      }
    } catch (error) {
      if (error instanceof ConsentNeeded && !this.#hasActed) {
        return { value: { consent: error.label, kind: error.kind } };
      }
      if (!(error instanceof PageError || error instanceof ConsentNeeded)) {
        console.error(error);
      }
      return { error: error.message };
    } finally {
      this.#isActing = false;
    }
  }

  get #win() {
    return this.contentWindow;
  }

  /** Plain XML and SVG files have no body. */
  get #root() {
    return this.document.body ?? this.document.documentElement;
  }

  /** The visible text of an element. Leaves out editors that hold something secret. */
  #textOf(element) {
    const hasSecret = [...(element?.querySelectorAll("[contenteditable]") ?? [])].some(isSecret);
    return hasSecret
      ? this.#plainText(this.#walk(element, { doc: 0, budget: MAX_ELEMENTS }))
      : element?.innerText ?? element?.textContent ?? "";
  }

  /** Zen's PDF viewer only draws the pages in view, so ask it for the text of all pages. */
  async #pdfText() {
    if (this.document.nodePrincipal.originNoSuffix !== PDF_VIEWER) {
      return null;
    }
    // The viewer itself takes a moment to start.
    const find = () => this.#win.wrappedJSObject.PDFViewerApplication?.pdfDocument;
    for (const end = ChromeUtils.now() + PDF_TIME; !find() && ChromeUtils.now() < end; ) {
      await sleep(100);
    }
    const pdf = find();
    if (!pdf) {
      throw new PageError("The PDF is not loaded yet, or Zen cannot read it. Try again.");
    }
    const pages = [];
    const count = pdf.numPages;
    for (let number = 1; number <= Math.min(count, MAX_PDF_PAGES); number++) {
      const page = Cu.waiveXrays(await pdf.getPage(number));
      const content = Cu.waiveXrays(await page.getTextContent());
      const text = Array.from(content.items, item => (item.str ?? "") + (item.hasEOL ? "\n" : "")).join("");
      pages.push(`Page ${number} of ${count}\n${text}`);
    }
    if (count > MAX_PDF_PAGES) {
      pages.push(`(${count - MAX_PDF_PAGES} more pages were left out.)`);
    }
    return pages.join("\n\n");
  }

  /** All secret fields, also those inside of components. */
  #secretFields() {
    const components = this.document.getConnectedShadowRoots().filter(root => !root.isUAWidget());
    return [this.document, ...components].flatMap(root => [...root.querySelectorAll(FIELDS)].filter(isSecret));
  }

  #rememberSecrets() {
    for (const field of this.#secretFields()) {
      rememberSecret(field);
      if (this.#guard) {
        markSecret(field);
      }
    }
  }

  #hasSecret() {
    return this.#secretFields().some(field => contentOf(field));
  }

  // Reading

  #viewport() {
    return { width: this.#win.innerWidth, height: this.#win.innerHeight };
  }

  /** Returns { lines: [{ depth, text, frame }] }. The parent process adds the frames. */
  #read({ doc, interactive, ref }) {
    const root = ref ? this.#element(ref) : this.#root;
    const lines = [];
    if (!root) {
      return { lines };
    }
    const state = { doc, budget: MAX_ELEMENTS };
    const print = (nodes, depth) => {
      for (const node of nodes) {
        const shown = !interactive || node.interactive || node.frame;
        if (shown) {
          lines.push({ depth, text: node.line, frame: node.frame });
        }
        print(node.kids ?? [], shown ? depth + 1 : depth);
      }
    };
    print(this.#toNodes(this.#walk(root, state)), 0);
    if (state.budget <= 0) {
      lines.push({ depth: 0, text: "(The page is very large. The rest was left out.)" });
    }
    return { lines };
  }

  /** Children as rendered, including shadow trees and slotted content. */
  #children(element, tag) {
    if (tag === "SLOT") {
      const assigned = element.assignedNodes({ flatten: true });
      return assigned.length ? assigned : element.childNodes;
    }
    return (element.openOrClosedShadowRoot ?? element).childNodes;
  }

  /** Adds what a node shows to a flat list of strings, "\n" for a block boundary, and nodes. */
  #walk(node, state, parts = []) {
    if (node.nodeType === 3) {
      parts.push(node.data);
    }
    const tag = node.nodeType === 1 ? tagOf(node) : null;
    if (!tag || SKIPPED_TAGS.has(tag) || state.budget-- <= 0) {
      return parts;
    }
    if (tag === "BR") {
      parts.push("\n");
      return parts;
    }
    const style = this.#win.getComputedStyle(node);
    const display = style?.display;
    if (!style || display === "none" || node.getAttribute("aria-hidden") === "true") {
      return parts;
    }
    const role = this.#role(node, tag, style);
    const hidden = style.visibility !== "visible";
    const frame = frameOf(node);
    if (role === "iframe" || frame) {
      if (frame && !hidden) {
        parts.push({ line: this.#line(node, { role: "iframe", name: this.#name(node, ""), ref: this.#ref(node, state.doc) }), frame });
      }
      return parts;
    }
    const isBlock = (hidden || !role) && !display.startsWith("inline") && display !== "contents";
    if (isBlock) {
      parts.push("\n");
    }
    const own = hidden || role || tag === "LABEL" ? [] : parts;
    if (!NATIVE_FIELDS.has(tag) && !isSecret(node)) {
      for (const child of this.#children(node, tag)) {
        this.#walk(child, state, own);
      }
    }
    if (own !== parts) {
      // A field shows the text of its label itself.
      const isSilent = hidden || (tag === "LABEL" && node.control && isRendered(node.control));
      const shown = isSilent ? own.filter(part => typeof part !== "string") : own;
      if (role && !hidden) {
        parts.push(this.#node(node, role, shown, state));
      } else {
        shown.forEach(part => parts.push(part));
      }
    }
    if (isBlock) {
      parts.push("\n");
    }
    return parts;
  }

  #node(element, role, parts, state) {
    const interactive = INTERACTIVE_ROLES.has(role);
    const kids = this.#toNodes(parts);
    const onlyText = kids.every(kid => !kid.isElement);
    const content = interactive || onlyText ? squash(this.#plainText(parts)) : "";
    const keepKids = interactive ? this.#hasInteractive(kids) : !onlyText;
    const name = this.#name(element, content, interactive || (onlyText && !content));
    const hasRef = interactive || (REGION_ROLES.has(role) && (name || role !== "list"));
    const ref = hasRef ? this.#ref(element, state.doc) : null;
    const describe = () => this.#line(element, { role, name, ref });
    return {
      role, name, ref, interactive, parts,
      isElement: true,
      kids: keepKids ? kids : [],
      get line() {
        return describe(); // Takes time, and a search only needs the lines that fit.
      },
    };
  }

  #hasInteractive(kids) {
    return kids.some(kid => kid.interactive || kid.frame || this.#hasInteractive(kid.kids ?? []));
  }

  #plainText(parts) {
    return parts.map(part => (typeof part === "string" ? part : ` ${this.#plainText(part.parts ?? [])} `)).join("");
  }

  /** Joins neighbouring text into one line per block. Drops list items and cells that only wrap something. */
  #toNodes(parts) {
    const nodes = [];
    let text = "";
    const flush = () => {
      const line = squash(text);
      if (line) {
        nodes.push({ line, parts: [line] });
      }
      text = "";
    };
    for (const part of parts) {
      if (part === "\n") {
        flush();
      } else if (typeof part === "string") {
        text += part;
      } else {
        flush();
        const wraps = ["listitem", "cell", "row"].includes(part.role) && part.kids.length === 1;
        nodes.push(wraps ? part.kids[0] : part);
      }
    }
    flush();
    return nodes;
  }

  #role(element, tag, style) {
    const explicit = element.getAttribute("role")?.trim().split(/\s+/)[0].toLowerCase();
    if (/^[a-z]{1,30}$/.test(explicit ?? "") && !["presentation", "none", "generic"].includes(explicit)) {
      return explicit;
    }
    if (tag === "INPUT") {
      return element.type === "hidden" ? null : INPUT_ROLES[element.type] ?? "textbox";
    }
    if (tag === "A" ? element.hasAttribute("href") : tag === "a" && element.href?.baseVal) { // The second is SVG.
      return "link";
    }
    if (TAG_ROLES[tag]) {
      return TAG_ROLES[tag];
    }
    if (element.isContentEditable && !element.parentElement?.isContentEditable) {
      return "textbox";
    }
    // Many pages make plain elements clickable. The pointer cursor gives them away.
    const pointer = style.cursor === "pointer" &&
      (!element.parentElement || this.#win.getComputedStyle(element.parentElement).cursor !== "pointer");
    if (tag === "LABEL") {
      // Many pages switch the real checkbox off and show only its label.
      return element.control && !isRendered(element.control) ? "clickable" : null;
    }
    if (pointer) {
      return "clickable";
    }
    return element.hasAttribute("aria-label") ? "region" : null;
  }

  #line(element, { role, name, ref }) {
    const words = [role === "heading" ? `heading ${/^H(\d)$/.exec(tagOf(element))?.[1] ?? (Number(element.ariaLevel) || "")}`.trim() : role];
    if (name) {
      words.push(JSON.stringify(shorten(name, MAX_NAME)));
    }
    if (ref) {
      words.push(`[${ref}]`);
    }
    if (role === "link" && element.href) {
      words.push(...this.#destination(element));
    }
    words.push(...this.#states(element));
    return words.join(" ");
  }

  /** Query and fragment can hold tokens. They are not needed to follow the link. */
  #destination(link) {
    const uri = link.hrefURI ?? null;
    if (!uri || !["http", "https"].includes(uri.scheme)) {
      return uri ? [`→ ${uri.scheme}:`] : [];
    }
    const samePage = uri.equalsExceptRef(this.document.documentURIObject);
    const site = uri.prePath === this.document.documentURIObject.prePath ? "" : `//${uri.hostPort}`;
    return samePage ? [] : [`→ ${shorten(site + uri.filePath, MAX_NAME)}${uri.query ? "?…" : ""}`];
  }

  #name(element, content, canBePicture = true) {
    const labelled = element.getAttribute("aria-labelledby");
    if (labelled) {
      const root = element.getRootNode();
      const text = labelled.split(/\s+/).map(id => root.getElementById?.(id)?.textContent ?? "").join(" ");
      if (squash(text)) {
        return squash(text);
      }
    }
    const label = element.getAttribute("aria-label") || element.getAttribute("alt");
    if (label) {
      return squash(label);
    }
    const labels = labelsOf(element);
    if (labels.length) {
      const text = squash(labels.map(entry => entry.innerText).join(" "));
      if (text) {
        return text;
      }
    }
    const tag = tagOf(element);
    if (tag === "INPUT" && ["submit", "reset", "button"].includes(element.type)) {
      return element.value || element.type;
    }
    const own = tag === "TEXTAREA" || element.isContentEditable ? "" : content;
    return own || squash(element.getAttribute("placeholder") || element.getAttribute("title") ||
      (canBePicture && this.#pictureName(element)) ||
      (["INPUT", "SELECT", "TEXTAREA", "IFRAME"].includes(tag) ? element.name ?? "" : ""));
  }

  /** Many buttons only hold a picture. */
  #pictureName(element) {
    const picture = element.querySelector("img[alt], [aria-label], [title], svg title");
    return picture?.getAttribute("alt") || picture?.getAttribute("aria-label") || picture?.getAttribute("title") ||
      (picture?.localName === "title" ? picture.textContent : "");
  }

  #states(element) {
    const states = [];
    const tag = tagOf(element);
    const value = text => states.push(`value=${JSON.stringify(shorten(squash(text), MAX_VALUE))}`);
    if (isSecret(element)) {
      rememberSecret(element); // Also finds fields inside of components
      states.push("secret", contentOf(element) ? "filled" : "empty");
    } else if (tag === "SELECT") {
      value([...element.selectedOptions].map(option => option.label).join(", "));
      if (element.options.length <= 20) {
        states.push(`options=${JSON.stringify([...element.options].map(option => squash(option.label)))}`);
      }
    } else if (["INPUT", "LABEL"].includes(tag) && ["checkbox", "radio"].includes((element.control ?? element).type)) {
      states.push((element.control ?? element).checked ? "checked" : "not checked");
    } else if (["INPUT", "TEXTAREA"].includes(tag) &&
        !["submit", "reset", "button", "image", "file"].includes(element.type)) {
      if (element.value) {
        value(element.value);
      }
    } else if (element.isContentEditable && element.innerText) {
      value(element.innerText);
    }
    const names = element.getAttributeNames();
    for (const attribute of ["checked", "expanded", "selected", "pressed", "current"]) {
      const state = names.includes(`aria-${attribute}`) ? element.getAttribute(`aria-${attribute}`) : "";
      if (/^[a-z]{1,20}$/.test(state) && !(state === "false" && attribute === "current")) {
        states.push(`${attribute}=${state}`);
      }
    }
    // Asking an element for something that its kind does not have is slow.
    const isField = FIELD_TAGS.has(tag);
    if ((isField && element.disabled) || element.getAttribute("aria-disabled") === "true") {
      states.push("disabled");
    }
    if (isField && element.required) {
      states.push("required");
    }
    return states;
  }

  #ref(element, doc) {
    let ref = this.#refOf.get(element);
    if (!ref) {
      ref = `d${doc}e${this.#nextRef++}`;
      this.#refOf.set(element, ref);
      this.#refs.set(ref, Cu.getWeakReference(element));
    }
    return ref;
  }

  #element(ref) {
    const element = this.#refs.get(ref)?.get();
    if (!element?.isConnected) {
      throw new PageError(`${ref} is no longer on the page. Call read_page again.`);
    }
    return element;
  }

  // Finding and waiting

  /** Finds elements by what read_page shows of them, for example Send or button "Send". */
  #find({ find, doc }) {
    const [, role, quoted] = /^([a-z ]+?)(?: \d)? "(.*)"$/i.exec(find.trim()) ?? [];
    // Not squash: it would turn a guessed password into the text that stands for the real one.
    const wanted = (quoted ?? find).replace(/\s+/g, " ").trim().toLowerCase();
    const levels = [[], [], []];
    const search = nodes => {
      for (const node of nodes) {
        if (node.ref && node.name && (role ? node.role === role : node.interactive)) {
          const name = node.name.toLowerCase();
          const level = name === wanted ? 0 : name.startsWith(wanted) ? 1 : name.includes(wanted) ? 2 : -1;
          levels[level]?.push(node);
        }
        search(node.kids ?? []);
      }
    };
    if (this.#root && wanted) {
      search(this.#toNodes(this.#walk(this.#root, { doc, budget: MAX_ELEMENTS })));
    }
    const best = levels.find(level => level.length) ?? [];
    return { level: levels.indexOf(best), matches: best.map(node => ({ ref: node.ref, line: node.line })) };
  }

  /** Requests of this page that can still change it. */
  #requests() {
    const { TYPE_FETCH, TYPE_XMLHTTPREQUEST, TYPE_SCRIPT } = Ci.nsIContentPolicy;
    const requests = [...(this.document.documentLoadGroup?.requests ?? [])];
    return requests.filter(request => {
      const type = request instanceof Ci.nsIChannel && request.loadInfo?.externalContentPolicyType;
      return [TYPE_FETCH, TYPE_XMLHTTPREQUEST, TYPE_SCRIPT].includes(type);
    });
  }

  #changes(callback) {
    const observer = new this.#win.MutationObserver(callback);
    observer.observe(this.document, { subtree: true, childList: true, characterData: true, attributes: true });
    return observer;
  }

  /** Waits until the page has reacted: no changes for a moment and no new requests under way. */
  async #settle() {
    if (this.document.readyState === "loading") {
      const parsed = new Promise(resolve => this.document.addEventListener("DOMContentLoaded", resolve, { once: true }));
      await Promise.race([parsed, sleep(Math.max(0, MAX_PARSE - this.#win.performance.now()))]);
    }
    const end = ChromeUtils.now() + MAX_SETTLE;
    let last = ChromeUtils.now();
    const observer = this.#changes(() => (last = ChromeUtils.now()));
    while (ChromeUtils.now() < end) {
      const busy = this.#requests().some(request => !this.#known.has(request));
      if (!busy && ChromeUtils.now() - last >= QUIET_TIME) {
        break;
      }
      await new Promise(resolve => setTimeout(resolve, 15));
    }
    observer.disconnect();
    return { stopped: this.#takeStopped() };
  }

  /** Waits for all given conditions. Returns { met } and, for a change, the new text. */
  async #wait({ text, gone, changed, from, time }) {
    const element = changed ? this.#element(changed) : null;
    if (isSecret(element)) {
      throw new PageError(SECRET_MESSAGE);
    }
    // The texts to look for stay as they are: a guessed password must not find a hidden one.
    const plain = value => value?.replace(/\s+/g, " ").trim().toLowerCase();
    const [wanted, unwanted] = [plain(text), plain(gone)];
    const read = () => squash(this.#textOf(element));
    const first = from ?? (element && read());
    const check = () => {
      if (element && read() === first) {
        return false;
      }
      if (text === undefined && gone === undefined) {
        return true;
      }
      const page = squash(this.#textOf(this.#root)).toLowerCase();
      return (wanted === undefined || page.includes(wanted)) && (unwanted === undefined || !page.includes(unwanted));
    };
    const end = ChromeUtils.now() + time;
    let met = check();
    while (!met && ChromeUtils.now() < end) {
      await this.#nextChange(Math.min(500, end - ChromeUtils.now()));
      met = check();
    }
    return { met, from: first, ...(element && met ? { now: shorten(read(), MAX_VALUE) } : {}) };
  }

  /** Resolves soon after the page changes, or when the time is up. */
  #nextChange(time) {
    return new Promise(resolve => {
      const done = () => {
        clearTimeout(timer);
        if (Cu.isDeadWrapper(observer)) {
          return; // The page is gone, and so is the question about it.
        }
        observer.disconnect();
        setTimeout(resolve, 30); // Collects changes that come together.
      };
      const observer = this.#changes(done);
      const timer = setTimeout(done, time);
    });
  }

  /** Where the screenshot has to be blacked out, and where the frames are. */
  #secrets() {
    this.#cursor.hide(); // A picture for Claude shows only the page.
    const boxes = [];
    const frames = [];
    const add = (list, box, more) => {
      const { x, y, width, height } = box;
      list.push({ x, y, width, height, ...more });
    };
    const search = root => {
      const walker = this.document.createTreeWalker(root, 5 /* elements and text */);
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        if (node.nodeType === 3) {
          if (node.data.length >= MIN_SECRET && hide(node.data) !== node.data) {
            const range = this.document.createRange();
            range.selectNode(node);
            [...range.getClientRects()].forEach(box => add(boxes, box));
          }
          continue;
        }
        const frame = frameOf(node);
        if (frame) {
          add(frames, node.getBoundingClientRect(), { id: frame });
        } else if (isSecret(node) && contentOf(node)) {
          add(boxes, node.getBoundingClientRect());
        }
        if (node.openOrClosedShadowRoot && !NATIVE_FIELDS.has(tagOf(node))) {
          search(node.openOrClosedShadowRoot);
        }
      }
    };
    search(this.document);
    return { boxes, frames };
  }

  // Acting

  get #events() {
    // Gecko's own helper for test input. It ships with Zen and is loaded from there.
    if (!this.#eventUtils) {
      this.#eventUtils = { window: this.#win, parent: this.#win, _EU_Ci: Ci, _EU_Cc: Cc };
      Services.scriptloader.loadSubScript(
        "chrome://remote/content/external/EventUtils.js",
        this.#eventUtils
      );
    }
    return this.#eventUtils;
  }

  /** The topmost element at a point, looking into shadow trees. */
  #hit(x, y) {
    let element = this.document.elementFromPoint(x, y);
    while (element?.openOrClosedShadowRoot) {
      const inner = element.openOrClosedShadowRoot.elementFromPoint(x, y);
      if (!inner || inner === element) {
        break;
      }
      element = inner;
    }
    return element;
  }

  /**
   * Returns a visible point of the element, or fails if something covers it.
   * Pages often hide the real field and show its label instead.
   */
  #pointOf(element) {
    try {
      return this.#visiblePointOf(element);
    } catch (error) {
      for (const label of labelsOf(element)) {
        try {
          return this.#visiblePointOf(label);
        } catch {}
      }
      throw error;
    }
  }

  #visiblePointOf(element) {
    element.scrollIntoView({ block: "center", inline: "center", behavior: "instant" });
    const boxes = [...element.getClientRects()].filter(box => box.width > 0 && box.height > 0);
    if (!boxes.length) {
      throw new PageError("The element has no visible size.");
    }
    let cover = null;
    let inside = null;
    for (const box of boxes) {
      const left = Math.max(box.left, 0);
      const top = Math.max(box.top, 0);
      const right = Math.min(box.right, this.#win.innerWidth);
      const bottom = Math.min(box.bottom, this.#win.innerHeight);
      if (right <= left || bottom <= top) {
        continue;
      }
      for (const [fx, fy] of [[0.5, 0.5], [0.2, 0.5], [0.8, 0.5], [0.5, 0.2], [0.5, 0.8]]) {
        const x = left + (right - left) * fx;
        const y = top + (bottom - top) * fy;
        const hit = this.#hit(x, y);
        if (!hit || !(contains(element, hit) || contains(hit, element) || labelsOf(element).some(label => contains(label, hit)))) {
          cover = hit;
        } else if (this.#isOnAnother(hit, element)) {
          inside ??= { x, y };
        } else {
          return { x, y };
        }
      }
    }
    if (inside) {
      return inside;
    }
    if (!cover) {
      throw new PageError("The element is outside the visible area.");
    }
    throw new PageError(`The element is covered by ${quote(cover.localName + (cover.id ? `#${cover.id}` : ""))}. Close or move that first.`);
  }

  /** Whether a click there would press another button than this one, for example Delete in a row of a list. */
  #isOnAnother(hit, element) {
    const inner = innerButton(hit, element);
    return !!inner && !!this.#ownText(element) && (inner.matches(CONTROLS) || this.#stepsAt(inner).length > 0);
  }

  /** Resolves a ref or a point. A point inside a frame is passed back to the parent process. */
  #target({ ref, x, y }) {
    if (ref) {
      ({ x, y } = this.#pointOf(this.#element(ref)));
    }
    const element = this.#hit(x, y);
    if (!element) {
      throw new PageError("There is nothing at this point.");
    }
    const frame = frameOf(element);
    if (frame) {
      this.#cursor.hide(); // It goes on in the frame.
      const box = element.getBoundingClientRect();
      const style = this.#win.getComputedStyle(element);
      return {
        frame,
        x: x - box.left - element.clientLeft - parseFloat(style.paddingLeft),
        y: y - box.top - element.clientTop - parseFloat(style.paddingTop),
      };
    }
    return { element, x, y };
  }

  #click(data) {
    let target = this.#target(data);
    if (target.frame) {
      return target;
    }
    this.#mouse(target, { type: "mousemove" });
    // Menus may open under the mouse, so look again at what is there now.
    target = this.#target({ x: target.x, y: target.y });
    if (target.frame) {
      return target;
    }
    const { element } = target;
    this.#checkViewer(element);
    const button = BUTTONS[data.button ?? "left"];
    if (element.closest("select, option") && button === 0) {
      throw new PageError("Use form_input to choose an option of a select box.");
    }
    if (this.#activated(element).some(entry => entry.matches(":disabled"))) {
      throw new PageError("This is disabled at the moment.");
    }
    if (this.#activated(element).some(entry => entry.localName === "input" && entry.type === "file")) {
      throw new PageError("Files cannot be uploaded. Ask the user to choose the file.");
    }
    if (button === 1) {
      const link = element.closest("a[href]");
      if (!link) {
        throw new PageError("The middle button only works on links, because it can paste what the user has selected.");
      }
      this.#useConsent(element);
      this.#showCursor(target, true);
      const address = URL.parse(link.href.baseVal ?? link.href, link.baseURI);
      if (!address) {
        throw new PageError("This link has no valid address.");
      }
      return { open: address.href }; // Zen opens the link itself, so the page gets no paste.
    }
    // The user agrees to one click, not to several.
    const count = this.#useConsent(element) ? 1 : data.count ?? 1;
    if (button === 2) {
      this.#blockNativeMenu();
    }
    this.#hasActed = true;
    for (let clickCount = 1; clickCount <= count; clickCount++) {
      this.#mouse(target, { type: "mousedown", button, clickCount });
      this.#mouse(target, { type: "mouseup", button, clickCount });
      if (button === 2) {
        this.#mouse(target, { type: "contextmenu", button });
      }
    }
    return { done: true };
  }

  /** Zen shows PDF and JSON files with pages of its own. Their buttons save files and use the user's signatures. */
  get #isViewer() {
    return this.document.nodePrincipal.schemeIs("resource");
  }

  #checkViewer(element) {
    const isPdf = this.document.nodePrincipal.originNoSuffix === PDF_VIEWER;
    if (this.#isViewer && (isPdf ? !element?.closest("#viewer") : element?.closest(".toolbar"))) {
      throw new PageError("The buttons of Zen's own viewer cannot be used. page_text reads the whole file.");
    }
  }

  #mouse({ x, y }, event) {
    this.#showCursor({ x, y }, !event.type || event.type === "mousedown");
    this.#events.synthesizeMouseAtPoint(x, y, event, this.#win);
  }

  /** Pages may show their own menu. Zen's menu would only be in the user's way. */
  #blockNativeMenu() {
    const options = { mozSystemGroup: true, capture: true, once: true };
    this.document.addEventListener("contextmenu", event => event.preventDefault(), options);
  }

  /** Everything that a click on this element can set off: what it is in, and the fields of its labels. */
  #activated(element) {
    const found = [];
    for (let node = element; node && node !== this.document.documentElement; node = above(node)) {
      if (node.nodeType === 1 && node !== this.document.body) {
        found.push(node);
        if (node.localName === "label" && node.control) {
          found.push(node.control);
        }
      }
    }
    return found;
  }

  /** What the user has to agree to before this element is pressed, or null. `more` are the names of chosen options. */
  #consequencesOf(element, more) {
    return this.#stepsAt(element, more).find(({ kind }) => !this.#allowed.includes(kind)) ?? null;
  }

  /** All that pressing this element can do, also what the user has allowed for the whole site. */
  #stepsAt(element, more = []) {
    const isButton = entry => entry.matches(CLICK_TARGETS);
    const isPointer = entry => !!entry && this.#win.getComputedStyle(entry)?.cursor === "pointer";
    let chain = this.#activated(element);
    const isText = entry => isEditable(entry) && !isButton(entry);
    const field = chain.findLastIndex(isText);
    if (field >= 0) {
      // Putting the cursor into a text sets nothing off, but editors can contain buttons.
      chain = chain.slice(0, field).filter(entry => !isText(entry));
    }
    // Pages can make any element clickable. Look at buttons, at what has a pointer, and at everything inside of them.
    // If there is nothing like that, look at everything around the point.
    const first = chain.findIndex(entry => isButton(entry) || isPointer(entry));
    const buttons = first < 0 ? chain : chain.filter((entry, i) => i <= first || isButton(entry) || isPointer(entry));
    // Choosing something does nothing yet.
    const isChoice = !!buttons.find(isButton)?.matches(CHOICES);
    const texts = more.map(text => squash(text ?? ""));
    const stepsIn = (label, max) => stepsOf(label, max).map(kind => ({ label, kind }));
    const steps = texts.flatMap(label => stepsIn(label)).filter(({ kind }) => kind === "delete");
    let question = "";
    for (const entry of buttons) {
      const target = entry.closest(CLICK_TARGETS);
      const content = entry.localName === "select" ? "" : squash(entry.innerText || entry.textContent || "");
      if (content.length <= (target?.matches(LINKS) ? MAX_LINK_TEXT : isButton(entry) ? Infinity : MAX_BUTTON_TEXT)) {
        texts.push(...this.#labelsOf(entry, content));
        if (!hasAddress(target) && entry.localName !== "select" && !isChoice) {
          const names = isButton(entry) || isPointer(entry) ? this.#ownLabelsOf(entry, content) : entry === buttons[0] ? [content] : [];
          const inSearch = isSearch(entry.form ?? entry.closest("form"));
          steps.push(...names.flatMap(label => stepsIn(label)).filter(({ kind }) => kind !== "send" || !inSearch));
          question ||= names.some(isYes) ? this.#questionAround(element) : "";
        }
      }
    }
    const labels = [...texts, question].map(text => squash(text ?? "")).flatMap(text => {
      const reason = consequenceIn(text);
      return !reason ? [] : text.length > MAX_QUESTION ? `${text.slice(0, MAX_NAME)}… ${reason}` : text;
    });
    const all = shorten([...new Set(labels)].slice(0, 3).join(" / "), MAX_REASON);
    return [...(all ? [{ label: all, kind: "press" }] : []), ...steps, ...stepsIn(question, MAX_QUESTION)];
  }

  /** What a dialog asks. Its "Yes" or "OK" says nothing by itself. */
  #questionAround(element) {
    const dialog = this.#activated(element).find(entry => entry.matches(DIALOGS));
    const text = dialog ? squash(dialog.innerText) : "";
    return text.length <= MAX_QUESTION ? text : "";
  }

  /** Stops if the user has to agree first. Returns true if this uses up their agreement. */
  #useConsent(element, more) {
    return this.#agreeTo(this.#consequencesOf(element, more), element);
  }

  #agreeTo(reason, element) {
    if (reason && reason.label !== this.#agreed) {
      throw new ConsentNeeded(reason);
    }
    if (reason) {
      this.#agreed = null;
      this.#lastAgreed = { ...reason, element, time: ChromeUtils.now(), seen: {} };
    }
    return !!reason;
  }

  /**
   * Whether the user has just agreed to this, so that the page may do it in answer. It can press the same button, or
   * send a form after a yes to something big. A yes to deleting something is none to paying, and it is for once.
   */
  #isAgreed({ type, submitter }, button, { label }) {
    const agreed = this.#lastAgreed;
    const isSame = agreed && (agreed.label === label || contains(button, agreed.element) ||
      (agreed.kind === "press" && type === "submit" && !submitter));
    if (!isSame || ChromeUtils.now() - agreed.time >= REACTION_TIME) {
      return false;
    }
    agreed.seen[type] = (agreed.seen[type] ?? 0) + 1;
    return agreed.seen[type] <= MAX_ANSWERS;
  }

  /** What a button says, without the buttons inside of it. A row of a list can hold some, and be clickable as a whole. */
  #ownLabelsOf(entry, content) {
    const text = this.#ownText(entry, content);
    const buttons = buttonsIn(entry);
    // What has no text of its own around a single button belongs to that.
    const isOne = !text && entry.querySelectorAll(buttons).length < 2;
    const labels = isOne ? this.#labelsOf(entry, content) : this.#labelsOf(entry, text, part => !innerButton(part, entry, buttons));
    return labels.map(label => squash(label ?? ""));
  }

  #ownText(entry, content = squash(entry.innerText ?? "")) {
    const inner = content.length > MAX_ROW ? [] : [...entry.querySelectorAll(buttonsIn(entry))];
    return inner.reduce((text, button) => text.replace(squash(button.innerText ?? ""), ""), content).trim();
  }

  /** All that a button says. If it only shows an icon, the technical name of that often tells what it does. */
  #labelsOf(entry, content, isPart = () => true) {
    const parts = [...entry.querySelectorAll("img[alt], [aria-label], [title], svg title")].filter(isPart).slice(0, 20);
    const labels = [content.slice(0, MAX_BUTTON), this.#name(entry, content, false), ...[entry, ...parts].flatMap(part =>
      [part.localName === "title" ? part.textContent : "", ...["aria-label", "title", "alt", "value"].map(name => part.getAttribute(name))])];
    return labels.some(text => squash(text ?? "")) ? labels : [iconIn(entry, isPart)];
  }

  /**
   * What Enter does in this field: the button it stands for, whether it sends the text, and what the user has to agree
   * to. In a chat, only a button next to the field shows that. Some, such as Discord, have none, but the field has a name.
   */
  #enterIn(field) {
    const own = this.#pressedBy("Enter", field);
    if (!this.#canHoldMessage(field)) {
      return { button: own, isSending: false, reason: own && this.#consequencesOf(own) };
    }
    const button = own && this.#consequencesOf(own) ? own : this.#sendButtonFor(field);
    const name = this.#messageName(field);
    const isSending = !!(button || name);
    const label = `Enter (${shorten(name ?? this.#namesOf(field)[0] ?? "", 60)})`;
    return {
      button: button ?? own,
      isSending,
      reason: (button && this.#consequencesOf(button)) ?? (isSending && !this.#allowed.includes("send") ? { label, kind: "send" } : null),
    };
  }

  /** The name of a field for messages. Some editors only show it as long as there is no text, so it is kept. */
  #messageName(field) {
    const name = this.#namesOf(field).find(isMessageName) ?? this.#messageFields.get(field);
    this.#messageFields.set(field, name);
    return name;
  }

  /** Searches send nothing to anybody. */
  #canHoldMessage(field) {
    return isEditable(field) && field.type !== "search" && !field.closest("[role=search]") && !isSearch(field.closest("form")) &&
      !this.#namesOf(field).some(isSearchName);
  }

  /** Editors often keep the name of the field in their first, empty paragraph. */
  #namesOf(field) {
    const hints = [field, field.firstElementChild].flatMap(entry =>
      ["aria-placeholder", "data-placeholder", "placeholder"].map(name => entry?.getAttribute(name)));
    return [this.#name(field, ""), ...hints].map(name => squash(name ?? "")).filter(Boolean);
  }

  /** What a key sets off: a button by itself, or with Enter in a field the form's default button. */
  #pressedBy(key, field) {
    if (!field || !["Enter", " "].includes(key)) {
      return null;
    }
    const isButton = !isEditable(field) && !["checkbox", "radio", "range", "color"].includes(field.type);
    if (isButton || (key === " " && !isEditable(field))) {
      return field;
    }
    if (key === " " || field.localName !== "input" || !field.form) {
      return null;
    }
    return this.#defaultButton(field.form);
  }

  /** In chats, Enter sends the text, although nothing shows that but a button near the field. Looks from the field outwards. */
  #sendButtonFor(field) {
    const form = field.closest("form");
    let budget = MAX_COMPOSER;
    let part;
    const search = entry => {
      budget--;
      if (part-- <= 0 || SKIPPED_TAGS.has(tagOf(entry))) {
        return null;
      }
      if (this.#isSendButton(entry, form)) {
        return entry;
      }
      const isClosed = NATIVE_FIELDS.has(tagOf(entry)) || entry.localName === "svg";
      return isClosed ? null : searchFrom(entry.openOrClosedShadowRoot?.firstElementChild) ?? searchFrom(entry.firstElementChild);
    };
    const searchFrom = first => {
      for (let entry = first; entry && part > 0; entry = entry.nextElementSibling) {
        const found = search(entry);
        if (found) {
          return found;
        }
      }
      return null;
    };
    const searchBeside = (first, step, max) => {
      for (let entry = first; entry && max > 0 && budget > 0; entry = entry[step]) {
        if (!SKIPPED_TAGS.has(tagOf(entry)) && entry.localName !== "br") {
          max--;
          part = MAX_PART;
          const found = search(entry);
          if (found) {
            return found;
          }
        }
      }
      return null;
    };
    let area = field;
    for (let i = 0; i < COMPOSER_LEVELS && area !== this.document.body && above(area); i++) {
      const outer = above(area);
      const max = outer === this.document.body ? NEAR : Infinity;
      // The root of a component has nothing beside it, but its host can have more children.
      const found = area.nodeType === 1
        ? searchBeside(area.nextElementSibling, "nextElementSibling", max) ?? searchBeside(area.previousElementSibling, "previousElementSibling", max)
        : searchBeside(outer.firstElementChild, "nextElementSibling", max);
      if (found) {
        return found;
      }
      area = outer;
    }
    return null;
  }

  #isSendButton(entry, form) {
    const isButton = entry.matches(`${KEY_BUTTONS}, [role=button]`);
    if (!isButton && !entry.matches("a, [onclick]") && this.#win.getComputedStyle(entry).cursor !== "pointer") {
      return false;
    }
    const owner = entry.form ?? entry.closest("form");
    if (hasAddress(entry.closest(LINKS)) || (owner && (owner !== form || isSearch(owner)))) {
      return false;
    }
    // innerText leaves out what is hidden, but is slow, because Zen first has to lay out the page.
    const all = entry.textContent;
    if (!isButton && all.length > MAX_BUTTON) {
      return false;
    }
    const content = squash(all.length > MAX_BUTTON_TEXT ? entry.innerText || all.slice(0, MAX_BUTTON) : all);
    const sends = text => stepsOf(text).includes("send");
    if (content && !sends(content) && !entry.matches(LABELLED) && !entry.querySelector(LABELLED)) {
      return false; // The most common case by far, so make it quick.
    }
    return (isButton || (content.length <= MAX_BUTTON_TEXT && !entry.matches(CHOICES))) &&
      this.#labelsOf(entry, content).some(text => sends(squash(text ?? ""))) && entry.checkVisibility();
  }

  #defaultButton(form) {
    // form.elements leaves out image buttons.
    const buttons = "button, input[type=submit], input[type=image]";
    const isSubmit = entry => entry.form === form && ["submit", "image"].includes(entry.type);
    return [...form.getRootNode().querySelectorAll(buttons)].find(isSubmit) ?? null;
  }

  #hover(data) {
    const target = this.#target(data);
    if (target.frame) {
      return target;
    }
    this.#mouse(target, { type: "mousemove" });
    return { done: true };
  }

  #showCursor(point, isPress = false) {
    try {
      this.#cursor.show(this.document, point, this.#look, isPress);
    } catch (error) {
      console.error(error); // Only a picture for the user. What Claude does must not fail because of it.
    }
  }

  /** Points at an element that is used without the mouse, if it is in view. */
  #pointAt(element, isPress = false) {
    const box = element?.nodeType === 1 && element !== this.#root ? element.getBoundingClientRect() : null;
    if (box?.width && box.height) {
      const [x, y] = [box.x + Math.min(box.width / 2, 200), box.y + box.height / 2];
      if (x >= 0 && y >= 0 && x <= this.#win.innerWidth && y <= this.#win.innerHeight) {
        this.#showCursor({ x, y }, isPress);
      }
    }
  }

  get #focused() {
    let element = this.document.activeElement;
    while (element?.openOrClosedShadowRoot?.activeElement) {
      element = element.openOrClosedShadowRoot.activeElement;
    }
    return element;
  }

  /** If the focus is inside a frame, returns that frame for the parent process. */
  #focusedFrame() {
    const frame = frameOf(this.#focused);
    return frame ? { frame } : null;
  }

  /**
   * The only place that sends keys. Pages can move the focus at any time, so it checks each key.
   * Returns true if the user had to agree to this.
   */
  #press(key, modifiers = {}) {
    const field = this.#focused;
    if (frameOf(field)) {
      throw new PageError("The focus moved into a frame. Give the ref of a field there.");
    }
    // Enter sends a login form, but it would change a text with several lines.
    const harmless = ["Tab", "Escape", ...(field?.localName === "input" ? ["Enter"] : [])];
    if (!harmless.includes(key) && holdsSecret(field)) {
      throw new PageError(SECRET_MESSAGE);
    }
    const isChoice = field?.localName === "select" || (field?.type === "radio" && key.startsWith("Arrow"));
    if (isChoice && !harmless.includes(key)) {
      throw new PageError("Use form_input to choose something here.");
    }
    // Some pages also send with Shift+Enter. To start a new line, there is #breakLine.
    const { button, reason } = key === "Enter" ? this.#enterIn(field) : { button: this.#pressedBy(key, field) };
    if (button) {
      this.#checkViewer(button);
    }
    const chosen = ["Enter", " "].includes(key) && field?.getAttribute("aria-activedescendant");
    const option = chosen && field.getRootNode().getElementById?.(chosen);
    const pressed = button ?? option;
    const usedConsent = this.#agreeTo((pressed && this.#consequencesOf(pressed, [option?.textContent])) ?? reason, pressed ?? field);
    this.#hasActed = true;
    this.#typedAt = key === "Enter" ? this.#typedAt : ChromeUtils.now();
    if (isEditable(field) && !this.#messageFields.has(field)) {
      this.#messageName(field);
    }
    const name = [...key].length > 1 ? `KEY_${key}` : key;
    const isPress = !Object.keys(modifiers).length && field?.matches(key === "Enter" ? KEY_BUTTONS : key === " " ? `${KEY_BUTTONS}, ${KEY_BOXES}` : "no-key");
    const reacted = this.#watchKey();
    this.#events.synthesizeKey(name, modifiers, this.#win);
    // Zen only lets keys press buttons in the tab that the user sees.
    if (!reacted() && isPress && field.isConnected && !field.matches(":disabled")) {
      field.click();
    }
    return usedConsent;
  }

  /** Returns a function that tells whether a key has led to a click, or was handled by the page itself. */
  #watchKey() {
    let reacted = false;
    const note = event => (reacted ||= event.type === "click" || event.defaultPrevented);
    const types = ["keydown", "keypress", "keyup", "click"];
    // The system group comes after the page's own listeners.
    types.forEach(type => this.#win.addEventListener(type, note, { mozSystemGroup: true, capture: type === "click" }));
    return () => {
      types.forEach(type => this.#win.removeEventListener(type, note, { mozSystemGroup: true, capture: type === "click" }));
      return reacted;
    };
  }

  /** Starts a new line in a chat without the Enter key, which could send the text. */
  #breakLine(field) {
    if (this.#focused !== field || holdsSecret(field)) {
      throw new PageError("The focus has moved to something else while the text was typed. Look at the page.");
    }
    this.#hasActed = true;
    this.#typedAt = ChromeUtils.now();
    this.document.execCommand("insertLineBreak");
  }

  /** How long to wait before Enter, because a button for sending could still appear next to the new text. */
  #timeToShowButton(field) {
    const { button, isSending } = this.#enterIn(field);
    return button || isSending || !this.#canHoldMessage(field) ? 0 : Math.max(0, this.#typedAt + SHOW_BUTTON - ChromeUtils.now());
  }

  /** This can return the `rest` that is still to be typed after some time. It then comes back with `again`. */
  #type({ ref, text, replace, submit, again }) {
    if (ref) {
      this.#focus(this.#element(ref));
    } else {
      const frame = this.#focusedFrame();
      if (frame) {
        return frame;
      }
    }
    const field = this.#focused;
    if (holdsSecret(field)) {
      throw new PageError(SECRET_MESSAGE);
    }
    if (!isEditable(field)) {
      throw new PageError("No text field has the focus. Give the ref of the field.");
    }
    if (field.disabled || field.readOnly) {
      throw new PageError(LOCKED_FIELD);
    }
    this.#pointAt(field);
    const lines = text.replace(/\r\n?/g, "\n");
    const { button, isSending, reason } = this.#enterIn(field);
    const isChat = isSending && field.localName !== "input"; // There, Enter always does more than start a new line.
    if (!again && (submit || (lines.includes("\n") && !isChat))) {
      if (reason && reason.label !== this.#agreed) {
        throw new ConsentNeeded(reason); // Before the text is typed, so that the user is asked first.
      }
    }
    if (replace) {
      if (typeof field.select === "function") {
        field.select();
      } else {
        this.#win.getSelection().selectAllChildren(field);
      }
      this.#press("Backspace");
    }
    const characters = [...lines];
    for (const [i, character] of characters.entries()) {
      const wait = character === "\n" && !again && this.#timeToShowButton(field);
      if (wait) {
        return { wait, rest: ["type", { text: characters.slice(i).join(""), submit, again: true }] };
      }
      if (character === "\n" && isChat) {
        this.#breakLine(field);
      } else {
        this.#press({ "\n": "Enter", "\t": "Tab" }[character] ?? character);
      }
    }
    if (submit && lines && (again || !(button || isSending))) {
      // As if Claude had asked for the key, so that a late yes also counts when it asks for it again.
      return { wait: this.#timeToShowButton(field), rest: ["key", { keys: "Enter" }] };
    }
    if (submit) {
      this.#press("Enter");
    }
    return { done: true };
  }

  /** Puts the focus into a text field, or into the one that a component holds. */
  #focus(element) {
    const field = [element, ...element.querySelectorAll(FIELDS)].find(isEditable);
    this.#checkViewer(field ?? element);
    if (isSecret(element) || holdsSecret(field)) {
      throw new PageError(SECRET_MESSAGE);
    }
    if (!field) {
      throw new PageError("This is not a text field.");
    }
    if (field.disabled || field.readOnly) {
      throw new PageError(LOCKED_FIELD);
    }
    if (this.#focused === field) {
      return;
    }
    const point = this.#pointOf(field);
    const hit = this.#hit(point.x, point.y);
    // Pages expect a click before typing. But a button inside of the field must not be pressed.
    const isButton = hit !== field && this.#activated(hit).some(entry => contains(field, entry) && entry.matches(CLICK_TARGETS) && entry !== field);
    if (hit === field || (field.isContentEditable && contains(field, hit) && !isButton)) {
      this.#mouse(point, {});
    }
    if (this.#focused !== field && !contains(field, this.#focused)) {
      field.focus({ preventScroll: true });
    }
  }

  #key(data) {
    const { keys, repeat = 1 } = data;
    const frame = this.#focusedFrame();
    if (frame) {
      return frame;
    }
    const { key, modifiers } = parseKeys(keys);
    const usesClipboard = (modifiers.ctrlKey || modifiers.metaKey) && ["c", "v", "x", "Insert"].includes(key.length === 1 ? key.toLowerCase() : key);
    if (usesClipboard || (modifiers.shiftKey && ["Insert", "Delete"].includes(key))) {
      throw new PageError("The clipboard is off limits, because it often holds passwords. Use type instead.");
    }
    if (this.#isViewer && Object.keys(modifiers).some(name => name !== "shiftKey")) {
      throw new PageError("Shortcuts cannot be used in Zen's own viewer. page_text reads the whole file.");
    }
    if (modifiers.altKey && key.length === 1) {
      throw new PageError("Shortcuts with alt can press buttons of the page. Use click instead.");
    }
    const wait = key === "Enter" && this.#timeToShowButton(this.#focused);
    if (wait) {
      return { wait, rest: ["key", { keys, repeat: data.repeat }] }; // Just as it came, so that a late yes still fits.
    }
    this.#pointAt(this.#focused);
    for (let i = 0; i < repeat; i++) {
      if (this.#press(key, modifiers)) {
        break; // The user agreed to one press, not to several.
      }
    }
    return { done: true };
  }

  #scroll({ ref, direction, amount }) {
    const element = ref ? this.#element(ref) : null;
    if (!direction) {
      if (!element) {
        throw new PageError("Give a direction or a ref.");
      }
      element.scrollIntoView({ block: "center", inline: "center", behavior: "instant" });
      return { done: true };
    }
    const vertical = direction === "up" || direction === "down";
    const box = this.#scrollBox(element ?? this.#hit(this.#win.innerWidth / 2, this.#win.innerHeight / 2), vertical);
    const size = vertical ? box.clientHeight : box.clientWidth;
    const step = size * (amount ?? 0.8) * (direction === "up" || direction === "left" ? -1 : 1);
    box.scrollBy({ [vertical ? "top" : "left"]: step, behavior: "instant" });
    const [position, length] = vertical
      ? [box.scrollTop, box.scrollHeight]
      : [box.scrollLeft, box.scrollWidth];
    return {
      done: true,
      position: `Showing ${Math.round(position)} to ${Math.round(position + size)} of ${length} px.`,
    };
  }

  #scrollBox(start, vertical) {
    for (let node = start; node; node = node.parentElement ?? node.getRootNode().host) {
      const style = this.#win.getComputedStyle(node);
      const overflow = vertical ? style.overflowY : style.overflowX;
      const room = vertical ? node.scrollHeight - node.clientHeight : node.scrollWidth - node.clientWidth;
      if (room > 1 && ["auto", "scroll"].includes(overflow)) {
        return node;
      }
    }
    return this.document.scrollingElement ?? this.document.documentElement;
  }

  #set({ ref, value }) {
    const element = this.#element(ref);
    this.#checkViewer(element);
    if (isSecret(element)) {
      throw new PageError(SECRET_MESSAGE);
    }
    if (element.disabled || element.readOnly) {
      throw new PageError(LOCKED_FIELD);
    }
    this.#pointAt(element, true);
    if (element.localName === "select") {
      const wanted = String(value);
      const options = [...element.options];
      const option =
        options.find(entry => entry.value === wanted) ??
        options.find(entry => squash(entry.label).toLowerCase() === squash(wanted).toLowerCase());
      if (option) {
        this.#useConsent(element, [option.label]);
      }
      if (!option || option.disabled) {
        throw new PageError(`No such option. The page offers: ${options.slice(0, 50).map(o => quote(o.label)).join(", ")}`);
      }
      if (element.multiple) {
        option.selected = true;
      } else {
        element.selectedIndex = option.index;
      }
      for (const type of ["input", "change"]) {
        element.dispatchEvent(new this.#win.Event(type, { bubbles: true }));
      }
      return { done: true, now: shorten(squash(option.label), MAX_VALUE) };
    }
    if (element.localName === "input" && ["checkbox", "radio"].includes(element.type)) {
      if (typeof value !== "boolean") {
        throw new PageError("Give true or false for this field.");
      }
      if (element.checked !== value) {
        this.#useConsent(element);
        element.click();
      }
      return { done: true, now: element.checked ? "checked" : "not checked" };
    }
    const plainInput = element.localName === "input" &&
      !["file", "submit", "reset", "button", "image", "hidden"].includes(element.type);
    if (plainInput || element.localName === "textarea") {
      element.focus({ preventScroll: true });
      element.setUserInput(String(value));
      this.#typedAt = ChromeUtils.now();
      element.dispatchEvent(new this.#win.Event("change", { bubbles: true }));
      return { done: true, now: shorten(squash(element.value), MAX_VALUE) };
    }
    throw new PageError("This is not a form field. Use click or type.");
  }

  // Scripts

  /**
   * A script can leave something behind, so until this document goes, it takes no passwords or codes from the user,
   * and buttons that need the user's agreement only react to real clicks.
   */
  #expectScript({ notices } = {}) {
    this.#notices = notices ?? this.#notices;
    if (!this.#guard) {
      this.#guard = event => this.#guardPress(event);
      this.#guardTyping = event => this.#guardSecret(event);
      this.#outside = this.docShell.chromeEventHandler;
      GUARDED_EVENTS.forEach(type => this.#outside.addEventListener(type, this.#guard, GUARD_OPTIONS));
      TYPING_EVENTS.forEach(type => this.#outside.addEventListener(type, this.#guardTyping, GUARD_OPTIONS));
      this.#rememberSecrets();
    }
    return { done: true };
  }

  /** Something secret is here after all, for example from a password manager. Claude is out until the page is loaded again. */
  #close() {
    if (!this.#sawSecret) {
      this.#sawSecret = true;
      this.sendAsyncMessage("sawSecret");
    }
  }

  /** Comes before the page's own listeners, so neither the page nor what a script left there gets to know the key. */
  #guardSecret(event) {
    const field = event.composedTarget ?? event.target;
    if (field?.nodeType !== 1 || !isSecret(field)) {
      return;
    }
    if (event.type === "input") {
      this.#close();
      return;
    }
    if (!event.isTrusted) {
      return;
    }
    const isKey = event.type.startsWith("key");
    const isShortcut = isKey && ([...event.key].length !== 1 || event.metaKey || (event.ctrlKey && !event.altKey));
    if (isShortcut || event.inputType?.startsWith("delete")) {
      return;
    }
    event.preventDefault();
    event.stopImmediatePropagation();
    this.#notify(field, this.#notices.secret);
  }

  /** The buttons that were held back since the last time. */
  #takeStopped() {
    const labels = [...this.#stopped];
    this.#stopped.clear();
    return labels;
  }

  /** Tells the user on the page why something did not work. */
  #notify(element, text) {
    if (text && element.isConnected) {
      this.#cursor.notify(this.document, element.getBoundingClientRect(), text);
    }
  }

  /** Runs code in the page itself, as Zen's console does, with the rights of the page. */
  async #script({ code, seconds }) {
    if (this.#isViewer) {
      throw new PageError(NOT_IN_VIEWER);
    }
    if (this.#hasSecret()) {
      throw new PageError("Scripts cannot run while a password or code is filled in on this page.");
    }
    this.#expectScript();
    this.#stopped.clear();
    this.#lastReal = -Infinity;
    this.#lastAgreed = null;
    const logs = [];
    const { promise, resolve } = Promise.withResolvers();
    const giveUp = () => resolve({ error: `The script did not end within ${seconds} seconds.` });
    const timer = setTimeout(giveUp, seconds * 1000);
    const page = consoleOf(this.#win);
    const tools = this.#scriptTools({
      zenLog: line => logs.length < MAX_LOGS && logs.push(line),
      zenDone: value => resolve({ value }),
      zenFail: error => resolve({ error }),
    });
    const end = ChromeUtils.now() + seconds * 1000;
    this.#hasScript = true;
    try {
      if (!start(code, page, { zenRun: page.makeDebuggeeValue(tools.zenRun) }) || ChromeUtils.now() > end) {
        giveUp(); // Zen has ended an endless loop.
      }
      const { value, error } = await promise;
      if (this.#sawSecret || this.#hasSecret()) {
        throw new PageError(TAINTED); // It came while the script was running.
      }
      return {
        done: true, value: value && hide(value), error: error && hide(error), logs: logs.splice(0).map(hide),
        stopped: this.#takeStopped(),
      };
    } finally {
      this.#hasScript = false;
      clearTimeout(timer);
    }
  }

  /** Functions for the code from Claude. They look at values of the page, so they have only its rights too. */
  #scriptTools(functions) {
    const sandbox = Cu.Sandbox(this.#win, {
      sandboxPrototype: this.#win, sameZoneAs: this.#win, wantXrays: false, wantComponents: false, sandboxName: "Script of Claude",
    });
    for (const [defineAs, action] of Object.entries(functions)) {
      Cu.exportFunction((...values) => void action(...values.map(String)), sandbox, { defineAs });
    }
    Cu.evalInSandbox(SCRIPT_TOOLS, sandbox, "latest", "zen-bridge", 1);
    return Cu.waiveXrays(sandbox);
  }

  /** Comes before the page's own listeners. Real clicks of the user are trusted and pass. */
  #guardPress(event) {
    const target = event.composedTarget ?? event.target;
    const element = target?.nodeType === 3 ? target.parentElement : target;
    if (event.isTrusted && event.type !== "submit") {
      // What the page does in answer to a click of the user may pass. If Claude clicks, that takes their agreement.
      this.#lastReal = this.#isActing ? this.#lastReal : ChromeUtils.now();
      return;
    }
    const isAnswer = ChromeUtils.now() - this.#lastReal < (this.#hasScript ? REACTION_TIME_IN_SCRIPT : REACTION_TIME);
    if (element?.nodeType !== 1 || element.ownerDocument !== this.document || isAnswer) {
      return;
    }
    const button = event.type === "submit" ? event.submitter ?? this.#defaultButton(element) : element;
    const reason = button && PRESS_EVENTS.includes(event.type) && this.#consequencesOf(button);
    // Many pages send forms by themselves now and then, so that only counts while the script runs.
    if (reason && (reason.kind !== "send" || this.#hasScript) && !this.#isAgreed(event, button, reason)) {
      event.preventDefault();
      event.stopImmediatePropagation();
      this.#stopped.add(reason.label);
      if (!this.#hasScript) {
        this.#notify(button, this.#notices.press);
      }
    } else if (event.type === "click" && this.#hasScript) {
      this.#pointAt(element, true);
    }
  }
}

/** What Zen's developer tools use to run code from their console. Loaded only when it is needed. */
function consoleOf(win) {
  if (!globalThis.Debugger) {
    ChromeUtils.importESModule("moz-src:///devtools/platform/jsdebugger.sys.mjs").addDebuggerToGlobal(globalThis);
  }
  return new Debugger().makeGlobalObjectReference(win);
}

/** Starts code that is either one expression or the body of a function with return. False if Zen has ended it. */
function start(code, page, bindings) {
  const run = body =>
    page.executeInGlobalWithBindings(`zenRun(async console => {${body}\n})`, bindings, { url: "zen-bridge-script", lineNumber: 0 });
  let result = run(`return (\n${code.replace(/[\s;]+$/, "")}\n)`);
  if (result && "throw" in result) {
    result = run(`\n${code}`);
  }
  if (result && "throw" in result) {
    const error = result.throw.unsafeDereference?.();
    throw new PageError(`The script has an error: ${String(error?.message ?? error)} (line ${error?.lineNumber ?? "?"})`);
  }
  return !!result;
}

/** Runs next to the code from Claude, with the same rights. */
const SCRIPT_TOOLS = `
  const zenShow = value => {
    if (value === undefined) return "undefined";
    if (typeof value === "string" || typeof value === "bigint") return String(value);
    if (value instanceof Element) return value.outerHTML.slice(0, 2000);
    if (typeof value?.length === "number" && typeof value.item === "function") value = [...value];
    const seen = new WeakSet();
    const text = JSON.stringify(value, (key, entry) => {
      if (entry instanceof Element) return "<" + entry.localName + (entry.id ? " id=" + entry.id : "") + ">";
      if (typeof entry === "bigint" || typeof entry === "function" || typeof entry === "symbol") return String(entry);
      if (typeof entry === "object" && entry !== null) {
        if (seen.has(entry)) return "(shown above)";
        seen.add(entry);
      }
      return entry instanceof window.Map || entry instanceof window.Set ? [...entry] : entry;
    });
    return text ?? String(value);
  };
  const zenLine = (...values) => zenLog(values.map(zenShow).join(" ").slice(0, 2000));
  const zenConsole = { log: zenLine, info: zenLine, warn: zenLine, error: zenLine, debug: zenLine };
  var zenRun = async action => {
    try {
      zenDone(zenShow(await action(zenConsole)));
    } catch (error) {
      zenFail(typeof error === "object" && error && "message" in error ? (error.name ?? "Error") + ": " + error.message : String(error));
    }
  };
`;

/** Pages that are strict XML write the names of their elements in small letters. What only has the same name in SVG stays small. */
function tagOf(element) {
  const { tagName } = element;
  return tagName < "a" || element.namespaceURI !== "http://www.w3.org/1999/xhtml" ? tagName : tagName.toUpperCase();
}

const FIELDS = "input, textarea, [contenteditable]";
/** True for secret fields, and for editors with a secret part. */
const holdsSecret = field => isSecret(field) ||
  (!!field?.isContentEditable && [...field.querySelectorAll("[contenteditable]")].some(isSecret));
/** What Enter and Space press, and what only Space presses. */
const KEY_BUTTONS = "button, summary, input:is([type=button], [type=submit], [type=reset], [type=image])";
const KEY_BOXES = "input:is([type=checkbox], [type=radio])";

/** The next element outwards as it is drawn, across components. */
const above = node => node.openOrClosedAssignedSlot ?? node.parentNode ?? node.host;
const NO_TEXT = ["checkbox", "radio", "button", "submit", "reset", "file", "image", "range", "color", "hidden"];

const LINKS = "a:not([role=button])";
/** Some frameworks turn a click on such a link into a form that is sent. */
const SENDING_LINKS = ["data-method", "data-turbo-method"].map(name => `[${name}]:not([${name}=get i])`).join(", ");
/** On such a link, a word like Delete is more than the name of a page. */
const DELETING_ADDRESS = /(?<![a-z])(delete|destroy|remove|trash|löschen)(?![a-z])/i;
const LABELLED = "[aria-label], [aria-labelledby], [title], [alt], [value], svg title";

/** Links that lead nowhere are used as buttons. Others have an address, but send or delete something there. */
function hasAddress(link) {
  if (!link?.matches(LINKS) || link.protocol === "javascript:" || link.matches(SENDING_LINKS)) {
    return false;
  }
  const address = (link.getAttribute("href") ?? link.getAttribute("xlink:href") ?? "").trim();
  return !["", "#", "#!"].includes(address) && !DELETING_ADDRESS.test(address);
}

const ICONS = {
  Send: /(?<![a-z])(btn|button|icon|message|msg|chat)?(send|senden|absenden|publish|paper ?plane)(btn|button|icon|message|msg)?(?![a-z])/i,
  Delete: /(?<![a-z])(btn|button|icon)?(delete|trash|garbage|dustbin|löschen)(can|btn|button|icon)?(?![a-z])/i,
};

/** Finds names such as fa-paper-plane or deleteButton in a button that has no other name. */
function iconIn(button, isPart) {
  const parts = [button, ...button.querySelectorAll("*")].slice(0, 20).filter(isPart);
  const values = parts.flatMap(part => [...part.attributes].filter(({ name }) => /^(id|name|class|href|xlink:href|data-.*)$/.test(name)))
    .flatMap(({ value }) => value.slice(0, 2000).split(/\s+/));
  const wordsOf = value => value.replace(/([a-z\d])(?=[A-Z])/g, "$1 ").replace(/[^\p{L}]+/gu, " ");
  for (const [name, icon] of Object.entries(ICONS)) {
    const found = values.find(value => icon.test(wordsOf(value)));
    if (found) {
      return `${name} (${squash(found).slice(0, 30)})`;
    }
  }
  return "";
}

const isSearch = form => !!form && (form.matches("[role=search]") || !!form.querySelector("input[type=search]"));

function isEditable(element) {
  return !!element && (element.isContentEditable || element.localName === "textarea" ||
    (element.localName === "input" && !NO_TEXT.includes(element.type)));
}

/** False for elements that are switched off completely. Fields that are only transparent or tiny still work. */
const isRendered = element => element.checkVisibility({ visibilityProperty: true });

/** Text from the page inside of a message, so that it cannot pass for the message itself. */
const quote = text => JSON.stringify(shorten(squash(String(text)), 60));

/** The id of the frame that an element shows. Old elements such as object can show pages too. */
function frameOf(element) {
  return ["iframe", "frame", "object", "embed"].includes(element?.localName) ? element.browsingContext?.id : undefined;
}

/** Turns "ctrl+a" into a key and its modifiers. */
function parseKeys(keys) {
  const parts = keys.endsWith("+") ? [...keys.slice(0, -1).split("+").filter(Boolean), "+"] : keys.split("+");
  const last = parts.pop();
  const modifiers = {};
  for (const part of parts) {
    const modifier = MODIFIERS[part.trim().toLowerCase()];
    if (!modifier) {
      throw new PageError(`Unknown modifier: ${part}`);
    }
    modifiers[modifier] = true;
  }
  const name = last.trim().toLowerCase();
  const key = KEY_NAMES[name] ??
    (/^f([1-9]|1[0-2])$/.test(name) ? name.toUpperCase() : [...last].length === 1 ? last : null);
  if (!key) {
    throw new PageError(`Unknown key: ${last || keys}`);
  }
  return { key, modifiers };
}

/** If this part of an element is in a button of its own, returns that button. */
function innerButton(part, outer, buttons = buttonsIn(outer)) {
  for (let node = part; node && node !== outer; node = above(node)) {
    if (node.nodeType === 1 && node.matches(buttons)) {
      return contains(outer, node) ? node : null;
    }
  }
  return null;
}

/** What counts as a button of its own inside of this one. In a real button, pieces with a listener are only parts of it. */
function buttonsIn(outer) {
  if (outer.matches(MENU_ITEM)) {
    return ":not(*)";
  }
  const real = `${CONTROLS}, a[href]`;
  return outer.matches(real) ? real : `${real}, [onclick]`;
}

/** Like Node.contains, but across shadow trees. */
function contains(outer, inner) {
  for (let node = inner; node; node = above(node)) {
    if (node === outer) {
      return true;
    }
  }
  return false;
}
