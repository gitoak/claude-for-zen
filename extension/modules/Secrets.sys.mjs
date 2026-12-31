/** Rules that keep passwords, codes, card data and keys away from Claude. */

// \b does not know umlauts.
const START = "(?<![\\p{L}\\d])";
const END = "(?![\\p{L}\\d])";

const AUTOCOMPLETE = new Set([
  "current-password", "new-password", "one-time-code", "cc-number", "cc-csc", "cc-exp",
  "cc-exp-month", "cc-exp-year",
]);

// Pages often forget the autocomplete attribute, so the field's own words count too.
const FIELD_WORDS = new RegExp(
  [
    "^pass$",
    // These also count as a part of longer words, such as Benutzerpasswort.
    String.raw`password|passwort|passwd|passphrase|passcode|kennwort|einmal ?code|geheimzahl|kreditkart|credit ?card|kartennummer|kartenprüf`,
    START + "(" + [
      "pwd|otp|totp|2fa|mfa|pin|tan|cvv2?|cvc2?|csc|iban|ssn|social security number",
      "one time (code|pin)|(auth|authentication|login|sms|e ?mail) code",
      "(verification|security|recovery|backup|confirmation) (code|key|phrase)s?|seed phrase",
      "(sicherheits|bestätigungs|wiederherstellungs|prüf)(code|schlüssel|ziffer|nummer)",
      "(card|cc) ?(number|num|no|cvc|cvv)|(debit|bank) ?card",
      "api ?(key|token)|(secret|private|access) (key|token)|client secret",
    ].join("|") + ")" + END,
  ].join("|"),
  "iu"
);

const KEYS = new RegExp(
  [
    String.raw`-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)`,
    String.raw`\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]*`,
    String.raw`\bgh[opsur]_\w{30,}`,
    String.raw`\bgithub_pat_\w{30,}`,
    String.raw`\bglpat-[\w-]{20,}`,
    String.raw`\bxox[a-z]-[\w-]{10,}`,
    String.raw`\b(?:AKIA|ASIA)[0-9A-Z]{16}\b`,
    String.raw`\bAIza[\w-]{35}`,
    String.raw`\bsk-[\w-]{20,}`,
    String.raw`\b[rs]k_live_\w{16,}`,
  ].join("|"),
  "g"
);

/** Password managers on the web. Claude never gets to see these. */
const VAULTS = [
  "vault.bitwarden.com", "vault.bitwarden.eu", "1password.com", "1password.eu", "1password.ca",
  "lastpass.com", "dashlane.com", "nordpass.com", "keepersecurity.com", "keepersecurity.eu",
  "passwords.google.com", "pass.proton.me",
];

const anyOf = (...words) => new RegExp(`${START}(${words.join("|")})${END}`, "iu");

const CONSEQUENCES = anyOf(
  "buy|pay|purchase|donate|order now",
  "(place|submit|confirm|complete)( your| my| the| a)? (order|purchase|payment|booking|reservation|bid|trade)",
  "(send|transfer|withdraw) (money|funds|payment)",
  "kaufen|bezahlen|überweisen|spenden|(zahlungs|kosten)pflichtig|jetzt (bestellen|buchen|bieten)|book now|bid now",
  "(bestellung|zahlung|kauf|buchung|reservierung) (abschicken|abschließen|absenden|bestätigen)|gebot abgeben",
  "cancel( your| my| this| the)? (subscription|membership|plan|order|booking|reservation)",
  "(abo|abonnement|mitgliedschaft|vertrag|tarif) (kündigen|beenden)|jetzt kündigen|(bestellung|buchung|reservierung) stornieren",
  "(delete|remove|close|deactivate)( your| my| this| the)? account|(account|konto) (löschen|entfernen|schließen|deaktivieren)",
  "(delete|transfer)( your| my| this| the)? (repository|repo|project|organi[sz]ation|workspace|team|database|domain|server|site|website)",
  "(repository|projekt|organisation|workspace|team|datenbank|domain|server|website) (löschen|übertragen)",
  "permanently delete|delete (permanently|forever)|endgültig löschen|empty( the)? (trash|bin)|papierkorb leeren",
  "authorize|authorise|autorisieren|(grant|allow) access|zugriff (gewähren|erlauben|zulassen)"
);

/** What buttons do whose label is one of these words. On links, they are only names of pages. */
const STEPS = {
  press: anyOf(
    "subscribe|start( your| my)?( free)? trial|upgrade|sell|bid|withdraw|deposit|transfer",
    "abonnieren|(testphase|testzeitraum|probeabo) starten|verkaufen|bieten|auszahlen|einzahlen"
  ),
  delete: anyOf("delete|erase|destroy|löschen"),
  send: anyOf(
    "send|submit|post|repost|publish|tweet|comment|invite|merge|reply all|approve|vote|share now",
    "(ab|ver)?senden|(ab|ver)schicken|einreichen|veröffentlichen|posten|kommentieren|einladen|allen antworten",
    "genehmigen|freigeben|abstimmen|jetzt teilen"
  ),
};
const MAX_STEP = 40;
/** What stands between the things that one button does, as in "Send and delete". */
const AND = /[.,;:!?/&+]|(?<!\p{L})(?:and|und|then|dann|or|oder)(?!\p{L})/iu;
/** Labels for screen readers can be longer, as in "Delete the message from Jane Doe about the meeting". */
const DELETING = /^(delete|erase) .{1,200}$|^.{1,200} löschen$/iu;

