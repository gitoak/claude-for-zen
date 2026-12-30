/** The socket is open to all programs of this user, so check here and not only in the MCP server. */
import { ToolError } from "./Errors.sys.mjs";

const MAX_TEXT = 5000; // Typing sends real keys, which takes time.
const MAX_VALUE = 200000;
const MAX_CODE = 50000;
const LONG = { value: MAX_VALUE, code: MAX_CODE };

const isString = value => typeof value === "string" && value.length <= MAX_TEXT;
const isBoolean = value => typeof value === "boolean";
const isObject = value => typeof value === "object" && value !== null && !Array.isArray(value);
const isWhole = (min, max) => value => Number.isInteger(value) && value >= min && value <= max;
const isBetween = (min, max) => value => Number.isFinite(value) && value >= min && value <= max;

const PARAMS = {
  tab: Number.isInteger, tabs: Array.isArray, url: isString, to: isString, workspace: isString,
  container: isString, folder: isString, parent: isString, name: isString, icon: isString,
  text: isString, gone: isString, changed: isString, find: isString, trigger: isString, keys: isString,
  ref: isString, query: isString, action: isString, layout: isString,
  direction: value => ["up", "down", "left", "right"].includes(value),
  button: value => ["left", "middle", "right"].includes(value),
  x: Number.isFinite, y: Number.isFinite, amount: isBetween(0, 50), seconds: isBetween(0, 120),
  count: isWhole(1, 3), repeat: value => isBoolean(value) || isWhole(1, 50)(value),
  position: Number.isInteger, offset: isWhole(0, Infinity), max_chars: isWhole(1, 200000),
  minutes: isBetween(0.01, 1440), reload_minutes: isBetween(1, 1440),
  select: isBoolean, interactive: isBoolean, replace: isBoolean, submit: isBoolean, essentials: isBoolean,
  pinned: isBoolean, collapsed: isBoolean, close_tabs: isBoolean, enabled: isBoolean,
  value: value => (typeof value === "string" && value.length <= MAX_VALUE) || isBoolean(value) || Number.isFinite(value),
  code: value => typeof value === "string" && value.length <= MAX_CODE, reason: isString,
  steps: Array.isArray, chains: Array.isArray, when: isObject,
};

export function checkParams(params) {
  for (const [name, value] of Object.entries(params)) {
    if (!Object.hasOwn(PARAMS, name)) {
      throw new ToolError(`Unknown parameter: ${name}`);
    }
    if (typeof value === "string" && value.length > (LONG[name] ?? MAX_TEXT)) {
      throw new ToolError(name === "text"
        ? `text can have ${MAX_TEXT} characters. For more, use form_input with value, or several steps.`
        : `${name} is too long.`);
    }
    if (!PARAMS[name](value)) {
      throw new ToolError(`Invalid value for ${name}.`);
    }
  }
}
