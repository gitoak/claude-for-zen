/** Zen's own functions change its window in several steps, and now and then one of them never comes back. */
import { setTimeout, clearTimeout } from "resource://gre/modules/Timer.sys.mjs";
import { ToolError } from "./Errors.sys.mjs";

const MAX_TIME = 8000;
const MAX_TURN = 10000;

/** Waits for a function of Zen, but not for ever. A page that crashes during an animation is enough to stop one. */
export async function inTime(promise) {
  let timer;
  const tooLate = new Promise((_, reject) => {
    timer = setTimeout(
      () => reject(new ToolError("Zen has not finished this. A page may be asking the user something. Call tabs_list to see how things are.")),
      MAX_TIME
    );
  });
  try {
    return await Promise.race([promise, tooLate]);
  } finally {
    clearTimeout(timer);
  }
}

/** Returns a function that runs others one after the other. One that is stuck holds up the next only for a while. */
export function oneAfterTheOther(maxTurn = MAX_TURN) {
  let free = Promise.resolve();
  return action => {
    const turn = free.then(action);
    const patience = free.then(() => new Promise(resolve => setTimeout(resolve, maxTurn))); // Counts from the start of this turn.
    free = Promise.race([turn.catch(() => {}), patience]);
    return turn;
  };
}