/** Buttons that only say yes. What they do is in the question above them. */
const YES = /^(yes|ok|okay|confirm|continue|proceed|i('m| am) sure|ja|bestätigen|weiter|fortfahren)(?!\p{L})/iu;

/** Names of fields for messages. Some chats send with Enter and have no button at all, so that is the only sign. */
const MESSAGE = anyOf(
  "messages?|msg|chat|reply|respond|comments?|say something|write (to|something)|send|tweet",
  "\\p{L}*nachricht|antwort(en)?|kommentar|kommentieren|schreib(e|en)?|senden"
);
const SEARCH = anyOf("search|find|filter|such(e|en|begriff)?|durchsuchen");
/** A channel can also be called "search", and one field can be for both, as in "Search or type a message". */
const WRITING = new RegExp(
  `^(message|reply|write to|nachricht an|antwort)|${START}(${[
    "(type|write|enter|send|add|leave) (an? |your )?(new )?(message|reply|comment)",
    "(eine |deine |ihre )?(neue )?(nachricht|antwort|kommentar) (ein|schreiben|eingeben|senden|verfassen)",
  ].join("|")})${END}`,
  "iu"
);

export const SECRET_MESSAGE =
  "This field is for a password, a code, a key or card data. Ask the user to fill it in themselves.";

export const redact = text => text.replace(KEYS, "[hidden key]");

/** German pages use invisible hyphens in long words. Such characters must not hide a word from these rules. */
const plain = text => text.normalize("NFKC").replace(/\p{Default_Ignorable_Code_Point}/gu, "");

/** The part of a label that shows that a button spends money, deletes something big or hands out access. Or null. */
export function consequenceIn(label) {
  const text = plain(label);
  const found = CONSEQUENCES.exec(text);
  return found && text.slice(Math.max(0, found.index - 30), found.index + found[0].length + 30);
}

/** The kinds of steps that a button with this label stands for, as in "Send and delete". */
export function stepsOf(label, max = MAX_STEP) {
  const text = plain(label);
  if (text.length > max) {
    return DELETING.test(text) ? ["delete"] : [];
  }
  // In "Delete comment", the second word only says what is deleted, so the first kind that fits a part counts.
  const kinds = Object.keys(STEPS);
  const found = text.split(AND).map(part => kinds.find(kind => STEPS[kind].test(part)));
  return kinds.filter(kind => found.includes(kind));
}

export const isYes = label => plain(label).length <= MAX_STEP && YES.test(plain(label));

export const isSearchName = name => SEARCH.test(plain(name)) && !WRITING.test(plain(name));

export const isMessageName = name => MESSAGE.test(plain(name)) && !isSearchName(name);

export function isVault(host) {
  return VAULTS.some(vault => host === vault || host.endsWith(`.${vault}`));
}

/** The labels of each field, by the document or component they are in. */
let labels = new WeakMap();

/** Call this before looking at a page that may have changed. */
export const forgetLabels = () => (labels = new WeakMap());

/** Like element.labels. That searches the whole page for every field, which takes many seconds on large pages. */
export function labelsOf(field) {
  const root = field.getRootNode();
  let found = labels.get(root);
  if (!found) {
    found = new Map();
    for (const label of root.querySelectorAll?.("label") ?? []) {
      if (label.control) {
        found.set(label.control, [...(found.get(label.control) ?? []), label]);
      }
    }
    labels.set(root, found);
  }
  return found.get(field) ?? [];
}

/** What a field holds, whether it is an input or an editable part of the page. */
export const contentOf = field => field.value ?? field.textContent ?? "";

/** Fields that were secret when a script came to the page. It could take away what shows that. */
const marked = new WeakSet();
export const markSecret = field => marked.add(field);

/** True for fields whose content Claude may neither see nor set. */
export function isSecret(element) {
  if (!element) {
    return false;
  }
  if (marked.has(element)) {
    return true;
  }
  const { localName } = element;
  const isInput = localName === "input";
  if (!["input", "textarea", "select"].includes(localName)) {
    for (let node = element.isContentEditable ? element : null; node; node = node.parentElement) {
      if (node.hasAttribute("contenteditable") && hasSecretName(node)) {
        return true;
      }
    }
    return false;
  }
  const tokens = (element.getAttribute("autocomplete") ?? "").toLowerCase().split(/\s+/);
  if (localName === "select") {
    return tokens.some(token => AUTOCOMPLETE.has(token));
  }
  // hasBeenTypePassword stays true when a page shows the password as plain text.
  if (isInput && (element.type === "password" || element.hasBeenTypePassword)) {
    return true;
  }
  if (tokens.some(token => AUTOCOMPLETE.has(token))) {
    return true;
  }
  if (["search", "checkbox", "radio", "submit", "button", "reset", "file", "image", "hidden"].includes(element.type)) {
    return false;
  }
  // Codes are often spread over boxes for one character each.
  return element.maxLength === 1 || hasSecretName(element);
}

function hasSecretName(element) {
  const names = ["name", "id", "placeholder", "aria-label", "data-testid"].map(name => element.getAttribute(name));
  const ofLabels = labelsOf(element).map(label => label.textContent);
  const root = element.getRootNode();
  const others = (element.getAttribute("aria-labelledby") ?? "").split(/\s+/)
    .map(id => id && root.getElementById?.(id)?.textContent);
  return [...names, ...ofLabels, ...others].some(text => text && FIELD_WORDS.test(words(text)));
}

/** "cardNumber" and "card_number" become "card Number" and "card number". */
function words(text) {
  return plain(text).replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[\s_\-.:[\]]+/g, " ").trim();
}
