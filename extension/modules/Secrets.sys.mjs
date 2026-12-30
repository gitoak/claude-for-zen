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

const CONSEQUENCES = new RegExp(
  `${START}(${[
    "buy|pay|purchase|donate|order now",
    "(place|submit|confirm|complete)( your| my| the)? (order|purchase|payment|booking)",
    "(send|transfer) (money|funds|payment)",
    "kaufen|bezahlen|überweisen|spenden|(zahlungs|kosten)pflichtig|jetzt (bestellen|buchen)|book now",
    "(bestellung|zahlung|kauf|buchung) (abschicken|abschließen|absenden|bestätigen)",
    "(delete|close|deactivate)( your| my| this)? account|(account|konto) (löschen|schließen|deaktivieren)",
    "permanently delete|delete permanently|endgültig löschen",
    "authorize|authorise|autorisieren|(grant|allow) access|zugriff (gewähren|erlauben|zulassen)",
  ].join("|")})${END}`,
  "iu"
);

/** Labels of buttons that send or publish something. On links, these words are only names of pages. */
const SENDING = new RegExp(
  `${START}(${[
    "send|submit|post|repost|publish|tweet|comment|invite|merge|reply all",
    "(ab|ver)?senden|(ab|ver)schicken|einreichen|veröffentlichen|posten|kommentieren|einladen|allen antworten",
  ].join("|")})${END}`,
  "iu"
);
const MAX_SENDING = 40;

export const SECRET_MESSAGE =
  "This field is for a password, a code, a key or card data. Ask the user to fill it in themselves.";

export const redact = text => text.replace(KEYS, "[hidden key]");

/** German pages use invisible hyphens in long words. Such characters must not hide a word from these rules. */
const plain = text => text.normalize("NFKC").replace(/\p{Default_Ignorable_Code_Point}/gu, "");

/** The part of a label that shows that a button spends money, deletes an account or hands out access. Or null. */
export function consequenceIn(label) {
  const text = plain(label);
  const found = CONSEQUENCES.exec(text);
  return found && text.slice(Math.max(0, found.index - 30), found.index + found[0].length + 30);
}

export function sends(label) {
  const text = plain(label);
  return text.length <= MAX_SENDING && SENDING.test(text);
}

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
  const isInput = element.localName === "input";
  const tokens = (element.getAttribute("autocomplete") ?? "").toLowerCase().split(/\s+/);
  if (element.localName === "select") {
    return tokens.some(token => AUTOCOMPLETE.has(token));
  }
  if (!isInput && element.localName !== "textarea") {
    for (let node = element.isContentEditable ? element : null; node; node = node.parentElement) {
      if (node.hasAttribute("contenteditable") && hasSecretName(node)) {
        return true;
      }
    }
    return false;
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
