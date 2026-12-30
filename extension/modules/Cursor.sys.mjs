/**
 * Claude's own mouse pointer on a page. It shows the user what Claude does there.
 * Gecko keeps it outside of the document: the page cannot see, read or cover it, and clicks go through it.
 */
import { setTimeout, clearTimeout } from "resource://gre/modules/Timer.sys.mjs";

const SVG = "http://www.w3.org/2000/svg";
const VISIBLE_TIME = 4000;
const NOTICE_TIME = 8000;
const NOTICE_WIDTH = 280;
const STYLE = `
  .cursor {
    position: fixed; inset: 0 auto auto 0; z-index: 1; pointer-events: none;
    opacity: 0; transition: opacity 150ms cubic-bezier(0.23, 1, 0.32, 1);
  }
  .cursor.shown { opacity: 1; }
  .cursor.shown.moving {
    transition: opacity 150ms cubic-bezier(0.23, 1, 0.32, 1), transform 200ms cubic-bezier(0.77, 0, 0.175, 1);
  }
  .cursor[hidden], .ring[hidden], .notice[hidden] { display: none; }
  .notice {
    position: fixed; z-index: 2; pointer-events: none; box-sizing: border-box; max-width: ${NOTICE_WIDTH}px;
    padding: 8px 10px; border: 1px solid #d97757; border-radius: 6px; background: #1f1f1e; color: #fff;
    font: 13px/18px system-ui, sans-serif;
  }
  svg { display: block; width: 22px; height: 22px; overflow: visible; }
  path { stroke: #fff; stroke-width: 1.5; stroke-linejoin: round; paint-order: stroke; }
  .name {
    position: absolute; left: 16px; top: 18px; padding: 1px 6px; border-radius: 6px;
    color: #1f1f1e; font: 600 11px/16px system-ui, sans-serif; white-space: nowrap;
  }
  .ring {
    position: fixed; inset: -18px auto auto -18px; z-index: 0; pointer-events: none;
    box-sizing: border-box; width: 36px; height: 36px; border: 3px solid; border-radius: 50%; opacity: 0;
  }
  @media (prefers-reduced-motion: reduce) {
    .cursor.shown.moving { transition-property: opacity; }
  }
`;

export class Cursor {
  #parts = null;
  #timer = null;
  #noticeTimer = null;

  #create(document) {
    const make = (tag, name) => {
      const element = document.createElement(tag);
      element.className = name;
      return element;
    };
    const { root } = document.insertAnonymousContent();
    // Unlike a style element, this also works on pages that forbid styles.
    const sheet = new document.defaultView.CSSStyleSheet();
    sheet.replaceSync(STYLE);
    root.adoptedStyleSheets.push(sheet);
    const [cursor, name, ring, notice] = ["cursor", "name", "ring", "notice"].map(part => make("div", part));
    notice.hidden = true;
    const picture = document.createElementNS(SVG, "svg");
    const arrow = document.createElementNS(SVG, "path");
    picture.setAttribute("viewBox", "0 0 22 22");
    arrow.setAttribute("d", "M1 1 L6.5 18 L9.8 10.8 L17 7.5 Z");
    picture.append(arrow);
    cursor.append(picture, name);
    root.append(ring, cursor, notice);
    return { cursor, name, ring, arrow, notice };
  }

  /** Moves to a point. The action itself does not wait for this. */
  show(document, { x, y }, { label, color } = {}, isPress = false) {
    const { cursor, name, ring, arrow } = (this.#parts ??= this.#create(document));
    const place = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
    cursor.classList.toggle("moving", cursor.classList.contains("shown"));
    cursor.hidden = false;
    cursor.classList.add("shown");
    cursor.style.transform = place;
    name.textContent = label;
    name.style.backgroundColor = arrow.style.fill = color;
    ring.hidden = false;
    if (isPress) {
      ring.style.borderColor = color;
      ring.getAnimations().forEach(animation => animation.cancel());
      const isCalm = document.defaultView.matchMedia("(prefers-reduced-motion: reduce)").matches;
      ring.style.transform = place;
      ring.animate(
        [{ transform: `${place} scale(${isCalm ? 1 : 0.5})`, opacity: 0.9 }, { transform: `${place} scale(1)`, opacity: 0 }],
        { duration: 300, easing: "cubic-bezier(0.23, 1, 0.32, 1)" }
      );
    }
    clearTimeout(this.#timer);
    this.#timer = setTimeout(() => cursor.classList.remove("shown", "moving"), VISIBLE_TIME);
  }

  /** Text for the user, below or above an element. */
  notify(document, box, text) {
    const { notice } = (this.#parts ??= this.#create(document));
    const { innerWidth, innerHeight } = document.defaultView;
    const isLow = box.bottom > innerHeight - 90;
    notice.textContent = text;
    notice.style.left = `${Math.max(8, Math.min(box.left, innerWidth - NOTICE_WIDTH - 8))}px`;
    notice.style.top = isLow ? "" : `${Math.max(8, box.bottom + 6)}px`;
    notice.style.bottom = isLow ? `${Math.max(8, Math.min(innerHeight - box.top + 6, innerHeight - 90))}px` : "";
    notice.hidden = false;
    clearTimeout(this.#noticeTimer);
    this.#noticeTimer = setTimeout(() => (notice.hidden = true), NOTICE_TIME);
  }

  /** At once, for a picture of the page or when the pointer goes into a frame. */
  hide() {
    if (this.#parts) {
      const { cursor, ring, notice } = this.#parts;
      cursor.hidden = ring.hidden = notice.hidden = true;
      cursor.classList.remove("shown", "moving");
    }
  }

  stop() {
    clearTimeout(this.#timer);
    clearTimeout(this.#noticeTimer);
  }
}
